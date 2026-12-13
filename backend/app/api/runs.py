import uuid

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.api.schemas import CallbackIn, DecisionIn, EventIn
from app.db import get_db
from app.engine.executor import StepFailed, _end, callback_token, complete_step, spent_this_month
from app.engine.record import person, record
from app.engine.scorecard import task_record
from app.errors import Refusal
from app.policy import policy
from app.models import Agent, Approval, Event, Run, Step, User, Workflow, now
from app.security import Member, at_least, current_member

router = APIRouter(prefix="/api", tags=["runs"])


def step_out(s: Step, agents: dict) -> dict:
    return {"id": str(s.id), "node_id": s.node_id, "kind": s.kind, "label": s.label, "attempt": s.attempt, "status": s.status, "handle": s.handle,
            "input": s.input or {}, "output": s.output or {}, "error": s.error, "agent": agents.get(s.agent_id), "task": s.task, "cost_usd": s.cost_usd,
            "tokens_in": s.tokens_in, "tokens_out": s.tokens_out, "wait_event": s.wait_event,
            "started_at": s.started_at.isoformat(), "finished_at": s.finished_at.isoformat() if s.finished_at else None}


def event_out(e: Event) -> dict:
    return {"id": str(e.id), "at": e.at.isoformat(), "actor_kind": e.actor_kind, "actor": e.actor, "kind": e.kind, "summary": e.summary, "data": e.data or {},
            "run_id": str(e.run_id) if e.run_id else None, "step_id": str(e.step_id) if e.step_id else None}


def run_out(db: Session, r: Run, full: bool = True) -> dict:
    starter = db.get(User, r.started_by) if r.started_by else None
    out = {"id": str(r.id), "title": r.title, "workflow_id": str(r.workflow_id), "workflow": r.workflow_name, "workflow_version": r.workflow_version, "status": r.status,
           "cost_usd": r.cost_usd, "error": r.error, "started_by": starter.name if starter else None,
           "created_at": r.created_at.isoformat(), "finished_at": r.finished_at.isoformat() if r.finished_at else None}
    waiting = db.scalars(select(Step).where(Step.run_id == r.id, Step.status == "waiting")).all()
    out["trigger"], out["repeats"] = (r.state or {}).get("trigger") or "manual", int((r.state or {}).get("repeats") or 0)
    out["waiting_on"] = [{"label": s.label, "kind": s.kind, "event": s.wait_event if s.kind == "control.wait" else "GitHub" if (s.wait_event or "").startswith("poll:") else None} for s in waiting]
    if full:
        agents = {a.id: a.name for a in db.scalars(select(Agent).where(Agent.workspace_id == r.workspace_id))}
        out["inputs"] = r.inputs or {}
        out["definition"] = r.definition
        out["steps"] = [step_out(s, agents) for s in db.scalars(select(Step).where(Step.run_id == r.id).order_by(Step.started_at, Step.id))]
        out["events"] = [event_out(e) for e in db.scalars(select(Event).where(Event.run_id == r.id).order_by(Event.at, Event.id))]
        out["approvals"] = [approval_out(db, a, full=False) for a in db.scalars(select(Approval).where(Approval.run_id == r.id).order_by(Approval.created_at))]
    return out


def approval_out(db: Session, a: Approval, full: bool = True, user: Member | None = None) -> dict:
    run = db.get(Run, a.run_id)
    decider = db.get(User, a.decided_by) if a.decided_by else None
    out = {"id": str(a.id), "title": a.title, "question": a.question, "status": a.status, "required_role": a.required_role, "edited": a.edited, "note": a.note,
           "run_id": str(a.run_id), "run_title": run.title if run else "", "workflow": run.workflow_name if run else "", "step_id": str(a.step_id),
           "agent": (a.evidence or {}).get("subject", {}).get("agent"), "task": a.subject_task,
           "decided_by": decider.name if decider else None, "decided_at": a.decided_at.isoformat() if a.decided_at else None,
           "due_at": a.due_at.isoformat() if a.due_at else None, "overdue": bool(a.status == "pending" and a.due_at and a.due_at < now()), "created_at": a.created_at.isoformat()}
    if full:
        out["evidence"] = a.evidence or {}
        out["agent_id"] = str(a.subject_agent_id) if a.subject_agent_id else None
        # the agent's record on this task, so the decision is made knowing how its work has fared before
        out["track_record"] = task_record(db, a.subject_agent_id, a.subject_task) if a.subject_agent_id and a.subject_task else None
        starter = db.get(User, run.started_by) if run and run.started_by else None
        out["started_by"] = starter.name if starter else None
        if user is not None:
            can, why = _may_decide(a, run, user)
            out["can_decide"], out["cannot_decide_reason"] = can, why
    return out


