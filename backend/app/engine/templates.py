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
    "github_ticket_to_merged_pull_request": {
        "name": "Ticket to merged pull request (GitHub)",
        "description": "The same path on real systems: a coding agent that runs as an Actions workflow opens a pull request, GitHub's checks decide whether it goes on, the review is posted on the pull request, and an approved change is merged. Needs a GitHub connection that lists the repository.",
        "steps": ["Start", "Write specification", "Approve specification", "Implement (GitHub)", "Wait for checks", "Review change", "Post review", "Approve change", "Merge", "Notify"],
    },
    "ams_alert_to_resolution": {
        "name": "Alert to resolution (managed services)",
        "description": "A monitoring alert starts the run. An agent triages it — noise, a known issue, or one for an engineer — and a person confirms until the agent's record earns it the right to pass. Known issues get a proposed runbook, an approval, the fix, a health check and a written summary; anything else goes to a lead at once.",
        "steps": ["Alert arrives", "Triage", "Confirm triage", "Noise? Known?", "Plan the fix", "Approve the fix", "Run the runbook", "Check health", "Summarize", "Notify"],
    },
    "ams_health_check": {
        "name": "Scheduled health check (managed services)",
        "description": "Every few minutes the platform calls a service's address itself. It speaks only when something changes: when the service starts failing an agent drafts a first diagnosis and the team is told; when it recovers the team is told once. Arrives as a draft: give it the address to watch.",
        "steps": ["Every 5 minutes", "Check the address", "Changed?", "Diagnose", "Notify"],
    },
    "ams_shift_handover": {
        "name": "Shift handover report (managed services)",
        "description": "Twice a day an agent writes the handover from what actually happened in this workspace — runs, failures, decisions waiting, spend — and a lead approves it before it goes to the team.",
        "steps": ["Every 12 hours", "Activity digest", "Write handover", "Approve", "Send to the team"],
    },
}

_AMS = ("ams_alert_to_resolution", "ams_health_check", "ams_shift_handover")

_AGENTS = [
    {"slug": "spec-writer", "name": "Spec writer", "kind": "prompt", "description": "Turns a ticket into a specification with acceptance criteria.",
     "instructions": "You write software specifications. Be concrete: behavior, acceptance criteria, what is out of scope. Never invent requirements the ticket does not support; list open questions instead.",
     "scopes": ["tickets:read"], "budget_usd_per_run": 0.5, "budget_usd_per_day": 10.0},
    {"slug": "coder", "name": "Coder", "kind": "external", "description": "An outside coding agent. Works on a feature branch and delivers a pull request.",
     "instructions": "adapter: simulated\nSwitch to 'adapter: callback' to hand jobs to a real coding agent that reports back to the step's callback door.",
     "scopes": ["repo:write:agent/*", "repo:read", "ci:read"], "budget_usd_per_run": 5.0, "budget_usd_per_day": 50.0},
    {"slug": "github-coder", "name": "Coder (GitHub)", "kind": "external", "only": ("github_ticket_to_merged_pull_request",),
     "description": "A coding agent that runs as an Actions workflow in the repository and delivers a pull request.",
     "instructions": "adapter: github\nworkflow: coding-agent.yml\ntimeout_minutes: 60",
     "scopes": [], "budget_usd_per_run": 5.0, "budget_usd_per_day": 50.0},
    {"slug": "alert-triager", "name": "Alert triager", "kind": "prompt", "only": ("ams_alert_to_resolution",),
     "description": "Reads a monitoring alert and says what it is: noise, a known issue with a runbook, or one for an engineer.",
     "instructions": "You triage monitoring alerts for an application support team. Begin with exactly one line: 'VERDICT: noise', 'VERDICT: known issue' or 'VERDICT: needs an engineer'. Then give the evidence in the alert for that verdict, and for a known issue name the runbook. When in doubt, say it needs an engineer: a real incident called noise is the worst outcome.",
     "scopes": ["alerts:read", "runbooks:read"], "budget_usd_per_run": 0.25, "budget_usd_per_day": 20.0},
    {"slug": "incident-responder", "name": "Incident responder", "kind": "prompt", "only": ("ams_alert_to_resolution", "ams_health_check"),
     "description": "Proposes what to do about a known issue or a failing service: probable cause, the runbook, the steps, the risk.",
     "instructions": "You propose remediation for production incidents. State the probable cause and how sure you are, the runbook to run, the exact steps, and the risk of running it. Never propose an action outside the named service. If no runbook fits, say so and ask for an engineer.",
     "scopes": ["alerts:read", "runbooks:read", "runbooks:run:approved"], "budget_usd_per_run": 0.5, "budget_usd_per_day": 20.0},
    {"slug": "service-reporter", "name": "Service reporter", "kind": "prompt", "only": ("ams_alert_to_resolution", "ams_shift_handover"),
     "description": "Writes what happened, for people who were not there: incident summaries and shift handovers.",
     "instructions": "You write for an application support team. Be factual and short: what happened, what was done, what is still open, what the next person should look at first. Never state a cause that the material does not support.",
     "scopes": ["workspace:read"], "budget_usd_per_run": 0.25, "budget_usd_per_day": 10.0},
    {"slug": "reviewer", "name": "Reviewer", "kind": "prompt", "description": "Reads a change against its specification and reports findings.",
     "instructions": "You review code changes against a specification. Report blocking findings first, then non-blocking ones. Say plainly when you found nothing blocking.",
     "scopes": ["repo:read"], "budget_usd_per_run": 0.5, "budget_usd_per_day": 10.0},
]


