"""A stand-in GitHub for development and tests. NOT GitHub: it keeps a few repositories in memory and answers the
handful of REST calls this platform makes, in GitHub's shapes.

    .venv/bin/uvicorn tools.mock_github:app --port 9100

Then add a GitHub connection in a workspace with API address http://localhost:9100, token `good-token`, and the
repository acme/incident-desk. A workflow whose file name contains "agent" plays the coding agent: dispatching it
opens (or updates) a pull request on the branch it was given. POST /_mock/behave changes what happens next:
  {"agent": "pr" | "fail" | "nochange", "checks": "success" | "failure" | "failure-once" | "none", "merge": "ok" | "refuse", "slow": 0..n}
`slow` is how many looks a workflow run or a check stays unfinished for.
"""
import hashlib
import itertools

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

TOKEN = "good-token"
app = FastAPI(title="Mock GitHub (development only)")
_ids = itertools.count(1000)


def _fresh() -> dict:
    return {"behave": {"agent": "pr", "checks": "success", "merge": "ok", "slow": 0}, "calls": [],
            "repos": {"acme/incident-desk": {"pulls": {}, "runs": [], "checks": {}, "comments": [], "next": 41},
                      "acme/read-only": {"pulls": {}, "runs": [], "checks": {}, "comments": [], "next": 1, "read_only": True}}}


S = _fresh()


def reset() -> dict:
    S.clear()
    S.update(_fresh())
    return S


def _no(status: int, message: str) -> JSONResponse:
    return JSONResponse({"message": message, "documentation_url": "https://docs.github.com/rest"}, status_code=status)


@app.middleware("http")
async def gate(request: Request, call_next):
    if not request.url.path.startswith("/_mock") and request.headers.get("authorization") != f"Bearer {TOKEN}":
        return _no(401, "Bad credentials")
    S["calls"].append(f"{request.method} {request.url.path}")
    return await call_next(request)


@app.post("/_mock/behave")
async def behave(request: Request):
    S["behave"].update(await request.json())
    return S["behave"]


@app.post("/_mock/reset")
def do_reset():
    return reset()["behave"]


@app.get("/_mock/state")
def state():
    return S


@app.get("/user")
def user():
    return {"login": "agent-manager-bot", "id": 1}


def _repo(owner: str, name: str):
    return S["repos"].get(f"{owner}/{name}")


@app.get("/repos/{owner}/{name}")
def repo(owner: str, name: str):
    r = _repo(owner, name)
    if not r:
        return _no(404, "Not Found")
    return {"full_name": f"{owner}/{name}", "default_branch": "main", "permissions": {"pull": True, "push": not r.get("read_only"), "admin": False}}


def _pull_out(owner: str, name: str, p: dict) -> dict:
    return {"number": p["number"], "title": p["title"], "body": p["body"], "state": p["state"], "html_url": f"https://github.example/{owner}/{name}/pull/{p['number']}",
            "head": {"ref": p["branch"], "sha": p["sha"]}, "base": {"ref": "main"}, "merged": p.get("merged", False)}


@app.get("/repos/{owner}/{name}/pulls")
def pulls(owner: str, name: str, head: str = "", state: str = "open"):
    r = _repo(owner, name)
    if not r:
        return _no(404, "Not Found")
    branch = head.split(":", 1)[1] if ":" in head else head
    return [_pull_out(owner, name, p) for p in r["pulls"].values() if p["state"] == state and (not branch or p["branch"] == branch)]


@app.get("/repos/{owner}/{name}/pulls/{number}")
def pull(owner: str, name: str, number: int):
    r = _repo(owner, name)
    if not r or number not in r["pulls"]:
        return _no(404, "Not Found")
    return _pull_out(owner, name, r["pulls"][number])


@app.get("/repos/{owner}/{name}/pulls/{number}/files")
def pull_files(owner: str, name: str, number: int):
    r = _repo(owner, name)
    if not r or number not in r["pulls"]:
        return _no(404, "Not Found")
    return r["pulls"][number]["files"]


@app.post("/repos/{owner}/{name}/issues/{number}/comments", status_code=201)
async def comment(owner: str, name: str, number: int, request: Request):
    r = _repo(owner, name)
    if not r or number not in r["pulls"]:
        return _no(404, "Not Found")
    body = (await request.json())["body"]
    r["comments"].append({"number": number, "body": body})
    return {"id": next(_ids), "body": body, "html_url": f"https://github.example/{owner}/{name}/pull/{number}#issuecomment-{len(r['comments'])}"}


