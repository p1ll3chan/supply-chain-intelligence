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


# --- Test database ---------------------------------------------------------------------------
# Default: in-memory SQLite. Set TEST_DATABASE_URL to a disposable Postgres database (an admin
# URL; the tests wipe its public schema) to run the whole suite on Postgres instead: the schema
# is then built by the real migrations, including row-level security, and the app connects as an
# ordinary role, as in production, so the policies actually apply.
PG_ADMIN_URL = os.environ.get("TEST_DATABASE_URL", "")
SQLITE_TEST_URL = "sqlite://"


def _postgres_app_engine():
    import secrets
    from sqlalchemy import text as _text
    from sqlalchemy.engine import make_url
    from app.database import migrate
    admin = create_engine(PG_ADMIN_URL)
    with admin.begin() as conn:
        conn.execute(_text("DROP SCHEMA public CASCADE"))
        conn.execute(_text("CREATE SCHEMA public"))
    migrate.upgrade_to_head(admin)
    password = secrets.token_hex(16)
    with admin.begin() as conn:
        conn.execute(_text("DROP ROLE IF EXISTS sci_app_test"))
        conn.execute(_text(f"CREATE ROLE sci_app_test LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD '{password}'"))
        conn.execute(_text("GRANT USAGE ON SCHEMA public TO sci_app_test"))
        conn.execute(_text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO sci_app_test"))
        conn.execute(_text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO sci_app_test"))
    url = make_url(PG_ADMIN_URL).set(username="sci_app_test", password=password)
    return admin, create_engine(url, pool_size=5, max_overflow=20, pool_timeout=10, pool_pre_ping=True)


if PG_ADMIN_URL:
    admin_engine, test_engine = _postgres_app_engine()
else:
    admin_engine = None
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
    """Create all tables once per test session, then drop them (SQLite; Postgres uses migrations)."""
    if admin_engine is None:
        Base.metadata.create_all(bind=test_engine)
    yield
    if admin_engine is None:
        Base.metadata.drop_all(bind=test_engine)
    else:
        test_engine.dispose()
        admin_engine.dispose()


def _wipe():
    if admin_engine is not None:   # the table owner, so row-level security does not hide rows
        from sqlalchemy import text as _text
        names = ", ".join(t.name for t in Base.metadata.sorted_tables)
        with admin_engine.begin() as conn:
            # A session a test left open in a transaction would block TRUNCATE forever.
            conn.execute(_text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                               "WHERE usename = 'sci_app_test' AND state LIKE 'idle in transaction%'"))
            conn.execute(_text("SET LOCAL lock_timeout = '10s'"))
            conn.execute(_text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
        return
    with test_engine.connect() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
        conn.commit()


@pytest.fixture(autouse=True)
def _clean_db():
    """Clear all data before each test for isolation."""
    _wipe()
    yield
    _wipe()


@pytest.fixture()
def tenant():
    """A default organization with an OWNER who is signed in (session token for the client).

    Business endpoints now require a member of an organization; most tests act as this owner.
    """
    from datetime import timedelta
    from app.auth.tokens import hash_token, new_token, utcnow
    from app.models.tenancy import Organization, OrganizationMembership, Role, User, UserSession
    s = TestingSessionLocal()
    try:
        # Enterprise: the tests exercise every feature; plan limits have their own tests (test_billing.py)
        org = Organization(name="Test Manufacturing", slug="test-manufacturing", default_currency="USD",
                           timezone="UTC", settings={}, plan="enterprise")
        user = User(email="owner@tests.example", full_name="Test Owner", email_verified_at=utcnow())
        s.add_all([org, user])
        s.flush()
        s.add(OrganizationMembership(user_id=user.id, organization_id=org.id, role=Role.OWNER))
        token = new_token()
        s.add(UserSession(user_id=user.id, token_hash=hash_token(token), active_organization_id=org.id,
                          expires_at=utcnow() + timedelta(days=1)))
        s.commit()
        yield {"organization_id": org.id, "user_id": user.id, "token": token}
    finally:
        s.close()


@pytest.fixture()
def client(tenant) -> TestClient:
    """TestClient signed in as the default organization's owner (Bearer session, no CSRF needed)."""
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, headers={"Authorization": f"Bearer {tenant['token']}"}) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def anon_client(tenant) -> TestClient:
    """TestClient with no session: what a payment provider's webhook call looks like."""
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def db(tenant):
    """A database session scoped to the default organization, like a request's session."""
    from app.tenancy import set_tenant
    session = TestingSessionLocal()
    set_tenant(session, tenant["organization_id"])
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



@pytest.fixture()
def india(tenant):
    """Make the test organization Indian (country IN, Karnataka), for tests of the India regional
    module: GST/HSN, GSTIN/Udyam, MSMED Act wording."""
    from app.models.tenancy import Organization
    s = TestingSessionLocal()
    org = s.get(Organization, tenant["organization_id"])
    org.country, org.tax_jurisdiction = "IN", "IN-KA"
    s.commit()
    s.close()
    return tenant
