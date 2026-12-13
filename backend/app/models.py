"""The platform's tables.

A workspace owns everything in it; people belong to workspaces through memberships. Agents are registered with a scope and a budget. A workflow is a graph of
steps; a run is one execution of a workflow version, carried step by step; an approval is a person's
decision with the evidence they saw; the record is the append-only trail of everything that happened.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

J = JSON().with_variant(JSONB(), "postgresql")


def now() -> datetime:
    return datetime.now(timezone.utc)


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def fk(target: str, **kw) -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target, ondelete="CASCADE"), index=True, **kw)


class Workspace(Base):
    """The top of the app: a team's or a project's own space. Everything below belongs to exactly one workspace."""
    __tablename__ = "workspaces"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    # {autonomy_allowed, autonomy_streak, four_eyes_always, monthly_budget_usd} — read through app.policy, which supplies the defaults
    policy: Mapped[dict] = mapped_column(J, default=dict)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class User(Base):
    """A person. Identity comes from the sign-in (an Okta token, or a local password in development); what a person
    may do is never stored here — it is their role in each workspace."""
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str | None] = mapped_column(String(300), nullable=True)   # null: signs in with a token, or was added and has not arrived yet
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Membership(Base):
    """A person's role in one workspace. owner: everything, and the workspace itself · admin: people, autonomy ·
    lead: designs workflows, registers agents · approver: decides gates · member: starts runs, reads."""
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    user_id: Mapped[uuid.UUID] = fk("users.id")
    role: Mapped[str] = mapped_column(String(20), default="member")
    added_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ModelConnection(Base):
    """Where an agent's model lives. The key is stored and never returned."""
    __tablename__ = "model_connections"
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    name: Mapped[str] = mapped_column(String(200))
    provider: Mapped[str] = mapped_column(String(40))      # stub | anthropic | openai_compatible
    model: Mapped[str] = mapped_column(String(200), default="")
    base_url: Mapped[str] = mapped_column(String(500), default="")
    api_key: Mapped[str] = mapped_column(Text, default="")
    usd_per_1k_input: Mapped[float] = mapped_column(Float, default=0.0)
    usd_per_1k_output: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Connector(Base):
    """A workspace's connection to an outside system (GitHub so far). The secret is sealed and never returned."""
    __tablename__ = "connectors"
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    kind: Mapped[str] = mapped_column(String(40), default="github")
    name: Mapped[str] = mapped_column(String(200))
    base_url: Mapped[str] = mapped_column(String(500), default="")
    secret: Mapped[str] = mapped_column(Text, default="")
    config: Mapped[dict] = mapped_column(J, default=dict)          # github: {repositories: ["owner/name", …]}
    last_check: Mapped[dict | None] = mapped_column(J, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class Agent(Base):
    __tablename__ = "agents"
    __table_args__ = (UniqueConstraint("workspace_id", "slug"),)
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(100))
    # prompt: instructions + a model connection, run by the platform · external: a job handed to an outside agent
    kind: Mapped[str] = mapped_column(String(20), default="prompt")
    description: Mapped[str] = mapped_column(Text, default="")
    instructions: Mapped[str] = mapped_column(Text, default="")
    connection_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("model_connections.id", ondelete="SET NULL"), nullable=True)
    # What the agent may touch, in words the gates and the record show: e.g. "repo:service-desk:feature/*", "tickets:read".
    scopes: Mapped[list] = mapped_column(J, default=list)
    budget_usd_per_run: Mapped[float] = mapped_column(Float, default=1.0)
    budget_usd_per_day: Mapped[float] = mapped_column(Float, default=20.0)
    supervisor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")   # active | paused
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Workflow(Base):
    __tablename__ = "workflows"
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    definition: Mapped[dict] = mapped_column(J, default=dict)   # {nodes: [...], edges: [...]}
    status: Mapped[str] = mapped_column(String(20), default="draft")   # draft | ready
    issues: Mapped[list] = mapped_column(J, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    template_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    workflow_name: Mapped[str] = mapped_column(String(200), default="")
    workflow_version: Mapped[int] = mapped_column(Integer, default=1)
    definition: Mapped[dict] = mapped_column(J, default=dict)   # the snapshot this run executes
    title: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)   # running | waiting | succeeded | failed | cancelled
    inputs: Mapped[dict] = mapped_column(J, default=dict)
    state: Mapped[dict] = mapped_column(J, default=dict)        # {steps: {node_id: {output, status}}, visits: {node_id: n}}
    frontier: Mapped[list] = mapped_column(J, default=list)     # node ids ready to run
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Step(Base):
    """One visit of one node in one run."""
    __tablename__ = "steps"
    id: Mapped[uuid.UUID] = pk()
    run_id: Mapped[uuid.UUID] = fk("runs.id")
    node_id: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(60))
    label: Mapped[str] = mapped_column(String(200), default="")
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="running")   # running | waiting | succeeded | failed
    input: Mapped[dict] = mapped_column(J, default=dict)
    output: Mapped[dict] = mapped_column(J, default=dict)
    handle: Mapped[str | None] = mapped_column(String(40), nullable=True)   # which way the run left this step
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    task: Mapped[str | None] = mapped_column(String(100), nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    wait_event: Mapped[str | None] = mapped_column(String(100), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Approval(Base):
    """A person's decision, with what they were shown."""
    __tablename__ = "approvals"
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    run_id: Mapped[uuid.UUID] = fk("runs.id")
    step_id: Mapped[uuid.UUID] = fk("steps.id")
    title: Mapped[str] = mapped_column(String(300))
    question: Mapped[str] = mapped_column(Text, default="")
    # {subject: {node_id, label, agent, task, output}, context: [{label, output}], scopes: [...], cost_usd, if_wrong}
    evidence: Mapped[dict] = mapped_column(J, default=dict)
    required_role: Mapped[str] = mapped_column(String(20), default="approver")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)   # pending | approved | rejected | changes | auto
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    subject_agent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    subject_task: Mapped[str | None] = mapped_column(String(100), nullable=True)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AutonomyPolicy(Base):
    """Earned autonomy: for one agent on one task, whether a gate may pass without a person. Set by a person, on the record."""
    __tablename__ = "autonomy_policies"
    __table_args__ = (UniqueConstraint("agent_id", "task"),)
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    agent_id: Mapped[uuid.UUID] = fk("agents.id")
    task: Mapped[str] = mapped_column(String(100))
    level: Mapped[str] = mapped_column(String(20), default="propose")   # propose | auto
    basis: Mapped[dict] = mapped_column(J, default=dict)                # the track record at the moment it was set
    set_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Event(Base):
    """The record. Append-only: nothing here is updated or deleted by the application."""
    __tablename__ = "events"
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("runs.id", ondelete="CASCADE"), nullable=True, index=True)
    step_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    actor_kind: Mapped[str] = mapped_column(String(20))     # person | agent | system
    actor: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(60), index=True)
    summary: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(J, default=dict)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    role: Mapped[str | None] = mapped_column(String(20), nullable=True)   # or everyone holding this role
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str | None] = mapped_column(String(300), nullable=True)
    read_by: Mapped[list] = mapped_column(J, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
