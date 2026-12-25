"""Alembic environment configuration."""
from __future__ import annotations

from logging.config import fileConfig

from alembic import context

# Import the models so Alembic can detect them for autogenerate
from app.database import Base  # noqa: F401
import app.models  # noqa: F401 – registers all ORM classes

# Alembic Config object
config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        # Required for SQLite ALTER TABLE emulation
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    from app.database import engine
    connectable = config.attributes.get("engine", engine)
    with connectable.connect() as connection:
        # Batch mode rebuilds a table by dropping it. With foreign keys on, that
        # drop would cascade and delete the rows that point at it.
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
