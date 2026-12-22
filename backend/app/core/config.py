"""
Core configuration for the Supply Chain Intelligence System.
Reads all settings from environment variables with sensible defaults.
"""
from pydantic_settings import BaseSettings
from functools import lru_cache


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

    class Config:
        env_file = ".env"
        case_sensitive = True


@lru_cache()
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
