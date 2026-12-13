"""Secrets at rest. A token or key a workspace hands over is sealed before it is stored and opened only at the moment
it is sent to its own service. The sealing key is derived from AGENT_MANAGER_SECRET_KEY: change that key and stored
secrets can no longer be opened — they are entered again. Values stored before sealing existed are read as they are."""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

_PREFIX = "sealed:"


def _box() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("vault:" + settings.secret_key).encode()).digest()))


def seal(value: str | None) -> str:
    return _PREFIX + _box().encrypt(value.encode()).decode() if value else ""


def unseal(stored: str | None) -> str:
    if not stored:
        return ""
    if not stored.startswith(_PREFIX):
        return stored
    try:
        return _box().decrypt(stored[len(_PREFIX):].encode()).decode()
    except InvalidToken:
        return ""        # sealed under another key: as good as missing, and reported as missing
