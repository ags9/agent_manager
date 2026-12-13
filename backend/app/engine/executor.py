"""The engine. A run is a workflow snapshot carried step by step, stored in Postgres so it survives restarts
and can wait for days.

`advance(run)` executes every node on the run's frontier. A node either finishes (its output is stored and the
nodes on the matching outgoing handle join the frontier), waits (for a person or an event — the run rests until
`complete_step` is called), or fails (the run follows a `failed` edge if the node has one, otherwise it ends).
Loops are allowed; no node runs more than `max_visits_per_node` times in one run.
"""
import hashlib
import hmac
import json
import re
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.config import settings
from app.engine import github_steps, providers, watch_steps
from app.engine.kinds import KINDS, default_handle
from app.engine.outcomes import StepFailed, Waiting
from app.engine.record import notify, record
from app.engine.render import render
from app.models import Agent, Approval, AutonomyPolicy, ModelConnection, Run, Step, User, Workspace, now
from app.policy import policy


# ── helpers ─────────────────────────────────────────────────────────────────

def _nodes(run: Run) -> dict[str, dict]:
    return {n["id"]: n for n in run.definition.get("nodes", [])}


def _context(run: Run) -> dict:
    return {"inputs": run.inputs or {}, "steps": (run.state or {}).get("steps", {}), "run": {"id": str(run.id), "title": run.title}}


def _latest_step(db: Session, run: Run, node_id: str) -> Step | None:
    return db.scalar(select(Step).where(Step.run_id == run.id, Step.node_id == node_id).order_by(Step.started_at.desc()).limit(1))


def callback_token(step_id: uuid.UUID) -> str:
    return hmac.new(settings.secret_key.encode(), str(step_id).encode(), hashlib.sha256).hexdigest()[:32]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "change"


def _spent_today(db: Session, agent: Agent) -> float:
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return float(db.scalar(select(func.coalesce(func.sum(Step.cost_usd), 0.0)).where(Step.agent_id == agent.id, Step.started_at >= start)) or 0.0)


def spent_this_month(db: Session, workspace_id: uuid.UUID) -> float:
    start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return float(db.scalar(select(func.coalesce(func.sum(Step.cost_usd), 0.0)).join(Run, Run.id == Step.run_id).where(Run.workspace_id == workspace_id, Step.started_at >= start)) or 0.0)


def _spent_in_run(db: Session, agent: Agent, run: Run) -> float:
    return float(db.scalar(select(func.coalesce(func.sum(Step.cost_usd), 0.0)).where(Step.agent_id == agent.id, Step.run_id == run.id)) or 0.0)


def _agent(db: Session, run: Run, cfg: dict, kind: str) -> Agent:
    try:
        agent = db.get(Agent, uuid.UUID(str(cfg.get("agent_id"))))
    except (ValueError, TypeError):
        agent = None
    if not agent or agent.workspace_id != run.workspace_id:
        raise StepFailed("AGENT-NOT-FOUND", "The agent this step names does not exist.")
    if agent.kind != kind:
        raise StepFailed("AGENT-WRONG-KIND", f"{agent.name} is a {agent.kind} agent; this step needs a {kind} agent.")
    if agent.status != "active":
        raise StepFailed("AGENT-PAUSED", f"{agent.name} is paused. A lead or admin resumes it under Agents.")
    cap = policy(db.get(Workspace, run.workspace_id))["monthly_budget_usd"]
    if cap is not None and spent_this_month(db, run.workspace_id) >= cap:
        raise StepFailed("BUDGET-WORKSPACE", f"This workspace has reached its budget for the month (${cap:.2f}). Nothing was sent. An owner can raise it under Workspace.")
    if _spent_today(db, agent) >= agent.budget_usd_per_day:
        raise StepFailed("BUDGET-DAY", f"{agent.name} has reached its budget for today (${agent.budget_usd_per_day:.2f}). Nothing was sent.")
    return agent


# ── the step kinds ──────────────────────────────────────────────────────────

