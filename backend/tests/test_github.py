"""The GitHub connection and the steps that act through it, against a stand-in GitHub that answers in GitHub's shapes."""
import pytest
from fastapi.testclient import TestClient

from app.connectors import github
from app.db import SessionLocal
from app.engine.executor import tick
from app.models import Connector
from tests.conftest import Api, decide, start, waiting
from tools import mock_github

REPO = "acme/incident-desk"
GH = {"ticket_title": "Add CSV export", "repository": REPO}


@pytest.fixture()
def hub(monkeypatch):
    """The stand-in GitHub, reset. `hub(agent="fail")` changes what it does next; `hub.state` is what it holds."""
    state = mock_github.reset()
    monkeypatch.setattr(github, "client_factory", lambda base, headers: TestClient(mock_github.app, base_url="https://github.test", headers=headers))

    def behave(**kw):
        state["behave"].update(kw)
    behave.state, behave.repo = state, state["repos"][REPO]
    return behave


def connect(api: Api, repos=(REPO,), token="good-token", name="GitHub") -> dict:
    r = api.post("/api/connectors", {"name": name, "token": token, "repositories": list(repos)})
    assert r.status_code == 200, r.text
    return r.json()


def flow(api: Api, allow: bool = True) -> dict:
    """The GitHub template, with its coder allowed to touch the repository."""
    wf = api.post("/api/workflows", {"name": "To merged PR", "template": "github_ticket_to_merged_pull_request"}).json()
    assert wf["status"] == "ready", wf["issues"]
    if allow:
        coder = next(a for a in api.get("/api/agents").json()["agents"] if a["slug"] == "github-coder")
        assert api.put(f"/api/agents/{coder['id']}", {"name": coder["name"], "kind": "external", "instructions": coder["instructions"], "scopes": [f"repo:{REPO}"]}).status_code == 200
    return wf


def look() -> None:
    with SessionLocal() as db:
        tick(db)


def steps(api: Api, run_id: str) -> list[tuple[str, str, str | None]]:
    return [(s["node_id"], s["status"], s["handle"]) for s in api.get(f"/api/runs/{run_id}").json()["steps"]]


def test_a_connection_holds_a_sealed_token_and_a_list_of_repositories(admin: Api, hub):
    approver = admin.add("Arun", "approver")
    assert approver.post("/api/connectors", {"name": "x", "token": "t", "repositories": [REPO]}).json()["code"] == "ROLE-REQUIRED"
    assert admin.post("/api/connectors", {"name": "x", "repositories": [REPO]}).json()["code"] == "TOKEN-REQUIRED"
    assert admin.post("/api/connectors", {"name": "x", "token": "t", "repositories": ["not a repo"]}).json()["code"] == "REPO-INVALID"
    assert admin.post("/api/connectors", {"name": "x", "token": "t", "base_url": "http://internal.example", "repositories": []}).json()["code"] == "ADDRESS-NOT-HTTPS"
    c = connect(admin, [REPO, "acme/read-only", "acme/gone"])
    assert c["token_set"] is True and "token" not in c and "good-token" not in admin.get("/api/connectors").text and c["base_url"] == "https://api.github.com"
    with SessionLocal() as db:                                  # sealed at rest, not merely hidden
        stored = db.get(Connector, c["id"]).secret
        assert stored.startswith("sealed:") and "good-token" not in stored
    assert admin.post("/api/connectors", {"name": "second", "token": "t", "repositories": ["ACME/Incident-Desk"]}).json()["code"] == "REPO-TAKEN"
    # the check says who the token is and what it can do in each repository
    checked = admin.post(f"/api/connectors/{c['id']}/check").json()["last_check"]
    assert checked["login"] == "agent-manager-bot" and checked["ok"] is False
    assert [(r["name"], r["ok"], r["can_write"]) for r in checked["repositories"]] == [(REPO, True, True), ("acme/read-only", True, False), ("acme/gone", False, False)]
    kept = admin.put(f"/api/connectors/{c['id']}", {"name": "GitHub", "repositories": [REPO]}).json()          # no token given: the held one stays
    assert kept["token_set"] is True and admin.post(f"/api/connectors/{c['id']}/check").json()["last_check"]["ok"] is True
    bad = admin.put(f"/api/connectors/{c['id']}", {"name": "GitHub", "token": "wrong", "repositories": [REPO]}).json()
    assert bad["last_check"] is None and admin.post(f"/api/connectors/{c['id']}/check").json()["last_check"]["message"] == "GitHub does not accept this token."
    # another workspace sees none of it
    other = admin.in_(admin.post("/api/workspaces", {"name": "Elsewhere"}).json()["id"])
    assert other.get("/api/connectors").json()["connectors"] == [] and other.post(f"/api/connectors/{c['id']}/check").json()["code"] == "CONNECTION-NOT-FOUND"
    assert admin.delete(f"/api/connectors/{c['id']}").status_code == 204
    assert {"connection.created", "connection.changed", "connection.removed"} <= {e["kind"] for e in admin.get("/api/record", params={"kind": "connection"}).json()["events"]}


