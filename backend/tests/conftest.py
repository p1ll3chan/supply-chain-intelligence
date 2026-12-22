"""
pytest configuration and shared fixtures for the test suite.
"""
import pytest
from fastapi.testclient import TestClient
from unittest.mock import MagicMock
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import os
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["ENVIRONMENT"] = "testing"
os.environ["APP_ENV"] = "testing"
os.environ["FLEETBASE_SYNC_SECONDS"] = "0"   # no background polling during tests
# Tests must never reach paid/external services, even if backend/.env holds real keys.
# Environment variables take precedence over the .env file in pydantic-settings.
for _key in ("OPENAI_API_KEY", "OPENROUTER_API_KEY", "TAVILY_API_KEY", "DATA_GOV_IN_API_KEY"):
    os.environ[_key] = ""

# Ensure new models are registered with Base.metadata for table creation
import app.models.supply_chain_event  # noqa: F401
import app.models.inventory  # noqa: F401

from app.main import app
from app.database.session import get_db, Base


# --- In-memory SQLite engine for unit tests ---
SQLITE_TEST_URL = "sqlite://"

test_engine = create_engine(
    SQLITE_TEST_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestingSessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=test_engine,
)


def override_get_db():
    """Override the DB dependency to use the in-memory test database."""
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    """Create all tables once per test session, then drop them."""
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture(autouse=True)
def _clean_db():
    """Clear all data before each test for isolation."""
    with test_engine.connect() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
        conn.commit()
    yield
    with test_engine.connect() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
        conn.commit()


@pytest.fixture()
def client() -> TestClient:
    """
    Provides a FastAPI TestClient with the DB dependency overridden
    to use the SQLite test database. No real PostgreSQL required.
    """
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()

@pytest.fixture()
def db():
    """Provides a database session for tests to inspect the database."""
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _reset_auth_state():
    """Rate-limit counters and the captured email outbox are process-wide; clear them per test."""
    from app.auth.ratelimit import limiter
    from app.services.notifications import email
    limiter.reset()
    email.outbox.clear()
    yield
    limiter.reset()
    email.outbox.clear()


@pytest.fixture()
def new_client(client):
    """Factory for extra clients (separate cookie jars), sharing the test database."""
    from fastapi.testclient import TestClient as _TC
    made = []

    def make():
        c = _TC(app)
        made.append(c)
        return c
    yield make
    for c in made:
        c.close()


@pytest.fixture()
def settings():
    from app.core.config import get_settings
    s = get_settings()
    saved = dict(vars(s))
    yield s
    for k, v in saved.items():
        setattr(s, k, v)