def ensure_agents(db: Session, workspace_id: uuid.UUID, key: str = "") -> dict[str, Agent]:
    conn = db.scalar(select(ModelConnection).where(ModelConnection.workspace_id == workspace_id, ModelConnection.provider == "stub"))
    if not conn:
        conn = ModelConnection(workspace_id=workspace_id, name="Stub model (no key)", provider="stub", model="stub", usd_per_1k_input=0.003, usd_per_1k_output=0.015)
        db.add(conn)
        db.flush()
    out: dict[str, Agent] = {}
    for spec in _AGENTS:
        spec = dict(spec)
        only = spec.pop("only", None)
        if (only and key not in only) or (not only and key in _AMS):
            continue
        a = db.scalar(select(Agent).where(Agent.workspace_id == workspace_id, Agent.slug == spec["slug"]))
        if not a:
            a = Agent(workspace_id=workspace_id, connection_id=conn.id if spec["kind"] == "prompt" else None, **spec)
            db.add(a)
            db.flush()
        out[spec["slug"]] = a
    return out


def build(db: Session, workspace_id: uuid.UUID, key: str) -> dict:
    if key not in TEMPLATES:
        raise KeyError(key)
    a = ensure_agents(db, workspace_id, key)

    def node(id_, kind, label, x, y, **config):
        return {"id": id_, "kind": kind, "label": label, "position": {"x": x, "y": y}, "config": config}

    def edge(s, t, h=None):
        return {"id": f"{s}{':' + h if h else ''}->{t}", "source": s, "target": t, "source_handle": h}

    if key == "github_ticket_to_merged_pull_request":
        return _github(a, node, edge)
    if key in _AMS:
        return {"ams_alert_to_resolution": _ams_alert, "ams_health_check": _ams_health, "ams_shift_handover": _ams_handover}[key](a, node, edge)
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


def _github(a: dict[str, Agent], node, edge) -> dict:
    repo, pr = "{{inputs.repository}}", "{{steps.code.pull_request.number}}"
    nodes = [
        node("start", "trigger.manual", "Start", 40, 60, inputs=[
            {"name": "ticket_title", "label": "Ticket title", "type": "text", "required": True},
            {"name": "ticket_body", "label": "Ticket description", "type": "textarea"},
            {"name": "repository", "label": "Repository (owner/name)", "type": "text", "required": True}]),
        node("spec", "agent.task", "Write specification", 350, 60, agent_id=str(a["spec-writer"].id), task="write_spec",
             prompt="Write a specification for this ticket.\n\nTitle: {{inputs.ticket_title}}\n\nDescription:\n{{inputs.ticket_body}}\n\nReviewer's note on the previous draft (if any):\n{{steps.approve_spec.note}}"),
        node("approve_spec", "human.approval", "Approve specification", 660, 60, title="Specification: {{inputs.ticket_title}}",
             question="Is this the right thing to build? Edit the specification if it is close; send it back with a note if it is not.",
             subject="spec", context=[], role="approver", gate="by_track_record", due_hours=24,
             if_wrong="The coding agent builds exactly this and opens a real pull request. A wrong specification costs a full implementation and review cycle."),
        node("code", "agent.external", "Implement", 970, 60, agent_id=str(a["github-coder"].id), task="implement_change", repository=repo,
             instruction="Implement this specification and open a pull request.\n\n{{steps.spec.text}}\n\nFailing checks on the previous attempt (if any):\n{{steps.checks.text}}\n\nApprover's note on the previous attempt (if any):\n{{steps.approve_change.note}}"),
        node("checks", "github.checks", "Wait for checks", 40, 340, repository=repo, number=pr, timeout_minutes=30, when_none="fail"),
        node("review", "agent.task", "Review change", 350, 340, agent_id=str(a["reviewer"].id), task="review_change",
             prompt="Review this change against its specification.\n\nSpecification:\n{{steps.spec.text}}\n\nChange summary:\n{{steps.code.summary}}\n\nDiff:\n{{steps.code.diff}}"),
        node("post_review", "github.comment", "Post review", 660, 340, repository=repo, number=pr, body="**Review by the Reviewer agent** (run {{run.title}})\n\n{{steps.review.text}}"),
        node("approve_change", "human.approval", "Approve change", 970, 340, title="Change: {{inputs.ticket_title}}",
             question="Does this pull request do what the specification says, and may it be merged?",
             subject="code", context=["spec", "checks", "review"], role="approver", gate="always", four_eyes=False, due_hours=24,
             if_wrong="Approving merges the pull request into the repository's default branch. Whatever deploys from that branch will pick it up."),
        node("merge", "github.merge", "Merge", 970, 620, repository=repo, number=pr, method="squash"),
        node("done", "notify", "Tell the requester", 660, 620, to_role="starter", title="Merged: {{inputs.ticket_title}}", message="{{steps.merge.text}}"),
        node("merge_failed", "notify", "Merge refused", 350, 620, to_role="lead", title="Merge refused: {{inputs.ticket_title}}", message="{{steps.merge.text}}"),
        node("rejected", "notify", "Tell the requester it was rejected", 40, 620, to_role="starter", title="Rejected: {{inputs.ticket_title}}", message="The request was rejected at review. The pull request stays open for a person to close."),
    ]
    edges = [edge("start", "spec"), edge("spec", "approve_spec", "out"), edge("approve_spec", "code", "approved"), edge("approve_spec", "spec", "changes"),
             edge("approve_spec", "rejected", "rejected"), edge("code", "checks", "out"), edge("checks", "review", "ok"), edge("checks", "code", "failed"),
             edge("review", "post_review", "out"), edge("post_review", "approve_change", "ok"), edge("post_review", "approve_change", "failed"),
             edge("approve_change", "merge", "approved"), edge("approve_change", "code", "changes"), edge("approve_change", "rejected", "rejected"),
             edge("merge", "done", "ok"), edge("merge", "merge_failed", "failed")]
    return {"nodes": nodes, "edges": edges}