def test_a_ticket_becomes_a_merged_pull_request(admin: Api, hub):
    connect(admin)
    run = start(admin, flow(admin), **GH)
    decide(admin, waiting(admin)[0]["id"])                      # the specification
    # the coding agent's workflow was dispatched with the task and a branch; its pull request came back as the change set
    job = hub.repo["runs"][0]
    assert job["workflow"] == "coding-agent.yml" and job["ref"] == "main" and job["inputs"]["branch"].startswith("agent-manager/add-csv-export") and "Specification" in job["inputs"]["task"]
    gate = waiting(admin)[0]
    full = admin.get(f"/api/approvals/{gate['id']}").json()
    change = full["evidence"]["subject"]["output"]
    assert change["simulated"] is False and change["pull_request"]["number"] == 41 and change["pull_request"]["url"].endswith("/pull/41")
    assert [f["path"] for f in change["files"]] == ["src/export/csv.py", "tests/test_export_csv.py"] and "+def export_csv" in change["diff"]
    assert full["evidence"]["scopes"] == [f"repo:{REPO}"]
    checks = next(c for c in full["evidence"]["context"] if c["node_id"] == "checks")["output"]
    assert checks["result"] == "passed" and [c["name"] for c in checks["checks"]] == ["lint", "unit-tests"] and checks["tests"] == {"passed": 2, "failed": 0}
    # the review was posted on the pull request before the person was asked
    assert hub.repo["comments"][0]["number"] == 41 and hub.repo["comments"][0]["body"].startswith("**Review by the Reviewer agent**")
    assert hub.repo["pulls"][41]["state"] == "open"                                       # nothing merges before the decision
    decide(admin, gate["id"])
    done = admin.get(f"/api/runs/{run['id']}").json()
    assert done["status"] == "succeeded" and hub.repo["pulls"][41]["merged"] is True and hub.repo["pulls"][41]["merge_method"] == "squash"
    assert [s[0] for s in steps(admin, run["id"])] == ["start", "spec", "approve_spec", "code", "checks", "review", "post_review", "approve_change", "merge", "done"]
    said = [e["summary"] for e in done["events"]]
    assert any("Started coding-agent.yml in acme/incident-desk" in s for s in said) and any("Merged pull request #41" in s for s in said)
    assert not any(s["output"].get("simulated") for s in done["steps"])


def test_failing_checks_and_a_send_back_go_to_the_agent_on_the_same_pull_request(admin: Api, hub):
    connect(admin)
    wf = flow(admin)
    hub(checks="failure-once")                                  # the first attempt fails a check; the second passes
    run = start(admin, wf, **GH)
    decide(admin, waiting(admin)[0]["id"])
    # attempt 1 failed its checks; the agent was sent back with the failure and pushed to the same branch and pull request
    first, second = hub.repo["runs"]
    assert second["inputs"]["branch"] == first["inputs"]["branch"] and second["inputs"]["attempt"] == "2" and "unit-tests (failure)" in second["inputs"]["task"]
    assert [s for s in steps(admin, run["id"]) if s[0] in ("code", "checks")] == [("code", "succeeded", "out"), ("checks", "succeeded", "failed"), ("code", "succeeded", "out"), ("checks", "succeeded", "ok")]
    assert len(hub.repo["pulls"]) == 1 and hub.repo["pulls"][41]["commits"] == 2
    gate = waiting(admin)[0]
    decide(admin, gate["id"], "changes", note="Queue exports over 10,000 rows.")
    assert "Queue exports over 10,000 rows." in hub.repo["runs"][2]["inputs"]["task"] and hub.repo["pulls"][41]["commits"] == 3
    hub(merge="refuse")
    decide(admin, waiting(admin)[0]["id"])
    done = admin.get(f"/api/runs/{run['id']}").json()
    # GitHub's branch rules have the last word: the merge step fails in GitHub's own words and the lead is told
    merge = next(s for s in done["steps"] if s["node_id"] == "merge")
    assert merge["status"] == "failed" and "MERGE-REFUSED" in merge["error"] and "approving review required" in merge["error"]
    assert done["status"] == "succeeded" and done["steps"][-1]["node_id"] == "merge_failed" and hub.repo["pulls"][41].get("merged") is not True


def test_steps_wait_for_github_and_the_worker_looks_again(admin: Api, hub):
    connect(admin)
    wf = flow(admin)
    hub(slow=1)                                                 # the workflow and the checks each need one more look
    run = start(admin, wf, **GH)
    decide(admin, waiting(admin)[0]["id"])
    r = admin.get(f"/api/runs/{run['id']}").json()
    assert r["status"] == "waiting" and r["waiting_on"] == [{"label": "Implement", "kind": "agent.external", "event": "GitHub"}]
    look()                                                      # the workflow has ended: the pull request is taken; the checks are still running
    assert admin.get(f"/api/runs/{run['id']}").json()["waiting_on"][0]["label"] == "Wait for checks"
    look()
    assert [a["title"].split(":")[0] for a in waiting(admin)] == ["Change"]
    # a cancelled run is left alone by the worker
    hub(slow=5)
    run2 = start(admin, wf, **GH | {"ticket_title": "Second"})
    decide(admin, next(a for a in waiting(admin) if a["run_id"] == run2["id"])["id"])
    admin.post(f"/api/runs/{run2['id']}/cancel")
    look()
    assert admin.get(f"/api/runs/{run2['id']}").json()["status"] == "cancelled"