def _run_agent_task(db: Session, run: Run, step: Step, cfg: dict) -> tuple[dict, str]:
    agent = _agent(db, run, cfg, "prompt")
    step.agent_id, step.task = agent.id, cfg.get("task") or "task"
    ctx = _context(run)
    prompt = render(cfg.get("prompt"), ctx)
    step.input = {"prompt": prompt, "instructions": agent.instructions, "scopes": agent.scopes}
    conn = db.get(ModelConnection, agent.connection_id) if agent.connection_id else None
    try:
        c = providers.complete(conn, step.task, agent.instructions, prompt, ctx)
    except providers.ProviderError as e:
        raise StepFailed("MODEL-UNAVAILABLE", str(e))
    step.tokens_in, step.tokens_out, step.cost_usd = c.tokens_in, c.tokens_out, providers.cost(conn, c)
    db.flush()
    if _spent_in_run(db, agent, run) > agent.budget_usd_per_run:
        raise StepFailed("BUDGET-RUN", f"{agent.name} went past its budget for one run (${agent.budget_usd_per_run:.2f}). Its output was discarded.")
    record(db, run.workspace_id, "agent.completed", f"{agent.name} finished {step.task}", actor_kind="agent", actor=agent.name, run_id=run.id, step_id=step.id,
           data={"task": step.task, "model": c.model, "tokens_in": c.tokens_in, "tokens_out": c.tokens_out, "cost_usd": step.cost_usd, "prompt": prompt, "output": c.text})
    return {"text": c.text, "model": c.model, "agent": agent.name, "task": step.task}, "out"


def _run_agent_external(db: Session, run: Run, step: Step, cfg: dict) -> tuple[dict, str]:
    agent = _agent(db, run, cfg, "external")
    step.agent_id, step.task = agent.id, cfg.get("task") or "change"
    ctx = _context(run)
    instruction, repo = render(cfg.get("instruction"), ctx), render(cfg.get("repository"), ctx)
    job = {"repository": repo, "instruction": instruction, "scopes": agent.scopes, "attempt": step.attempt}
    step.input = job
    record(db, run.workspace_id, "agent.job_sent", f"Job handed to {agent.name}: {step.task} in {repo}", actor_kind="system", run_id=run.id, step_id=step.id, data=job)
    adapter = (agent.instructions or "").strip().lower()
    if adapter.startswith("adapter: github"):
        # A coding agent that runs as an Actions workflow in the repository: real branch, real pull request.
        return github_steps.hand_off(db, run, step, agent, repo.strip(), instruction, (run.state or {}).get("steps", {}).get(step.node_id))
    if adapter.startswith("adapter: callback"):
        # A real outside agent: it does the work in its own time and reports to the callback door.
        step.wait_event = f"external:{step.id}"
        step.output = {"callback": f"/api/hooks/steps/{step.id}?token={callback_token(step.id)}"}
        raise Waiting(step.wait_event)
    title = str((run.inputs or {}).get("ticket_title") or run.title or "change")
    slug = _slug(title)
    number = 100 + int(hashlib.sha256(f"{run.id}{step.attempt}".encode()).hexdigest()[:4], 16) % 900
    files = [{"path": f"src/features/{slug}/handler.py", "additions": 64, "deletions": 0},
             {"path": f"src/features/{slug}/schema.py", "additions": 28, "deletions": 0},
             {"path": f"tests/features/test_{slug.replace('-', '_')}.py", "additions": 71, "deletions": 0}]
    diff = "\n".join([
        f"diff --git a/src/features/{slug}/handler.py b/src/features/{slug}/handler.py", "new file mode 100644",
        "+def handle(request, store):", f"+    \"\"\"{title}.\"\"\"", "+    data = validate(request)", "+    record = store.save(data, by=request.user)", "+    return record",
        "", f"diff --git a/tests/features/test_{slug.replace('-', '_')}.py b/tests/features/test_{slug.replace('-', '_')}.py", "new file mode 100644",
        "+def test_saves_valid_input(store, user): ...", "+def test_refuses_invalid_input(store, user): ...", "+def test_records_who_and_when(store, user): ...",
    ])
    out = {"simulated": True, "agent": agent.name, "task": step.task, "repository": repo, "branch": f"agent/{slug}",
           "pull_request": {"number": number, "title": title, "url": None}, "files": files, "diff": diff,
           "summary": f"Implemented '{title}' in {len(files)} files with tests." + (" Revised after review." if step.attempt > 1 else ""),
           "text": f"Pull request #{number}: {title} — {len(files)} files, +{sum(f['additions'] for f in files)} lines (simulated coding agent)."}
    record(db, run.workspace_id, "agent.completed", f"{agent.name} opened pull request #{number} (simulated)", actor_kind="agent", actor=agent.name, run_id=run.id, step_id=step.id,
           data={"task": step.task, "branch": out["branch"], "files": files})
    return out, "out"


