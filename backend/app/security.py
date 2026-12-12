"""Who is asking, and in which workspace.

Identity: a bearer token. Either the client's identity provider issued it (Okta; verified in app.oidc, and the person
is created on first arrival), or — in development — this app did, after a local email-and-password sign-in.
Authority: never on the person. A request names its workspace in the X-Workspace header, and the person's role there
decides what they may do. Someone who is not a member is told the workspace does not exist.
"""
import base64
import hashlib
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import oidc
from app.config import settings
from app.db import get_db
from app.errors import Refusal
from app.models import Membership, User, Workspace, now

ROLES = ["member", "approver", "lead", "admin", "owner"]


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 240_000)
    return "pbkdf2$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str | None) -> bool:
    try:
        _, salt_b64, digest_b64 = (stored or "").split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), 240_000)
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except Exception:
        return False


def make_token(user: User) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.token_minutes)
    return jwt.encode({"sub": str(user.id), "exp": exp}, settings.secret_key, algorithm="HS256")


def _from_issuer(token: str, db: Session) -> User:
    claims = oidc.verify(token)
    email = str(claims.get(settings.oidc_email_claim) or "").strip().lower()
    if not email and "@" in str(claims.get("sub", "")):
        email = str(claims["sub"]).strip().lower()
    info: dict = {}
    if not email:
        info = oidc.userinfo(token)
        email = str(info.get("email") or "").strip().lower()
    if not email:
        raise ValueError("the token names no email")
    user = db.scalar(select(User).where(User.email == email))
    name = str(claims.get(settings.oidc_name_claim) or "").strip()
    if not user or (not name and user.name == user.email):
        name = name or str((info or oidc.userinfo(token)).get("name") or "").strip()
    if not user:
        user = User(email=email, name=name or email)      # first arrival
        db.add(user)
        db.flush()
    elif name and user.name != name:
        user.name = name                                   # added by email before they ever signed in, or renamed at the provider
    return user


def current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Refusal(401, "AUTH-REQUIRED", "Sign in to continue.")
    token = authorization.split(" ", 1)[1]
    try:
        alg = jwt.get_unverified_header(token).get("alg")
        if alg == "HS256":
            if not settings.allow_local_signin:
                raise ValueError("local sign-in is off")
            user = db.get(User, uuid.UUID(jwt.decode(token, settings.secret_key, algorithms=["HS256"])["sub"]))
        elif settings.oidc_issuer:
            user = _from_issuer(token, db)
        else:
            user = None
    except Exception:
        raise Refusal(401, "AUTH-INVALID", "That session is no longer valid. Sign in again.")
    if not user or not user.is_active:
        raise Refusal(401, "AUTH-INVALID", "That session is no longer valid. Sign in again.")
    if not user.last_seen_at or (now() - user.last_seen_at).total_seconds() > 300:
        user.last_seen_at = now()
        db.commit()
    return user


class Member:
    """A person inside one workspace: what the handlers below a workspace receive."""
    def __init__(self, user: User, workspace: Workspace, role: str):
        self.user, self.workspace, self.role = user, workspace, role
        self.id, self.name, self.email, self.workspace_id = user.id, user.name, user.email, workspace.id


def at_least(who, role: str) -> bool:
    return ROLES.index(who.role) >= ROLES.index(role)


def membership(db: Session, user: User, workspace_id: uuid.UUID, need: str = "member") -> Member:
    ws = db.get(Workspace, workspace_id)
    m = db.scalar(select(Membership).where(Membership.workspace_id == workspace_id, Membership.user_id == user.id)) if ws else None
    if not ws or not m:
        raise Refusal(404, "WORKSPACE-NOT-FOUND", "There is no such workspace, or you are not a member of it.")
    who = Member(user, ws, m.role)
    if not at_least(who, need):
        raise Refusal(403, "ROLE-REQUIRED", f"This needs the {need} role in {ws.name}; you are {m.role} there.")
    return who


def current_member(request: Request, x_workspace: str | None = Header(default=None), user: User = Depends(current_user), db: Session = Depends(get_db)) -> Member:
    try:
        wid = uuid.UUID(str(x_workspace))
    except ValueError:
        raise Refusal(400, "WORKSPACE-REQUIRED", "Choose a workspace first.")
    who = membership(db, user, wid)
    if who.workspace.archived_at and request.method not in ("GET", "HEAD"):
        raise Refusal(409, "WORKSPACE-ARCHIVED", f"{who.workspace.name} is archived: it can be read, not changed. An owner can restore it.")
    return who


def require(role: str):
    def dep(who: Member = Depends(current_member)) -> Member:
        if not at_least(who, role):
            raise Refusal(403, "ROLE-REQUIRED", f"This needs the {role} role in {who.workspace.name}; you are {who.role} there.")
        return who
    return dep
