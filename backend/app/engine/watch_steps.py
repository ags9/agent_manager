"""Steps for watching running services: a real check of a web address, and a digest of what happened in a workspace."""
import time
from datetime import timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.engine.outcomes import StepFailed
from app.engine.record import record
from app.engine.render import render
from app.models import Approval, Run, Step, now


def fetch(url: str, timeout: float) -> tuple[int, str, int]:
    """One GET: (status, the first part of the body, milliseconds). Tests put a stand-in here."""
    started = time.monotonic()
    r = httpx.get(url, timeout=timeout, follow_redirects=True, headers={"User-Agent": "agent-manager-check"})
    return r.status_code, r.text[:20000], int((time.monotonic() - started) * 1000)


def _num(v, default: float) -> float:
    try:
        return float(v) if v not in (None, "") else default
    except (TypeError, ValueError):
        return default


def run_http_check(db: Session, run: Run, step: Step, cfg: dict, ctx: dict) -> tuple[dict, str]:
    url, want, needle = render(cfg.get("url"), ctx).strip(), int(_num(cfg.get("expect_status"), 200)), render(cfg.get("contains"), ctx).strip()
    timeout = min(60.0, max(1.0, _num(cfg.get("timeout_seconds"), 10)))
    if not (url.startswith("https://") or url.startswith("http://")):
        raise StepFailed("ADDRESS-INVALID", f"'{url}' is not a web address. It starts with https:// or http://.")
    step.input = {"url": url, "expect_status": want, "contains": needle, "timeout_seconds": timeout}
    status, ms, why = None, None, None
    try:
        status, body, ms = fetch(url, timeout)
        if status != want:
            why = f"answered {status}, expected {want}"
        elif needle and needle not in body:
            why = f"answered {status} but the text '{needle[:60]}' was not in the answer"
    except httpx.TimeoutException:
        why = f"did not answer within {timeout:g} seconds"
    except httpx.HTTPError as e:
        why = f"could not be reached ({e.__class__.__name__})"
    healthy = why is None
    # the same check in the previous run of this workflow: a workflow can then speak only when something changed
    before = db.scalar(select(Step).join(Run, Run.id == Step.run_id).where(Run.workflow_id == run.workflow_id, Run.id != run.id, Step.node_id == step.node_id, Step.status == "succeeded")
                       .order_by(Step.started_at.desc()).limit(1))
    previous = (before.output or {}).get("result") if before else None
    result = "healthy" if healthy else "failing"
    changed = (previous is not None and previous != result) or (previous is None and not healthy)
    text = f"{url} is healthy ({status} in {ms} ms)." if healthy else f"{url} is failing: it {why}."
    if changed and previous:
        text += f" It was {previous} at the previous check."
    out = {"action": "http.check", "url": url, "status": status, "ms": ms, "result": result, "previous": previous, "changed": "true" if changed else "false", "text": text}
    if changed or not healthy:
        record(db, run.workspace_id, "system.action", text, run_id=run.id, step_id=step.id, data={"url": url, "status": status, "ms": ms, "result": result})
    return out, "ok" if healthy else "failed"


def run_digest(db: Session, run: Run, step: Step, cfg: dict, ctx: dict) -> tuple[dict, str]:
    hours = max(1.0, _num(cfg.get("hours"), 12))
    since = now() - timedelta(hours=hours)
    step.input = {"hours": hours, "since": since.isoformat()}
    runs = db.scalars(select(Run).where(Run.workspace_id == run.workspace_id, Run.created_at >= since, Run.id != run.id).order_by(Run.created_at)).all()
    by_status: dict[str, int] = {}
    by_flow: dict[str, dict[str, int]] = {}
    for r in runs:
        by_status[r.status] = by_status.get(r.status, 0) + 1
        f = by_flow.setdefault(r.workflow_name, {})
        f[r.status] = f.get(r.status, 0) + 1
    decided = db.scalars(select(Approval).where(Approval.workspace_id == run.workspace_id, Approval.decided_at >= since, Approval.status != "pending")).all()
    pending = db.scalars(select(Approval).where(Approval.workspace_id == run.workspace_id, Approval.status == "pending").order_by(Approval.created_at)).all()
    cost = float(db.scalar(select(func.coalesce(func.sum(Step.cost_usd), 0.0)).join(Run, Run.id == Step.run_id).where(Run.workspace_id == run.workspace_id, Step.started_at >= since)) or 0.0)
    auto = sum(1 for a in decided if a.status == "auto")
    lines = [f"Activity in the last {hours:g} hours", "",
             f"Runs started: {len(runs)}" + (" (" + ", ".join(f"{n} {s}" for s, n in sorted(by_status.items())) + ")" if runs else ""),
             f"Decisions made: {len(decided)} ({auto} passed on an agent's record, {len(decided) - auto} by a person)",
             f"Decisions still waiting: {len(pending)}", f"Agent spend: ${cost:.2f}", ""]
    if by_flow:
        lines += ["By workflow:"] + [f"- {name}: " + ", ".join(f"{n} {s}" for s, n in sorted(st.items())) for name, st in sorted(by_flow.items())] + [""]
    failed = [r for r in runs if r.status == "failed"]
    if failed:
        lines += ["Failed runs:"] + [f"- {r.title}: {r.error or 'no reason recorded'}" for r in failed[:15]] + [""]
    if pending:
        lines += ["Waiting on a person:"] + [f"- {a.title} (needs {a.required_role}, waiting since {a.created_at:%Y-%m-%d %H:%M} UTC)" for a in pending[:15]] + [""]
    if not runs and not pending:
        lines += ["Nothing ran and nothing is waiting."]
    text = "\n".join(lines).strip()
    return {"hours": hours, "runs": len(runs), "by_status": by_status, "failed": len(failed), "waiting": len(pending), "decided": len(decided), "passed_on_record": auto, "cost_usd": round(cost, 4), "text": text}, "out"
