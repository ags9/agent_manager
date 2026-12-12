"""Workspaces: the top layer. Each is its own world; a person's role is theirs per workspace; the owner sets the rules."""
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app import oidc
from app.config import settings
from app.main import app
from tests.conftest import INPUTS, Api, decide, signup, start, waiting

TEMPLATE = {"name": "Ticket to tested change", "template": "ticket_to_tested_change"}


def test_a_workspace_is_its_own_world_and_one_inbox_spans_them(admin: Api, workflow: dict):
    bo = signup(admin.client, "Bo")
    assert bo.me()["workspaces"] == [] and bo.get("/api/workspaces").json()["workspaces"] == []
    other = bo.in_(bo.post("/api/workspaces", {"name": "Billing rewrite", "description": "A different team."}).json()["id"])
    # nothing crosses: Bo's workspace starts empty, and Ada's is not there for him at all
    assert other.get("/api/workflows").json()["workflows"] == [] and other.get("/api/agents").json()["agents"] == []
    assert bo.in_(admin.ws).get("/api/workflows").json()["code"] == "WORKSPACE-NOT-FOUND"
    assert bo.get(f"/api/workspaces/{admin.ws}").json()["code"] == "WORKSPACE-NOT-FOUND"
    assert other.get(f"/api/workflows/{workflow['id']}").json()["code"] == "WORKFLOW-NOT-FOUND"
    # the same template in the second workspace brings its own agents, with their own (empty) records
    wf2 = other.post("/api/workflows", TEMPLATE).json()
    run1, run2 = start(admin, workflow), start(other, wf2)
    assert admin.get(f"/api/runs/{run2['id']}").json()["code"] == "RUN-NOT-FOUND"
    assert {a["slug"] for a in other.get("/api/agents").json()["agents"]} == {"spec-writer", "coder", "reviewer"}
    assert not {a["id"] for a in other.get("/api/agents").json()["agents"]} & {a["id"] for a in admin.get("/api/agents").json()["agents"]}
    # Ada is an approver in Bo's workspace and an owner in her own: one inbox shows both gates
    assert other.post(f"/api/workspaces/{other.ws}/members", {"email": "ada@example.com", "role": "approver"}).status_code == 200
    box = admin.get("/api/inbox").json()
    assert box["waiting_for_me"] == 2 and {a["workspace"] for a in box["approvals"]} == {"Acme Engineering", "Billing rewrite"}
    theirs = next(a for a in box["approvals"] if a["workspace"] == "Billing rewrite")
    assert decide(admin, theirs["id"]).json()["code"] == "APPROVAL-NOT-FOUND"            # the wrong workspace in the header
    assert decide(admin.in_(theirs["workspace_id"]), theirs["id"]).status_code == 200
    assert admin.in_(other.ws).post("/api/workflows", {"name": "x"}).json()["code"] == "ROLE-REQUIRED"   # an approver there, not a lead
    assert any(n["title"] == "You were added to Billing rewrite" for n in admin.get("/api/notifications").json()["notifications"])
    assert run1["id"] != run2["id"]