def _may_decide(a: Approval, run: Run | None, user: Member) -> tuple[bool, str | None]:
    if a.status != "pending":
        return False, "This has already been decided."
    if not at_least(user, a.required_role):
        return False, f"This gate needs the {a.required_role} role in {user.workspace.name}; you are {user.role} there."
    if ((a.evidence or {}).get("four_eyes") or policy(user.workspace)["four_eyes_always"]) and run and run.started_by == user.id:
        return False, "Four eyes: the person who started the run may not decide this gate."
    return True, None


def _run(db: Session, user: Member, rid: uuid.UUID) -> Run:
    r = db.get(Run, rid)
    if not r or r.workspace_id != user.workspace_id:
        raise Refusal(404, "RUN-NOT-FOUND", "There is no such run here.")
    return r


@router.get("/runs")
def runs(status: str | None = None, workflow_id: uuid.UUID | None = None, limit: int = Query(50, le=200), user: Member = Depends(current_member), db: Session = Depends(get_db)):
    q = select(Run).where(Run.workspace_id == user.workspace_id)
    if status:
        q = q.where(Run.status == status)
    if workflow_id:
        q = q.where(Run.workflow_id == workflow_id)
    return {"runs": [run_out(db, r, full=False) for r in db.scalars(q.order_by(Run.created_at.desc()).limit(limit))]}


@router.get("/runs/{rid}")
def get_run(rid: uuid.UUID, user: Member = Depends(current_member), db: Session = Depends(get_db)):
    return run_out(db, _run(db, user, rid))


@router.post("/runs/{rid}/cancel")
def cancel(rid: uuid.UUID, user: Member = Depends(current_member), db: Session = Depends(get_db)):
    r = _run(db, user, rid)
    if r.status not in ("running", "waiting"):
        raise Refusal(409, "RUN-ENDED", f"The run has already {r.status}.")
    if r.started_by != user.id and not at_least(user, "lead"):
        raise Refusal(403, "ROLE-REQUIRED", "Only the person who started a run, a lead or an admin may cancel it.")
    for s in db.scalars(select(Step).where(Step.run_id == r.id, Step.status == "waiting")):
        s.status, s.error, s.finished_at = "failed", "cancelled", now()
    for a in db.scalars(select(Approval).where(Approval.run_id == r.id, Approval.status == "pending")):
        a.status, a.note, a.decided_by, a.decided_at = "rejected", "The run was cancelled.", user.id, now()
        a.subject_agent_id = None      # a cancellation says nothing about the agent's work; keep it out of the track record
    record(db, r.workspace_id, "run.cancel_requested", f"Cancelled by {user.name}", run_id=r.id, **person(user))
    _end(db, r, "cancelled", f"Cancelled by {user.name}")
    db.commit()
    return run_out(db, r)


@router.post("/runs/{rid}/events")
def send_event(rid: uuid.UUID, body: EventIn, user: Member = Depends(current_member), db: Session = Depends(get_db)):
    r = _run(db, user, rid)
    step = db.scalar(select(Step).where(Step.run_id == r.id, Step.status == "waiting", Step.kind == "control.wait", Step.wait_event == body.name))
    if not step:
        raise Refusal(409, "EVENT-NOT-AWAITED", f"This run is not waiting for an event named '{body.name}'.")
    record(db, r.workspace_id, "event.received", f"Event '{body.name}' received", run_id=r.id, step_id=step.id, data=body.data, **person(user))
    try:
        complete_step(db, r, step, {"event": body.name, "data": body.data, "text": body.name}, "out")
    except StepFailed as e:
        raise Refusal(409, e.code, e.message)
    return run_out(db, r)


# ── approvals ───────────────────────────────────────────────────────────────

@router.get("/approvals")
def approvals(scope: str = "waiting", user: Member = Depends(current_member), db: Session = Depends(get_db)):
    q = select(Approval).where(Approval.workspace_id == user.workspace_id)
    q = q.where(Approval.status == "pending") if scope == "waiting" else q.where(Approval.status != "pending")
    rows = db.scalars(q.order_by(Approval.created_at.desc()).limit(200)).all()
    out = []
    for a in rows:
        d = approval_out(db, a, full=False)
        d["can_decide"] = _may_decide(a, db.get(Run, a.run_id), user)[0]
        out.append(d)
    waiting_for_me = sum(1 for a in db.scalars(select(Approval).where(Approval.workspace_id == user.workspace_id, Approval.status == "pending")) if _may_decide(a, db.get(Run, a.run_id), user)[0])
    return {"approvals": out, "waiting_for_me": waiting_for_me}


