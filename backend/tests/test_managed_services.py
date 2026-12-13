"""Managed services: runs started by an alert or a schedule, a real check of an address, and the three templates."""
import httpx
import pytest

from app.db import SessionLocal
from app.engine import watch_steps
from app.engine.executor import tick
from tests.conftest import Api, decide, waiting

ALERT = {"service": "billing-api", "severity": "high", "summary": "Disk usage above 90% on billing-api-2", "details": {"host": "billing-api-2", "used_pct": 93}}


def template(api: Api, key: str) -> dict:
    return api.post("/api/workflows", {"name": key, "template": key}).json()


def post(api: Api, wf: dict, body: dict, hook: str | None = None):
    return api.client.post(hook or api.get(f"/api/workflows/{wf['id']}").json()["hook"], json=body)


def look() -> None:
    with SessionLocal() as db:
        tick(db)


def nodes(api: Api, run_id: str) -> list[str]:
    return [s["node_id"] for s in api.get(f"/api/runs/{run_id}").json()["steps"]]


def test_an_alert_starts_a_run_and_a_known_issue_is_fixed_with_two_decisions(admin: Api):
    wf = template(admin, "ams_alert_to_resolution")
    assert wf["status"] == "ready" and wf["trigger"] == "webhook" and wf["hook"].startswith(f"/api/hooks/workflows/{wf['id']}?token=")
    assert admin.add("Mia", "member").get(f"/api/workflows/{wf['id']}").json()["hook"] is None      # the address is for those who may change the workflow
    # the door: wrong token, missing field, then the real thing — with no sign-in at all
    assert admin.client.post(f"/api/hooks/workflows/{wf['id']}?token=nope", json=ALERT).json()["code"] == "HOOK-UNKNOWN"
    assert post(admin, wf, {"service": "billing-api"}).json()["code"] == "INPUTS-MISSING"
    r = post(admin, wf, ALERT).json()
    assert r["repeat"] is False and r["status"] == "waiting"
    run = admin.get(f"/api/runs/{r['run_id']}").json()
    assert run["title"] == ALERT["summary"] and run["started_by"] is None and '"used_pct": 93' in run["inputs"]["payload"] and run["inputs"]["details"] == '{"host": "billing-api-2", "used_pct": 93}'
    assert any(e["summary"].startswith("Run started by an incoming alert") for e in run["events"])
    # the same alert again while this one is open is counted, not started; a different alert starts its own run
    again = post(admin, wf, ALERT).json()
    assert again == {"run_id": r["run_id"], "status": "waiting", "repeat": True}
    assert any("arrived again (1 repeat)" in e["summary"] for e in admin.get(f"/api/runs/{r['run_id']}").json()["events"])
    other = post(admin, wf, ALERT | {"summary": "p99 latency above 2s", "severity": "critical"}).json()
    assert other["repeat"] is False and other["run_id"] != r["run_id"]
    # known issue: confirm the triage, approve the fix, and it runs to a written summary
    triage = next(a for a in waiting(admin) if a["run_id"] == r["run_id"])
    assert "VERDICT: known issue" in admin.get(f"/api/approvals/{triage['id']}").json()["evidence"]["subject"]["output"]["text"]
    decide(admin, triage["id"])
    fix = next(a for a in waiting(admin) if a["run_id"] == r["run_id"])
    assert fix["title"] == f"Fix: {ALERT['summary']}" and "free-disk-space" in admin.get(f"/api/approvals/{fix['id']}").json()["evidence"]["subject"]["output"]["text"]
    decide(admin, fix["id"])
    done = admin.get(f"/api/runs/{r['run_id']}").json()
    assert done["status"] == "succeeded" and nodes(admin, r["run_id"]) == ["start", "triage", "confirm_triage", "is_noise", "is_known", "plan", "approve_fix", "remediate", "verify", "summary", "resolved"]
    assert next(s for s in done["steps"] if s["node_id"] == "remediate")["output"]["simulated"] is True      # no runbook connector yet, and it says so
    # the unknown one goes to an engineer after the triage is confirmed: nothing is planned or run
    decide(admin, next(a for a in waiting(admin) if a["run_id"] == other["run_id"])["id"])
    assert nodes(admin, other["run_id"])[-3:] == ["is_noise", "is_known", "escalate"] and admin.get(f"/api/runs/{other['run_id']}").json()["status"] == "succeeded"
    # once the first is finished, the same alert is a new occurrence
    assert post(admin, wf, ALERT).json()["repeat"] is False


