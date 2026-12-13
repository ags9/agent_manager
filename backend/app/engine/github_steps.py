"""The steps that act on GitHub, and the GitHub way of handing a job to an outside coding agent.

Nothing here is simulated. A step names a repository; the workspace's GitHub connection that lists that repository
is used, and a repository no connection lists cannot be reached. Steps that wait on GitHub (a pull request to appear,
checks to finish, a workflow to end) keep their place in the step itself and are looked at again by the worker.
"""
import json
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import settings
from app.connectors.github import REPO, GitHub, GitHubError, client, connector_for
from app.engine.outcomes import StepFailed, Waiting
from app.engine.record import record
from app.engine.render import render
from app.models import Agent, Run, Step

GOOD = ("success", "neutral", "skipped")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "change"


def github_for(db: Session, run: Run, repo: str) -> GitHub:
    if not REPO.match(repo or ""):
        raise StepFailed("REPO-INVALID", f"'{repo}' is not a repository. Write it as owner/name.")
    c = connector_for(db, run.workspace_id, repo)
    if not c:
        raise StepFailed("REPO-NOT-CONNECTED", f"No GitHub connection in this workspace lists {repo}. A lead adds it under Workspace settings.")
    return client(c)


def call(fn, *args):
    """A GitHub call inside a step: a refusal from GitHub fails the step, in GitHub's own words."""
    try:
        return fn(*args)
    except GitHubError as e:
        raise StepFailed("GITHUB-UNREACHABLE" if e.status == 0 else f"GITHUB-{e.status}", e.message if e.status == 0 else f"GitHub refused ({e.status}): {e.message}")


def _number(cfg: dict, ctx: dict) -> int:
    raw = render(str(cfg.get("number") or ""), ctx).strip().lstrip("#")
    if not raw.isdigit():
        raise StepFailed("PR-NUMBER-MISSING", f"This step needs a pull request number and got '{raw or 'nothing'}'. It usually comes from the coding step: {{{{steps.code.pull_request.number}}}}.")
    return int(raw)


def _minutes(cfg: dict, default: float) -> float:
    try:
        return max(1.0, float(cfg.get("timeout_minutes") or default))
    except (TypeError, ValueError):
        return default


def begin(db: Session, run: Run, step: Step, kind: str, state: dict, minutes: float) -> tuple[dict, str]:
    """Start waiting on GitHub. Looks once at once — an answer that is already there is taken without a wait."""
    step.output = {"poll": state | {"kind": kind, "deadline": (_now() + timedelta(minutes=minutes)).isoformat(), "started": _now().isoformat()}}
    step.wait_event = f"poll:{kind}"
    db.flush()
    done = look(db, run, step)
    if done:
        return done
    raise Waiting(step.wait_event)


def look(db: Session, run: Run, step: Step) -> tuple[dict, str] | None:
    """One look at what a waiting step is waiting for: its result, or None to keep waiting. Raises StepFailed to give up."""
    state = dict((step.output or {}).get("poll") or {})
    gh = github_for(db, run, state["repo"])
    try:
        done = LOOKS[state["kind"]](db, run, step, gh, state)
    except GitHubError as e:
        if e.status in (401, 404, 422):
            raise StepFailed(f"GITHUB-{e.status}", f"GitHub refused ({e.status}): {e.message}")
        done, state["last_error"] = None, f"{e.status}: {e.message}"      # unreachable, rate limited or 5xx: look again later
    if done:
        return done
    if _now() > datetime.fromisoformat(state["deadline"]):
        raise StepFailed("GITHUB-TIMEOUT", TIMEOUTS[state["kind"]](state))
    state["next_at"] = (_now() + timedelta(seconds=settings.poll_seconds)).isoformat()
    step.output = {"poll": state}
    return None


# ── the coding agent, reached through GitHub ────────────────────────────────

