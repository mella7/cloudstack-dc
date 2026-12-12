"""Runtime configuration, read from the environment or a .env file.

get_settings() is cached, and the app lifespan clears the cache on startup.
An lru_cache survives a uvicorn reload, so without that every .env edit
appears to do nothing until the process is killed.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-only-secret-change-me-before-real-use"  # noqa: S105  refused outside dry run


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    # ---- mode ---------------------------------------------------------
    # DRY_RUN swaps Terraform and the CloudStack API for simulators behind
    # the same interfaces. Every route, the job queue and the UI run the
    # same code either way.
    dry_run: bool = True
    dry_run_delay: float = 0.25
    # Failure injection for the unhappy path: plan, apply or reconcile.
    dry_run_fail_at: str = ""

    # ---- portal -------------------------------------------------------
    secret_key: str = DEV_SECRET
    token_ttl_minutes: int = 480
    seed_demo_users: bool = True
    database_url: str = "sqlite:///./portal.db"
    workspace_root: str = "./workspaces"
    policy_file: str = "policies/default.yaml"
    cors_origins: str = "http://localhost:5173"
    metrics_token: str = ""

    # ---- worker -------------------------------------------------------
    worker_enabled: bool = True
    worker_concurrency: int = 2
    worker_poll_seconds: float = 0.5
    job_stale_seconds: int = 90
    reaper_interval_seconds: int = 60

    # ---- CloudStack ---------------------------------------------------
    # The admin key is used for exactly one thing: creating a CloudStack
    # account per portal user. Deploys run with that user's own key.
    cloudstack_api_url: str = "http://192.168.56.11:8080/client/api"
    cloudstack_api_key: str = ""
    cloudstack_secret_key: str = ""
    cloudstack_domain_id: str = ""
    # per_user: each portal user gets a CloudStack account and API key.
    # shared: everything runs with the key above (single-tenant setups).
    identity_mode: str = "per_user"

    # The cloud configured above appears in the portal under this name. More
    # clouds can be connected from the UI by an admin.
    primary_cloud_name: str = "Primary"
    zone: str = "zone1"
    template: str = "ubuntu-22.04-cloudinit"
    service_offering: str = "Small Instance"
    network_offering: str = "DefaultIsolatedNetworkOfferingWithSourceNatService"
    disk_offering: str = "Custom"

    terraform_bin: str = "terraform"
    provider_version: str = "0.6.0"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def assert_safe(self) -> None:
        """Refuse to run against a real cluster with development defaults."""
        if self.dry_run:
            return
        problems = []
        if self.secret_key == DEV_SECRET or len(self.secret_key) < 32:
            problems.append("SECRET_KEY must be set to at least 32 random characters")
        if self.seed_demo_users:
            problems.append("SEED_DEMO_USERS must be false outside dry run")
        if not (self.cloudstack_api_key and self.cloudstack_secret_key):
            problems.append("CLOUDSTACK_API_KEY and CLOUDSTACK_SECRET_KEY are required")
        if problems:
            raise RuntimeError("unsafe configuration: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
