"""Passwords and tokens. PBKDF2 from the standard library; a signed bearer token names the user."""
import base64
import hashlib
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.errors import Refusal
from app.models import User

ROLES = ["member", "approver", "lead", "admin"]


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 240_000)
    return "pbkdf2$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_b64, digest_b64 = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), 240_000)
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except Exception:
        return False


def make_token(user: User) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.token_minutes)
    return jwt.encode({"sub": str(user.id), "org": str(user.org_id), "exp": exp}, settings.secret_key, algorithm="HS256")


def current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Refusal(401, "AUTH-REQUIRED", "Sign in to continue.")
    try:
        claims = jwt.decode(authorization.split(" ", 1)[1], settings.secret_key, algorithms=["HS256"])
        user = db.get(User, uuid.UUID(claims["sub"]))
    except Exception:
        raise Refusal(401, "AUTH-INVALID", "That session is no longer valid. Sign in again.")
    if not user or not user.is_active:
        raise Refusal(401, "AUTH-INVALID", "That session is no longer valid. Sign in again.")
    return user


def at_least(user: User, role: str) -> bool:
    return ROLES.index(user.role) >= ROLES.index(role)


def require(role: str):
    def dep(user: User = Depends(current_user)) -> User:
        if not at_least(user, role):
            raise Refusal(403, "ROLE-REQUIRED", f"This needs the {role} role; you are signed in as {user.role}.")
        return user
    return dep