def test_the_owner_adds_people_and_a_workspace_always_has_an_owner(admin: Api):
    ws = f"/api/workspaces/{admin.ws}"
    # someone who has never signed in is held by email and finds the workspace waiting
    r = admin.post(f"{ws}/members", {"email": "Nia@Example.com", "name": "Nia", "role": "lead"}).json()
    assert r["arrived"] is False and r["role"] == "lead"
    nia = signup(admin.client, "Nia")
    assert [(w["name"], w["role"]) for w in nia.me()["workspaces"]] == [("Acme Engineering", "lead")]
    assert admin.post(f"{ws}/members", {"email": "nia@example.com", "role": "member"}).json()["code"] == "MEMBER-EXISTS"
    assert admin.post(f"{ws}/members", {"email": "x@example.com", "role": "emperor"}).json()["code"] == "ROLE-UNKNOWN"
    lead, boss = nia.in_(admin.ws), admin.add("Omar", "admin")
    omar, ada = boss.me()["id"], admin.me()["id"]
    # a lead does not manage people; an admin does, but never the owners
    assert lead.post(f"{ws}/members", {"email": "y@example.com", "role": "member"}).json()["code"] == "ROLE-REQUIRED"
    assert boss.post(f"{ws}/members", {"email": "y@example.com", "role": "owner"}).json()["code"] == "OWNER-REQUIRED"
    assert boss.patch(f"{ws}/members/{ada}", {"role": "member"}).json()["code"] == "OWNER-REQUIRED"
    assert boss.patch(f"{ws}/members/{nia.me()['id']}", {"role": "approver"}).json()["role"] == "approver"
    assert boss.patch(f"{ws}/members/{omar}", {"role": "lead"}).json()["code"] == "MEMBER-SELF"
    # the last owner can neither step down nor leave; with a second owner, either may
    assert admin.patch(f"{ws}/members/{ada}", {"role": "admin"}).json()["code"] == "MEMBER-SELF"
    assert admin.delete(f"{ws}/members/{ada}").json()["code"] == "LAST-OWNER"
    assert admin.patch(f"{ws}/members/{omar}", {"role": "owner"}).json()["role"] == "owner"
    assert admin.patch(f"{ws}/members/{ada}", {"role": "admin"}).json()["role"] == "admin"
    assert admin.put(ws, {"name": "Mine"}).json()["code"] == "ROLE-REQUIRED"            # no longer an owner
    assert boss.delete(f"{ws}/members/{omar}").json()["code"] == "LAST-OWNER"
    # leaving is always allowed otherwise, and removal ends access at once
    assert lead.delete(f"{ws}/members/{nia.me()['id']}").status_code == 204 and lead.get("/api/workflows").json()["code"] == "WORKSPACE-NOT-FOUND"
    assert boss.delete(f"{ws}/members/{ada}").status_code == 204 and admin.get("/api/runs").json()["code"] == "WORKSPACE-NOT-FOUND"
    kinds = [e["kind"] for e in boss.get("/api/record", params={"kind": "member"}).json()["events"]]
    assert {"member.added", "member.changed", "member.left", "member.removed"} <= set(kinds)
    assert [m["role"] for m in boss.get(f"{ws}/members").json()["members"]] == ["owner"]


def test_the_owner_sets_the_rules_of_the_workspace(admin: Api, workflow: dict):
    ws, approver = f"/api/workspaces/{admin.ws}", admin.add("Arun", "approver")
    assert admin.get(ws).json()["policy"] == {"autonomy_allowed": True, "autonomy_streak": 3, "four_eyes_always": False, "monthly_budget_usd": None}
    assert approver.put(ws, {"policy": {"autonomy_streak": 1}}).json()["code"] == "ROLE-REQUIRED"
    assert admin.put(ws, {"policy": {"autonomy_streak": 0}}).json()["code"] == "POLICY-STREAK"
    # this team asks for less: one clean approval earns it
    assert admin.put(ws, {"description": "Faster.", "policy": {"autonomy_streak": 1}}).json()["policy"]["autonomy_streak"] == 1
    run = start(admin, workflow)
    decide(admin, waiting(admin)[0]["id"])
    spec = next(a for a in admin.get("/api/agents").json()["agents"] if a["slug"] == "spec-writer")
    assert admin.put(f"/api/agents/{spec['id']}/autonomy", {"task": "write_spec", "level": "auto"}).status_code == 200
    # four eyes for every gate: the starter may not decide, whatever the workflow says
    admin.put(ws, {"policy": {"four_eyes_always": True}})
    gate = next(a for a in waiting(admin) if a["run_id"] == run["id"])
    assert gate["can_decide"] is False and "Four eyes" in decide(admin, gate["id"]).json()["message"]
    assert decide(approver, gate["id"]).status_code == 200
    # autonomy switched off: the grant stays on the record, but the gate waits for a person again, and no new grant is given
    admin.put(ws, {"policy": {"autonomy_allowed": False, "four_eyes_always": False}})
    run2 = start(admin, workflow)
    assert [a["title"].split(":")[0] for a in waiting(admin) if a["run_id"] == run2["id"]] == ["Specification"]
    assert admin.put(f"/api/agents/{spec['id']}/autonomy", {"task": "write_spec", "level": "auto"}).json()["code"] == "AUTONOMY-OFF"
    admin.put(ws, {"policy": {"autonomy_allowed": True}})
    # a monthly budget: once spent, nothing more is sent to any agent here
    assert admin.get(ws).json()["spend_month_usd"] > 0
    admin.put(ws, {"policy": {"monthly_budget_usd": 0.001}})
    run3 = admin.get(f"/api/runs/{start(admin, workflow)['id']}").json()
    assert run3["status"] == "failed" and "budget for the month" in run3["error"]
    assert admin.put(ws, {"policy": {"monthly_budget_usd": ""}}).json()["policy"]["monthly_budget_usd"] is None
    assert any(e["kind"] == "workspace.changed" for e in admin.get("/api/record", params={"kind": "workspace"}).json()["events"])


