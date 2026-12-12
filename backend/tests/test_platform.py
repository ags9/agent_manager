"""The platform's promises, each as a test: a run is carried step by step and rests at its gates; an approval shows its
evidence and is decided by the right person; autonomy is earned and granted on the record; budgets and loop limits stop
work; outside agents report through a door; the record keeps everything."""
from datetime import timedelta

from sqlalchemy import select

from tests.conftest import INPUTS, Api, decide, start, waiting


def step_labels(run: dict) -> list[str]:
    return [f"{s['label']}#{s['attempt']}:{s['status']}" for s in run["steps"]]


def test_a_ticket_is_carried_to_the_test_environment_with_two_people_deciding(admin: Api, workflow: dict):
    assert workflow["status"] == "ready" and workflow["issues"] == [] and workflow["steps"] == 11
    run = start(admin, workflow)
    # the run rests at the first gate; nothing past it has happened
    assert run["status"] == "waiting" and [s["label"] for s in run["steps"]] == ["Start", "Write specification", "Approve specification"]
    assert run["waiting_on"][0]["label"] == "Approve specification"
    spec_step = run["steps"][1]
    assert spec_step["agent"] == "Spec writer" and spec_step["task"] == "write_spec" and spec_step["cost_usd"] > 0 and "Let agents reassign a ticket" in spec_step["output"]["text"]
    # the approval carries its evidence: what the agent was asked, what it produced, what it may touch, what is at stake
    (ap,) = waiting(admin)
    assert ap["can_decide"] and ap["agent"] == "Spec writer" and ap["task"] == "write_spec"
    full = admin.get(f"/api/approvals/{ap['id']}").json()
    ev = full["evidence"]
    assert "Acceptance criteria" in ev["subject"]["output"]["text"] and "Let agents reassign a ticket" in ev["subject"]["input"]["prompt"]
    assert ev["scopes"] == ["tickets:read"] and "full implementation" in ev["if_wrong"] and full["can_decide"] is True
    assert decide(admin, ap["id"]).json()["status"] == "approved"
    # the coding agent, the tests and the reviewer ran; the run rests at the second gate with all three shown
    run = admin.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "waiting" and [s["label"] for s in run["steps"]][3:] == ["Implement", "Run tests", "Review change", "Approve change"]
    code = next(s for s in run["steps"] if s["label"] == "Implement")
    assert code["output"]["simulated"] is True and code["output"]["branch"] == "agent/let-agents-reassign-a-ticket" and code["input"]["repository"] == "acme/service-desk"
    (ap2,) = waiting(admin)
    ev2 = admin.get(f"/api/approvals/{ap2['id']}").json()["evidence"]
    assert ev2["subject"]["agent"] == "Coder" and [c["label"] for c in ev2["context"]] == ["Write specification", "Run tests", "Review change"]
    assert ev2["scopes"] == ["repo:write:agent/*", "repo:read", "ci:read"]
    decide(admin, ap2["id"])
    run = admin.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "succeeded" and run["waiting_on"] == [] and run["finished_at"]
    assert [s["label"] for s in run["steps"]][-2:] == ["Deploy to test", "Tell the requester"] and all(s["status"] == "succeeded" for s in run["steps"])
    assert run["cost_usd"] == round(sum(s["cost_usd"] for s in run["steps"]), 6) > 0
    # the record has every act, in order, with who did it
    kinds = [e["kind"] for e in run["events"]]
    assert kinds[0] == "run.started" and kinds[-1] == "run.succeeded" and kinds.count("approval.approved") == 2 and kinds.count("agent.completed") == 3
    assert {e["actor_kind"] for e in run["events"]} == {"person", "agent", "system"}
    note = admin.get("/api/notifications").json()
    assert any(n["title"].startswith("Deployed to test") for n in note["notifications"])
    ov = admin.get("/api/overview").json()
    assert ov["runs"]["succeeded"] == 1 and ov["decisions"] == 2 and ov["first_pass_rate"] == 1.0 and ov["spend_usd"] > 0