def adapter_settings(agent: Agent) -> dict:
    """An outside agent's adapter is written on the agent as `key: value` lines; the first names the adapter."""
    out: dict[str, str] = {}
    for line in (agent.instructions or "").splitlines():
        m = re.match(r"^\s*([a-z_]+)\s*:\s*(\S.*?)\s*$", line)
        if m and m.group(1) not in out:
            out[m.group(1)] = m.group(2)
    return out


def may_touch(agent: Agent, repo: str) -> bool:
    owner = repo.split("/")[0].lower()
    return any(s.lower() in (f"repo:{repo.lower()}", f"repo:{owner}/*") for s in agent.scopes or [])


def hand_off(db: Session, run: Run, step: Step, agent: Agent, repo: str, instruction: str, previous: dict | None) -> tuple[dict, str]:
    """Hand the job to a coding agent that runs as an Actions workflow in the repository: dispatch it with the task and
    a branch name, wait for the workflow to end, and take the pull request it opened (or updated) on that branch."""
    conf = adapter_settings(agent)
    if not conf.get("workflow"):
        raise StepFailed("ADAPTER-CONFIG", f"{agent.name} uses the GitHub adapter but names no workflow. Add a line such as 'workflow: coding-agent.yml' to its adapter.")
    if not REPO.match(repo or ""):
        raise StepFailed("REPO-INVALID", f"'{repo}' is not a repository. Write it as owner/name.")
    if not may_touch(agent, repo):
        raise StepFailed("SCOPE-DENIED", f"{agent.name} may not touch {repo}: its scope does not list 'repo:{repo}'. A lead adds it under Agents. Nothing was sent.")
    gh = github_for(db, run, repo)
    info = call(gh.repo, repo)
    title = str((run.inputs or {}).get("ticket_title") or run.title or "change")
    branch = (previous or {}).get("branch") or f"agent-manager/{_slug(title)}-{str(run.id)[:8]}"
    ref = conf.get("ref") or info.get("default_branch") or "main"
    known = [r["id"] for r in call(gh.workflow_runs, repo, conf["workflow"])]
    call(gh.dispatch, repo, conf["workflow"], ref, {"task": instruction[:60000], "branch": branch, "title": title[:200], "run": str(run.id), "attempt": step.attempt})
    record(db, run.workspace_id, "system.action", f"Started {conf['workflow']} in {repo} for {agent.name} (branch {branch})", run_id=run.id, step_id=step.id,
           data={"repository": repo, "workflow": conf["workflow"], "ref": ref, "branch": branch})
    state = {"repo": repo, "branch": branch, "workflow": conf["workflow"], "known_runs": known, "agent": agent.name, "task": step.task,
             "previous_sha": ((previous or {}).get("pull_request") or {}).get("head_sha")}
    return begin(db, run, step, "github.pr", state, _minutes(conf, 60))


def _look_pr(db: Session, run: Run, step: Step, gh: GitHub, st: dict) -> tuple[dict, str] | None:
    job = next((r for r in gh.workflow_runs(st["repo"], st["workflow"]) if r["id"] not in st["known_runs"]), None)
    if not job or job.get("status") != "completed":
        return None
    if job.get("conclusion") != "success":
        raise StepFailed("AGENT-WORKFLOW-FAILED", f"{st['agent']}'s workflow ended as '{job.get('conclusion')}' without delivering: {job.get('html_url')}")
    pr = gh.open_pull(st["repo"], st["branch"])
    if not pr or pr["head"]["sha"] == st.get("previous_sha"):
        raise StepFailed("AGENT-NO-CHANGE", f"{st['agent']}'s workflow finished but {'did not change the pull request' if pr else 'opened no pull request'} on {st['branch']}: {job.get('html_url')}")
    files = gh.pull_files(st["repo"], pr["number"])
    listed = [{"path": f["filename"], "additions": f.get("additions", 0), "deletions": f.get("deletions", 0), "status": f.get("status")} for f in files]
    diff = "\n".join(f"diff --git a/{f['filename']} b/{f['filename']}\n{f.get('patch') or '(binary or too large to show)'}" for f in files)
    plus, minus = sum(f["additions"] for f in listed), sum(f["deletions"] for f in listed)
    out = {"simulated": False, "agent": st["agent"], "task": st["task"], "repository": st["repo"], "branch": st["branch"],
           "pull_request": {"number": pr["number"], "title": pr["title"], "url": pr["html_url"], "head_sha": pr["head"]["sha"]},
           "files": listed, "diff": diff[:30000] + ("\n… (truncated)" if len(diff) > 30000 else ""), "summary": (pr.get("body") or pr["title"] or "")[:2000],
           "workflow_run": job.get("html_url"), "text": f"Pull request #{pr['number']}: {pr['title']} — {len(listed)} file{'s' if len(listed) != 1 else ''}, +{plus} −{minus}."}
    record(db, run.workspace_id, "agent.completed", f"{st['agent']} delivered pull request #{pr['number']} in {st['repo']}", actor_kind="agent", actor=st["agent"], run_id=run.id, step_id=step.id,
           data={"task": st["task"], "branch": st["branch"], "url": pr["html_url"], "files": listed})
    return out, "out"


