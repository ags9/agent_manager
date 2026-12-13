"""Settings. Every value has a local-development default; a deployment overrides them with AGENT_MANAGER_* environment variables."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AGENT_MANAGER_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg2://agent_manager:agent_manager@localhost:5432/agent_manager_dev"
    secret_key: str = "dev-only-change-me-in-every-deployment"
    token_minutes: int = 720
    # Sign-in. With an issuer set, the app accepts that issuer's tokens (Okta) and creates a person on first arrival.
    # Local email-and-password sign-in is for development; switch it off wherever an issuer is set.
    oidc_issuer: str = ""
    oidc_audience: str = ""
    oidc_client_id: str = ""
    oidc_scopes: str = "openid profile email"
    oidc_email_claim: str = "email"
    oidc_name_claim: str = "name"
    allow_local_signin: bool = True
    # How often a step that waits on an outside system (a pull request, checks, a workflow) looks again.
    poll_seconds: float = 15.0
    # The worker advances runs every few seconds; the API also advances a run inline when it is started or decided.
    worker_interval_seconds: float = 2.0
    # How many consecutive unchanged approvals make an agent eligible to work a task without a gate (a workspace may set its own).
    autonomy_streak: int = 10
    # No node may run more often than this within one run (loops must end).
    max_visits_per_node: int = 5
    version: str = "0.3.0"


settings = Settings()