def test_sent_back_work_returns_to_the_agent_with_the_note_and_an_edit_travels_downstream(admin: Api, workflow: dict):
    run = start(admin, workflow)
    (ap,) = waiting(admin)
    assert decide(admin, ap["id"], "changes").json()["code"] == "NOTE-REQUIRED"
    assert decide(admin, ap["id"], "changes", note="Say what happens to the ticket's history.").status_code == 200
    run = admin.get(f"/api/runs/{run['id']}").json()
    assert step_labels(run)[-2:] == ["Write specification#2:succeeded", "Approve specification#2:waiting"]
    second = run["steps"][-2]
    assert "Say what happens to the ticket's history." in second["input"]["prompt"] and "Revised after review" in second["output"]["text"]
    # approve with an edit: the approver's text is what the coding agent receives; the agent's original stays on its step
    (ap,) = waiting(admin)
    r = decide(admin, ap["id"], "approve", edited_text="# Specification (edited by the approver)\nReassign keeps the full history.")
    assert r.json()["edited"] is True
    run = admin.get(f"/api/runs/{run['id']}").json()
    code = next(s for s in run["steps"] if s["label"] == "Implement")
    assert "edited by the approver" in code["input"]["instruction"] and "Revised after review" in second["output"]["text"]
    edit_event = next(e for e in run["events"] if e["kind"] == "approval.approved")
    assert edit_event["data"]["edited"] is True and "Revised after review" in edit_event["data"]["original"]
    # a rejection at the second gate takes the rejected path; nothing is deployed
    (ap,) = waiting(admin)
    decide(admin, ap["id"], "reject", note="Out of scope this quarter.")
    run = admin.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "succeeded" and run["steps"][-1]["label"] == "Tell the requester it was rejected" and "Deploy to test" not in [s["label"] for s in run["steps"]]
    # a decided approval cannot be decided again
    assert decide(admin, ap["id"]).json()["code"] == "APPROVAL-DECIDED"


def test_only_the_right_person_decides_a_gate(admin: Api, workflow: dict, db):
    member, approver = admin.add("Mia", "member"), admin.add("Arun", "approver")
    # a member may start a run but not decide its gates, and not design workflows
    run = start(member, workflow)
    (ap,) = waiting(member)
    assert ap["can_decide"] is False
    r = decide(member, ap["id"])
    assert r.status_code == 403 and r.json()["code"] == "APPROVAL-NOT-YOURS" and "approver role" in r.json()["message"]
    assert member.post("/api/workflows", {"name": "x"}).json()["code"] == "ROLE-REQUIRED"
    assert decide(approver, ap["id"]).status_code == 200
    # four eyes: turn it on for the change gate; the starter (even an admin) may not decide it
    d = admin.get(f"/api/workflows/{workflow['id']}").json()
    for n in d["definition"]["nodes"]:
        if n["id"] == "approve_change":
            n["config"]["four_eyes"] = True
    saved = admin.put(f"/api/workflows/{workflow['id']}", {"definition": d["definition"], "expected_version": d["version"]}).json()
    assert saved["version"] == d["version"] + 1 and saved["status"] == "ready"
    assert admin.put(f"/api/workflows/{workflow['id']}", {"definition": d["definition"], "expected_version": d["version"]}).json()["code"] == "WORKFLOW-CHANGED"
    run2 = start(admin, workflow)
    decide(approver, waiting(admin)[0]["id"])
    gate = next(a for a in waiting(admin) if a["run_id"] == run2["id"])
    assert gate["can_decide"] is False
    r = decide(admin, gate["id"])
    assert r.status_code == 403 and "Four eyes" in r.json()["message"]
    assert decide(approver, gate["id"]).status_code == 200 and admin.get(f"/api/runs/{run2['id']}").json()["status"] == "succeeded"
    # the first run is still at its second gate; cancelling it closes the gate without touching the agent's track record
    assert admin.post(f"/api/runs/{run['id']}/cancel").json()["status"] == "cancelled"
    assert admin.post(f"/api/runs/{run['id']}/cancel").json()["code"] == "RUN-ENDED"
    coder = next(a for a in admin.get("/api/agents").json()["agents"] if a["slug"] == "coder")
    assert coder["summary"]["decided"] == 1