@router.get("/approvals/{aid}")
def get_approval(aid: uuid.UUID, user: Member = Depends(current_member), db: Session = Depends(get_db)):
    a = db.get(Approval, aid)
    if not a or a.workspace_id != user.workspace_id:
        raise Refusal(404, "APPROVAL-NOT-FOUND", "There is no such approval here.")
    return approval_out(db, a, user=user)


@router.post("/approvals/{aid}/decide")
def decide(aid: uuid.UUID, body: DecisionIn, user: Member = Depends(current_member), db: Session = Depends(get_db)):
    a = db.get(Approval, aid)
    if not a or a.workspace_id != user.workspace_id:
        raise Refusal(404, "APPROVAL-NOT-FOUND", "There is no such approval here.")
    run, step = db.get(Run, a.run_id), db.get(Step, a.step_id)
    ok, why = _may_decide(a, run, user)
    if not ok:
        raise Refusal(409 if a.status != "pending" else 403, "APPROVAL-NOT-YOURS" if a.status == "pending" else "APPROVAL-DECIDED", why or "")
    if body.decision not in ("approve", "changes", "reject"):
        raise Refusal(422, "DECISION-UNKNOWN", "A decision is approve, changes or reject.")
    if body.decision in ("changes", "reject") and not (body.note or "").strip():
        raise Refusal(422, "NOTE-REQUIRED", "Say why — the note goes back to the agent and onto the record.")
    subject_id = (a.evidence or {}).get("subject", {}).get("node_id")
    original = ((run.state or {}).get("steps", {}).get(subject_id) or {}).get("text")
    edited = body.decision == "approve" and body.edited_text is not None and body.edited_text.strip() != (original or "").strip()
    if edited:
        # The approver's version is what continues downstream; the agent's original stays on its step and in the record.
        state = dict(run.state)
        state["steps"][subject_id] = dict(state["steps"][subject_id]) | {"text": body.edited_text, "edited_by": user.name}
        run.state = state
        flag_modified(run, "state")
    a.status = {"approve": "approved", "changes": "changes", "reject": "rejected"}[body.decision]
    a.edited, a.note, a.decided_by, a.decided_at = edited, (body.note or "").strip() or None, user.id, now()
    handle = {"approve": "approved", "changes": "changes", "reject": "rejected"}[body.decision]
    record(db, a.workspace_id, f"approval.{a.status}", f"{a.title}: {'approved' + (' with edits' if edited else '') if a.status == 'approved' else 'sent back' if a.status == 'changes' else 'rejected'} by {user.name}",
           run_id=run.id, step_id=step.id, data={"note": a.note, "edited": edited, **({"original": original, "edited_text": body.edited_text} if edited else {})}, **person(user))
    try:
        complete_step(db, run, step, {"decision": a.status, "note": a.note or "", "edited": edited, "by": user.name, "text": a.note or a.status}, handle)
    except StepFailed as e:
        raise Refusal(409, e.code, e.message)
    return approval_out(db, a, user=user)


# ── the record ──────────────────────────────────────────────────────────────

@router.get("/record")
def the_record(kind: str | None = None, actor_kind: str | None = None, run_id: uuid.UUID | None = None, limit: int = Query(200, le=1000),
               user: Member = Depends(current_member), db: Session = Depends(get_db)):
    q = select(Event).where(Event.workspace_id == user.workspace_id)
    if kind:
        q = q.where(Event.kind.like(kind + "%"))
    if actor_kind:
        q = q.where(Event.actor_kind == actor_kind)
    if run_id:
        q = q.where(Event.run_id == run_id)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    return {"total": total, "events": [event_out(e) for e in db.scalars(q.order_by(Event.at.desc(), Event.id).limit(limit))]}


