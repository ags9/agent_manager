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

Real: the engine (runs, loops, waits, recovery), gates, roles, four-eyes, budgets, the scorecard and autonomy,
the record, model calls through a real connection, the callback door for outside agents.

Simulated, and labeled so wherever it appears: the coding agent's pull request (`adapter: simulated`), CI, deploy
and ticket comments (no connectors yet), and all text from the stub model.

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

The first person to open the app names the organization and becomes its admin. Create the template workflow from
the home page and start a run; it works at once on the stub model.

Settings are environment variables prefixed `AGENT_MANAGER_`: `DATABASE_URL`, `SECRET_KEY` (set this outside development),
`AUTONOMY_STREAK` (default 10), `MAX_VISITS_PER_NODE` (default 5), `TOKEN_MINUTES`.

## Checks

```bash
cd backend && .venv/bin/python -m pytest tests -q     # 9 tests against agent_manager_test
cd web && npx ng lint && npx ng build
```

## Layout

- `backend/app/engine` — step kinds (the one registry the designer, validator and executor share), executor,
  validation, scorecard, templates, model providers.
- `backend/app/api` — auth and people, agents and connections, workflows, runs, approvals, record.
- `web/src/app` — Angular 20, standalone components, signals, no UI kit. The look is the Dusk palette (dark by default, amber accent, square corners, mono labels). `pages/designer.ts` is the canvas;
  `pages/approval.ts` is the decision page.

One instance serves one organization. A second use (for example, managed services) is a second instance.
