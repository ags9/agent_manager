import re
import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import AgentIn, AutonomyIn, ConnectionIn
from app.db import get_db
from app.engine.record import person, record
from app.engine.scorecard import scorecard, task_record
from app.errors import Refusal
from app.models import Agent, AutonomyPolicy, ModelConnection, User
from app.security import current_user, require

router = APIRouter(prefix="/api", tags=["agents"])
PROVIDERS = ["stub", "anthropic", "openai_compatible"]


def conn_out(c: ModelConnection) -> dict:
    return {"id": str(c.id), "name": c.name, "provider": c.provider, "model": c.model, "base_url": c.base_url, "key_set": bool(c.api_key),
            "usd_per_1k_input": c.usd_per_1k_input, "usd_per_1k_output": c.usd_per_1k_output}


def agent_out(db: Session, a: Agent, full: bool = False) -> dict:
    conn = db.get(ModelConnection, a.connection_id) if a.connection_id else None
    sup = db.get(User, a.supervisor_id) if a.supervisor_id else None
    out = {"id": str(a.id), "name": a.name, "slug": a.slug, "kind": a.kind, "description": a.description, "instructions": a.instructions,
           "connection_id": str(a.connection_id) if a.connection_id else None, "connection": conn.name if conn else None,
           "scopes": a.scopes or [], "budget_usd_per_run": a.budget_usd_per_run, "budget_usd_per_day": a.budget_usd_per_day,
           "supervisor_id": str(a.supervisor_id) if a.supervisor_id else None, "supervisor": sup.name if sup else None, "status": a.status}
    sc = scorecard(db, a)
    out["summary"] = {"tasks": len(sc["tasks"]), "decided": sum(t["decided"] for t in sc["tasks"]), "approved_unchanged": sum(t["approved_unchanged"] for t in sc["tasks"]),
                      "autonomous_tasks": sum(1 for t in sc["tasks"] if t["level"] == "auto"), "cost_usd": sc["cost_usd"]}
    if full:
        out["scorecard"] = sc
    return out


def _get(db: Session, user: User, aid: uuid.UUID) -> Agent:
    a = db.get(Agent, aid)
    if not a or a.org_id != user.org_id:
        raise Refusal(404, "AGENT-NOT-FOUND", "There is no such agent here.")
    return a


@router.get("/connections")
def connections(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"providers": PROVIDERS, "connections": [conn_out(c) for c in db.scalars(select(ModelConnection).where(ModelConnection.org_id == user.org_id).order_by(ModelConnection.name))]}


@router.post("/connections")
def add_connection(body: ConnectionIn, user: User = Depends(require("lead")), db: Session = Depends(get_db)):
    if body.provider not in PROVIDERS:
        raise Refusal(422, "PROVIDER-UNKNOWN", f"Providers are {', '.join(PROVIDERS)}.")
    if body.provider == "openai_compatible" and not body.base_url:
        raise Refusal(422, "BASE-URL-REQUIRED", "An OpenAI-compatible connection needs its base URL.")
    c = ModelConnection(org_id=user.org_id, name=body.name.strip(), provider=body.provider, model=body.model, base_url=body.base_url, api_key=body.api_key or "",
                        usd_per_1k_input=body.usd_per_1k_input, usd_per_1k_output=body.usd_per_1k_output)
    db.add(c)
    record(db, user.org_id, "connection.added", f"Model connection added: {c.name} ({c.provider})", **person(user))
    db.commit()
    return conn_out(c)


@router.put("/connections/{cid}")
def update_connection(cid: uuid.UUID, body: ConnectionIn, user: User = Depends(require("lead")), db: Session = Depends(get_db)):
    c = db.get(ModelConnection, cid)
    if not c or c.org_id != user.org_id:
        raise Refusal(404, "CONNECTION-NOT-FOUND", "There is no such connection here.")
    c.name, c.provider, c.model, c.base_url = body.name.strip(), body.provider, body.model, body.base_url
    c.usd_per_1k_input, c.usd_per_1k_output = body.usd_per_1k_input, body.usd_per_1k_output
    if body.api_key:          # blank keeps the key held; it is never echoed
        c.api_key = body.api_key
    record(db, user.org_id, "connection.changed", f"Model connection changed: {c.name}", **person(user))
    db.commit()
    return conn_out(c)


@router.get("/agents")
def agents(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"agents": [agent_out(db, a) for a in db.scalars(select(Agent).where(Agent.org_id == user.org_id).order_by(Agent.name))]}