def _ams_alert(a: dict[str, Agent], node, edge) -> dict:
    alert = "Service: {{inputs.service}}\nSeverity: {{inputs.severity}}\nAlert: {{inputs.summary}}\n\nDetails:\n{{inputs.details}}"
    nodes = [
        node("start", "trigger.webhook", "Alert arrives", 40, 60, dedupe="{{inputs.service}}: {{inputs.summary}}", inputs=[
            {"name": "service", "label": "Service", "type": "text", "required": True},
            {"name": "severity", "label": "Severity", "type": "text"},
            {"name": "summary", "label": "What the alert says", "type": "text", "required": True},
            {"name": "details", "label": "Details", "type": "textarea"}]),
        node("triage", "agent.task", "Triage", 350, 60, agent_id=str(a["alert-triager"].id), task="triage_alert",
             prompt="Triage this alert.\n\n" + alert + "\n\nReviewer's note on your previous triage (if any):\n{{steps.confirm_triage.note}}"),
        node("confirm_triage", "human.approval", "Confirm triage", 660, 60, title="Triage: {{inputs.summary}}",
             question="Is the verdict right? Edit the first line if it is not: the run goes where the verdict says.",
             subject="triage", context=[], role="approver", gate="by_track_record", due_hours=0.25,
             if_wrong="A real incident confirmed as noise is closed and nobody looks at it until it alerts again. A wrong 'known issue' is caught at the next approval, before anything is run."),
        node("is_noise", "control.branch", "Noise?", 970, 60, value="{{steps.triage.text}}", op="contains", against="VERDICT: noise"),
        node("is_known", "control.branch", "Known issue?", 40, 340, value="{{steps.triage.text}}", op="contains", against="VERDICT: known"),
        node("plan", "agent.task", "Plan the fix", 350, 340, agent_id=str(a["incident-responder"].id), task="plan_remediation",
             prompt="Propose the remediation for this alert.\n\n" + alert + "\n\nTriage:\n{{steps.triage.text}}\n\nApprover's note on your previous plan (if any):\n{{steps.approve_fix.note}}"),
        node("approve_fix", "human.approval", "Approve the fix", 660, 340, title="Fix: {{inputs.summary}}",
             question="May this runbook be run against {{inputs.service}} now?",
             subject="plan", context=["triage"], role="approver", gate="always", due_hours=0.5,
             if_wrong="The runbook is run against the live service. A wrong runbook can turn a degraded service into an outage."),
        node("remediate", "system.action", "Run the runbook", 970, 340, action="runbook.run", target="{{inputs.service}}", detail="{{steps.plan.text}}", simulate_result="pass"),
        node("verify", "system.action", "Check health", 40, 620, action="health.check", target="{{inputs.service}}", simulate_result="pass"),
        node("summary", "agent.task", "Summarize", 350, 620, agent_id=str(a["service-reporter"].id), task="write_incident_summary",
             prompt="Write the incident summary.\n\n" + alert + "\n\nTriage:\n{{steps.triage.text}}\n\nWhat was done:\n{{steps.plan.text}}\n\nHealth afterwards:\n{{steps.verify.text}}"),
        node("resolved", "notify", "Tell the team it is resolved", 660, 620, to_role="member", title="Resolved: {{inputs.summary}}", message="{{steps.summary.text}}"),
        node("close_noise", "system.action", "Close as noise", 970, 620, action="ticket.comment", target="{{inputs.service}}", detail="Closed as noise.\n\n{{steps.triage.text}}", simulate_result="pass"),
        node("escalate", "notify", "Hand to an engineer", 350, 900, to_role="lead", title="Needs an engineer: {{inputs.summary}}",
             message="{{inputs.service}} ({{inputs.severity}})\n\n{{steps.triage.text}}\n\n{{steps.remediate.text}} {{steps.verify.text}}"),
    ]
    edges = [edge("start", "triage"), edge("triage", "confirm_triage", "out"), edge("confirm_triage", "is_noise", "approved"), edge("confirm_triage", "triage", "changes"),
             edge("confirm_triage", "escalate", "rejected"), edge("is_noise", "close_noise", "then"), edge("is_noise", "is_known", "else"), edge("is_known", "plan", "then"),
             edge("is_known", "escalate", "else"), edge("plan", "approve_fix", "out"), edge("approve_fix", "remediate", "approved"), edge("approve_fix", "plan", "changes"),
             edge("approve_fix", "escalate", "rejected"), edge("remediate", "verify", "ok"), edge("remediate", "escalate", "failed"), edge("verify", "summary", "ok"),
             edge("verify", "escalate", "failed"), edge("summary", "resolved", "out")]
    return {"nodes": nodes, "edges": edges}


