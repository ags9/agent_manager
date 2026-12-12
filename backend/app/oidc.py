"""Tokens from the client's identity provider (Okta). The app does not own sign-in: it verifies the token's signature
against the issuer's published keys, checks issuer, audience and expiry, and reads who the person is."""
import time

import httpx
import jwt

from app.config import settings

_cache: dict = {"at": 0.0, "discovery": None, "jwks": None}


def discovery() -> dict:
    if not _cache["discovery"] or time.time() - _cache["at"] > 3600:
        r = httpx.get(settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration", timeout=10)
        r.raise_for_status()
        _cache.update(discovery=r.json(), at=time.time(), jwks=None)
    return _cache["discovery"]


def _signing_key(token: str):
    if _cache["jwks"] is None:
        _cache["jwks"] = jwt.PyJWKClient(discovery()["jwks_uri"], cache_keys=True)
    return _cache["jwks"].get_signing_key_from_jwt(token).key


def verify(token: str) -> dict:
    """The token's claims, or an exception. Audience is checked when one is configured."""
    opts = {"require": ["exp", "iss"], "verify_aud": bool(settings.oidc_audience)}
    return jwt.decode(token, _signing_key(token), algorithms=["RS256", "ES256"], issuer=settings.oidc_issuer,
                      audience=settings.oidc_audience or None, options=opts, leeway=30)


def userinfo(token: str) -> dict:
    """Okta access tokens often carry no name; the issuer's userinfo endpoint does. Asked once, when a person first arrives."""
    try:
        r = httpx.get(discovery()["userinfo_endpoint"], headers={"Authorization": f"Bearer {token}"}, timeout=10)
        return r.json() if r.status_code == 200 else {}
    except Exception:
        return {}
