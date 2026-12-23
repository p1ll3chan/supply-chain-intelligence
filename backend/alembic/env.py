"""Alembic environment: runs migrations against the app's configured database.

The URL comes from DATABASE_URL (app settings), or from an existing connection passed in
config.attributes["connection"] (used by tests and by app.database.migrate).
"""
from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import get_settings
from app.database.session import Base
import app.models  # noqa: F401  registers every model on Base.metadata

config = context.config
target_metadata = Base.metadata


def _system_mode(connection) -> None:
    """Migrations see every organization's rows under row-level security (this transaction only)."""
    if connection.dialect.name == "postgresql":
        connection.exec_driver_sql("SELECT set_config('app.system', 'on', true)")


def _configure(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        # SQLite cannot ALTER most constraints; batch mode rebuilds the table instead.
        render_as_batch=connection.dialect.name == "sqlite",
        compare_type=True,
    )


def run_migrations_offline() -> None:
    context.configure(
        url=get_settings().DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _configure(connection)
        with context.begin_transaction():
            _system_mode(connection)
            context.run_migrations()
        return
    engine = engine_from_config(
        {"sqlalchemy.url": get_settings().DATABASE_URL}, prefix="sqlalchemy.", poolclass=pool.NullPool
    )
    with engine.connect() as connection:
        _configure(connection)
        with context.begin_transaction():
            _system_mode(connection)
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