def _ams_health(a: dict[str, Agent], node, edge) -> dict:
    nodes = [
        node("start", "trigger.schedule", "Every 5 minutes", 40, 60, every_minutes=5),
        node("check", "http.check", "Check the address", 350, 60, url="", expect_status=200, contains="", timeout_seconds=10),
        node("newly_failing", "control.branch", "Newly failing?", 660, 60, value="{{steps.check.changed}}", op="equals", against="true"),
        node("diagnose", "agent.task", "First diagnosis", 970, 60, agent_id=str(a["incident-responder"].id), task="diagnose_outage",
             prompt="A scheduled health check has started failing. Give a first diagnosis and what to look at.\n\n{{steps.check.text}}"),
        node("tell_failing", "notify", "Tell the team it is failing", 970, 340, to_role="approver", title="Failing: {{steps.check.url}}", message="{{steps.check.text}}\n\n{{steps.diagnose.text}}"),
        node("recovered", "control.branch", "Just recovered?", 350, 340, value="{{steps.check.changed}}", op="equals", against="true"),
        node("tell_recovered", "notify", "Tell the team it recovered", 660, 340, to_role="approver", title="Recovered: {{steps.check.url}}", message="{{steps.check.text}}"),
    ]
    edges = [edge("start", "check"), edge("check", "newly_failing", "failed"), edge("newly_failing", "diagnose", "then"), edge("diagnose", "tell_failing", "out"),
             edge("diagnose", "tell_failing", "failed"), edge("check", "recovered", "ok"), edge("recovered", "tell_recovered", "then")]
    return {"nodes": nodes, "edges": edges}


def _ams_handover(a: dict[str, Agent], node, edge) -> dict:
    nodes = [
        node("start", "trigger.schedule", "Every 12 hours", 40, 60, every_minutes=720),
        node("digest", "workspace.digest", "Activity digest", 350, 60, hours=12),
        node("write", "agent.task", "Write handover", 660, 60, agent_id=str(a["service-reporter"].id), task="write_handover",
             prompt="Write the shift handover from this activity. Lead with what the next shift must do first.\n\n{{steps.digest.text}}\n\nLead's note on your previous draft (if any):\n{{steps.approve.note}}"),
        node("approve", "human.approval", "Approve handover", 970, 60, title="Shift handover", question="Is this what the next shift needs to know? Edit it if something is missing.",
             subject="write", context=["digest"], role="lead", gate="by_track_record", due_hours=1,
             if_wrong="The next shift starts from this. Something left out is something they do not know to look at."),
        node("send", "notify", "Send to the team", 970, 340, to_role="member", title="Shift handover", message="{{steps.write.text}}"),
    ]
    edges = [edge("start", "digest"), edge("digest", "write", "out"), edge("write", "approve", "out"), edge("approve", "send", "approved"), edge("approve", "write", "changes")]
    return {"nodes": nodes, "edges": edges}
