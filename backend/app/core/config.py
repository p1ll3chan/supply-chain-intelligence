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

    # RAG: Feature toggles
    RAG_WEB_SEARCH_ENABLED: bool = True

    class Config:
        env_file = ".env"
        case_sensitive = True


@lru_cache()
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