@router.post("/agents")
def add_agent(body: AgentIn, user: User = Depends(require("lead")), db: Session = Depends(get_db)):
    if body.kind not in ("prompt", "external"):
        raise Refusal(422, "AGENT-KIND", "An agent is 'prompt' (run by the platform) or 'external' (an outside agent handed jobs).")
    slug = (body.slug or re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-"))[:100]
    if db.scalar(select(Agent).where(Agent.org_id == user.org_id, Agent.slug == slug)):
        raise Refusal(409, "AGENT-EXISTS", f"An agent with the slug '{slug}' already exists.")
    a = Agent(org_id=user.org_id, name=body.name.strip(), slug=slug, kind=body.kind, description=body.description, instructions=body.instructions,
              connection_id=uuid.UUID(body.connection_id) if body.connection_id else None, scopes=body.scopes,
              budget_usd_per_run=body.budget_usd_per_run, budget_usd_per_day=body.budget_usd_per_day,
              supervisor_id=uuid.UUID(body.supervisor_id) if body.supervisor_id else user.id)
    db.add(a)
    db.flush()
    record(db, user.org_id, "agent.registered", f"Agent registered: {a.name} ({a.kind})", data={"scopes": a.scopes, "budget_usd_per_run": a.budget_usd_per_run}, **person(user))
    db.commit()
    return agent_out(db, a, full=True)


@router.get("/agents/{aid}")
def agent(aid: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return agent_out(db, _get(db, user, aid), full=True)


@router.put("/agents/{aid}")
def update_agent(aid: uuid.UUID, body: AgentIn, user: User = Depends(require("lead")), db: Session = Depends(get_db)):
    a = _get(db, user, aid)
    before = {"scopes": a.scopes, "budget_usd_per_run": a.budget_usd_per_run, "budget_usd_per_day": a.budget_usd_per_day, "status": a.status}
    a.name, a.description, a.instructions, a.scopes = body.name.strip(), body.description, body.instructions, body.scopes
    a.connection_id = uuid.UUID(body.connection_id) if body.connection_id else None
    a.budget_usd_per_run, a.budget_usd_per_day = body.budget_usd_per_run, body.budget_usd_per_day
    a.supervisor_id = uuid.UUID(body.supervisor_id) if body.supervisor_id else a.supervisor_id
    if body.status in ("active", "paused"):
        a.status = body.status
    after = {"scopes": a.scopes, "budget_usd_per_run": a.budget_usd_per_run, "budget_usd_per_day": a.budget_usd_per_day, "status": a.status}
    record(db, user.org_id, "agent.changed", f"Agent changed: {a.name}", data={"before": before, "after": after}, **person(user))
    db.commit()
    return agent_out(db, a, full=True)


@router.put("/agents/{aid}/autonomy")
def set_autonomy(aid: uuid.UUID, body: AutonomyIn, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    """Earned autonomy is granted by a person, on a track record, and both are written to the record. Taking it back needs no record at all."""
    a = _get(db, user, aid)
    if body.level not in ("propose", "auto"):
        raise Refusal(422, "LEVEL-UNKNOWN", "A level is 'propose' (a person decides) or 'auto' (the gate passes on the agent's record).")
    rec = task_record(db, a.id, body.task)
    if body.level == "auto":
        if not rec or not rec["eligible"]:
            need = rec["needs"] if rec else scorecard(db, a)["streak_required"]
            raise Refusal(409, "AUTONOMY-NOT-EARNED", f"{a.name} has not earned this on {body.task}: {need} more approval(s) in a row with no edits are needed.",
                          streak=rec["streak"] if rec else 0, required=scorecard(db, a)["streak_required"])
    pol = db.scalar(select(AutonomyPolicy).where(AutonomyPolicy.agent_id == a.id, AutonomyPolicy.task == body.task))
    basis = {k: rec[k] for k in ("decided", "approved_unchanged", "approved_edited", "sent_back", "rejected", "streak", "first_pass_rate")} if rec else {}
    if not pol:
        pol = AutonomyPolicy(org_id=user.org_id, agent_id=a.id, task=body.task)
        db.add(pol)
    pol.level, pol.basis, pol.set_by = body.level, basis, user.id
    record(db, user.org_id, "autonomy.granted" if body.level == "auto" else "autonomy.withdrawn",
           f"{a.name} on {body.task}: {'may pass its gate without a person' if body.level == 'auto' else 'a person decides again'}", data={"basis": basis}, **person(user))
    db.commit()
    return agent_out(db, a, full=True)