def _run_approval(db: Session, run: Run, step: Step, cfg: dict) -> tuple[dict, str]:
    nodes = _nodes(run)
    rules = policy(db.get(Workspace, run.workspace_id))
    subject_id = cfg.get("subject")
    subject_step = _latest_step(db, run, subject_id) if subject_id else None
    steps_out = (run.state or {}).get("steps", {})
    agent = db.get(Agent, subject_step.agent_id) if subject_step and subject_step.agent_id else None
    evidence = {
        "subject": {"node_id": subject_id, "label": nodes.get(subject_id, {}).get("label", subject_id), "agent": agent.name if agent else None,
                    "task": subject_step.task if subject_step else None, "attempt": subject_step.attempt if subject_step else None,
                    "input": subject_step.input if subject_step else {}, "output": steps_out.get(subject_id, {})},
        "context": [{"node_id": c, "label": nodes.get(c, {}).get("label", c), "kind": nodes.get(c, {}).get("kind"), "output": steps_out.get(c, {})}
                    for c in (cfg.get("context") or []) if c in steps_out],
        "scopes": agent.scopes if agent else [],
        "cost_usd": round(run.cost_usd + sum(s.cost_usd for s in db.scalars(select(Step).where(Step.run_id == run.id, Step.status == "running"))), 6),
        "if_wrong": cfg.get("if_wrong") or "",
        "four_eyes": bool(cfg.get("four_eyes")) or rules["four_eyes_always"],
    }
    ctx = _context(run)
    ap = Approval(workspace_id=run.workspace_id, run_id=run.id, step_id=step.id, title=render(cfg.get("title"), ctx) or "Approval",
                  question=render(cfg.get("question"), ctx), evidence=evidence, required_role=cfg.get("role") or "approver",
                  subject_agent_id=agent.id if agent else None, subject_task=subject_step.task if subject_step else None)
    if cfg.get("due_hours"):
        ap.due_at = now() + timedelta(hours=float(cfg["due_hours"]))
    db.add(ap)
    if cfg.get("gate") == "by_track_record" and agent and subject_step and subject_step.task:
        pol = db.scalar(select(AutonomyPolicy).where(AutonomyPolicy.agent_id == agent.id, AutonomyPolicy.task == subject_step.task))
        if pol and pol.level == "auto" and rules["autonomy_allowed"]:
            granter = db.get(User, pol.set_by) if pol.set_by else None
            ap.status, ap.decided_at = "auto", now()
            ap.note = f"Passed without a person: {agent.name} holds autonomy on {subject_step.task}, granted by {granter.name if granter else 'an admin'} on {pol.set_at:%Y-%m-%d}."
            record(db, run.workspace_id, "approval.auto", f"{ap.title}: passed under earned autonomy ({agent.name} on {subject_step.task})", run_id=run.id, step_id=step.id,
                   data={"agent": agent.name, "task": subject_step.task, "policy_basis": pol.basis})
            return {"decision": "approved", "auto": True, "note": ap.note}, "approved"
    db.flush()
    notify(db, run.workspace_id, f"Approval needed: {ap.title}", run.title, role=ap.required_role, link=f"/inbox/{ap.id}")
    record(db, run.workspace_id, "approval.requested", f"Approval requested: {ap.title}", run_id=run.id, step_id=step.id, data={"role": ap.required_role, "approval_id": str(ap.id)})
    raise Waiting(f"approval:{ap.id}")


