
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import LoginIn, RegisterIn
from app.config import settings
from app.db import get_db
from app.errors import Refusal
from app.models import Approval, Membership, Notification, Run, User, Workspace
from app.security import ROLES, Member, current_user, hash_password, make_token, verify_password

router = APIRouter(prefix="/api", tags=["auth"])


def user_out(u: User) -> dict:
    return {"id": str(u.id), "email": u.email, "name": u.name}


def my_memberships(db: Session, user: User) -> list[tuple[Membership, Workspace]]:
    return list(db.execute(select(Membership, Workspace).join(Workspace, Workspace.id == Membership.workspace_id).where(Membership.user_id == user.id).order_by(Workspace.name)).all())


def me_out(db: Session, u: User) -> dict:
    return user_out(u) | {"workspaces": [{"id": str(w.id), "name": w.name, "description": w.description, "role": m.role, "archived": bool(w.archived_at)} for m, w in my_memberships(db, u)]}


@router.get("/setup")
def setup():
    """How people sign in here. The page asks before it shows a form."""
    oidc = {"issuer": settings.oidc_issuer, "client_id": settings.oidc_client_id, "scopes": settings.oidc_scopes} if settings.oidc_issuer and settings.oidc_client_id else None
    return {"version": settings.version, "auth": {"local": settings.allow_local_signin, "oidc": oidc}}


def _local() -> None:
    if not settings.allow_local_signin:
        raise Refusal(403, "LOCAL-SIGNIN-OFF", "This instance signs people in through the company sign-in only.")


@router.post("/auth/register")
def register(body: RegisterIn, db: Session = Depends(get_db)):
    """Development sign-up. Someone who was added to a workspace by email before they had an account claims that entry here."""
    _local()
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user and user.password_hash:
        raise Refusal(409, "USER-EXISTS", "Someone already has that email. Sign in instead.")
    if not user:
        user = User(email=email, name=body.name.strip())
        db.add(user)
    user.name, user.password_hash = body.name.strip(), hash_password(body.password)
    db.commit()
    return {"token": make_token(user), "user": me_out(db, user)}


@router.post("/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    _local()
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise Refusal(401, "AUTH-FAILED", "That email and password do not match an active account.")
    return {"token": make_token(user), "user": me_out(db, user)}


@router.get("/auth/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return me_out(db, user)


@router.get("/inbox")
def inbox(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Every decision waiting in every workspace this person belongs to — one inbox, however many teams."""
    from app.api.runs import _may_decide, approval_out
    out = []
    for m, ws in my_memberships(db, user):
        if ws.archived_at:
            continue
        who = Member(user, ws, m.role)
        for a in db.scalars(select(Approval).where(Approval.workspace_id == ws.id, Approval.status == "pending").order_by(Approval.created_at.desc()).limit(200)):
            d = approval_out(db, a, full=False)
            d["can_decide"] = _may_decide(a, db.get(Run, a.run_id), who)[0]
            d["workspace_id"], d["workspace"] = str(ws.id), ws.name
            out.append(d)
    out.sort(key=lambda d: (not d["can_decide"], d["created_at"]), reverse=False)
    return {"approvals": out, "waiting_for_me": sum(1 for d in out if d["can_decide"])}


def _my_notifications(db: Session, user: User) -> list[tuple[Notification, Workspace]]:
    rows = []
    for m, ws in my_memberships(db, user):
        for n in db.scalars(select(Notification).where(Notification.workspace_id == ws.id).order_by(Notification.created_at.desc()).limit(100)):
            if n.user_id == user.id or (n.user_id is None and (n.role is None or ROLES.index(m.role) >= ROLES.index(n.role))):
                rows.append((n, ws))
    rows.sort(key=lambda r: r[0].created_at, reverse=True)
    return rows


@router.get("/notifications")
def notifications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    mine, uid = _my_notifications(db, user), str(user.id)
    return {"unread": sum(1 for n, _ in mine if uid not in (n.read_by or [])),
            "notifications": [{"id": str(n.id), "title": n.title, "body": n.body, "link": n.link, "created_at": n.created_at.isoformat(), "read": uid in (n.read_by or []),
                               "workspace_id": str(ws.id), "workspace": ws.name} for n, ws in mine[:50]]}


@router.post("/notifications/read-all")
def read_all(user: User = Depends(current_user), db: Session = Depends(get_db)):
    uid = str(user.id)
    for n, _ in _my_notifications(db, user):
        if uid not in (n.read_by or []):
            n.read_by = list(n.read_by or []) + [uid]
    db.commit()
    return {"ok": True}


