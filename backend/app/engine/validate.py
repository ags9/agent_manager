"""A definition is checked when it is saved. A workflow is `ready` only with no issues; the issues say, per step,
what a person still has to pick."""
import uuid

from sqlalchemy.orm import Session

from app.engine.kinds import KINDS
from app.models import Agent


def validate(db: Session, workspace_id: uuid.UUID, definition: dict) -> list[dict]:
    issues: list[dict] = []
    nodes = definition.get("nodes") or []
    edges = definition.get("edges") or []
    by_id = {n.get("id"): n for n in nodes}

    def add(node_id: str | None, message: str) -> None:
        issues.append({"node": node_id, "message": message})

    if not nodes:
        add(None, "The workflow has no steps yet.")
        return issues
    entries = [n for n in nodes if KINDS.get(n.get("kind"), {}).get("entry")]
    if len(entries) != 1:
        add(None, "A workflow needs exactly one Start step." if not entries else "A workflow may have only one Start step.")
    for n in nodes:
        spec = KINDS.get(n.get("kind"))
        if not spec:
            add(n.get("id"), f"'{n.get('kind')}' is not a step kind this platform has.")
            continue
        cfg = n.get("config") or {}
        for f in spec["fields"]:
            v = cfg.get(f["key"])
            if f.get("required") and (v is None or v == "" or v == []):
                add(n["id"], f"{n.get('label') or spec['label']}: pick {f['label'].lower()}.")
                continue
            if f["type"] == "agent" and v:
                try:
                    agent = db.get(Agent, uuid.UUID(str(v)))
                except ValueError:
                    agent = None
                if not agent or agent.workspace_id != workspace_id:
                    add(n["id"], f"{n.get('label') or spec['label']}: the agent no longer exists.")
                elif f.get("agent_kind") and agent.kind != f["agent_kind"]:
                    add(n["id"], f"{n.get('label') or spec['label']}: {agent.name} is a {agent.kind} agent; this step needs a {f['agent_kind']} agent.")
            if f["type"] == "node" and v and v not in by_id:
                add(n["id"], f"{n.get('label') or spec['label']}: '{v}' is not a step in this workflow.")
            if f["type"] == "nodes":
                for ref in v or []:
                    if ref not in by_id:
                        add(n["id"], f"{n.get('label') or spec['label']}: '{ref}' is not a step in this workflow.")
    for e in edges:
        s, t = by_id.get(e.get("source")), by_id.get(e.get("target"))
        if not s or not t:
            add(None, "A connection points at a step that is not there.")
            continue
        handles = KINDS.get(s.get("kind"), {}).get("handles", [])
        if e.get("source_handle") and e["source_handle"] not in handles:
            add(s["id"], f"{s.get('label') or s['id']}: there is no '{e['source_handle']}' way out of this step.")
        if KINDS.get(t.get("kind"), {}).get("entry"):
            add(t["id"], "Nothing may lead into the Start step.")
    if len(entries) == 1:
        seen, todo = set(), [entries[0]["id"]]
        while todo:
            cur = todo.pop()
            if cur in seen:
                continue
            seen.add(cur)
            todo += [e["target"] for e in edges if e.get("source") == cur]
        for n in nodes:
            if n.get("id") not in seen and KINDS.get(n.get("kind")):
                add(n["id"], f"{n.get('label') or n['id']}: nothing leads here.")
    return issues
