# Agent Manager

An agent platform where agents do the work and people stay answerable for it. First slice: software delivery,
from a ticket to a tested change, with a person deciding at the specification and at the change.

## What makes it different

1. **Earned autonomy.** Every agent has a track record per task, built from the decisions people make on its work.
   A gate set to "by track record" passes without a person only after an unbroken run of approvals with no edits,
   and only once an admin grants it. Any admin can withdraw it at once.
2. **Approvals that carry evidence.** A decision page shows what the agent was asked, what it produced, what it may
   touch, what it has cost, its record on this task, and what happens if the approver is wrong. Written work can be
   edited before it is approved; the edit counts against the agent's record.
3. **A complete record.** Every run keeps each step's input and output, and an append-only line for everything a
   person, an agent or the platform did.
4. **Agent-neutral.** Agents the platform runs use any model connection (Anthropic, any OpenAI-compatible endpoint,
   or a no-key stub). Outside coding agents are handed jobs and report back to a callback address.
5. **Playbooks as templates.** A template is a workflow plus the agents it needs. "Ticket to tested change" ships.

## What is real and what is simulated in this build

Real: workspaces and memberships, token sign-in, the engine (runs, loops, waits, recovery), gates, roles, four-eyes,
budgets, the scorecard and autonomy, the record, model calls through a real connection, and everything that goes
through a GitHub connection (below).

Simulated, and labeled so wherever it appears: the first template's coding agent (`adapter: simulated`) and its
`system.action` steps (CI, deploy, ticket comment, runbook, health check), and all text from the stub model.

## GitHub

A workspace connects GitHub under Workspace settings: a token, and the repositories it may be used for
(github.com, or GitHub Enterprise Server by its API address). That list is the ceiling for the whole workspace and
decides which token a step uses. Tokens are sealed in the database and never returned.

- **Hand off to a coding agent** with `adapter: github` on the agent: the platform starts an Actions workflow in the
  repository (`workflow: coding-agent.yml`) with the task and a branch, waits for it to end, and takes the pull request
  on that branch as the change set. A job that comes back (failed checks, a send-back) goes to the same branch and
  pull request. The agent needs the repository in its own scope (`repo:owner/name`), or nothing is sent.
  `docs/github-coding-agent.yml` is an example of that workflow; the coding agent inside it is yours to choose.