def _run_system_action(db: Session, run: Run, step: Step, cfg: dict) -> tuple[dict, str]:
    ctx = _context(run)
    action, target = cfg.get("action") or "", render(cfg.get("target"), ctx)
    ok = (cfg.get("simulate_result") or "pass") == "pass"
    step.input = {"action": action, "target": target, "detail": render(cfg.get("detail"), ctx)}
    if action == "ci.run":
        out = {"simulated": True, "action": action, "target": target, "result": "passed" if ok else "failed",
               "tests": {"passed": 12 if ok else 9, "failed": 0 if ok else 3}, "text": f"CI {'passed' if ok else 'failed'} on {target or 'the pipeline'} (simulated)."}
    elif action == "deploy":
        out = {"simulated": True, "action": action, "target": target, "result": "deployed" if ok else "failed",
               "text": f"{'Deployed to' if ok else 'Deployment failed on'} {target or 'the environment'} (simulated)."}
    elif action == "ticket.comment":
        out = {"simulated": True, "action": action, "target": target, "result": "commented", "text": f"Comment added to {target or 'the ticket'} (simulated)."}
    elif action == "runbook.run":
        out = {"simulated": True, "action": action, "target": target, "result": "completed" if ok else "failed",
               "text": f"Runbook {'completed' if ok else 'failed'}: {target or 'the runbook'} (simulated — no runbook connector is installed)."}
    elif action == "health.check":
        out = {"simulated": True, "action": action, "target": target, "result": "healthy" if ok else "failing",
               "text": f"{target or 'The service'} is {'healthy' if ok else 'still failing'} (simulated check)."}
    else:
        raise StepFailed("ACTION-UNKNOWN", f"There is no action named '{action}'.")
    record(db, run.workspace_id, "system.action", out["text"], run_id=run.id, step_id=step.id, data=step.input | {"result": out["result"], "simulated": True})
    return out, "ok" if ok else "failed"


def _run_branch(db: Session, run: Run, step: Step, cfg: dict) -> tuple[dict, str]:
    value, against, op = render(cfg.get("value"), _context(run)), str(cfg.get("against") or ""), cfg.get("op") or "contains"
    hit = (against.lower() in value.lower()) if op == "contains" else (value.strip() == against.strip()) if op == "equals" else bool(value.strip())
    step.input = {"value": value[:500], "op": op, "against": against}
    return {"result": hit, "text": "then" if hit else "else"}, "then" if hit else "else"


def _run_wait(db: Session, run: Run, step: Step, cfg: dict) -> tuple[dict, str]:
    step.wait_event = str(cfg.get("event") or "continue")
    record(db, run.workspace_id, "run.waiting", f"Waiting for the event '{step.wait_event}'", run_id=run.id, step_id=step.id)
    raise Waiting(step.wait_event)


def _run_notify(db: Session, run: Run, step: Step, cfg: dict) -> tuple[dict, str]:
    ctx = _context(run)
    title, message, to = render(cfg.get("title"), ctx), render(cfg.get("message"), ctx), cfg.get("to_role") or "starter"
    if to == "starter":
        notify(db, run.workspace_id, title, message, user_id=run.started_by, link=f"/runs/{run.id}")
    else:
        notify(db, run.workspace_id, title, message, role=to, link=f"/runs/{run.id}")
    record(db, run.workspace_id, "notify.sent", f"Notified {to}: {title}", run_id=run.id, step_id=step.id, data={"to": to, "message": message})
    return {"to": to, "title": title, "text": message or title}, "out"


def _run_trigger(db: Session, run: Run, step: Step, cfg: dict) -> tuple[dict, str]:
    return dict(run.inputs or {}), "out"


def _github(fn):
    return lambda db, run, step, cfg: fn(db, run, step, cfg, _context(run))


RUNNERS = {"github.checks": _github(github_steps.run_checks), "github.comment": _github(github_steps.run_comment), "github.merge": _github(github_steps.run_merge),
           "github.dispatch": _github(github_steps.run_dispatch), "http.check": _github(watch_steps.run_http_check), "workspace.digest": _github(watch_steps.run_digest),
           "trigger.webhook": _run_trigger, "trigger.schedule": _run_trigger, "trigger.manual": _run_trigger, "agent.task": _run_agent_task, "agent.external": _run_agent_external, "human.approval": _run_approval,
           "system.action": _run_system_action, "control.branch": _run_branch, "control.wait": _run_wait, "notify": _run_notify}


