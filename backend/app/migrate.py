"""Bring the database schema up to date with Alembic.

Alembic is the only thing that creates or changes tables. This runs on every
start, because free hosting plans often have no shell for running it by hand.
"""
from __future__ import annotations

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect

import app.models  # noqa: F401 - registers all tables
from app.database import Base, engine

logger = logging.getLogger("uvicorn.error")

BACKEND_DIR = Path(__file__).resolve().parent.parent

# Newest revision whose schema equals what Base.metadata.create_all() produced
# before Alembic became the only way to create tables.
CREATE_ALL_REVISION = "7b5d0a9f2c41"


def alembic_config(engine: Engine) -> Config:
    config = Config()
    config.attributes["engine"] = engine
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def _missing_parts(inspector, tables: set[str]) -> list[str]:
    missing = []
    for table in Base.metadata.sorted_tables:
        if table.name not in tables:
            missing.append(table.name)
            continue
        present = {column["name"] for column in inspector.get_columns(table.name)}
        missing += [f"{table.name}.{c.name}" for c in table.columns if c.name not in present]
    return missing


def init_db(engine: Engine = engine) -> None:
    config = alembic_config(engine)
    heads = set(ScriptDirectory.from_config(config).get_heads())
    with engine.connect() as connection:
        if set(MigrationContext.configure(connection).get_current_heads()) == heads:
            return  # already up to date: touch nothing
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        ours = tables & set(Base.metadata.tables)
        missing = _missing_parts(inspector, tables)

    if ours and "alembic_version" not in tables:
        # Tables were created by an older version of this app, without Alembic.
        if missing:
            raise RuntimeError(
                "This database was created by an older version without migration history "
                f"and lacks: {', '.join(missing)}. Nothing was changed. Back it up, then run "
                "'alembic stamp <revision>' with the revision that matches it."
            )
        logger.info("Adopting the existing database into Alembic.")
        command.stamp(config, CREATE_ALL_REVISION)

    command.upgrade(config, "head")
