import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import LoginIn, RegisterIn, UserIn, UserPatch
from app.config import settings
from app.db import get_db
from app.engine.record import person, record
from app.errors import Refusal
from app.models import Notification, Organization, User
from app.security import ROLES, current_user, hash_password, make_token, require, verify_password

router = APIRouter(prefix="/api", tags=["auth"])


def user_out(u: User, org: Organization | None = None) -> dict:
    return {"id": str(u.id), "email": u.email, "name": u.name, "role": u.role, "is_active": u.is_active, "org_id": str(u.org_id),
            **({"organization": org.name} if org else {})}


@router.get("/setup")
def setup(db: Session = Depends(get_db)):
    """Whether this instance still needs its first organization."""
    return {"needs_setup": db.scalar(select(func.count()).select_from(Organization)) == 0, "version": settings.version}


@router.post("/auth/register")
def register(body: RegisterIn, db: Session = Depends(get_db)):
    if db.scalar(select(func.count()).select_from(Organization)) > 0 or not settings.allow_registration:
        raise Refusal(409, "SETUP-DONE", "This instance already has its organization. Ask an admin to add you.")
    org = Organization(name=body.organization.strip())
    db.add(org)
    db.flush()
    user = User(org_id=org.id, email=body.email.strip().lower(), name=body.name.strip(), password_hash=hash_password(body.password), role="admin")
    db.add(user)
    db.flush()
    record(db, org.id, "org.created", f"{org.name} was set up by {user.name}", **person(user))
    db.commit()
    return {"token": make_token(user), "user": user_out(user, org)}


@router.post("/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise Refusal(401, "AUTH-FAILED", "That email and password do not match an active account.")
    return {"token": make_token(user), "user": user_out(user, db.get(Organization, user.org_id))}


@router.get("/auth/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return user_out(user, db.get(Organization, user.org_id))


@router.get("/users")
def users(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"users": [user_out(u) for u in db.scalars(select(User).where(User.org_id == user.org_id).order_by(User.name))]}


@router.post("/users")
def add_user(body: UserIn, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    if body.role not in ROLES:
        raise Refusal(422, "ROLE-UNKNOWN", f"Roles are {', '.join(ROLES)}.")
    if db.scalar(select(User).where(User.email == body.email.strip().lower())):
        raise Refusal(409, "USER-EXISTS", "Someone already has that email.")
    u = User(org_id=user.org_id, email=body.email.strip().lower(), name=body.name.strip(), password_hash=hash_password(body.password), role=body.role)
    db.add(u)
    record(db, user.org_id, "user.added", f"{u.name} was added as {u.role}", **person(user))
    db.commit()
    return user_out(u)


@router.patch("/users/{uid}")
def patch_user(uid: uuid.UUID, body: UserPatch, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u or u.org_id != user.org_id:
        raise Refusal(404, "USER-NOT-FOUND", "There is no such person here.")
    if u.id == user.id:
        raise Refusal(409, "USER-SELF", "You cannot change your own role or deactivate yourself.")
    if body.role is not None:
        if body.role not in ROLES:
            raise Refusal(422, "ROLE-UNKNOWN", f"Roles are {', '.join(ROLES)}.")
        u.role = body.role
    if body.is_active is not None:
        u.is_active = body.is_active
    record(db, user.org_id, "user.changed", f"{u.name}: role {u.role}, {'active' if u.is_active else 'deactivated'}", **person(user))
    db.commit()
    return user_out(u)


@router.get("/notifications")
def notifications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Notification).where(Notification.org_id == user.org_id).order_by(Notification.created_at.desc()).limit(100)).all()
    mine = [n for n in rows if n.user_id == user.id or (n.user_id is None and (n.role is None or ROLES.index(user.role) >= ROLES.index(n.role)))]
    uid = str(user.id)
    return {"unread": sum(1 for n in mine if uid not in (n.read_by or [])),
            "notifications": [{"id": str(n.id), "title": n.title, "body": n.body, "link": n.link, "created_at": n.created_at.isoformat(), "read": uid in (n.read_by or [])} for n in mine[:50]]}


@router.post("/notifications/read-all")
def read_all(user: User = Depends(current_user), db: Session = Depends(get_db)):
    uid = str(user.id)
    for n in db.scalars(select(Notification).where(Notification.org_id == user.org_id)):
        if uid not in (n.read_by or []):
            n.read_by = list(n.read_by or []) + [uid]
    db.commit()
    return {"ok": True}