# ── carrying a run ──────────────────────────────────────────────────────────

def _finish_step(db: Session, run: Run, step: Step, output: dict, handle: str) -> None:
    step.status, step.output, step.handle, step.finished_at = "succeeded", output, handle, now()
    state = dict(run.state or {})
    state.setdefault("steps", {})[step.node_id] = output
    run.state = state
    flag_modified(run, "state")
    run.cost_usd = round((run.cost_usd or 0.0) + (step.cost_usd or 0.0), 6)
    _follow(run, step.node_id, handle)


def _follow(run: Run, node_id: str, handle: str) -> bool:
    nodes = _nodes(run)
    kind = nodes[node_id]["kind"]
    targets = [e["target"] for e in run.definition.get("edges", [])
               if e["source"] == node_id and (e.get("source_handle") == handle or (not e.get("source_handle") and handle == default_handle(kind)))]
    run.frontier = list(run.frontier or []) + [t for t in targets if t in nodes]
    flag_modified(run, "frontier")
    return bool(targets)


def _fail_step(db: Session, run: Run, step: Step, code: str, message: str) -> None:
    step.status, step.error, step.handle, step.finished_at = "failed", f"{code}: {message}", "failed", now()
    run.cost_usd = round((run.cost_usd or 0.0) + (step.cost_usd or 0.0), 6)
    state = dict(run.state or {})
    state.setdefault("steps", {})[step.node_id] = {"error": step.error, "text": message}
    run.state = state
    flag_modified(run, "state")
    record(db, run.workspace_id, "step.failed", f"{step.label or step.node_id} failed — {message}", run_id=run.id, step_id=step.id, data={"code": code})
    if not _follow(run, step.node_id, "failed"):
        _end(db, run, "failed", f"{step.label or step.node_id}: {message}")


def _end(db: Session, run: Run, status: str, error: str | None = None) -> None:
    run.status, run.error, run.finished_at, run.frontier = status, error, now(), []
    record(db, run.workspace_id, f"run.{status}", f"Run {status}: {run.title}" + (f" — {error}" if error else ""), run_id=run.id, data={"cost_usd": run.cost_usd})
    if run.started_by and status != "succeeded":
        notify(db, run.workspace_id, f"Run {status}: {run.title}", error or "", user_id=run.started_by, link=f"/runs/{run.id}")


def advance(db: Session, run: Run, budget: int = 200) -> Run:
    """Run everything that is ready. Returns when the run is waiting on a person or an event, or has ended."""
    nodes = _nodes(run)
    while run.status in ("running", "waiting") and run.frontier and budget > 0:
        budget -= 1
        run.status = "running"
        node_id = run.frontier[0]
        run.frontier = list(run.frontier[1:])
        flag_modified(run, "frontier")
        node = nodes.get(node_id)
        if not node:
            continue
        state = dict(run.state or {})
        visits = dict(state.get("visits", {}))
        visits[node_id] = visits.get(node_id, 0) + 1
        state["visits"] = visits
        run.state = state
        flag_modified(run, "state")
        step = Step(run_id=run.id, node_id=node_id, kind=node["kind"], label=node.get("label") or KINDS[node["kind"]]["label"], attempt=visits[node_id])
        db.add(step)
        db.flush()
        if visits[node_id] > settings.max_visits_per_node:
            step.status, step.error, step.finished_at = "failed", "LOOP-LIMIT", now()
            _end(db, run, "failed", f"{step.label} was reached {visits[node_id]} times; a run stops a loop after {settings.max_visits_per_node}.")
            break
        try:
            output, handle = RUNNERS[node["kind"]](db, run, step, node.get("config") or {})
            _finish_step(db, run, step, output, handle)
        except Waiting as w:
            step.status, step.wait_event = "waiting", w.event or step.wait_event
        except StepFailed as f:
            _fail_step(db, run, step, f.code, f.message)
        db.flush()
    if run.status in ("running", "waiting") and not run.frontier:
        waiting = db.scalar(select(func.count()).select_from(Step).where(Step.run_id == run.id, Step.status == "waiting"))
        if waiting:
            run.status = "waiting"
        else:
            _end(db, run, "succeeded")
    db.commit()
    return run


