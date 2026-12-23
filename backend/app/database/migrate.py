"""
Bring the database schema to the latest Alembic revision.

- development: upgrade automatically at startup. A database created before migrations
  existed (tables but no alembic_version) is stamped at the baseline 0001 first, then
  upgraded, so its data is kept.
- testing: unchanged; tests build their schema with create_all.
- any other APP_ENV (staging, production): never migrate at startup, because several API
  instances could race. Run `alembic upgrade head` as a deploy step; the API refuses to
  start if the schema is behind.
"""
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
BASELINE_REVISION = "0001"


def alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return cfg


def head_revision() -> str:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def is_legacy_database(engine: Engine) -> bool:
    """Tables created by create_all() before migrations existed, with no alembic_version."""
    tables = set(inspect(engine).get_table_names())
    return "alembic_version" not in tables and "components" in tables


def _atomic_engine(engine: Engine) -> Engine:
    """An engine whose transactions also cover DDL.

    Python's sqlite3 driver commits before every CREATE/ALTER by default, so a failed
    migration would leave a half-changed schema. Taking over BEGIN makes the whole upgrade
    one transaction that rolls back completely. Postgres DDL is transactional already.
    """
    if engine.dialect.name != "sqlite" or engine.url.database in (None, "", ":memory:"):
        return engine
    atomic = create_engine(engine.url)

    @event.listens_for(atomic, "connect")
    def _no_driver_transactions(dbapi_connection, _record):
        dbapi_connection.isolation_level = None

    @event.listens_for(atomic, "begin")
    def _begin(conn):
        conn.exec_driver_sql("BEGIN")

    return atomic


def _create_missing_indexes(conn, metadata) -> list[str]:
    """Indexes the old additive startup sync never created (it added columns only)."""
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    created = []
    for table in metadata.sorted_tables:
        if table.name not in tables:
            continue
        columns = {c["name"] for c in inspector.get_columns(table.name)}
        existing = {i["name"] for i in inspector.get_indexes(table.name)}
        for index in table.indexes:
            if index.name not in existing and all(c.name in columns for c in index.columns):
                index.create(conn)
                created.append(index.name)
    return created


def upgrade_to_head(engine: Engine) -> str:
    """Upgrade (stamping a legacy database at the baseline first), in one transaction.

    Returns the new revision.
    """
    from app.database.session import Base
    import app.models  # noqa: F401

    cfg = alembic_config()
    migration_engine = _atomic_engine(engine)
    try:
        with migration_engine.begin() as conn:
            cfg.attributes["connection"] = conn
            if is_legacy_database(migration_engine):
                logger.warning("database has no migration history; stamping baseline %s", BASELINE_REVISION)
                created = _create_missing_indexes(conn, Base.metadata)
                if created:
                    logger.warning("created indexes missing from the legacy schema: %s", ", ".join(created))
                command.stamp(cfg, BASELINE_REVISION)
            command.upgrade(cfg, "head")
    finally:
        if migration_engine is not engine:
            migration_engine.dispose()
    return current_revision(engine)


def require_head(engine: Engine) -> None:
    current, head = current_revision(engine), head_revision()
    if current != head:
        raise RuntimeError(
            f"Database schema is at {current or 'no revision'}, expected {head}. "
            "Run `alembic upgrade head` (see docs/DATABASE_MIGRATIONS.md) before starting the API."
        )
