"""A stand-in identity provider for development and tests of the company sign-in. NOT for any real deployment:
it signs in anyone as whoever they type.

It speaks just enough OpenID Connect for the app: discovery, an authorize page (authorization code with PKCE),
the token exchange, the signing keys and userinfo. Run it, then start the API with

    AGENT_MANAGER_OIDC_ISSUER=http://localhost:9000 AGENT_MANAGER_OIDC_CLIENT_ID=agent-manager AGENT_MANAGER_OIDC_AUDIENCE=api://agent-manager

    .venv/bin/uvicorn tools.mock_issuer:app --port 9000
"""
import base64
import hashlib
import html
import json
import secrets
import time

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Form, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

ISSUER, AUDIENCE, KID = "http://localhost:9000", "api://agent-manager", "dev-key-1"
_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_codes: dict[str, dict] = {}

app = FastAPI(title="Mock issuer (development only)")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.get("/.well-known/openid-configuration")
def discovery():
    return {"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize", "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/keys", "userinfo_endpoint": f"{ISSUER}/userinfo"}


@app.get("/keys")
def keys():
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(_key.public_key()))
    return {"keys": [jwk | {"kid": KID, "use": "sig", "alg": "RS256"}]}


@app.get("/authorize", response_class=HTMLResponse)
def authorize(client_id: str, redirect_uri: str, state: str, code_challenge: str, scope: str = "openid"):
    f = lambda v: html.escape(v, quote=True)   # noqa: E731
    return f"""<!doctype html><title>Mock company sign-in</title>
<body style="font-family: system-ui; background: #13141e; color: #f8f8f2; display: grid; place-items: center; min-height: 100vh; margin: 0">
<form method="post" action="/authorize" style="width: 360px; padding: 28px; background: #252636; border: 1px solid #2c2e3e">
<p style="font: 700 11px monospace; letter-spacing: .08em; color: #e89b2d; margin: 0 0 6px">DEVELOPMENT ONLY</p>
<h1 style="font-size: 20px; margin: 0 0 18px">Mock company sign-in</h1>
<input type="hidden" name="redirect_uri" value="{f(redirect_uri)}"><input type="hidden" name="state" value="{f(state)}"><input type="hidden" name="code_challenge" value="{f(code_challenge)}">
<label>Email<br><input name="email" type="email" required style="width: 100%; height: 34px; margin: 4px 0 12px; box-sizing: border-box"></label>
<label>Name<br><input name="name" required style="width: 100%; height: 34px; margin: 4px 0 16px; box-sizing: border-box"></label>
<button style="height: 34px; padding: 0 16px; background: #e89b2d; border: 0; font-weight: 700; cursor: pointer">Sign in</button></form></body>"""


@app.post("/authorize")
def authorize_post(redirect_uri: str = Form(...), state: str = Form(...), code_challenge: str = Form(...), email: str = Form(...), name: str = Form(...)):
    code = secrets.token_urlsafe(24)
    _codes[code] = {"challenge": code_challenge, "email": email.strip().lower(), "name": name.strip(), "redirect_uri": redirect_uri}
    return RedirectResponse(f"{redirect_uri}?code={code}&state={state}", status_code=303)


@app.post("/token")
def token(code: str = Form(...), code_verifier: str = Form(...), redirect_uri: str = Form(...), client_id: str = Form(...)):
    held = _codes.pop(code, None)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest()).rstrip(b"=").decode()
    if not held or held["challenge"] != challenge or held["redirect_uri"] != redirect_uri:
        return JSONResponse({"error": "invalid_grant", "error_description": "The code is unknown, used, or does not match its verifier."}, status_code=400)
    now = int(time.time())
    # like Okta's access tokens: the subject is the sign-in name, and there is no display name — the app asks userinfo for it
    claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": held["email"], "cid": client_id, "iat": now, "exp": now + 8 * 3600, "scp": ["openid", "profile", "email"], "n": held["name"]}
    return {"token_type": "Bearer", "expires_in": 8 * 3600, "access_token": jwt.encode(claims, _key, algorithm="RS256", headers={"kid": KID})}


@app.get("/userinfo")
def userinfo(authorization: str = Header(...)):
    c = jwt.decode(authorization.split(" ", 1)[1], _key.public_key(), algorithms=["RS256"], audience=AUDIENCE)
    return {"sub": c["sub"], "email": c["sub"], "name": c["n"]}