def complete_step(db: Session, run: Run, step: Step, output: dict, handle: str) -> Run:
    """A waiting step is answered (a decision, an event, an outside agent's report); the run carries on."""
    if step.status != "waiting":
        raise StepFailed("STEP-NOT-WAITING", "That step is not waiting for anything.")
    if run.status not in ("running", "waiting"):
        raise StepFailed("RUN-ENDED", f"The run has already {run.status}.")
    step.status = "running"
    _finish_step(db, run, step, output, handle)
    had_edge = any(e["source"] == step.node_id and (e.get("source_handle") == handle or (not e.get("source_handle") and handle == default_handle(step.kind)))
                   for e in run.definition.get("edges", []))
    if step.kind == "human.approval" and handle in ("rejected", "changes") and not had_edge:
        # A refusal with nowhere to go ends the run: nothing downstream may proceed on rejected work.
        _end(db, run, "cancelled", f"{step.label}: {'rejected' if handle == 'rejected' else 'sent back'} — {output.get('note') or 'no note'}")
        db.commit()
        return run
    run.status = "running"
    return advance(db, run)


def fail_waiting(db: Session, run: Run, step: Step, code: str, message: str) -> Run:
    """A waiting step gives up (a timeout, a refusal from the outside system); the run follows its `failed` way out, or ends."""
    step.status = "running"
    _fail_step(db, run, step, code, message)
    return advance(db, run)


def poll_waiting(db: Session) -> int:
    """Look again at every step that waits on an outside system and is due a look."""
    n = 0
    for step in db.scalars(select(Step).where(Step.status == "waiting", Step.wait_event.like("poll:%"))).all():
        run = db.get(Run, step.run_id)
        if not run or run.status not in ("running", "waiting"):
            continue
        due = ((step.output or {}).get("poll") or {}).get("next_at")
        if due and now() < datetime.fromisoformat(due):
            continue
        try:
            done = github_steps.look(db, run, step)
            if done:
                complete_step(db, run, step, done[0], done[1])
                n += 1
            else:
                flag_modified(step, "output")
                db.commit()
        except StepFailed as f:
            fail_waiting(db, run, step, f.code, f.message)
            n += 1
    return n


def hook_token(workflow_id: uuid.UUID) -> str:
    return hmac.new(settings.secret_key.encode(), f"hook:{workflow_id}".encode(), hashlib.sha256).hexdigest()[:32]


def entry_of(definition: dict) -> dict | None:
    return next((n for n in (definition or {}).get("nodes", []) if KINDS.get(n["kind"], {}).get("entry")), None)


def start_run(db: Session, workflow, inputs: dict, user: User | None, title: str | None = None, trigger: str = "manual", dedupe: str | None = None) -> Run:
    entry = entry_of(workflow.definition)
    named = next((str(inputs[k]) for k in ("ticket_title", "title", "summary", "alert", "name") if str(inputs.get(k) or "").strip()), None)
    if not title and not named and trigger == "schedule":
        named = f"{workflow.name} · {now():%Y-%m-%d %H:%M} UTC"
    run = Run(workspace_id=workflow.workspace_id, workflow_id=workflow.id, workflow_name=workflow.name, workflow_version=workflow.version,
              definition=workflow.definition, inputs=inputs, state={"steps": {}, "visits": {}, "trigger": trigger, "dedupe": dedupe, "repeats": 0},
              frontier=[entry["id"]] if entry else [], started_by=user.id if user else None, title=(title or named or workflow.name)[:300])
    db.add(run)
    db.flush()
    how = {"manual": "Run started", "webhook": "Run started by an incoming alert", "schedule": "Run started on schedule"}.get(trigger, "Run started")
    record(db, run.workspace_id, "run.started", f"{how}: {run.title}", actor_kind="person" if user else "system", actor=(user.name if user else "platform"),
           run_id=run.id, data={"workflow": workflow.name, "version": workflow.version, "inputs": inputs, "trigger": trigger})
    return advance(db, run)