- **Wait for checks**: the check runs and commit statuses GitHub reports on the pull request, from Actions or any CI.
- **Comment on pull request**, **Merge pull request** (GitHub's branch rules have the last word), and
  **Run a GitHub workflow** (a deployment, for instance) and wait for its result.

The template "Ticket to merged pull request (GitHub)" strings these together. Steps that wait on GitHub are looked at
again every `AGENT_MANAGER_POLL_SECONDS` (15); no inbound webhook is needed.

A token needs, on the listed repositories: read and write on Contents, Pull requests and Actions; read on Checks and
Commit statuses. `backend/tools/mock_github.py` is a stand-in GitHub for development and tests.

## Managed services

Three templates for an application support team, and the pieces they need:

- **Start on an alert.** A workflow has its own address; a monitoring tool posts JSON to it and a run starts, with no
  sign-in (the token in the address is the key). The same alert arriving again while its run is in progress is counted
  on that run instead of starting another.
- **Start on a schedule.** The platform starts the run itself every N minutes; a run still in progress postpones the next.
- **Check an address.** A real call to a health endpoint: status, optional text, time. It reports whether the result
  changed since the previous run, so a workflow speaks only when a service starts failing or recovers.
- **Activity digest.** What happened in the workspace over a period, as text for a handover.

"Alert to resolution" triages an alert (noise, a known issue, one for an engineer); a person confirms the triage until
the agent's record earns it the right to pass, and a fix is always approved by a person before it is run.
"Scheduled health check" watches an address. "Shift handover report" writes the handover from the workspace's activity.

Still simulated in these templates, and labeled so: running a runbook, the health check after a fix, and closing a
ticket — there is no connector yet for the client's runbook or ticket systems.

## Workspaces

The workspace is the top of the app. A workspace has a title and a description, and owns its workflows, agents (with their
track records and autonomy), runs, record, model connections, people, budget and rules. Nothing crosses between workspaces.

- Anyone signed in may create a workspace and becomes its **owner**. Roles are per workspace:
  member < approver < lead < admin < owner. Admins add people and grant autonomy; only an owner makes an owner, changes
  the rules, or archives. A workspace always keeps at least one owner.
- People are added by email. Someone who has never signed in is held by email and finds the workspace on first sign-in.
- Rules per workspace: whether agents may earn autonomy, how many clean approvals it takes, four eyes on every gate,
  and a monthly budget (at the cap, nothing more is sent to any agent there).
- One inbox shows the decisions waiting in every workspace a person belongs to.
- Archiving makes a workspace read-only; it can be restored. Nothing is deleted.

## Sign-in

The app does not own identity. Set the issuer and it accepts that issuer's tokens (Okta): signature against the
issuer's published keys, issuer, audience and expiry are checked, and a person is created on first arrival.

```
AGENT_MANAGER_OIDC_ISSUER=https://<your-okta-domain>/oauth2/<server>     # as the token's "iss" claim reads
AGENT_MANAGER_OIDC_AUDIENCE=<the audience of the access token>
AGENT_MANAGER_OIDC_CLIENT_ID=<the client id of the single-page app registered in Okta>
AGENT_MANAGER_ALLOW_LOCAL_SIGNIN=false
```

The browser uses the authorization-code flow with PKCE; register `<app address>/login/callback` as the redirect URI and
the app's address as a trusted origin. The email is read from the `email` claim, else an email-shaped `sub`, else the
issuer's userinfo endpoint (`AGENT_MANAGER_OIDC_EMAIL_CLAIM` / `_NAME_CLAIM` change the claim names).

With no issuer set, sign-in is a local email and password, for development. Leave local sign-in off wherever an issuer
is set: locally, anyone may claim an email that was added to a workspace but has not signed in yet.

To try the company sign-in without Okta, `backend/tools/mock_issuer.py` is a stand-in provider for development only
(it signs in anyone as whoever they type); its header says how to run it.

## Run it

Needs Python 3.12+, Node 22+, PostgreSQL 16+.

```bash
createuser agent_manager --pwprompt  # password: agent_manager (or set AGENT_MANAGER_DATABASE_URL)
createdb agent_manager_dev -O agent_manager
createdb agent_manager_test -O agent_manager

cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --port 8000

cd ../web
npm install
npx ng serve                          # http://localhost:4200, proxies /api to :8000
```

Create an account, create a workspace, then create the template workflow from the overview and start a run; it works
at once on the stub model.

Settings are environment variables prefixed `AGENT_MANAGER_`: `DATABASE_URL`, `SECRET_KEY` (set this outside
development; stored tokens and keys are sealed with it, so changing it means entering them again), the `OIDC_*` values above, `ALLOW_LOCAL_SIGNIN`, `AUTONOMY_STREAK` (the default a workspace starts
with, 10), `MAX_VISITS_PER_NODE` (default 5), `TOKEN_MINUTES`.

## Checks

```bash
cd backend && .venv/bin/python -m pytest tests -q     # 26 tests against agent_manager_test
cd web && npx ng lint && npx ng build
```

## Layout

- `backend/app/engine` — step kinds (the one registry the designer, validator and executor share), executor,
  validation, scorecard, templates, model providers.
- `backend/app/api` — sign-in, workspaces and their people, agents and connections, workflows, runs, approvals, record.
- `backend/app/security.py`, `oidc.py`, `policy.py` — who is asking and in which workspace; the issuer's tokens; a workspace's rules.
- `web/src/app` — Angular 20, standalone components, signals, no UI kit. The look is the Dusk palette (dark by default, amber accent, square corners, mono labels). `pages/designer.ts` is the canvas;
  `pages/approval.ts` is the decision page.

Model access: connections belong to a workspace. Where the company provides a model gateway, it is added as an
OpenAI-compatible connection; nothing else in a workflow or an agent changes.