@app.put("/repos/{owner}/{name}/pulls/{number}/merge")
async def merge(owner: str, name: str, number: int, request: Request):
    r = _repo(owner, name)
    if not r or number not in r["pulls"]:
        return _no(404, "Not Found")
    if S["behave"]["merge"] == "refuse":
        return _no(405, "Pull Request is not mergeable: 1 review requesting changes and 1 approving review required by reviewers with write access.")
    p = r["pulls"][number]
    p["state"], p["merged"], p["merge_method"] = "closed", True, (await request.json()).get("merge_method")
    return {"merged": True, "sha": hashlib.sha1(f"merge{number}".encode()).hexdigest(), "message": "Pull Request successfully merged"}


def _settle(item: dict) -> None:
    """Each look brings an unfinished thing one step closer to done."""
    if item["status"] != "completed":
        if item["slow"] <= 0:
            item["status"], item["conclusion"] = "completed", item["will"]
        else:
            item["slow"] -= 1


@app.get("/repos/{owner}/{name}/commits/{sha}/check-runs")
def check_runs(owner: str, name: str, sha: str):
    r = _repo(owner, name)
    if not r:
        return _no(404, "Not Found")
    runs = r["checks"].get(sha, [])
    for c in runs:
        _settle(c)
    return {"total_count": len(runs), "check_runs": [{"id": c["id"], "name": c["name"], "status": c["status"], "conclusion": c["conclusion"],
                                                       "html_url": f"https://github.example/{owner}/{name}/runs/{c['id']}"} for c in runs]}


@app.get("/repos/{owner}/{name}/commits/{sha}/status")
def combined_status(owner: str, name: str, sha: str):
    return {"state": "pending", "statuses": [], "sha": sha}


@app.get("/repos/{owner}/{name}/actions/workflows/{workflow}/runs")
def workflow_runs(owner: str, name: str, workflow: str):
    r = _repo(owner, name)
    if not r:
        return _no(404, "Not Found")
    mine = [x for x in r["runs"] if x["workflow"] == workflow]
    for x in mine:
        _settle(x)
    return {"total_count": len(mine), "workflow_runs": [{"id": x["id"], "status": x["status"], "conclusion": x["conclusion"], "event": "workflow_dispatch",
                                                          "html_url": f"https://github.example/{owner}/{name}/actions/runs/{x['id']}"} for x in reversed(mine)]}


@app.post("/repos/{owner}/{name}/actions/workflows/{workflow}/dispatches", status_code=204)
async def dispatch(owner: str, name: str, workflow: str, request: Request):
    r = _repo(owner, name)
    if not r:
        return _no(404, "Not Found")
    if r.get("read_only"):
        return _no(403, "Resource not accessible by personal access token")
    if workflow == "missing.yml":
        return _no(404, "Not Found")
    body, b = await request.json(), S["behave"]
    inputs = body.get("inputs") or {}
    job = {"id": next(_ids), "workflow": workflow, "ref": body.get("ref"), "inputs": inputs, "status": "in_progress", "conclusion": None, "slow": b["slow"],
           "will": "failure" if (b["agent"] == "fail" and "agent" in workflow) or inputs.get("fail") == "yes" else "success"}
    r["runs"].append(job)
    if "agent" in workflow and b["agent"] == "pr":
        branch = inputs["branch"]
        p = next((p for p in r["pulls"].values() if p["branch"] == branch and p["state"] == "open"), None)
        if not p:
            p = {"number": r["next"], "branch": branch, "state": "open", "title": inputs.get("title") or "Change", "commits": 0}
            r["pulls"][p["number"]] = p
            r["next"] += 1
        p["commits"] += 1
        p["sha"] = hashlib.sha1(f"{branch}{p['commits']}".encode()).hexdigest()
        p["body"] = f"Implements the task handed over by Agent Manager (attempt {inputs.get('attempt')}).\n\nTask:\n{inputs.get('task', '')[:400]}"
        p["files"] = [{"filename": "src/export/csv.py", "status": "added", "additions": 48 + p["commits"], "deletions": 0, "patch": "@@ -0,0 +1,3 @@\n+def export_csv(rows, columns):\n+    \"\"\"Write the filtered rows as CSV.\"\"\"\n+    return render(rows, columns)"},
                      {"filename": "tests/test_export_csv.py", "status": "added", "additions": 31, "deletions": 0, "patch": "@@ -0,0 +1,2 @@\n+def test_exports_visible_columns(): ...\n+def test_queues_large_exports(): ..."}]
        result = "failure" if b["checks"] == "failure-once" else b["checks"]
        if b["checks"] == "failure-once":
            b["checks"] = "success"
        if result != "none":
            r["checks"][p["sha"]] = [{"id": next(_ids), "name": n, "status": "in_progress", "conclusion": None, "slow": b["slow"], "will": "success" if n == "lint" else result} for n in ("lint", "unit-tests")]
    return JSONResponse(None, status_code=204)