def test_noise_is_closed_the_approver_can_overrule_and_autonomy_takes_over_the_routine(admin: Api):
    wf = template(admin, "ams_alert_to_resolution")
    noise = {"service": "search", "severity": "info", "summary": "Heartbeat test alert"}

    def alert(n: int) -> str:
        return post(admin, wf, noise | {"summary": f"Heartbeat test alert {n}"}).json()["run_id"]

    first = alert(1)
    gate = waiting(admin)[0]
    text = admin.get(f"/api/approvals/{gate['id']}").json()["evidence"]["subject"]["output"]["text"]
    assert text.startswith("VERDICT: noise")
    # the approver overrules by editing the verdict: the run goes where the edited verdict says
    decide(admin, gate["id"], edited_text=text.replace("VERDICT: noise", "VERDICT: needs an engineer"))
    assert nodes(admin, first)[-1] == "escalate"
    for n in (2, 3, 4):                                         # three clean confirmations in a row (the test streak)
        rid = alert(n)
        decide(admin, next(a for a in waiting(admin) if a["run_id"] == rid)["id"])
        assert nodes(admin, rid)[-1] == "close_noise"
    triager = next(a for a in admin.get("/api/agents").json()["agents"] if a["slug"] == "alert-triager")
    assert admin.put(f"/api/agents/{triager['id']}/autonomy", {"task": "triage_alert", "level": "auto"}).status_code == 200
    # from here routine noise is closed with no person involved, and a known issue still stops at the fix
    r = post(admin, wf, noise | {"summary": "Heartbeat test alert 5"}).json()
    assert r["status"] == "succeeded" and nodes(admin, r["run_id"])[-1] == "close_noise" and not [a for a in waiting(admin) if a["run_id"] == r["run_id"]]
    known = post(admin, wf, ALERT).json()
    assert [a["title"].split(":")[0] for a in waiting(admin) if a["run_id"] == known["run_id"]] == ["Fix"]
    assert admin.get("/api/overview").json()["auto_passed"] == 2


@pytest.fixture()
def site(monkeypatch):
    """A stand-in for the address being watched. `site.answer` is what the next call gets."""
    class Site:
        answer: tuple | Exception = (200, "status: ok", 41)
        calls: list[str] = []
    s = Site()
    s.calls = []

    def fetch(url, timeout):
        s.calls.append(url)
        if isinstance(s.answer, Exception):
            raise s.answer
        return s.answer
    monkeypatch.setattr(watch_steps, "fetch", fetch)
    return s


def test_a_scheduled_check_runs_by_itself_and_speaks_only_when_something_changes(admin: Api, site):
    wf = template(admin, "ams_health_check")
    assert wf["status"] == "draft" and wf["trigger"] == "schedule" and wf["every_minutes"] == 5 and "pick address" in wf["issues"][0]["message"]
    look()
    assert admin.get("/api/runs").json()["runs"] == []                                   # a draft is not started
    d = wf["definition"]
    next(n for n in d["nodes"] if n["id"] == "check")["config"] |= {"url": "https://billing.example.com/health", "contains": "status: ok"}
    next(n for n in d["nodes"] if n["id"] == "start")["config"]["every_minutes"] = 1
    wf = admin.put(f"/api/workflows/{wf['id']}", {"name": "Billing health", "definition": d, "expected_version": wf["version"]}).json()
    assert wf["status"] == "ready"

    def passes() -> list[dict]:
        return admin.get("/api/runs", params={"limit": 50}).json()["runs"]

    def last() -> list[str]:
        return nodes(admin, passes()[0]["id"])

    def due() -> None:                                          # move the clock: the last scheduled run is now over a minute old
        from sqlalchemy import text
        with SessionLocal() as db:
            db.execute(text("update runs set created_at = created_at - interval '2 minutes'"))
            db.commit()

    def notices() -> list[str]:
        return [n["title"] for n in admin.get("/api/notifications").json()["notifications"]]

    look()
    assert len(passes()) == 1 and passes()[0]["started_by"] is None and passes()[0]["title"].startswith("Billing health · ") and site.calls == ["https://billing.example.com/health"]
    assert last() == ["start", "check", "recovered"] and notices() == []                 # healthy from the start: nothing to say
    look()
    assert len(passes()) == 1                                                            # not due yet
    due(); site.answer = (503, "upstream unavailable", 30); look()
    assert last() == ["start", "check", "newly_failing", "diagnose", "tell_failing"] and notices() == ["Failing: https://billing.example.com/health"]
    out = next(s for s in admin.get(f"/api/runs/{passes()[0]['id']}").json()["steps"] if s["node_id"] == "check")["output"]
    assert out["result"] == "failing" and out["changed"] == "true" and "answered 503, expected 200" in out["text"] and "was healthy at the previous check" in out["text"]
    due(); site.answer = (200, "status: degraded", 30); look()
    assert last() == ["start", "check", "newly_failing"] and len(notices()) == 1            # still failing (wrong text): said once, not every time
    due(); site.answer = httpx.ConnectTimeout("slow"); look()
    assert last() == ["start", "check", "newly_failing"] and "did not answer within 10 seconds" in admin.get(f"/api/runs/{passes()[0]['id']}").json()["steps"][1]["output"]["text"]
    due(); site.answer = (200, "status: ok", 55); look()
    assert last() == ["start", "check", "recovered", "tell_recovered"] and notices()[0] == "Recovered: https://billing.example.com/health"
    assert len(passes()) == 5 and all(r["status"] == "succeeded" for r in passes())
    # an archived workspace is left alone
    admin.post(f"/api/workspaces/{admin.ws}/archive"); due(); look()
    assert len(passes()) == 5


