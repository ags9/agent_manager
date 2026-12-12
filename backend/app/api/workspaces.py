"""Workspaces: the top of the app. Anyone signed in may create one and becomes its owner; the owner adds people and
gives each a role. A workspace always has at least one owner, and can be archived (read, not changed) but not deleted."""
import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import MemberIn, MemberPatch, WorkspaceIn, WorkspacePatch
from app.db import get_db
from app.engine.executor import spent_this_month
from app.engine.record import notify, person, record
from app.errors import Refusal
from app.models import Agent, Approval, Membership, Run, User, Workflow, Workspace, now
from app.policy import KEYS, policy
from app.security import ROLES, Member, current_user, membership

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


def ws_out(db: Session, ws: Workspace, role: str, full: bool = False) -> dict:
    out = {"id": str(ws.id), "name": ws.name, "description": ws.description, "role": role, "archived": bool(ws.archived_at),
           "archived_at": ws.archived_at.isoformat() if ws.archived_at else None, "created_at": ws.created_at.isoformat(),
           "members": db.scalar(select(func.count()).select_from(Membership).where(Membership.workspace_id == ws.id)),
           "waiting": db.scalar(select(func.count()).select_from(Approval).where(Approval.workspace_id == ws.id, Approval.status == "pending")),
           "in_motion": db.scalar(select(func.count()).select_from(Run).where(Run.workspace_id == ws.id, Run.status.in_(["running", "waiting"])))}
    if full:
        out |= {"policy": policy(ws), "spend_month_usd": round(spent_this_month(db, ws.id), 4),
                "workflows": db.scalar(select(func.count()).select_from(Workflow).where(Workflow.workspace_id == ws.id)),
                "agents": db.scalar(select(func.count()).select_from(Agent).where(Agent.workspace_id == ws.id))}
    return out


def member_out(m: Membership, u: User) -> dict:
    return {"user_id": str(u.id), "name": u.name, "email": u.email, "role": m.role, "arrived": bool(u.last_seen_at or u.password_hash),
            "last_seen_at": u.last_seen_at.isoformat() if u.last_seen_at else None, "added_at": m.created_at.isoformat()}


def _owners(db: Session, wid: uuid.UUID) -> int:
    return db.scalar(select(func.count()).select_from(Membership).where(Membership.workspace_id == wid, Membership.role == "owner"))


def _open(who: Member) -> None:
    if who.workspace.archived_at:
        raise Refusal(409, "WORKSPACE-ARCHIVED", f"{who.workspace.name} is archived: it can be read, not changed. An owner can restore it.")


@router.get("")
def mine(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Membership, Workspace).join(Workspace, Workspace.id == Membership.workspace_id).where(Membership.user_id == user.id).order_by(Workspace.archived_at.is_not(None), Workspace.name)).all()
    return {"workspaces": [ws_out(db, w, m.role) for m, w in rows]}