# ── checks ──────────────────────────────────────────────────────────────────

def run_checks(db: Session, run: Run, step: Step, cfg: dict, ctx: dict) -> tuple[dict, str]:
    repo, number = render(cfg.get("repository"), ctx).strip(), _number(cfg, ctx)
    gh = github_for(db, run, repo)
    pr = call(gh.pull, repo, number)
    step.input = {"repository": repo, "pull_request": number, "sha": pr["head"]["sha"]}
    return begin(db, run, step, "github.checks", {"repo": repo, "number": number, "sha": pr["head"]["sha"], "url": pr.get("html_url"), "when_none": cfg.get("when_none") or "fail"}, _minutes(cfg, 30))


def _look_checks(db: Session, run: Run, step: Step, gh: GitHub, st: dict) -> tuple[dict, str] | None:
    checks = gh.checks(st["repo"], st["sha"])
    if not checks:
        if _now() < datetime.fromisoformat(st["started"]) + timedelta(minutes=3) and settings.poll_seconds > 0:
            return None                                    # CI may not have registered yet
        ok, text = st["when_none"] == "pass", f"No checks were reported on pull request #{st['number']}."
    elif not all(c["done"] for c in checks):
        return None
    else:
        bad = [c for c in checks if c["conclusion"] not in GOOD]
        ok = not bad
        text = f"All {len(checks)} checks passed on pull request #{st['number']}." if ok else f"{len(bad)} of {len(checks)} checks failed on pull request #{st['number']}: " + ", ".join(f"{c['name']} ({c['conclusion']})" for c in bad) + "."
    out = {"action": "github.checks", "repository": st["repo"], "number": st["number"], "sha": st["sha"], "url": st.get("url"), "result": "passed" if ok else "failed", "checks": checks,
           "tests": {"passed": sum(1 for c in checks if c["conclusion"] in GOOD), "failed": sum(1 for c in checks if c["conclusion"] not in GOOD)}, "text": text}
    record(db, run.workspace_id, "system.action", text, run_id=run.id, step_id=step.id, data={"repository": st["repo"], "sha": st["sha"], "result": out["result"]})
    return out, "ok" if ok else "failed"


# ── comment, merge ──────────────────────────────────────────────────────────

def run_comment(db: Session, run: Run, step: Step, cfg: dict, ctx: dict) -> tuple[dict, str]:
    repo, number, body = render(cfg.get("repository"), ctx).strip(), _number(cfg, ctx), render(cfg.get("body"), ctx).strip()
    if not body:
        raise StepFailed("COMMENT-EMPTY", "There was nothing to post: the comment rendered empty.")
    step.input = {"repository": repo, "number": number, "body": body}
    made = call(github_for(db, run, repo).comment, repo, number, body[:60000])
    text = f"Commented on #{number} in {repo}."
    record(db, run.workspace_id, "system.action", text, run_id=run.id, step_id=step.id, data={"repository": repo, "number": number, "url": made.get("html_url")})
    return {"action": "github.comment", "repository": repo, "number": number, "result": "commented", "url": made.get("html_url"), "text": text}, "ok"


