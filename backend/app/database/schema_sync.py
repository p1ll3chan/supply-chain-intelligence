"""
Additive schema sync for databases created by an older version of the models.

`Base.metadata.create_all` creates missing tables but never adds columns to
tables that already exist, so a dev database made before a model gained a
column fails with "no such column". This adds those columns in place.

It only ever ADDs columns. It never drops, renames or retypes anything; those
changes need a real migration.
"""
import logging
from typing import List

from sqlalchemy import MetaData, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.schema import Column

logger = logging.getLogger(__name__)


def _default_sql(column: Column, engine: Engine) -> str | None:
    """SQL literal for the column's default, or None if it has no usable one."""
    if column.server_default is not None and hasattr(column.server_default, "arg"):
        arg = column.server_default.arg
        return arg.text if hasattr(arg, "text") else str(arg)
    default = column.default
    if default is None or not default.is_scalar:
        return None  # no default, or a Python callable like datetime.utcnow
    render = column.type.literal_processor(engine.dialect)
    return render(default.arg) if render else None


def add_missing_columns(engine: Engine, metadata: MetaData) -> List[str]:
    """Add columns that exist on the models but not in the database.

    Returns the ALTER statements that ran. Columns that are NOT NULL with no
    usable default are skipped with a warning, since existing rows would
    have no value for them.
    """
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    preparer = engine.dialect.identifier_preparer
    applied: List[str] = []

    with engine.begin() as conn:
        for table in metadata.sorted_tables:
            if table.name not in existing_tables:
                continue  # create_all handles whole tables
            have = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in have:
                    continue
                col_type = column.type.compile(dialect=engine.dialect)
                sql = (
                    f"ALTER TABLE {preparer.quote(table.name)} "
                    f"ADD COLUMN {preparer.quote(column.name)} {col_type}"
                )
                default = _default_sql(column, engine)
                if default is not None:
                    sql += f" DEFAULT {default}"
                if not column.nullable:
                    if default is None:
                        logger.warning(
                            "schema sync: skipped %s.%s (NOT NULL with no default); "
                            "add it with a migration",
                            table.name, column.name,
                        )
                        continue
                    sql += " NOT NULL"
                conn.execute(text(sql))
                applied.append(sql)
                logger.warning("schema sync: %s", sql)
    return applied
