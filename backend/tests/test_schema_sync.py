"""
Tests for the additive startup schema sync (app/database/schema_sync.py).
"""
import logging

from sqlalchemy import Boolean, Column, Integer, MetaData, String, Table, create_engine, inspect, text

from app.database.schema_sync import add_missing_columns


def _old_db():
    """An engine whose `parts` table predates three newer columns, with one row."""
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE parts (id INTEGER PRIMARY KEY, name VARCHAR)"))
        conn.execute(text("INSERT INTO parts (id, name) VALUES (1, 'R-10K')"))
    return engine


def _new_metadata():
    md = MetaData()
    Table(
        "parts", md,
        Column("id", Integer, primary_key=True),
        Column("name", String),
        Column("city", String, nullable=True),
        Column("is_verified", Boolean, nullable=False, default=False),
        Column("required_code", String, nullable=False),  # no default: must be skipped
    )
    Table("brand_new", md, Column("id", Integer, primary_key=True))  # left to create_all
    return md


def test_adds_nullable_and_defaulted_columns_and_keeps_rows():
    engine = _old_db()
    applied = add_missing_columns(engine, _new_metadata())

    cols = {c["name"] for c in inspect(engine).get_columns("parts")}
    assert {"city", "is_verified"} <= cols
    assert len(applied) == 2
    with engine.connect() as conn:
        row = conn.execute(text("SELECT name, city, is_verified FROM parts")).one()
    assert row == ("R-10K", None, 0)


def test_skips_not_null_without_default_and_warns(caplog):
    engine = _old_db()
    with caplog.at_level(logging.WARNING):
        add_missing_columns(engine, _new_metadata())

    cols = {c["name"] for c in inspect(engine).get_columns("parts")}
    assert "required_code" not in cols
    assert "skipped parts.required_code" in caplog.text


def test_is_idempotent_and_ignores_missing_tables():
    engine = _old_db()
    md = _new_metadata()
    add_missing_columns(engine, md)

    assert add_missing_columns(engine, md) == []
    assert "brand_new" not in inspect(engine).get_table_names()
