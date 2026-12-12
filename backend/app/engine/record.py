import uuid

from sqlalchemy.orm import Session

from app.models import Event, Notification, User


def record(db: Session, workspace_id: uuid.UUID, kind: str, summary: str, *, actor_kind: str = "system", actor: str = "platform",
           run_id: uuid.UUID | None = None, step_id: uuid.UUID | None = None, data: dict | None = None) -> Event:
    e = Event(workspace_id=workspace_id, kind=kind, summary=summary, actor_kind=actor_kind, actor=actor, run_id=run_id, step_id=step_id, data=data or {})
    db.add(e)
    return e


def person(user: User | None) -> dict:
    return {"actor_kind": "person", "actor": user.name or user.email} if user else {"actor_kind": "system", "actor": "platform"}


def notify(db: Session, workspace_id: uuid.UUID, title: str, body: str = "", *, role: str | None = None,
           user_id: uuid.UUID | None = None, link: str | None = None) -> None:
    db.add(Notification(workspace_id=workspace_id, title=title, body=body, role=role, user_id=user_id, link=link))
