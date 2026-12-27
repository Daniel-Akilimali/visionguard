from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "development-only-secret-do-not-deploy"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VG_", env_file=".env", extra="ignore")

    environment: str = "development"            # development | production
    database_url: str = "sqlite:///./visionguard.db"
    secret_key: str = DEV_SECRET
    allowed_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173",
                                  "http://localhost:8000", "http://127.0.0.1:8000"]
    allowed_hosts: list[str] = ["*"]
    allow_registration: bool = True
    access_token_minutes: int = Field(15, ge=1, le=60)
    refresh_token_days: int = Field(14, ge=1, le=90)
    device_token_minutes: int = Field(10, ge=1, le=60)
    pairing_code_minutes: int = Field(10, ge=1, le=60)
    device_offline_grace_s: int = Field(180, ge=5)   # then its running sessions are marked interrupted
    maintenance_interval_s: int = Field(30, ge=1)
    audit_retention_days: int = Field(365, ge=30)
    static_dir: str | None = None               # serve the built dashboard from this folder
    log_level: str = "INFO"
    # Hosts that run several copies of the API (docs/DEPLOYMENT.md, "Vercel"). Needs PostgreSQL.
    cluster: bool = False
    listen_database_url: str | None = None      # direct connection for LISTEN when database_url goes through a pooler
    socket_max_s: int = 0                       # close live connections before the host does; 0 = never
    client_ip_header: str | None = None         # only a header the host always overwrites
    cron_secret: str | None = None

    @property
    def production(self) -> bool:
        return self.environment == "production"

    @model_validator(mode="after")
    def _refuse_unsafe_production(self) -> "Settings":
        if self.cluster and self.database_url.startswith("sqlite"):
            raise ValueError("VG_CLUSTER needs PostgreSQL")
        if self.production:
            if self.secret_key == DEV_SECRET or len(self.secret_key) < 32:
                raise ValueError("VG_SECRET_KEY must be a random value of at least 32 characters in production")
            if any(o == "*" or o.startswith("http://") for o in self.allowed_origins):
                raise ValueError("VG_ALLOWED_ORIGINS must list https:// origins in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