def test_autonomy_is_earned_then_granted_on_the_record_and_can_be_withdrawn(admin: Api, workflow: dict):
    writer = next(a for a in admin.get("/api/agents").json()["agents"] if a["slug"] == "spec-writer")
    url = f"/api/agents/{writer['id']}/autonomy"
    r = admin.put(url, {"task": "write_spec", "level": "auto"})
    assert r.status_code == 409 and r.json()["code"] == "AUTONOMY-NOT-EARNED" and "3 more" in r.json()["message"]
    # two clean approvals, then one with an edit: the streak starts over
    for i in range(2):
        start(admin, workflow, ticket_title=f"Change {i}")
        decide(admin, next(a for a in waiting(admin) if a["task"] == "write_spec")["id"])
    start(admin, workflow, ticket_title="Change edited")
    decide(admin, next(a for a in waiting(admin) if a["task"] == "write_spec")["id"], "approve", edited_text="A better specification.")
    card = admin.get(f"/api/agents/{writer['id']}").json()["scorecard"]
    t = card["tasks"][0]
    assert (t["task"], t["decided"], t["approved_unchanged"], t["approved_edited"], t["streak"], t["eligible"], t["needs"]) == ("write_spec", 3, 2, 1, 0, False, 3)
    assert t["first_pass_rate"] == 0.667 and card["streak_required"] == 3
    for i in range(3):
        start(admin, workflow, ticket_title=f"Clean {i}")
        decide(admin, next(a for a in waiting(admin) if a["task"] == "write_spec")["id"])
    approver = admin.add("Arun", "approver")
    assert approver.put(url, {"task": "write_spec", "level": "auto"}).json()["code"] == "ROLE-REQUIRED"
    granted = admin.put(url, {"task": "write_spec", "level": "auto"}).json()
    t = granted["scorecard"]["tasks"][0]
    assert t["level"] == "auto" and t["policy"]["basis"]["streak"] == 3 and granted["summary"]["autonomous_tasks"] == 1
    # the next run passes the specification gate without a person — and says so, by name, on the record
    run = start(admin, workflow, ticket_title="After autonomy")
    assert [s["label"] for s in run["steps"]][:4] == ["Start", "Write specification", "Approve specification", "Implement"]
    gate = run["steps"][2]
    assert gate["status"] == "succeeded" and gate["output"]["auto"] is True and "granted by Ada Admin" in gate["output"]["note"]
    assert any(e["kind"] == "approval.auto" and e["data"]["policy_basis"]["streak"] == 3 for e in run["events"])
    # the change gate is `always`: it still needs a person
    assert run["status"] == "waiting" and run["waiting_on"][0]["label"] == "Approve change"
    rec = admin.get("/api/record", params={"kind": "autonomy"}).json()
    assert rec["total"] == 1 and rec["events"][0]["actor"] == "Ada Admin"
    # withdrawn: a person decides again
    assert admin.put(url, {"task": "write_spec", "level": "propose"}).json()["scorecard"]["tasks"][0]["level"] == "propose"
    run = start(admin, workflow, ticket_title="After withdrawal")
    assert run["waiting_on"][0]["label"] == "Approve specification"
    assert admin.get("/api/overview").json()["auto_passed"] == 1


