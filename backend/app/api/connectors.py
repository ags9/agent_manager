"""A workspace's connections to outside systems. GitHub so far: a token, and the repositories it may be used for.
The token is sealed when stored and never returned; the repository list is the ceiling for every step in the workspace."""
import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.github import DEFAULT_URL, REPO, GitHubError, client
from app.db import get_db
from app.engine.record import person, record
from app.errors import Refusal
from app.models import Connector, now
from app.security import Member, current_member, require
from app.vault import seal, unseal

router = APIRouter(prefix="/api/connectors", tags=["connectors"])


class ConnectorIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    base_url: str = Field(default="", max_length=500)
    token: str | None = Field(default=None, max_length=2000)
    repositories: list[str] = Field(default_factory=list, max_length=200)


def out(c: Connector) -> dict:
    return {"id": str(c.id), "kind": c.kind, "name": c.name, "base_url": c.base_url or DEFAULT_URL, "repositories": (c.config or {}).get("repositories", []),
            "token_set": bool(unseal(c.secret)), "last_check": c.last_check, "updated_at": c.updated_at.isoformat()}


def _get(db: Session, user: Member, cid: uuid.UUID) -> Connector:
    c = db.get(Connector, cid)
    if not c or c.workspace_id != user.workspace_id:
        raise Refusal(404, "CONNECTION-NOT-FOUND", "There is no such connection in this workspace.")
    return c


def _clean(db: Session, user: Member, body: ConnectorIn, mine: uuid.UUID | None) -> tuple[str, list[str]]:
    url = (body.base_url or "").strip().rstrip("/") or DEFAULT_URL
    if not (url.startswith("https://") or url.startswith("http://localhost") or url.startswith("http://127.0.0.1")):
        raise Refusal(422, "ADDRESS-NOT-HTTPS", "The API address must start with https://. For github.com leave it empty; for GitHub Enterprise Server it is https://<host>/api/v3.")
    repos = list(dict.fromkeys(r.strip() for r in body.repositories if r.strip()))
    for r in repos:
        if not REPO.match(r):
            raise Refusal(422, "REPO-INVALID", f"'{r}' is not a repository. Write each as owner/name.", repository=r)
    # a repository belongs to one connection: that is how a step finds which token to use
    for other in db.scalars(select(Connector).where(Connector.workspace_id == user.workspace_id, Connector.kind == "github")):
        if other.id != mine:
            taken = {x.lower() for x in (other.config or {}).get("repositories", [])} & {r.lower() for r in repos}
            if taken:
                raise Refusal(409, "REPO-TAKEN", f"{sorted(taken)[0]} is already listed on the connection '{other.name}'. A repository belongs to one connection.")
    return url, repos


@router.get("")
def list_connectors(user: Member = Depends(current_member), db: Session = Depends(get_db)):
    rows = db.scalars(select(Connector).where(Connector.workspace_id == user.workspace_id).order_by(Connector.name)).all()
    return {"connectors": [out(c) for c in rows]}


@router.post("")
def create(body: ConnectorIn, user: Member = Depends(require("lead")), db: Session = Depends(get_db)):
    url, repos = _clean(db, user, body, None)
    if not body.token:
        raise Refusal(422, "TOKEN-REQUIRED", "A GitHub connection needs a token.")
    c = Connector(workspace_id=user.workspace_id, kind="github", name=body.name.strip(), base_url=url, secret=seal(body.token.strip()), config={"repositories": repos})
    db.add(c)
    db.flush()
    record(db, user.workspace_id, "connection.created", f"GitHub connection added: {c.name} ({len(repos)} repositories)", data={"repositories": repos, "address": url}, **person(user))
    db.commit()
    return out(c)


@router.put("/{cid}")
def update(cid: uuid.UUID, body: ConnectorIn, user: Member = Depends(require("lead")), db: Session = Depends(get_db)):
    c = _get(db, user, cid)
    url, repos = _clean(db, user, body, c.id)
    before = {"repositories": (c.config or {}).get("repositories", []), "address": c.base_url}
    c.name, c.base_url, c.config = body.name.strip(), url, {"repositories": repos}
    if body.token:                # blank keeps the token held; it is never echoed
        c.secret, c.last_check = seal(body.token.strip()), None
    record(db, user.workspace_id, "connection.changed", f"GitHub connection changed: {c.name}" + (" (new token)" if body.token else ""),
           data={"before": before, "after": {"repositories": repos, "address": url}}, **person(user))
    db.commit()
    return out(c)


@router.delete("/{cid}", status_code=204)
def delete(cid: uuid.UUID, user: Member = Depends(require("lead")), db: Session = Depends(get_db)):
    c = _get(db, user, cid)
    record(db, user.workspace_id, "connection.removed", f"GitHub connection removed: {c.name}", data={"repositories": (c.config or {}).get("repositories", [])}, **person(user))
    db.delete(c)
    db.commit()


@router.post("/{cid}/check")
def check(cid: uuid.UUID, user: Member = Depends(require("lead")), db: Session = Depends(get_db)):
    """Ask GitHub who the token is and whether it can reach — and write to — each listed repository."""
    c = _get(db, user, cid)
    gh = client(c)
    result: dict = {"at": now().isoformat(), "ok": False, "login": None, "message": None, "repositories": []}
    try:
        result["login"] = gh.me().get("login")
    except GitHubError as e:
        result["message"] = "GitHub does not accept this token." if e.status == 401 else e.message
    else:
        for r in (c.config or {}).get("repositories", []):
            try:
                perms = gh.repo(r).get("permissions") or {}
                result["repositories"].append({"name": r, "ok": True, "can_write": bool(perms.get("push")), "message": None if perms.get("push") else "Readable, but this token cannot write here."})
            except GitHubError as e:
                result["repositories"].append({"name": r, "ok": False, "can_write": False, "message": "Not found, or this token cannot see it." if e.status == 404 else e.message})
        result["ok"] = all(x["ok"] and x["can_write"] for x in result["repositories"])
    c.last_check = result
    db.commit()
    return out(c)