@router.post("")
def create(body: WorkspaceIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ws = Workspace(name=body.name.strip(), description=body.description.strip(), created_by=user.id)
    db.add(ws)
    db.flush()
    db.add(Membership(workspace_id=ws.id, user_id=user.id, role="owner", added_by=user.id))
    record(db, ws.id, "workspace.created", f"Workspace created: {ws.name}; {user.name} is its owner", **person(user))
    db.commit()
    return ws_out(db, ws, "owner", full=True)


@router.get("/{wid}")
def get(wid: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    who = membership(db, user, wid)
    return ws_out(db, who.workspace, who.role, full=True)


@router.put("/{wid}")
def update(wid: uuid.UUID, body: WorkspacePatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    who = membership(db, user, wid, "owner")
    _open(who)
    ws, before = who.workspace, {"name": who.workspace.name, "policy": policy(who.workspace)}
    if body.name is not None:
        ws.name = body.name.strip()
    if body.description is not None:
        ws.description = body.description.strip()
    if body.policy is not None:
        p = dict(ws.policy or {}) | {k: v for k, v in body.policy.items() if k in KEYS}
        streak = p.get("autonomy_streak")
        if streak not in (None, "") and not (1 <= int(streak) <= 1000):
            raise Refusal(422, "POLICY-STREAK", "The streak is a whole number of approvals, from 1 to 1000.")
        cap = p.get("monthly_budget_usd")
        if cap not in (None, "") and float(cap) < 0:
            raise Refusal(422, "POLICY-BUDGET", "A budget cannot be negative. Leave it empty for no cap.")
        if cap == "":
            p["monthly_budget_usd"] = None
        ws.policy = p
    after = {"name": ws.name, "policy": policy(ws)}
    if after != before:
        record(db, ws.id, "workspace.changed", f"Workspace changed: {ws.name}" + ("" if after["policy"] == before["policy"] else " (policy)"), data={"before": before, "after": after}, **person(user))
    db.commit()
    return ws_out(db, ws, who.role, full=True)


@router.post("/{wid}/archive")
def archive(wid: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    who = membership(db, user, wid, "owner")
    _open(who)
    busy = db.scalar(select(func.count()).select_from(Run).where(Run.workspace_id == wid, Run.status.in_(["running", "waiting"])))
    if busy:
        raise Refusal(409, "WORKSPACE-BUSY", f"{busy} run(s) are still in progress here. Let them finish or cancel them first.", runs=busy)
    who.workspace.archived_at = now()
    record(db, wid, "workspace.archived", f"Workspace archived: {who.workspace.name}", **person(user))
    db.commit()
    return ws_out(db, who.workspace, who.role, full=True)


@router.post("/{wid}/restore")
def restore(wid: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    who = membership(db, user, wid, "owner")
    who.workspace.archived_at = None
    record(db, wid, "workspace.restored", f"Workspace restored: {who.workspace.name}", **person(user))
    db.commit()
    return ws_out(db, who.workspace, who.role, full=True)


# ── people ──────────────────────────────────────────────────────────────────

@router.get("/{wid}/members")
def members(wid: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    membership(db, user, wid)
    rows = db.execute(select(Membership, User).join(User, User.id == Membership.user_id).where(Membership.workspace_id == wid)).all()
    rows = sorted(rows, key=lambda r: (-ROLES.index(r[0].role), r[1].name.lower()))
    return {"roles": ROLES, "members": [member_out(m, u) for m, u in rows]}


def _may_set(who: Member, role: str, target_role: str | None = None) -> None:
    if role not in ROLES:
        raise Refusal(422, "ROLE-UNKNOWN", f"Roles are {', '.join(ROLES)}.")
    if ("owner" in (role, target_role)) and who.role != "owner":
        raise Refusal(403, "OWNER-REQUIRED", "Only an owner may make someone an owner, or change or remove an owner.")


@router.post("/{wid}/members")
def add_member(wid: uuid.UUID, body: MemberIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Add a person by email. If they have never signed in, they are held by email and find the workspace waiting when they do."""
    who = membership(db, user, wid, "admin")
    _open(who)
    _may_set(who, body.role)
    email = body.email.strip().lower()
    if "@" not in email:
        raise Refusal(422, "EMAIL-INVALID", "Give the person's email address — the one they sign in with.")
    u = db.scalar(select(User).where(User.email == email))
    if not u:
        u = User(email=email, name=body.name.strip() or email)
        db.add(u)
        db.flush()
    if db.scalar(select(Membership).where(Membership.workspace_id == wid, Membership.user_id == u.id)):
        raise Refusal(409, "MEMBER-EXISTS", f"{u.name} is already in {who.workspace.name}.")
    m = Membership(workspace_id=wid, user_id=u.id, role=body.role, added_by=user.id)
    db.add(m)
    db.flush()
    notify(db, wid, f"You were added to {who.workspace.name}", f"{user.name} added you as {body.role}.", user_id=u.id, link="/")
    record(db, wid, "member.added", f"{u.name} ({u.email}) was added as {body.role}", **person(user))
    db.commit()
    return member_out(m, u)


def _target(db: Session, wid: uuid.UUID, uid: uuid.UUID) -> tuple[Membership, User]:
    m = db.scalar(select(Membership).where(Membership.workspace_id == wid, Membership.user_id == uid))
    if not m:
        raise Refusal(404, "MEMBER-NOT-FOUND", "That person is not in this workspace.")
    return m, db.get(User, uid)


@router.patch("/{wid}/members/{uid}")
def change_member(wid: uuid.UUID, uid: uuid.UUID, body: MemberPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    who = membership(db, user, wid, "admin")
    _open(who)
    m, u = _target(db, wid, uid)
    _may_set(who, body.role, m.role)
    if uid == user.id and not (m.role == "owner" and _owners(db, wid) > 1):
        raise Refusal(409, "MEMBER-SELF", "You cannot change your own role. An owner may step down only while another owner remains.")
    if m.role == "owner" and body.role != "owner" and _owners(db, wid) <= 1:
        raise Refusal(409, "LAST-OWNER", "A workspace always has an owner. Make someone else an owner first.")
    was, m.role = m.role, body.role
    if was != m.role:
        notify(db, wid, f"Your role in {who.workspace.name} is now {m.role}", f"Changed by {user.name}.", user_id=u.id, link="/")
        record(db, wid, "member.changed", f"{u.name}: {was} → {m.role}", **person(user))
    db.commit()
    return member_out(m, u)


@router.delete("/{wid}/members/{uid}", status_code=204)
def remove_member(wid: uuid.UUID, uid: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Remove someone, or leave. What they decided stays on the record under their name."""
    who = membership(db, user, wid, "member" if uid == user.id else "admin")
    m, u = _target(db, wid, uid)
    if uid != user.id:
        _open(who)
        _may_set(who, m.role, m.role)
    if m.role == "owner" and _owners(db, wid) <= 1:
        raise Refusal(409, "LAST-OWNER", "A workspace always has an owner. Make someone else an owner first.")
    for a in db.scalars(select(Agent).where(Agent.workspace_id == wid, Agent.supervisor_id == uid)):
        a.supervisor_id = None
    db.delete(m)
    record(db, wid, "member.left" if uid == user.id else "member.removed", f"{u.name} left" if uid == user.id else f"{u.name} was removed", **person(user))
    db.commit()