def test_budgets_paused_agents_and_loops_stop_work(admin: Api, workflow: dict):
    agents = {a["slug"]: a for a in admin.get("/api/agents").json()["agents"]}
    w = agents["spec-writer"]
    body = {"name": w["name"], "description": w["description"], "instructions": w["instructions"], "connection_id": w["connection_id"], "scopes": w["scopes"]}
    # a budget smaller than one specification: the output is discarded and the run ends, saying why
    admin.put(f"/api/agents/{w['id']}", body | {"budget_usd_per_run": 0.0001, "budget_usd_per_day": 10})
    run = start(admin, workflow)
    assert run["status"] == "failed" and "past its budget for one run" in run["error"] and run["steps"][-1]["error"].startswith("BUDGET-RUN")
    assert waiting(admin) == []
    # a day's budget already spent: nothing is sent at all
    admin.put(f"/api/agents/{w['id']}", body | {"budget_usd_per_run": 1, "budget_usd_per_day": 0.0001})
    run = start(admin, workflow)
    assert run["status"] == "failed" and "Nothing was sent" in run["error"] and run["steps"][-1]["cost_usd"] == 0
    # paused
    admin.put(f"/api/agents/{w['id']}", body | {"budget_usd_per_run": 1, "budget_usd_per_day": 10, "status": "paused"})
    assert "is paused" in start(admin, workflow)["error"]
    admin.put(f"/api/agents/{w['id']}", body | {"budget_usd_per_run": 1, "budget_usd_per_day": 10, "status": "active"})
    # tests that always fail send the work back to the coding agent — five times, then the run stops the loop
    d = admin.get(f"/api/workflows/{workflow['id']}").json()
    for n in d["definition"]["nodes"]:
        if n["id"] == "tests":
            n["config"]["simulate_result"] = "fail"
    admin.put(f"/api/workflows/{workflow['id']}", {"definition": d["definition"]})
    run = start(admin, workflow)
    decide(admin, waiting(admin)[0]["id"])
    run = admin.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "failed" and "stops a loop after 5" in run["error"]
    assert sum(1 for s in run["steps"] if s["label"] == "Implement") == 6 and run["steps"][-1]["error"] == "LOOP-LIMIT"
    # the record shows the agent's change of budget, before and after
    changed = admin.get("/api/record", params={"kind": "agent.changed"}).json()["events"]
    assert changed[-1]["data"]["after"]["budget_usd_per_run"] == 0.0001 and changed[-1]["data"]["before"]["budget_usd_per_run"] == 0.5


def test_a_definition_is_checked_in_words_and_a_draft_does_not_run(admin: Api, workflow: dict):
    empty = admin.post("/api/workflows", {"name": "Empty"}).json()
    assert empty["status"] == "draft" and empty["issues"][0]["message"] == "The workflow has no steps yet."
    assert admin.post(f"/api/workflows/{empty['id']}/runs", {"inputs": {}}).json()["code"] == "WORKFLOW-NOT-READY"
    coder = next(a for a in admin.get("/api/agents").json()["agents"] if a["slug"] == "coder")
    definition = {"nodes": [
        {"id": "start", "kind": "trigger.manual", "label": "Start", "config": {}},
        {"id": "write", "kind": "agent.task", "label": "Write", "config": {"agent_id": coder["id"], "task": "write", "prompt": "x"}},
        {"id": "gate", "kind": "human.approval", "label": "Gate", "config": {"title": "", "subject": "nowhere"}},
        {"id": "island", "kind": "notify", "label": "Island", "config": {"title": "t"}},
        {"id": "odd", "kind": "teleport", "label": "Odd", "config": {}},
    ], "edges": [{"id": "a", "source": "start", "target": "write"}, {"id": "b", "source": "write", "target": "gate", "source_handle": "sideways"},
                 {"id": "c", "source": "gate", "target": "start", "source_handle": "approved"}]}
    saved = admin.put(f"/api/workflows/{empty['id']}", {"definition": definition}).json()
    said = " | ".join(i["message"] for i in saved["issues"])
    assert saved["status"] == "draft"
    for expected in ["Coder is a external agent; this step needs a prompt agent", "Gate: pick title", "'nowhere' is not a step in this workflow",
                     "'teleport' is not a step kind", "there is no 'sideways' way out", "Nothing may lead into the Start step", "Island: nothing leads here"]:
        assert expected in said, expected
    # the template's own inputs are asked for by name
    r = admin.post(f"/api/workflows/{workflow['id']}/runs", {"inputs": {"ticket_title": "Only a title"}})
    assert r.status_code == 422 and r.json()["code"] == "INPUTS-MISSING" and r.json()["context"]["missing"] == ["Repository"]
    reg = admin.get("/api/registry").json()
    assert list(reg["kinds"]) == ["trigger.manual", "agent.task", "agent.external", "human.approval", "system.action", "control.branch", "control.wait", "notify"]
    assert reg["kinds"]["human.approval"]["handles"] == ["approved", "changes", "rejected"] and reg["templates"][0]["key"] == "ticket_to_tested_change"
    # a workflow with runs in progress is not deleted from under them
    start(admin, workflow)
    assert admin.delete(f"/api/workflows/{workflow['id']}").json()["code"] == "WORKFLOW-IN-USE"
    assert admin.delete(f"/api/workflows/{empty['id']}").status_code == 204