def start_from_hook(db: Session, workflow, payload: dict) -> tuple[Run, bool]:
    """Another system posted to a workflow's address. Returns the run, and whether this was a repeat counted on a run in progress."""
    cfg = (entry_of(workflow.definition) or {}).get("config") or {}
    inputs: dict = {}
    for f in cfg.get("inputs") or []:
        v = payload.get(f.get("name"))
        inputs[f["name"]] = "" if v is None else v if isinstance(v, str) else json.dumps(v, default=str)
    missing = [f.get("label") or f["name"] for f in cfg.get("inputs") or [] if f.get("required") and not inputs.get(f["name"], "").strip()]
    if missing:
        raise StepFailed("INPUTS-MISSING", f"What was posted lacks: {', '.join(missing)}.")
    inputs["payload"] = json.dumps(payload, indent=2, default=str)[:20000]
    key = render(cfg.get("dedupe"), {"inputs": inputs}).strip() or None
    if key:
        for active in db.scalars(select(Run).where(Run.workflow_id == workflow.id, Run.status.in_(["running", "waiting"]))):
            if (active.state or {}).get("dedupe") == key:
                state = dict(active.state)
                state["repeats"] = int(state.get("repeats") or 0) + 1
                active.state = state
                flag_modified(active, "state")
                record(db, active.workspace_id, "run.repeat", f"The same alert arrived again ({state['repeats']} repeat{'s' if state['repeats'] != 1 else ''}): {key}", run_id=active.id)
                db.commit()
                return active, True
    return start_run(db, workflow, inputs, None, trigger="webhook", dedupe=key), False


def run_schedules(db: Session) -> int:
    """Start every scheduled workflow that is due. One at a time per workflow: a run still in progress postpones the next."""
    from app.models import Workflow
    n = 0
    for wf in db.scalars(select(Workflow).where(Workflow.status == "ready")).all():
        entry = entry_of(wf.definition)
        if not entry or entry["kind"] != "trigger.schedule":
            continue
        ws = db.get(Workspace, wf.workspace_id)
        if not ws or ws.archived_at:
            continue
        try:
            every = max(1.0, float((entry.get("config") or {}).get("every_minutes") or 15))
        except (TypeError, ValueError):
            every = 15.0
        last = db.scalar(select(Run).where(Run.workflow_id == wf.id, Run.started_by.is_(None)).order_by(Run.created_at.desc()).limit(1))
        if last and (last.status in ("running", "waiting") or (now() - last.created_at).total_seconds() < every * 60):
            continue
        start_run(db, wf, {}, None, trigger="schedule")
        n += 1
    return n


def escalate_overdue(db: Session) -> int:
    """Approvals past their due time: tell the admins once. The run keeps waiting — nothing proceeds without the decision."""
    n = 0
    for ap in db.scalars(select(Approval).where(Approval.status == "pending", Approval.due_at.is_not(None), Approval.due_at < now())):
        if (ap.evidence or {}).get("escalated"):
            continue
        ev = dict(ap.evidence or {})
        ev["escalated"] = True
        ap.evidence = ev
        notify(db, ap.workspace_id, f"Overdue approval: {ap.title}", "No decision within the time allowed.", role="admin", link=f"/inbox/{ap.id}")
        record(db, ap.workspace_id, "approval.overdue", f"Approval overdue: {ap.title}", run_id=ap.run_id, step_id=ap.step_id)
        n += 1
    db.commit()
    return n


def tick(db: Session) -> int:
    """The worker's pass: carry any run left with a frontier (a restart mid-run), look again at steps waiting on an
    outside system, start scheduled workflows that are due, then check overdue approvals."""
    n = 0
    for run in db.scalars(select(Run).where(Run.status == "running")).all():
        if run.frontier:
            advance(db, run)
            n += 1
    n += poll_waiting(db)
    n += run_schedules(db)
    escalate_overdue(db)
    return n
