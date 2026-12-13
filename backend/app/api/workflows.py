import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import RunIn, WorkflowIn, WorkflowPatch
from app.db import get_db
from app.engine import templates
from app.engine.executor import entry_of, hook_token, start_run
from app.engine.kinds import CATEGORIES, KINDS
from app.engine.record import person, record
from app.engine.validate import validate
from app.errors import Refusal
from app.models import Run, User, Workflow
from app.security import Member, at_least, current_member, require

router = APIRouter(prefix="/api", tags=["workflows"])


def wf_out(w: Workflow, full: bool = True, runs: int | None = None, user: Member | None = None) -> dict:
    entry = entry_of(w.definition or {})
    out = {"trigger": entry["kind"].split(".")[1] if entry else None, "every_minutes": ((entry or {}).get("config") or {}).get("every_minutes") if entry and entry["kind"] == "trigger.schedule" else None,
           # the address another system posts to; shown to those who may change the workflow
           "hook": f"/api/hooks/workflows/{w.id}?token={hook_token(w.id)}" if entry and entry["kind"] == "trigger.webhook" and user and at_least(user, "lead") else None} | {"id": str(w.id), "name": w.name, "description": w.description, "status": w.status, "version": w.version, "issues": w.issues or [],
           "steps": len((w.definition or {}).get("nodes", [])), "template_key": w.template_key, "updated_at": w.updated_at.isoformat()}
    if runs is not None:
        out["runs"] = runs
    if full:
        out["definition"] = w.definition or {"nodes": [], "edges": []}
    return out


def _get(db: Session, user: Member, wid: uuid.UUID) -> Workflow:
    w = db.get(Workflow, wid)
    if not w or w.workspace_id != user.workspace_id:
        raise Refusal(404, "WORKFLOW-NOT-FOUND", "There is no such workflow here.")
    return w


@router.get("/registry")
def registry(user: Member = Depends(current_member)):
    return {"categories": CATEGORIES, "kinds": KINDS, "templates": [{"key": k, **v} for k, v in templates.TEMPLATES.items()]}


@router.get("/workflows")
def workflows(user: Member = Depends(current_member), db: Session = Depends(get_db)):
    counts = dict(db.execute(select(Run.workflow_id, func.count()).where(Run.workspace_id == user.workspace_id).group_by(Run.workflow_id)).all())
    return {"workflows": [wf_out(w, full=False, runs=counts.get(w.id, 0)) for w in db.scalars(select(Workflow).where(Workflow.workspace_id == user.workspace_id).order_by(Workflow.updated_at.desc()))]}


@router.post("/workflows")
def create(body: WorkflowIn, user: Member = Depends(require("lead")), db: Session = Depends(get_db)):
    definition = {"nodes": [], "edges": []}
    if body.template:
        if body.template not in templates.TEMPLATES:
            raise Refusal(404, "TEMPLATE-NOT-FOUND", "There is no such template.")
        definition = templates.build(db, user.workspace_id, body.template)
    w = Workflow(workspace_id=user.workspace_id, name=body.name.strip(), description=body.description or (templates.TEMPLATES[body.template]["description"] if body.template else ""),
                 definition=definition, template_key=body.template, created_by=user.id)
    w.issues = validate(db, user.workspace_id, definition)
    w.status = "draft" if w.issues else "ready"
    db.add(w)
    db.flush()
    record(db, user.workspace_id, "workflow.created", f"Workflow created: {w.name}" + (f" from the template '{body.template}'" if body.template else ""), **person(user))
    db.commit()
    return wf_out(w, user=user)


@router.get("/workflows/{wid}")
def get(wid: uuid.UUID, user: Member = Depends(current_member), db: Session = Depends(get_db)):
    return wf_out(_get(db, user, wid), user=user)


@router.put("/workflows/{wid}")
def update(wid: uuid.UUID, body: WorkflowPatch, user: Member = Depends(require("lead")), db: Session = Depends(get_db)):
    w = _get(db, user, wid)
    if body.expected_version is not None and body.expected_version != w.version:
        raise Refusal(409, "WORKFLOW-CHANGED", f"Someone saved version {w.version} while you were editing version {body.expected_version}. Reload to see it.")
    if body.name is not None:
        w.name = body.name.strip()
    if body.description is not None:
        w.description = body.description
    if body.definition is not None:
        w.definition = {"nodes": body.definition.get("nodes", []), "edges": body.definition.get("edges", [])}
        w.version += 1
        w.issues = validate(db, user.workspace_id, w.definition)
        w.status = "draft" if w.issues else "ready"
        record(db, user.workspace_id, "workflow.saved", f"Workflow saved: {w.name} (version {w.version}, {w.status})", data={"issues": len(w.issues)}, **person(user))
    db.commit()
    return wf_out(w, user=user)


@router.delete("/workflows/{wid}", status_code=204)
def delete(wid: uuid.UUID, user: Member = Depends(require("lead")), db: Session = Depends(get_db)):
    w = _get(db, user, wid)
    if db.scalar(select(func.count()).select_from(Run).where(Run.workflow_id == w.id, Run.status.in_(["running", "waiting"]))):
        raise Refusal(409, "WORKFLOW-IN-USE", "Runs of this workflow are still in progress. Cancel them first.")
    record(db, user.workspace_id, "workflow.deleted", f"Workflow deleted: {w.name}", **person(user))
    db.delete(w)
    db.commit()


@router.post("/workflows/{wid}/runs")
def run(wid: uuid.UUID, body: RunIn, user: Member = Depends(current_member), db: Session = Depends(get_db)):
    w = _get(db, user, wid)
    if w.status != "ready":
        raise Refusal(409, "WORKFLOW-NOT-READY", "This workflow is a draft. Its issues say what is still to pick.", issues=w.issues)
    entry = next((n for n in w.definition["nodes"] if KINDS[n["kind"]].get("entry")), None)
    missing = [i.get("label") or i["name"] for i in ((entry or {}).get("config") or {}).get("inputs") or [] if i.get("required") and not str(body.inputs.get(i["name"], "")).strip()]
    if missing:
        raise Refusal(422, "INPUTS-MISSING", f"To start, give: {', '.join(missing)}.", missing=missing)
    from app.api.runs import run_out
    return run_out(db, start_run(db, w, body.inputs, user, body.title))
