"""A workspace's policy, with the defaults filled in. Everything that asks "is this allowed here?" asks through this."""
from app.config import settings
from app.models import Workspace

KEYS = ("autonomy_allowed", "autonomy_streak", "four_eyes_always", "monthly_budget_usd")


def policy(ws: Workspace | None) -> dict:
    p = dict((ws.policy if ws else None) or {})
    return {
        "autonomy_allowed": bool(p.get("autonomy_allowed", True)),
        "autonomy_streak": int(p.get("autonomy_streak") or settings.autonomy_streak),
        "four_eyes_always": bool(p.get("four_eyes_always", False)),
        "monthly_budget_usd": float(p["monthly_budget_usd"]) if p.get("monthly_budget_usd") not in (None, "") else None,
    }