@router.get("/overview")
def overview(user: Member = Depends(current_member), db: Session = Depends(get_db)):
    by_status = dict(db.execute(select(Run.status, func.count()).where(Run.workspace_id == user.workspace_id).group_by(Run.status)).all())
    pending = db.scalars(select(Approval).where(Approval.workspace_id == user.workspace_id, Approval.status == "pending")).all()
    decided = db.scalars(select(Approval).where(Approval.workspace_id == user.workspace_id, Approval.status.in_(["approved", "changes", "rejected"]), Approval.subject_agent_id.is_not(None))).all()
    unchanged = sum(1 for a in decided if a.status == "approved" and not a.edited)
    return {"runs": {s: by_status.get(s, 0) for s in ("running", "waiting", "succeeded", "failed", "cancelled")},
            "waiting_for_me": sum(1 for a in pending if _may_decide(a, db.get(Run, a.run_id), user)[0]), "waiting_total": len(pending),
            "workflows": db.scalar(select(func.count()).select_from(Workflow).where(Workflow.workspace_id == user.workspace_id)),
            "agents": db.scalar(select(func.count()).select_from(Agent).where(Agent.workspace_id == user.workspace_id)),
            "spend_usd": round(float(db.scalar(select(func.coalesce(func.sum(Run.cost_usd), 0.0)).where(Run.workspace_id == user.workspace_id)) or 0.0), 4),
            "spend_month_usd": round(spent_this_month(db, user.workspace_id), 4), "monthly_budget_usd": policy(user.workspace)["monthly_budget_usd"],
            "decisions": len(decided), "first_pass_rate": round(unchanged / len(decided), 3) if decided else None,
            "auto_passed": db.scalar(select(func.count()).select_from(Approval).where(Approval.workspace_id == user.workspace_id, Approval.status == "auto"))}


# ── the callback door for outside agents ────────────────────────────────────

@router.post("/hooks/workflows/{workflow_id}")
def workflow_hook(workflow_id: uuid.UUID, payload: dict, token: str | None = Query(default=None), x_hook_token: str | None = Header(default=None), db: Session = Depends(get_db)):
    """Another system — a monitoring tool, say — starts a run by posting JSON here. The token is part of the workflow's address."""
    from app.engine.executor import entry_of, hook_token, start_from_hook
    from app.models import Workflow, Workspace
    wf = db.get(Workflow, workflow_id)
    entry = entry_of(wf.definition) if wf else None
    if not wf or not entry or entry["kind"] != "trigger.webhook" or (token or x_hook_token) != hook_token(workflow_id):
        raise Refusal(404, "HOOK-UNKNOWN", "Nothing is listening at that address.")
    if db.get(Workspace, wf.workspace_id).archived_at:
        raise Refusal(409, "WORKSPACE-ARCHIVED", "That workspace is archived; nothing can be started in it.")
    if wf.status != "ready":
        raise Refusal(409, "WORKFLOW-NOT-READY", "That workflow is a draft and cannot be started yet.")
    try:
        run, repeat = start_from_hook(db, wf, payload)
    except StepFailed as e:
        raise Refusal(422, e.code, e.message)
    return {"run_id": str(run.id), "status": run.status, "repeat": repeat}


@router.post("/hooks/steps/{step_id}")
def step_callback(step_id: uuid.UUID, body: CallbackIn, token: str = Query(...), db: Session = Depends(get_db)):
    """An outside coding agent reports its result here. The token is the one the job was handed out with."""
    step = db.get(Step, step_id)
    if not step or token != callback_token(step_id):
        raise Refusal(404, "CALLBACK-UNKNOWN", "There is no job waiting under that address.")
    run = db.get(Run, step.run_id)
    agent = db.get(Agent, step.agent_id) if step.agent_id else None
    name = agent.name if agent else "outside agent"
    step.cost_usd = max(0.0, body.cost_usd)
    try:
        if body.status == "failed":
            from app.engine.executor import _fail_step, advance
            if step.status != "waiting":
                raise StepFailed("STEP-NOT-WAITING", "That job has already been reported.")
            step.status = "running"
            _fail_step(db, run, step, "AGENT-REPORTED-FAILURE", body.error or "The agent reported that it could not complete the job.")
            advance(db, run)
        else:
            out = {"simulated": False, "agent": name, "task": step.task, "repository": (step.input or {}).get("repository"), "branch": body.branch,
                   "pull_request": body.pull_request, "files": body.files, "diff": body.diff, "summary": body.summary,
                   "text": body.summary or (f"Pull request #{body.pull_request.get('number')}" if body.pull_request else "Change delivered.")}
            record(db, run.workspace_id, "agent.completed", f"{name} reported: {out['text'][:160]}", actor_kind="agent", actor=name, run_id=run.id, step_id=step.id,
                   data={"branch": body.branch, "files": body.files, "cost_usd": step.cost_usd})
            complete_step(db, run, step, out, "out")
    except StepFailed as e:
        raise Refusal(409, e.code, e.message)
    return {"ok": True, "run_status": run.status}