def run_merge(db: Session, run: Run, step: Step, cfg: dict, ctx: dict) -> tuple[dict, str]:
    repo, number, method = render(cfg.get("repository"), ctx).strip(), _number(cfg, ctx), cfg.get("method") or "squash"
    step.input = {"repository": repo, "number": number, "method": method}
    gh = github_for(db, run, repo)
    try:
        made = gh.merge(repo, number, method)
    except GitHubError as e:
        # 405: not mergeable (branch rules, failing required checks, conflicts) · 409: the head moved
        raise StepFailed("MERGE-REFUSED" if e.status in (405, 409, 422) else f"GITHUB-{e.status}", f"GitHub did not merge #{number}: {e.message}")
    text = f"Merged pull request #{number} into {repo} ({method})."
    record(db, run.workspace_id, "system.action", text, run_id=run.id, step_id=step.id, data={"repository": repo, "number": number, "sha": made.get("sha")})
    return {"action": "github.merge", "repository": repo, "number": number, "result": "merged", "sha": made.get("sha"), "text": text}, "ok"


# ── a workflow run on request ───────────────────────────────────────────────

def run_dispatch(db: Session, run: Run, step: Step, cfg: dict, ctx: dict) -> tuple[dict, str]:
    repo, workflow = render(cfg.get("repository"), ctx).strip(), render(cfg.get("workflow"), ctx).strip()
    raw = render(cfg.get("inputs"), ctx).strip()
    try:
        inputs = json.loads(raw) if raw else {}
        if not isinstance(inputs, dict):
            raise ValueError
    except ValueError:
        raise StepFailed("INPUTS-NOT-JSON", "The workflow's inputs must be a JSON object, e.g. {\"environment\": \"test\"}.")
    gh = github_for(db, run, repo)
    ref = render(cfg.get("ref"), ctx).strip() or call(gh.repo, repo).get("default_branch") or "main"
    step.input = {"repository": repo, "workflow": workflow, "ref": ref, "inputs": inputs}
    known = [r["id"] for r in call(gh.workflow_runs, repo, workflow)]
    call(gh.dispatch, repo, workflow, ref, inputs)
    record(db, run.workspace_id, "system.action", f"Started {workflow} in {repo} on {ref}", run_id=run.id, step_id=step.id, data=step.input)
    return begin(db, run, step, "github.workflow", {"repo": repo, "workflow": workflow, "known_runs": known}, _minutes(cfg, 30))


def _look_workflow(db: Session, run: Run, step: Step, gh: GitHub, st: dict) -> tuple[dict, str] | None:
    job = next((r for r in gh.workflow_runs(st["repo"], st["workflow"]) if r["id"] not in st["known_runs"]), None)
    if not job or job.get("status") != "completed":
        return None
    ok = job.get("conclusion") == "success"
    text = f"{st['workflow']} {'succeeded' if ok else 'ended as ' + str(job.get('conclusion'))} in {st['repo']}."
    record(db, run.workspace_id, "system.action", text, run_id=run.id, step_id=step.id, data={"repository": st["repo"], "url": job.get("html_url")})
    return {"action": "github.dispatch", "repository": st["repo"], "workflow": st["workflow"], "result": "succeeded" if ok else "failed", "url": job.get("html_url"), "text": text}, "ok" if ok else "failed"


LOOKS = {"github.pr": _look_pr, "github.checks": _look_checks, "github.workflow": _look_workflow}
TIMEOUTS = {
    "github.pr": lambda s: f"{s['agent']}'s workflow ({s['workflow']}) had not finished in the time allowed.",
    "github.checks": lambda s: f"The checks on pull request #{s['number']} had not finished in the time allowed.",
    "github.workflow": lambda s: f"{s['workflow']} had not finished in the time allowed.",
}