def test_what_the_connection_and_the_scope_do_not_allow_is_not_done(admin: Api, hub):
    wf = flow(admin, allow=False)

    def code_error(**over) -> str:
        run = start(admin, wf, **GH | over)
        decide(admin, next(a for a in waiting(admin) if a["run_id"] == run["id"])["id"])
        r = admin.get(f"/api/runs/{run['id']}").json()
        assert r["status"] == "failed"
        return next(s for s in r["steps"] if s["node_id"] == "code")["error"]

    coder = next(a for a in admin.get("/api/agents").json()["agents"] if a["slug"] == "github-coder")

    def terms(**kw):
        assert admin.put(f"/api/agents/{coder['id']}", {"name": coder["name"], "kind": "external", "instructions": coder["instructions"], "scopes": []} | kw).status_code == 200

    # the agent's own scope comes first, then the workspace's connection; in neither case is anything sent to GitHub
    assert "SCOPE-DENIED" in code_error() and "repo:acme/incident-desk" in code_error()
    terms(scopes=["repo:acme/*"])
    assert "REPO-NOT-CONNECTED" in code_error() and hub.state["calls"] == []
    connect(admin, [REPO, "acme/read-only"])
    assert "REPO-NOT-CONNECTED" in code_error(repository="acme/other") and "REPO-INVALID" in code_error(repository="just-a-name")
    assert hub.state["calls"] == []
    # GitHub's refusals are reported in its words
    assert "GITHUB-403" in code_error(repository="acme/read-only")
    terms(scopes=["repo:acme/*"], instructions="adapter: github")
    assert "ADAPTER-CONFIG" in code_error()
    terms(scopes=["repo:acme/*"], instructions="adapter: github\nworkflow: missing.yml")
    assert "GITHUB-404" in code_error()
    terms(scopes=["repo:acme/*"], instructions="adapter: github\nworkflow: coding-agent.yml")
    hub(agent="fail")
    assert "AGENT-WORKFLOW-FAILED" in code_error() and "/actions/runs/" in code_error()
    hub(agent="nochange")
    assert "AGENT-NO-CHANGE" in code_error()
    assert hub.repo["pulls"] == {}


def test_a_workflow_can_run_an_actions_workflow_and_checks_can_be_absent(admin: Api, hub):
    connect(admin)
    spec = {"nodes": [
        {"id": "start", "kind": "trigger.manual", "label": "Start", "position": {"x": 0, "y": 0}, "config": {"inputs": [{"name": "fail", "label": "Fail", "type": "text"}]}},
        {"id": "deploy", "kind": "github.dispatch", "label": "Deploy to test", "position": {"x": 300, "y": 0}, "config": {"repository": REPO, "workflow": "deploy.yml", "inputs": "{\"environment\": \"test\", \"fail\": \"{{inputs.fail}}\"}"}},
        {"id": "good", "kind": "notify", "label": "Deployed", "position": {"x": 600, "y": 0}, "config": {"to_role": "starter", "title": "Deployed", "message": "{{steps.deploy.text}}"}},
        {"id": "bad", "kind": "notify", "label": "Not deployed", "position": {"x": 600, "y": 200}, "config": {"to_role": "lead", "title": "Not deployed", "message": "{{steps.deploy.url}}"}}],
        "edges": [{"id": "a", "source": "start", "target": "deploy"}, {"id": "b", "source": "deploy", "target": "good", "source_handle": "ok"}, {"id": "c", "source": "deploy", "target": "bad", "source_handle": "failed"}]}
    made = admin.post("/api/workflows", {"name": "Deploy"}).json()
    wf = admin.put(f"/api/workflows/{made['id']}", {"name": "Deploy", "definition": spec, "expected_version": made["version"]}).json()
    assert wf["status"] == "ready", wf["issues"]
    ok = admin.get(f"/api/runs/{start(admin, wf, fail='no')['id']}").json()
    assert ok["status"] == "succeeded" and ok["steps"][-1]["node_id"] == "good" and hub.repo["runs"][0]["inputs"] == {"environment": "test", "fail": "no"}
    assert ok["steps"][1]["output"]["result"] == "succeeded" and "/actions/runs/" in ok["steps"][1]["output"]["url"]
    assert admin.get(f"/api/runs/{start(admin, wf, fail='yes')['id']}").json()["steps"][-1]["node_id"] == "bad"
    # a repository with no CI: by default that is a failure, and a workflow may say otherwise
    hub(checks="none")
    flowed = flow(admin)
    run = start(admin, flowed, **GH)
    decide(admin, next(a for a in waiting(admin) if a["run_id"] == run["id"])["id"])
    assert [s for s in steps(admin, run["id"]) if s[0] == "checks"][0] == ("checks", "succeeded", "failed")
    assert "No checks were reported" in next(s for s in admin.get(f"/api/runs/{run['id']}").json()["steps"] if s["node_id"] == "checks")["output"]["text"]