def test_a_run_waits_for_an_event_and_for_an_outside_agent_that_reports_back(admin: Api):
    agent = admin.post("/api/agents", {"name": "Remote coder", "kind": "external", "instructions": "adapter: callback", "scopes": ["repo:write:agent/*"]}).json()
    assert agent["supervisor"] == "Ada Admin" and agent["slug"] == "remote-coder"
    wf = admin.post("/api/workflows", {"name": "Hand off"}).json()
    definition = {"nodes": [
        {"id": "start", "kind": "trigger.manual", "label": "Start", "config": {"inputs": [{"name": "title", "label": "Title", "required": True}]}},
        {"id": "hold", "kind": "control.wait", "label": "Wait for the freeze to lift", "config": {"event": "freeze.lifted"}},
        {"id": "job", "kind": "agent.external", "label": "Implement", "config": {"agent_id": agent["id"], "task": "implement_change", "repository": "acme/app", "instruction": "Do: {{inputs.title}}"}},
        {"id": "which", "kind": "control.branch", "label": "Touches auth?", "config": {"value": "{{steps.job.summary}}", "op": "contains", "against": "auth"}},
        {"id": "careful", "kind": "notify", "label": "Tell the leads", "config": {"to_role": "lead", "title": "Auth change: {{inputs.title}}"}},
        {"id": "plain", "kind": "notify", "label": "Tell the requester", "config": {"title": "Done: {{inputs.title}}"}},
        {"id": "gave_up", "kind": "notify", "label": "Agent failed", "config": {"to_role": "lead", "title": "Agent failed: {{steps.job.text}}"}},
    ], "edges": [{"id": "1", "source": "start", "target": "hold"}, {"id": "2", "source": "hold", "target": "job"}, {"id": "3", "source": "job", "target": "which", "source_handle": "out"},
                 {"id": "4", "source": "which", "target": "careful", "source_handle": "then"}, {"id": "5", "source": "which", "target": "plain", "source_handle": "else"},
                 {"id": "6", "source": "job", "target": "gave_up", "source_handle": "failed"}]}
    assert admin.put(f"/api/workflows/{wf['id']}", {"definition": definition}).json()["status"] == "ready"
    run = admin.post(f"/api/workflows/{wf['id']}/runs", {"inputs": {"title": "Rotate the auth keys"}}).json()
    assert run["status"] == "waiting" and run["waiting_on"] == [{"label": "Wait for the freeze to lift", "kind": "control.wait", "event": "freeze.lifted"}]
    assert admin.post(f"/api/runs/{run['id']}/events", {"name": "something.else"}).json()["code"] == "EVENT-NOT-AWAITED"
    run = admin.post(f"/api/runs/{run['id']}/events", {"name": "freeze.lifted"}).json()
    job = run["steps"][-1]
    assert run["status"] == "waiting" and job["status"] == "waiting" and job["input"]["instruction"] == "Do: Rotate the auth keys" and job["output"]["callback"].startswith(f"/api/hooks/steps/{job['id']}?token=")
    # the outside agent reports through the door it was given; a wrong token finds nothing
    assert admin.client.post(f"/api/hooks/steps/{job['id']}?token=wrong", json={"summary": "x"}).json()["code"] == "CALLBACK-UNKNOWN"
    r = admin.client.post(job["output"]["callback"], json={"summary": "Rotated the auth keys in 2 files.", "branch": "agent/rotate", "pull_request": {"number": 41}, "cost_usd": 0.42})
    assert r.json() == {"ok": True, "run_status": "succeeded"}
    assert admin.client.post(job["output"]["callback"], json={"summary": "again"}).json()["code"] == "STEP-NOT-WAITING"
    run = admin.get(f"/api/runs/{run['id']}").json()
    assert [s["label"] for s in run["steps"]][-2:] == ["Touches auth?", "Tell the leads"] and run["cost_usd"] == 0.42
    assert run["steps"][-3]["output"]["simulated"] is False and run["steps"][-3]["output"]["pull_request"] == {"number": 41}
    # a reported failure takes the failed way out
    run = admin.post(f"/api/workflows/{wf['id']}/runs", {"inputs": {"title": "Second"}}).json()
    run = admin.post(f"/api/runs/{run['id']}/events", {"name": "freeze.lifted"}).json()
    admin.client.post(run["steps"][-1]["output"]["callback"], json={"status": "failed", "error": "The repository refused the push."})
    run = admin.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "succeeded" and run["steps"][-1]["label"] == "Agent failed" and "refused the push" in run["steps"][-2]["error"]


