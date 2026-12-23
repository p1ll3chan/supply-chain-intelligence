"""
Core configuration for the Supply Chain Intelligence System.
Reads all settings from environment variables with sensible defaults.
"""
from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import Optional


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = "postgresql://scis_user:scis_password@db:5432/scis_db"
    
    # Application
    APP_ENV: str = "development"
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    
    # Internal variables for db connection pooling (not necessarily in .env, but part of config)
    DATABASE_POOL_SIZE: int = 5
    DATABASE_MAX_OVERFLOW: int = 10

    # RAG: Web Search (Tavily)
    TAVILY_API_KEY: str = ""

    # RAG: LLM & Embeddings (OpenAI)
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"

    # OpenRouter (one key, many models, OpenAI-compatible API). When the key is set it is used
    # for supplier reports, the agent and embeddings, each with the model suited to the job.
    OPENROUTER_API_KEY: str = ""
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    OPENROUTER_REPORT_MODEL: str = "anthropic/claude-haiku-5.5"       # fast, cheap, follows format
    OPENROUTER_AGENT_MODEL: str = "anthropic/claude-sonnet-5.5"       # reliable multi-step tool use
    OPENROUTER_EMBEDDING_MODEL: str = "openai/text-embedding-3-small"  # 1536-dim, cheap
    # Extra models organizations may pick in their AI preferences (comma-separated OpenRouter ids).
    # The two defaults above are always allowed. Keeps tenants from choosing arbitrarily costly models.
    AI_ALLOWED_MODELS: str = ""

    # Plans and billing (docs/SAAS_BILLING.md). Payment providers are optional: without them,
    # plans are changed by platform staff with scripts/set_plan.py.
    PLANS_FILE: str = ""                     # default: app/billing/plans.json
    BILLING_PROVIDER: str = ""               # stripe | razorpay | "" (none)
    STRIPE_SECRET_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    RAZORPAY_WEBHOOK_SECRET: str = ""

    # Report LLM: "auto" (OpenRouter if its key is set, else offline), "openrouter", "openai",
    # "anthropic" (Claude direct) or "mock" (always offline).
    LLM_PROVIDER: str = "auto"
    ANTHROPIC_MODEL: str = "claude-opus-5-5"

    # RAG: Feature toggles
    RAG_WEB_SEARCH_ENABLED: bool = True

    # Sourcing: Open Government Data (data.gov.in) — Udyam / MSME datasets
    DATA_GOV_IN_API_KEY: str = ""
    DATA_GOV_IN_UDYAM_RESOURCE_ID: str = ""

    # AI agent
    AGENT_MAX_STEPS: int = 8

    # Buyer company details printed on generated paperwork
    BUYER_COMPANY_NAME: str = "Buyer Company Pvt. Ltd."
    BUYER_JURISDICTION: str = "Bengaluru, Karnataka"

    # Fleetbase (open-source logistics platform) integration. Empty URL or key = off.
    FLEETBASE_API_URL: str = ""          # e.g. http://localhost:8100
    FLEETBASE_API_KEY: str = ""          # flb_live_/flb_test_ key from Developers > API Keys
    FLEETBASE_WEBHOOK_SECRET: str = ""   # signing secret of the Fleetbase webhook endpoint
    FLEETBASE_TIMEOUT_SECONDS: float = 15.0
    FLEETBASE_SYNC_SECONDS: int = 20     # poll active deliveries this often; 0 = off
    FLEETBASE_CONSOLE_URL: str = ""      # e.g. http://localhost:4200, for "open in Fleetbase" links

    # Authentication (docs/AUTHENTICATION.md)
    PUBLIC_APP_URL: str = "http://localhost:3000"   # base of links in emails (verify, reset, invite)
    SESSION_COOKIE_NAME: str = "sci_session"
    CSRF_COOKIE_NAME: str = "sci_csrf"
    COOKIE_SECURE: Optional[bool] = None             # None = Secure everywhere except development/testing
    SESSION_TTL_HOURS: int = 336                     # absolute lifetime (14 days)
    SESSION_IDLE_HOURS: int = 72                     # signed out after this long unused
    REQUIRE_EMAIL_VERIFICATION: bool = True
    PASSWORD_MIN_LENGTH: int = 12
    LOGIN_MAX_FAILURES: int = 5                      # per account, then locked
    LOGIN_LOCK_MINUTES: int = 15
    AUTH_RATE_LIMIT_PER_MINUTE: int = 20             # per client IP, on login/register/reset
    VERIFY_TOKEN_TTL_HOURS: int = 48
    RESET_TOKEN_TTL_MINUTES: int = 60
    INVITATION_TTL_DAYS: int = 7

    # Email (account emails; supplier messages are separate and never auto-sent)
    EMAIL_BACKEND: str = "log"                       # log | smtp
    EMAIL_FROM: str = "Supply Chain Intelligence <no-reply@localhost>"
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_STARTTLS: bool = True

    # Redis (optional): shared rate limits across API processes. Unset = in-process memory.
    REDIS_URL: str = ""

    # Background jobs (run by `python -m app.worker`)
    WORKER_POLL_SECONDS: float = 2.0
    JOB_MAX_ATTEMPTS: int = 5
    JOB_LEASE_SECONDS: int = 300          # a claimed job not finished by then is retried
    # Run the Fleetbase autosync inside the API process instead of the worker (single-process
    # setups only; with a worker running, leave this off so deliveries are not polled twice)
    RUN_SCHEDULER_IN_API: bool = False

    # File storage: local disk (development, single server) or any S3-compatible service
    STORAGE_BACKEND: str = "local"        # local | s3
    STORAGE_LOCAL_PATH: str = "./storage"
    S3_BUCKET: str = ""
    S3_ENDPOINT_URL: str = ""             # empty = AWS; set for R2, B2, SeaweedFS, MinIO...
    S3_REGION: str = "us-east-1"
    S3_ACCESS_KEY_ID: str = ""
    S3_SECRET_ACCESS_KEY: str = ""
    MAX_UPLOAD_MB: int = 20

    # Observability
    LOG_FORMAT: str = "text"              # text | json
    LOG_LEVEL: str = "INFO"
    METRICS_TOKEN: str = ""               # if set, /metrics needs `Authorization: Bearer <token>`

    # Browser origins allowed to call the API with credentials (comma-separated). Not needed
    # when the web app and the API share an origin, as in the production images.
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:5173"

    @property
    def cors_origins(self) -> list:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def cookie_secure(self) -> bool:
        if self.COOKIE_SECURE is not None:
            return self.COOKIE_SECURE
        return self.APP_ENV.lower() not in ("development", "testing")

    class Config:
        env_file = ".env"
        case_sensitive = True


@lru_cache()
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
