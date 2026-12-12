"""An agent's track record, per task, from the decisions people made on its work. This is what earned autonomy rests on:
an agent becomes eligible to pass a gate without a person only after an unbroken run of approvals with no edits."""
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Agent, Approval, AutonomyPolicy, Step, Workspace
from app.policy import policy


def scorecard(db: Session, agent: Agent) -> dict:
    decided = db.scalars(select(Approval).where(Approval.subject_agent_id == agent.id, Approval.status.in_(["approved", "rejected", "changes"]))
                         .order_by(Approval.decided_at.asc())).all()
    autos = db.execute(select(Approval.subject_task, func.count()).where(Approval.subject_agent_id == agent.id, Approval.status == "auto").group_by(Approval.subject_task)).all()
    auto_by_task = {t: n for t, n in autos}
    policies = {p.task: p for p in db.scalars(select(AutonomyPolicy).where(AutonomyPolicy.agent_id == agent.id))}
    agg: dict[str | None, list] = {}
    for task, status, cost in db.execute(select(Step.task, Step.status, Step.cost_usd).where(Step.agent_id == agent.id)):
        row = agg.setdefault(task, [0, 0.0, 0])
        row[0] += 1
        row[1] += float(cost or 0.0)
        row[2] += 1 if status == "failed" else 0
    costs = [(t, v[0], v[1], v[2]) for t, v in agg.items()]
    tasks: dict[str, dict] = {}
    for task, runs, cost, failed in costs:
        tasks[task or "task"] = {"task": task or "task", "steps": runs, "failed": int(failed or 0), "cost_usd": round(float(cost), 4), "decided": 0, "approved_unchanged": 0,
                                 "approved_edited": 0, "sent_back": 0, "rejected": 0, "streak": 0, "auto_passed": auto_by_task.get(task, 0)}
    for ap in decided:
        t = tasks.setdefault(ap.subject_task or "task", {"task": ap.subject_task or "task", "steps": 0, "failed": 0, "cost_usd": 0.0, "decided": 0, "approved_unchanged": 0,
                                                         "approved_edited": 0, "sent_back": 0, "rejected": 0, "streak": 0, "auto_passed": auto_by_task.get(ap.subject_task, 0)})
        t["decided"] += 1
        if ap.status == "approved" and not ap.edited:
            t["approved_unchanged"] += 1
            t["streak"] += 1
        else:
            t["streak"] = 0
            t["approved_edited" if ap.status == "approved" else "sent_back" if ap.status == "changes" else "rejected"] += 1
    rules = policy(db.get(Workspace, agent.workspace_id))
    need = rules["autonomy_streak"]
    for t in tasks.values():
        pol = policies.get(t["task"])
        t["first_pass_rate"] = round(t["approved_unchanged"] / t["decided"], 3) if t["decided"] else None
        t["level"] = pol.level if pol else "propose"
        t["eligible"] = t["streak"] >= need
        t["needs"] = max(0, need - t["streak"])
        t["policy"] = {"set_at": pol.set_at.isoformat(), "basis": pol.basis} if pol else None
    return {"agent_id": str(agent.id), "streak_required": need, "autonomy_allowed": rules["autonomy_allowed"], "tasks": sorted(tasks.values(), key=lambda x: x["task"]),
            "cost_usd": round(sum(t["cost_usd"] for t in tasks.values()), 4)}


def task_record(db: Session, agent_id: uuid.UUID, task: str) -> dict | None:
    agent = db.get(Agent, agent_id)
    if not agent:
        return None
    return next((t for t in scorecard(db, agent)["tasks"] if t["task"] == task), None)
