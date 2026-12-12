from pydantic import BaseModel, Field


class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=200)


class LoginIn(BaseModel):
    email: str
    password: str


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)


class WorkspacePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    policy: dict | None = None


class MemberIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    name: str = Field(default="", max_length=200)
    role: str = "member"


class MemberPatch(BaseModel):
    role: str


class ConnectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    provider: str
    model: str = ""
    base_url: str = ""
    api_key: str | None = None
    usd_per_1k_input: float = 0.0
    usd_per_1k_output: float = 0.0


class AgentIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str | None = None
    kind: str = "prompt"
    description: str = ""
    instructions: str = ""
    connection_id: str | None = None
    scopes: list[str] = []
    budget_usd_per_run: float = 1.0
    budget_usd_per_day: float = 20.0
    supervisor_id: str | None = None
    status: str | None = None


class WorkflowIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    template: str | None = None


class WorkflowPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    definition: dict | None = None
    expected_version: int | None = None


class RunIn(BaseModel):
    inputs: dict = {}
    title: str | None = None


class DecisionIn(BaseModel):
    decision: str            # approve | changes | reject
    note: str | None = None
    edited_text: str | None = None


class EventIn(BaseModel):
    name: str
    data: dict = {}


class AutonomyIn(BaseModel):
    task: str
    level: str               # propose | auto


class CallbackIn(BaseModel):
    status: str = "completed"          # completed | failed
    summary: str = ""
    branch: str | None = None
    pull_request: dict | None = None
    files: list[dict] = []
    diff: str = ""
    error: str | None = None
    cost_usd: float = 0.0
