"""Template references. {{inputs.name}} and {{steps.step_id.field}} resolve against the run; a reference that
resolves to nothing renders as empty text (a first pass through a loop has no reviewer note yet)."""
import json
import re

REF = re.compile(r"\{\{\s*([a-zA-Z0-9_.\-]+)\s*\}\}")


def lookup(path: str, context: dict):
    cur = context
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def render(template: str | None, context: dict) -> str:
    if not template:
        return ""

    def sub(m: re.Match) -> str:
        v = lookup(m.group(1), context)
        if v is None:
            return ""
        return v if isinstance(v, str) else json.dumps(v, indent=2, default=str)

    return REF.sub(sub, template)


def refs(template: str | None) -> list[str]:
    return REF.findall(template or "")
