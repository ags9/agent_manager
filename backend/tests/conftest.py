"""Tests run against a real Postgres (agent_manager_test), with the tables emptied before each test."""
import os

os.environ["AGENT_MANAGER_DATABASE_URL"] = os.environ.get("AGENT_MANAGER_TEST_DATABASE_URL", "postgresql+psycopg2://agent_manager:agent_manager@localhost:5432/agent_manager_test")
os.environ["AGENT_MANAGER_WORKER_INTERVAL_SECONDS"] = "0"
os.environ["AGENT_MANAGER_AUTONOMY_STREAK"] = "3"
os.environ["AGENT_MANAGER_POLL_SECONDS"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import models  # noqa: E402,F401
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _schema():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture(autouse=True)
def _clean():
    with engine.begin() as c:
        c.execute(text("TRUNCATE " + ", ".join(t.name for t in Base.metadata.sorted_tables) + " CASCADE"))
    yield


@pytest.fixture()
def db():
    with SessionLocal() as s:
        yield s


class Api:
    """A signed-in client inside one workspace. `add(name, role)` signs another person up and adds them to it."""
    def __init__(self, client: TestClient, token: str | None = None, ws: str | None = None):
        self.client, self.token, self.ws = client, token, ws

    def _h(self):
        return ({"Authorization": f"Bearer {self.token}"} if self.token else {}) | ({"X-Workspace": self.ws} if self.ws else {})

    def get(self, url, **kw):
        return self.client.get(url, headers=self._h(), **kw)

    def post(self, url, json=None, **kw):
        return self.client.post(url, headers=self._h(), json=json if json is not None else {}, **kw)

    def put(self, url, json=None, **kw):
        return self.client.put(url, headers=self._h(), json=json if json is not None else {}, **kw)

    def patch(self, url, json=None, **kw):
        return self.client.patch(url, headers=self._h(), json=json if json is not None else {}, **kw)

    def delete(self, url, **kw):
        return self.client.delete(url, headers=self._h(), **kw)

    def me(self) -> dict:
        return self.get("/api/auth/me").json()

    def in_(self, ws: str) -> "Api":
        return Api(self.client, self.token, ws)

    def add(self, name: str, role: str) -> "Api":
        other = signup(self.client, name)
        r = self.post(f"/api/workspaces/{self.ws}/members", {"email": f"{name.lower()}@example.com", "role": role})
        assert r.status_code == 200, r.text
        return other.in_(self.ws)


def signup(client: TestClient, name: str) -> Api:
    r = client.post("/api/auth/register", json={"name": name, "email": f"{name.lower().split()[0]}@example.com", "password": "password-1"})
    assert r.status_code == 200, r.text
    return Api(client, r.json()["token"])


@pytest.fixture()
def admin() -> Api:
    """Ada, who created the workspace "Acme Engineering" and so owns it."""
    ada = signup(TestClient(app), "Ada Admin")
    r = ada.post("/api/workspaces", {"name": "Acme Engineering", "description": "The service desk replacement."})
    assert r.status_code == 200, r.text
    return ada.in_(r.json()["id"])


@pytest.fixture()
def workflow(admin: Api) -> dict:
    r = admin.post("/api/workflows", {"name": "Ticket to tested change", "template": "ticket_to_tested_change"})
    assert r.status_code == 200, r.text
    return r.json()


INPUTS = {"ticket_title": "Let agents reassign a ticket", "ticket_body": "Support agents need to move a ticket to another team.", "repository": "acme/service-desk"}


def start(api: Api, wf: dict, **inputs) -> dict:
    r = api.post(f"/api/workflows/{wf['id']}/runs", {"inputs": INPUTS | inputs})
    assert r.status_code == 200, r.text
    return r.json()


def waiting(api: Api) -> list[dict]:
    return api.get("/api/approvals").json()["approvals"]


def decide(api: Api, approval_id: str, decision: str = "approve", **kw):
    return api.post(f"/api/approvals/{approval_id}/decide", {"decision": decision, **kw})