def test_an_archived_workspace_is_read_not_changed(admin: Api, workflow: dict):
    ws = f"/api/workspaces/{admin.ws}"
    run = start(admin, workflow)
    assert admin.post(f"{ws}/archive").json()["code"] == "WORKSPACE-BUSY"
    admin.post(f"/api/runs/{run['id']}/cancel")
    assert admin.post(f"{ws}/archive").json()["archived"] is True
    assert admin.get(f"/api/runs/{run['id']}").json()["status"] == "cancelled" and len(admin.get("/api/record").json()["events"]) > 3
    for r in (admin.post(f"/api/workflows/{workflow['id']}/runs", {"inputs": INPUTS}), admin.post("/api/workflows", {"name": "x"}),
              admin.put(ws, {"name": "y"}), admin.post(f"{ws}/members", {"email": "z@example.com"})):
        assert r.status_code == 409 and r.json()["code"] == "WORKSPACE-ARCHIVED"
    assert admin.me()["workspaces"][0]["archived"] is True
    assert admin.post(f"{ws}/restore").json()["archived"] is False and start(admin, workflow)["status"] == "waiting"


@pytest.fixture()
def issuer(monkeypatch):
    """A stand-in identity provider: tokens signed with a key the app is told to trust."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(settings, "oidc_issuer", "https://id.example.com/oauth2/default")
    monkeypatch.setattr(settings, "oidc_audience", "api://agent-manager")
    monkeypatch.setattr(settings, "oidc_client_id", "spa-client")
    monkeypatch.setattr(oidc, "_signing_key", lambda token: key.public_key())
    monkeypatch.setattr(oidc, "userinfo", lambda token: {"name": "Looked Up", "email": "lookup@example.com"})

    def mint(**claims):
        base = {"iss": settings.oidc_issuer, "aud": settings.oidc_audience, "exp": int(time.time()) + 600, "sub": "00u1"}
        return jwt.encode(base | claims, key, algorithm="RS256")
    return mint


def test_a_company_token_signs_a_person_in_and_they_arrive_on_first_use(admin: Api, issuer):
    client = TestClient(app)
    assert client.get("/api/setup").json()["auth"]["oidc"] == {"issuer": "https://id.example.com/oauth2/default", "client_id": "spa-client", "scopes": "openid profile email"}
    # added by email before she ever signed in; her first token finds the workspace waiting
    admin.post(f"/api/workspaces/{admin.ws}/members", {"email": "rosa@example.com", "role": "approver"})
    rosa = Api(client, issuer(email="Rosa@Example.com", name="Rosa Diaz"))
    me = rosa.me()
    assert me["name"] == "Rosa Diaz" and [(w["name"], w["role"]) for w in me["workspaces"]] == [("Acme Engineering", "approver")]
    assert rosa.in_(admin.ws).get("/api/workflows").status_code == 200
    # an access token that names only a subject: an email-shaped subject is used, otherwise the provider is asked once
    assert Api(client, issuer(sub="sam@example.com")).me()["email"] == "sam@example.com"
    assert Api(client, issuer(sub="00u9")).me() | {"id": ""} == {"id": "", "email": "lookup@example.com", "name": "Looked Up", "workspaces": []}
    # the wrong audience, an expired token, another issuer, a tampered signature: none of them is a person
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    forged = jwt.encode({"iss": settings.oidc_issuer, "aud": settings.oidc_audience, "exp": int(time.time()) + 600, "email": "rosa@example.com"}, other, algorithm="RS256")
    for bad in (issuer(email="rosa@example.com", aud="api://something-else"), issuer(email="rosa@example.com", exp=int(time.time()) - 600),
                issuer(email="rosa@example.com", iss="https://evil.example.com"), forged, "not-a-token"):
        assert Api(client, bad).get("/api/auth/me").json()["code"] == "AUTH-INVALID"


def test_local_sign_in_can_be_switched_off(admin: Api, issuer, monkeypatch):
    monkeypatch.setattr(settings, "allow_local_signin", False)
    assert admin.client.get("/api/setup").json()["auth"]["local"] is False
    assert admin.client.post("/api/auth/login", json={"email": "ada@example.com", "password": "password-1"}).json()["code"] == "LOCAL-SIGNIN-OFF"
    assert admin.client.post("/api/auth/register", json={"name": "X", "email": "x@example.com", "password": "password-1"}).json()["code"] == "LOCAL-SIGNIN-OFF"
    assert admin.get("/api/auth/me").json()["code"] == "AUTH-INVALID"                     # a token this app issued earlier no longer counts
    assert Api(admin.client, issuer(email="ada@example.com"), admin.ws).get(f"/api/workspaces/{admin.ws}").json()["role"] == "owner"