def test_the_handover_is_written_from_what_happened_and_a_lead_approves_it(admin: Api, site):
    alerts = template(admin, "ams_alert_to_resolution")
    done = post(admin, alerts, ALERT).json()["run_id"]
    for _ in range(2):
        decide(admin, next(a for a in waiting(admin) if a["run_id"] == done)["id"])
    post(admin, alerts, ALERT | {"summary": "Queue depth rising"})                       # left waiting for a person
    wf = template(admin, "ams_shift_handover")
    assert wf["status"] == "ready" and wf["every_minutes"] == 720
    look()
    gate = next(a for a in waiting(admin) if a["title"] == "Shift handover")
    full = admin.get(f"/api/approvals/{gate['id']}").json()
    digest = next(c for c in full["evidence"]["context"] if c["node_id"] == "digest")["output"]
    assert digest["runs"] == 2 and digest["by_status"] == {"succeeded": 1, "waiting": 1} and digest["waiting"] == 1 and digest["decided"] == 2
    assert "Triage: Queue depth rising (needs approver" in digest["text"] and "- ams_alert_to_resolution: 1 succeeded, 1 waiting" in digest["text"]
    assert "# Shift handover" in full["evidence"]["subject"]["output"]["text"] and "Runs started: 2" in full["evidence"]["subject"]["output"]["text"]
    assert full["required_role"] == "lead" and decide(admin.add("Arun", "approver"), gate["id"]).json()["code"] == "APPROVAL-NOT-YOURS"
    decide(admin, gate["id"])
    assert admin.get("/api/notifications").json()["notifications"][0]["title"] == "Shift handover"
    look()
    assert len([r for r in admin.get("/api/runs").json()["runs"] if r["workflow"] == "ams_shift_handover"]) == 1      # the next one is twelve hours away


def test_a_workflow_has_one_way_to_start_and_any_of_them_can_be_tried_by_hand(admin: Api):
    wf = template(admin, "ams_alert_to_resolution")
    by_hand = admin.post(f"/api/workflows/{wf['id']}/runs", {"inputs": {"service": "search", "summary": "Tried by hand"}})
    assert by_hand.status_code == 200 and by_hand.json()["started_by"] == "Ada Admin"
    assert admin.post(f"/api/workflows/{wf['id']}/runs", {"inputs": {}}).json()["code"] == "INPUTS-MISSING"
    d = wf["definition"]
    d["nodes"].append({"id": "second", "kind": "trigger.schedule", "label": "Also on a schedule", "position": {"x": 0, "y": 0}, "config": {"every_minutes": 5}})
    two = admin.put(f"/api/workflows/{wf['id']}", {"name": "x", "definition": d, "expected_version": wf["version"]}).json()
    assert two["status"] == "draft" and any("only one Start" in i["message"] for i in two["issues"])
    assert post(admin, wf, ALERT, hook=wf["hook"]).json()["code"] == "WORKFLOW-NOT-READY"
    # a workflow started by hand has no address to post to
    manual = template(admin, "ticket_to_tested_change")
    assert manual["hook"] is None and manual["trigger"] == "manual"
    assert admin.client.post(f"/api/hooks/workflows/{manual['id']}?token=x", json={}).json()["code"] == "HOOK-UNKNOWN"
