"""GitHub, as this platform uses it. One small client over the REST API (github.com or GitHub Enterprise Server),
and the rule for which connection serves which repository.

A workspace's GitHub connection carries a token and the list of repositories it may be used for. That list is both
the ceiling (no step reaches a repository outside it) and the routing (a step names a repository; the connection
that lists it is the one used).
"""
import re
import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Connector
from app.vault import unseal

REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
DEFAULT_URL = "https://api.github.com"


class GitHubError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message
        super().__init__(f"GitHub answered {status}: {message}")


def _client(base_url: str, headers: dict) -> httpx.Client:
    return httpx.Client(base_url=base_url, headers=headers, timeout=20, follow_redirects=True)


client_factory = _client       # tests put a stand-in GitHub here


class GitHub:
    def __init__(self, base_url: str, token: str):
        self.http = client_factory(base_url.rstrip("/"), {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "agent-manager"})

    def _do(self, method: str, path: str, ok: tuple[int, ...] = (200, 201, 204), **kw):
        try:
            r = self.http.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise GitHubError(0, f"GitHub could not be reached ({e.__class__.__name__}).")
        if r.status_code not in ok:
            try:
                msg = r.json().get("message") or r.text[:200]
            except Exception:
                msg = r.text[:200]
            raise GitHubError(r.status_code, msg)
        return r.json() if r.content and r.status_code != 204 else {}

    # who, and what may be reached
    def me(self) -> dict:
        return self._do("GET", "/user")

    def repo(self, repo: str) -> dict:
        return self._do("GET", f"/repos/{repo}")

    # pull requests
    def open_pull(self, repo: str, branch: str) -> dict | None:
        found = self._do("GET", f"/repos/{repo}/pulls", params={"head": f"{repo.split('/')[0]}:{branch}", "state": "open", "per_page": 5})
        return found[0] if found else None

    def pull(self, repo: str, number: int) -> dict:
        return self._do("GET", f"/repos/{repo}/pulls/{number}")

    def pull_files(self, repo: str, number: int) -> list[dict]:
        return self._do("GET", f"/repos/{repo}/pulls/{number}/files", params={"per_page": 100})

    def comment(self, repo: str, number: int, body: str) -> dict:
        return self._do("POST", f"/repos/{repo}/issues/{number}/comments", json={"body": body})

    def merge(self, repo: str, number: int, method: str) -> dict:
        return self._do("PUT", f"/repos/{repo}/pulls/{number}/merge", json={"merge_method": method})

    # checks: check runs (Actions and apps) and commit statuses (older integrations) together
    def checks(self, repo: str, sha: str) -> list[dict]:
        runs = self._do("GET", f"/repos/{repo}/commits/{sha}/check-runs", params={"per_page": 100}).get("check_runs", [])
        statuses = self._do("GET", f"/repos/{repo}/commits/{sha}/status").get("statuses", [])
        out = [{"name": c.get("name"), "done": c.get("status") == "completed", "conclusion": c.get("conclusion"), "url": c.get("html_url")} for c in runs]
        out += [{"name": s.get("context"), "done": s.get("state") != "pending", "conclusion": "success" if s.get("state") == "success" else None if s.get("state") == "pending" else "failure",
                 "url": s.get("target_url")} for s in statuses]
        return out

    # Actions workflows
    def workflow_runs(self, repo: str, workflow: str) -> list[dict]:
        return self._do("GET", f"/repos/{repo}/actions/workflows/{workflow}/runs", params={"event": "workflow_dispatch", "per_page": 20}).get("workflow_runs", [])

    def dispatch(self, repo: str, workflow: str, ref: str, inputs: dict) -> None:
        self._do("POST", f"/repos/{repo}/actions/workflows/{workflow}/dispatches", json={"ref": ref, "inputs": {k: str(v) for k, v in inputs.items()}})


def connector_for(db: Session, workspace_id: uuid.UUID, repo: str) -> Connector | None:
    for c in db.scalars(select(Connector).where(Connector.workspace_id == workspace_id, Connector.kind == "github")):
        if repo.lower() in [r.lower() for r in (c.config or {}).get("repositories", [])]:
            return c
    return None


def client(c: Connector) -> GitHub:
    return GitHub(c.base_url or DEFAULT_URL, unseal(c.secret))