def test_the_worker_carries_interrupted_runs_and_tells_admins_about_overdue_gates(admin: Api, workflow: dict, db):
    from app.engine.executor import tick
    from app.models import Approval, Run
    run = start(admin, workflow)
    (ap,) = waiting(admin)
    # an approval past its due time: admins are told once; the run keeps waiting
    row = db.get(Approval, ap["id"])
    row.due_at = row.created_at - timedelta(hours=1)
    db.commit()
    tick(db)
    tick(db)
    titles = [n["title"] for n in admin.get("/api/notifications").json()["notifications"]]
    assert titles.count(f"Overdue approval: {ap['title']}") == 1 and admin.get(f"/api/approvals/{ap['id']}").json()["overdue"] is True
    assert admin.get(f"/api/runs/{run['id']}").json()["status"] == "waiting"
    # a process that died between two steps: the run is found with work on its frontier and carried on
    decide(admin, ap["id"])
    r = db.scalar(select(Run).where(Run.id == run["id"]))
    db.refresh(r)
    assert r.status == "waiting"
    (ap2,) = waiting(admin)
    decide(admin, ap2["id"])
    db.refresh(r)
    r.status, r.frontier, r.finished_at = "running", ["done"], None
    db.commit()
    assert tick(db) == 1
    db.refresh(r)
    assert r.status == "succeeded" and admin.get(f"/api/runs/{run['id']}").json()["steps"][-1]["label"] == "Tell the requester"


def test_one_organization_per_instance_and_keys_never_echo(admin: Api):
    assert admin.client.get("/api/setup").json()["needs_setup"] is False
    r = admin.client.post("/api/auth/register", json={"organization": "Second", "name": "X", "email": "x@example.com", "password": "password-1"})
    assert r.status_code == 409 and r.json()["code"] == "SETUP-DONE"
    assert admin.client.get("/api/workflows").json()["code"] == "AUTH-REQUIRED"
    assert admin.client.post("/api/auth/login", json={"email": "ada@example.com", "password": "wrong"}).json()["code"] == "AUTH-FAILED"
    c = admin.post("/api/connections", {"name": "Claude", "provider": "anthropic", "model": "claude-sonnet", "api_key": "sk-secret", "usd_per_1k_input": 0.003, "usd_per_1k_output": 0.015}).json()
    assert c["key_set"] is True and "api_key" not in c and "sk-secret" not in admin.get("/api/connections").text
    kept = admin.put(f"/api/connections/{c['id']}", {"name": "Claude", "provider": "anthropic", "model": "claude-sonnet-new"}).json()
    assert kept["key_set"] is True and kept["model"] == "claude-sonnet-new"
    assert admin.post("/api/connections", {"name": "Local", "provider": "openai_compatible"}).json()["code"] == "BASE-URL-REQUIRED"
    lead = admin.add("Lena", "lead")
    assert lead.patch(f"/api/users/{admin.get('/api/auth/me').json()['id']}", {"role": "member"}).json()["code"] == "ROLE-REQUIRED"
    assert admin.patch(f"/api/users/{admin.get('/api/auth/me').json()['id']}", {"role": "member"}).json()["code"] == "USER-SELF"
    assert admin.get("/api/auth/me").json()["organization"] == "Acme Engineering"
