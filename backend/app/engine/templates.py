"""Workflow templates. A template arrives with the agents it needs (created if this organization does not have them),
so it runs at once on the stub model and a lead only has to swap in real connections."""
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Agent, ModelConnection

TEMPLATES = {
    "ticket_to_tested_change": {
        "name": "Ticket to tested change",
        "description": "A ticket becomes an approved specification, a coding agent's pull request, a reviewed change, and a deployment to the test environment — with a person deciding at the specification and at the change.",
        "steps": ["Start", "Write specification", "Approve specification", "Implement", "Run tests", "Review change", "Approve change", "Deploy to test", "Notify"],
    },
}

_AGENTS = [
    {"slug": "spec-writer", "name": "Spec writer", "kind": "prompt", "description": "Turns a ticket into a specification with acceptance criteria.",
     "instructions": "You write software specifications. Be concrete: behavior, acceptance criteria, what is out of scope. Never invent requirements the ticket does not support; list open questions instead.",
     "scopes": ["tickets:read"], "budget_usd_per_run": 0.5, "budget_usd_per_day": 10.0},
    {"slug": "coder", "name": "Coder", "kind": "external", "description": "An outside coding agent. Works on a feature branch and delivers a pull request.",
     "instructions": "adapter: simulated\nSwitch to 'adapter: callback' to hand jobs to a real coding agent that reports back to the step's callback door.",
     "scopes": ["repo:write:agent/*", "repo:read", "ci:read"], "budget_usd_per_run": 5.0, "budget_usd_per_day": 50.0},
    {"slug": "reviewer", "name": "Reviewer", "kind": "prompt", "description": "Reads a change against its specification and reports findings.",
     "instructions": "You review code changes against a specification. Report blocking findings first, then non-blocking ones. Say plainly when you found nothing blocking.",
     "scopes": ["repo:read"], "budget_usd_per_run": 0.5, "budget_usd_per_day": 10.0},
]


def ensure_agents(db: Session, workspace_id: uuid.UUID) -> dict[str, Agent]:
    conn = db.scalar(select(ModelConnection).where(ModelConnection.workspace_id == workspace_id, ModelConnection.provider == "stub"))
    if not conn:
        conn = ModelConnection(workspace_id=workspace_id, name="Stub model (no key)", provider="stub", model="stub", usd_per_1k_input=0.003, usd_per_1k_output=0.015)
        db.add(conn)
        db.flush()
    out: dict[str, Agent] = {}
    for spec in _AGENTS:
        a = db.scalar(select(Agent).where(Agent.workspace_id == workspace_id, Agent.slug == spec["slug"]))
        if not a:
            a = Agent(workspace_id=workspace_id, connection_id=conn.id if spec["kind"] == "prompt" else None, **spec)
            db.add(a)
            db.flush()
        out[spec["slug"]] = a
    return out


def build(db: Session, workspace_id: uuid.UUID, key: str) -> dict:
    if key != "ticket_to_tested_change":
        raise KeyError(key)
    a = ensure_agents(db, workspace_id)

    def node(id_, kind, label, x, y, **config):
        return {"id": id_, "kind": kind, "label": label, "position": {"x": x, "y": y}, "config": config}

    def edge(s, t, h=None):
        return {"id": f"{s}{':' + h if h else ''}->{t}", "source": s, "target": t, "source_handle": h}

    nodes = [
        node("start", "trigger.manual", "Start", 40, 60, inputs=[
            {"name": "ticket_title", "label": "Ticket title", "type": "text", "required": True},
            {"name": "ticket_body", "label": "Ticket description", "type": "textarea"},
            {"name": "repository", "label": "Repository", "type": "text", "required": True}]),
        node("spec", "agent.task", "Write specification", 350, 60, agent_id=str(a["spec-writer"].id), task="write_spec",
             prompt="Write a specification for this ticket.\n\nTitle: {{inputs.ticket_title}}\n\nDescription:\n{{inputs.ticket_body}}\n\nReviewer's note on the previous draft (if any):\n{{steps.approve_spec.note}}"),
        node("approve_spec", "human.approval", "Approve specification", 660, 60, title="Specification: {{inputs.ticket_title}}",
             question="Is this the right thing to build? Edit the specification if it is close; send it back with a note if it is not.",
             subject="spec", context=[], role="approver", gate="by_track_record", due_hours=24,
             if_wrong="The coding agent builds exactly this. A wrong specification costs a full implementation and review cycle."),
        node("code", "agent.external", "Implement", 970, 60, agent_id=str(a["coder"].id), task="implement_change", repository="{{inputs.repository}}",
             instruction="Implement this specification on a feature branch and open a pull request.\n\n{{steps.spec.text}}\n\nReviewer's note on the previous attempt (if any):\n{{steps.approve_change.note}}"),
        node("tests", "system.action", "Run tests", 40, 340, action="ci.run", target="{{inputs.repository}}", simulate_result="pass"),
        node("review", "agent.task", "Review change", 350, 340, agent_id=str(a["reviewer"].id), task="review_change",
             prompt="Review this change against its specification.\n\nSpecification:\n{{steps.spec.text}}\n\nChange summary:\n{{steps.code.summary}}\n\nDiff:\n{{steps.code.diff}}"),
        node("approve_change", "human.approval", "Approve change", 660, 340, title="Change: {{inputs.ticket_title}}",
             question="Does this change do what the specification says, and is it safe to deploy to the test environment?",
             subject="code", context=["spec", "tests", "review"], role="approver", gate="always", four_eyes=False, due_hours=24,
             if_wrong="The change is deployed to the test environment only. Production is not touched by this workflow."),
        node("deploy", "system.action", "Deploy to test", 970, 340, action="deploy", target="test", simulate_result="pass"),
        node("done", "notify", "Tell the requester", 970, 620, to_role="starter", title="Deployed to test: {{inputs.ticket_title}}",
             message="{{steps.code.text}} is on the test environment."),
        node("deploy_failed", "notify", "Deployment failed", 660, 620, to_role="lead", title="Deployment failed: {{inputs.ticket_title}}", message="{{steps.deploy.text}}"),
        node("rejected", "notify", "Tell the requester it was rejected", 350, 620, to_role="starter", title="Rejected: {{inputs.ticket_title}}",
             message="The request was rejected at review."),
    ]
    edges = [edge("start", "spec"), edge("spec", "approve_spec", "out"), edge("approve_spec", "code", "approved"), edge("approve_spec", "spec", "changes"),
             edge("approve_spec", "rejected", "rejected"), edge("code", "tests", "out"), edge("tests", "review", "ok"), edge("tests", "code", "failed"),
             edge("review", "approve_change", "out"), edge("approve_change", "deploy", "approved"), edge("approve_change", "code", "changes"),
             edge("approve_change", "rejected", "rejected"), edge("deploy", "done", "ok"), edge("deploy", "deploy_failed", "failed")]
    return {"nodes": nodes, "edges": edges}
