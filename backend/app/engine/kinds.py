"""The step kinds a workflow may use. This registry is the single source: the designer draws its palette and
its panels from it, the validator checks a definition against it, and the executor dispatches on it."""

# field types: text · textarea · number · select · toggle · agent · node · nodes · inputs
_REPO = {"key": "repository", "label": "Repository", "type": "text", "required": True, "help": "owner/name. It must be listed on one of this workspace's GitHub connections."}
_NUMBER = {"key": "number", "label": "Pull request number", "type": "text", "required": True, "help": "Usually from the coding step: {{steps.code.pull_request.number}}"}
KINDS: dict[str, dict] = {
    "trigger.manual": {
        "label": "Start", "category": "trigger", "entry": True, "handles": ["out"],
        "description": "A person starts the run and supplies its inputs.",
        "fields": [{"key": "inputs", "label": "Inputs asked at start", "type": "inputs", "help": "Each input is available to later steps as {{inputs.name}}."}],
    },
    "trigger.webhook": {
        "label": "Start on an alert", "category": "trigger", "entry": True, "handles": ["out"],
        "description": "Another system starts the run by posting JSON to this workflow's address — a monitoring alert, for instance. A person can still start it by hand to try it.",
        "fields": [{"key": "inputs", "label": "Fields read from what is posted", "type": "inputs", "help": "Each is available as {{inputs.name}}; everything posted is also available as {{inputs.payload}}."},
                   {"key": "dedupe", "label": "Count as the same alert while in progress", "type": "text",
                    "help": "e.g. {{inputs.service}}: {{inputs.summary}}. A repeat that arrives while a run with the same value is in progress is counted on that run instead of starting another."}],
    },
    "trigger.schedule": {
        "label": "Start on a schedule", "category": "trigger", "entry": True, "handles": ["out"],
        "description": "The platform starts the run itself, again and again. A run is skipped while the previous one is still in progress.",
        "fields": [{"key": "every_minutes", "label": "Every (minutes)", "type": "number", "required": True, "default": 15}],
    },
    "agent.task": {
        "label": "Agent task", "category": "agent", "handles": ["out", "failed"],
        "description": "An agent the platform runs: its instructions, this prompt, its model. The output is text.",
        "fields": [
            {"key": "agent_id", "label": "Agent", "type": "agent", "agent_kind": "prompt", "required": True},
            {"key": "task", "label": "Task name", "type": "text", "required": True, "help": "A short stable name, e.g. write_spec. The agent's track record is kept per task."},
            {"key": "prompt", "label": "Prompt", "type": "textarea", "required": True, "help": "Refer to earlier steps with {{inputs.name}} and {{steps.step_id.text}}."},
        ],
    },
    "agent.external": {
        "label": "Hand off to a coding agent", "category": "agent", "handles": ["out", "failed"],
        "description": "A job handed to an outside coding agent. The deliverable is a change set: a branch, a diff, a pull request. How the job travels is set on the agent: simulated, a callback, or GitHub.",
        "fields": [
            {"key": "agent_id", "label": "Agent", "type": "agent", "agent_kind": "external", "required": True},
            {"key": "task", "label": "Task name", "type": "text", "required": True},
            {"key": "repository", "label": "Repository", "type": "text", "required": True},
            {"key": "instruction", "label": "Instruction", "type": "textarea", "required": True},
        ],
    },
    "human.approval": {
        "label": "Approval", "category": "human", "handles": ["approved", "changes", "rejected"],
        "description": "A person decides, seeing what the agent saw and produced. Approve, send back with a note, or reject.",
        "fields": [
            {"key": "title", "label": "Title", "type": "text", "required": True},
            {"key": "question", "label": "What is being decided", "type": "textarea"},
            {"key": "subject", "label": "The work being judged", "type": "node", "required": True, "help": "The step whose output the approver accepts, edits or sends back."},
            {"key": "context", "label": "Also show", "type": "nodes", "help": "Other steps whose output helps the decision."},
            {"key": "if_wrong", "label": "If this is wrong", "type": "textarea", "help": "What happens downstream if the approver is mistaken. Shown on the approval."},
            {"key": "role", "label": "Who may decide", "type": "select", "options": ["approver", "lead", "admin"], "default": "approver"},
            {"key": "gate", "label": "Gate", "type": "select", "options": ["always", "by_track_record"], "default": "always",
             "help": "always: a person decides every time. by_track_record: passes without a person only where an admin has granted this agent autonomy on this task."},
            {"key": "four_eyes", "label": "Four eyes", "type": "toggle", "help": "The person who started the run may not decide this gate."},
            {"key": "due_hours", "label": "Due within (hours)", "type": "number", "help": "Past this, admins are told. The run keeps waiting."},
        ],
    },
    "system.action": {
        "label": "System action", "category": "system", "handles": ["ok", "failed"],
        "description": "Something done in a connected system. Until a connector is installed for the action, it is simulated and says so.",
        "fields": [
            {"key": "action", "label": "Action", "type": "select", "options": ["ci.run", "deploy", "ticket.comment", "runbook.run", "health.check"], "required": True},
            {"key": "target", "label": "Target", "type": "text", "help": "A pipeline, an environment, a ticket, a runbook or a service."},
            {"key": "detail", "label": "Detail", "type": "textarea"},
            {"key": "simulate_result", "label": "Simulated result", "type": "select", "options": ["pass", "fail"], "default": "pass", "help": "Only used while the action is simulated."},
        ],
    },
    "http.check": {
        "label": "Check an address", "category": "system", "handles": ["ok", "failed"],
        "description": "Calls a web address and judges the answer: its status, optionally a text it must contain, and how long it took. It also says whether the result changed since the previous run, so a workflow can speak only when something changes.",
        "fields": [{"key": "url", "label": "Address", "type": "text", "required": True, "help": "A health endpoint or any page, e.g. https://service.example.com/health"},
                   {"key": "expect_status", "label": "Expected status", "type": "number", "default": 200},
                   {"key": "contains", "label": "The answer must contain", "type": "text"},
                   {"key": "timeout_seconds", "label": "Give up after (seconds)", "type": "number", "default": 10}],
    },
    "workspace.digest": {
        "label": "Activity digest", "category": "system", "handles": ["out"],
        "description": "Collects what happened in this workspace over a period — runs, failures, decisions made and waiting, spend — as text for a later step, such as a handover report.",
        "fields": [{"key": "hours", "label": "Looking back (hours)", "type": "number", "default": 12}],
    },
    "github.checks": {
        "label": "Wait for checks", "category": "system", "handles": ["ok", "failed"],
        "description": "Waits for the checks GitHub reports on a pull request — Actions and any other CI that reports there — and goes on by their result.",
        "fields": [_REPO, _NUMBER,
                   {"key": "timeout_minutes", "label": "Give up after (minutes)", "type": "number", "default": 30},
                   {"key": "when_none", "label": "If no checks are reported", "type": "select", "options": ["fail", "pass"], "default": "fail", "help": "Decided three minutes after the step starts."}],
    },
    "github.comment": {
        "label": "Comment on pull request", "category": "system", "handles": ["ok", "failed"],
        "description": "Posts a comment on a pull request or an issue, for example an agent's review.",
        "fields": [_REPO, _NUMBER | {"label": "Pull request or issue number"}, {"key": "body", "label": "Comment", "type": "textarea", "required": True}],
    },
    "github.merge": {
        "label": "Merge pull request", "category": "system", "handles": ["ok", "failed"],
        "description": "Merges a pull request. GitHub's own branch rules still apply: if they refuse, the step fails and says why.",
        "fields": [_REPO, _NUMBER, {"key": "method", "label": "Method", "type": "select", "options": ["squash", "merge", "rebase"], "default": "squash"}],
    },
    "github.dispatch": {
        "label": "Run a GitHub workflow", "category": "system", "handles": ["ok", "failed"],
        "description": "Starts an Actions workflow that has a workflow_dispatch trigger — a deployment, for instance — and waits for its result.",
        "fields": [_REPO,
                   {"key": "workflow", "label": "Workflow file", "type": "text", "required": True, "help": "The file name under .github/workflows, e.g. deploy.yml"},
                   {"key": "ref", "label": "Branch or tag", "type": "text", "help": "Empty: the repository's default branch."},
                   {"key": "inputs", "label": "Inputs (JSON)", "type": "textarea", "help": "e.g. {\"environment\": \"test\"}"},
                   {"key": "timeout_minutes", "label": "Give up after (minutes)", "type": "number", "default": 30}],
    },
    "control.branch": {
        "label": "Branch", "category": "control", "handles": ["then", "else"],
        "description": "Continue one way or the other on a value from an earlier step.",
        "fields": [
            {"key": "value", "label": "Value", "type": "text", "required": True, "help": "e.g. {{steps.review.text}}"},
            {"key": "op", "label": "Test", "type": "select", "options": ["contains", "equals", "not_empty"], "default": "contains"},
            {"key": "against", "label": "Against", "type": "text"},
        ],
    },
    "control.wait": {
        "label": "Wait for event", "category": "control", "handles": ["out"],
        "description": "The run pauses until the named event is sent to it.",
        "fields": [{"key": "event", "label": "Event name", "type": "text", "required": True}],
    },
    "notify": {
        "label": "Notify", "category": "notify", "handles": ["out"],
        "description": "Tell people in the app. Outside channels arrive with their connectors.",
        "fields": [
            {"key": "to_role", "label": "To", "type": "select", "options": ["starter", "member", "approver", "lead", "admin"], "default": "starter"},
            {"key": "title", "label": "Title", "type": "text", "required": True},
            {"key": "message", "label": "Message", "type": "textarea"},
        ],
    },
}

CATEGORIES = [
    {"id": "trigger", "label": "Start"}, {"id": "agent", "label": "Agents"}, {"id": "human", "label": "People"},
    {"id": "system", "label": "Systems"}, {"id": "control", "label": "Control"}, {"id": "notify", "label": "Notify"},
]


def default_handle(kind: str) -> str:
    return KINDS[kind]["handles"][0]
