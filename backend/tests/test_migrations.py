"""
Alembic migrations: empty databases, legacy databases with data, downgrade, atomicity and the
production startup guard.

Runs on SQLite always. Set TEST_POSTGRES_URL (a database the tests may wipe, e.g.
postgresql://postgres:pw@127.0.0.1:55432/sci_test) to run the same tests on Postgres too.
"""
import os

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

import app.models  # noqa: F401
from app.database import migrate
from app.database.session import Base

PG_URL = os.environ.get("TEST_POSTGRES_URL", "")
BACKENDS = ["sqlite"] + (["postgres"] if PG_URL else [])


@pytest.fixture(params=BACKENDS)
def engine(request, tmp_path):
    if request.param == "sqlite":
        eng = create_engine(f"sqlite:///{tmp_path / 'migrate.db'}")
    else:
        eng = create_engine(PG_URL)
        with eng.begin() as conn:   # a clean schema for every test
            conn.execute(text("DROP SCHEMA public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
    yield eng
    eng.dispose()


def _run(engine, *args):
    """Run an alembic command (upgrade/downgrade/stamp) on this engine."""
    cfg = migrate.alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        getattr(command, args[0])(cfg, *args[1:])


def _make_legacy(engine):
    """A database as the app built it before migrations: baseline tables, no alembic_version."""
    _run(engine, "upgrade", migrate.BASELINE_REVISION)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE alembic_version"))
        conn.execute(text(
            "INSERT INTO components (component_name, component_category, quantity_required, unit, required_date) "
            "VALUES ('Cotton Fabric', 'Textiles', 5000, 'metres', '2027-01-08'), "
            "('Zip', 'Trims', 200, 'pieces', '2027-01-10')"))
        conn.execute(text("INSERT INTO suppliers (supplier_name, is_verified) VALUES ('Noyyal Cotton Mills', false)"))
        conn.execute(text("INSERT INTO supplier_components (component_id, supplier_id, confidence_score, verification_status) "
            "VALUES (1, 1, 0.9, 'pending')"))


def _schema_diff(engine):
    with engine.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _count(engine, sql):
    with engine.connect() as conn:
        return conn.execute(text(sql)).scalar()


def test_empty_database_upgrades_to_models_exactly(engine):
    assert migrate.upgrade_to_head(engine) == migrate.head_revision()
    assert _schema_diff(engine) == []
    assert _count(engine, "SELECT COUNT(*) FROM organizations") == 0   # no data, no organization


def test_legacy_data_is_kept_and_assigned_to_initial_organization(engine, monkeypatch):
    monkeypatch.setenv("INITIAL_ORGANIZATION_NAME", "Asha Garments Pvt Ltd")
    monkeypatch.setenv("INITIAL_ORGANIZATION_CURRENCY", "inr")
    _make_legacy(engine)
    assert migrate.is_legacy_database(engine)

    migrate.upgrade_to_head(engine)

    assert _count(engine, "SELECT COUNT(*) FROM components") == 2
    assert _count(engine, "SELECT COUNT(*) FROM suppliers") == 1
    with engine.connect() as conn:
        org = conn.execute(text("SELECT id, name, slug, default_currency FROM organizations")).one()
    assert (org.name, org.slug, org.default_currency) == ("Asha Garments Pvt Ltd", "asha-garments-pvt-ltd", "INR")
    for table in ("components", "suppliers", "supplier_components"):
        assert _count(engine, f"SELECT COUNT(*) FROM {table} WHERE organization_id IS NULL") == 0
        assert _count(engine, f"SELECT COUNT(*) FROM {table} WHERE organization_id = {org.id}") > 0
    assert _schema_diff(engine) == []


def test_initial_organization_name_has_a_default(engine, monkeypatch):
    monkeypatch.delenv("INITIAL_ORGANIZATION_NAME", raising=False)
    _make_legacy(engine)
    migrate.upgrade_to_head(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT name FROM organizations")).scalar() == "Default Organization"


def test_upgrade_is_idempotent(engine):
    _make_legacy(engine)
    migrate.upgrade_to_head(engine)
    migrate.upgrade_to_head(engine)   # second run is a no-op
    assert _count(engine, "SELECT COUNT(*) FROM organizations") == 1
    assert _count(engine, "SELECT COUNT(*) FROM components") == 2


def test_downgrade_removes_tenancy_but_keeps_business_rows(engine):
    _make_legacy(engine)
    migrate.upgrade_to_head(engine)
    _run(engine, "downgrade", migrate.BASELINE_REVISION)
    tables = set(inspect(engine).get_table_names())
    assert "organizations" not in tables and "users" not in tables
    assert "organization_id" not in {c["name"] for c in inspect(engine).get_columns("components")}
    assert _count(engine, "SELECT COUNT(*) FROM components") == 2


def test_failed_upgrade_leaves_database_unchanged(engine):
    """A conflicting table makes 0002 fail; nothing it did before the failure may remain."""
    _make_legacy(engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))   # 0002 will collide here
    with pytest.raises(Exception):
        migrate.upgrade_to_head(engine)
    insp = inspect(engine)
    assert "alembic_version" not in insp.get_table_names()
    assert "organizations" not in insp.get_table_names()
    assert "organization_id" not in {c["name"] for c in insp.get_columns("components")}
    assert _count(engine, "SELECT COUNT(*) FROM components") == 2


def test_production_refuses_to_start_on_an_old_schema(engine):
    _run(engine, "upgrade", migrate.BASELINE_REVISION)
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        migrate.require_head(engine)
    _run(engine, "upgrade", "head")
    migrate.require_head(engine)   # at head: no error


def test_every_business_table_is_tenant_owned():
    identity = {"organizations", "users", "user_sessions", "auth_tokens", "alembic_version",
                "worker_heartbeats"}   # platform tables: no tenant data
    missing = [t for t, tb in Base.metadata.tables.items()
               if t not in identity and "organization_id" not in tb.c]
    assert missing == [], f"tables without organization_id: {missing}"
