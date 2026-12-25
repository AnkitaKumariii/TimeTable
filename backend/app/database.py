from __future__ import annotations

import sqlite3

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import get_settings

settings = get_settings()


def _translate_libsql_error(exc: ValueError) -> Exception:
    """Map a libsql error onto the sqlite3 exception SQLAlchemy understands.

    The driver raises a bare ValueError for everything, so SQLAlchemy never
    turns constraint failures into IntegrityError unless we translate them.
    """
    message = str(exc)
    lowered = message.lower()
    if any(s in lowered for s in ("constraint", "double-booked")):
        return sqlite3.IntegrityError(message)
    return sqlite3.OperationalError(message)


class LibsqlCursor:
    """Cursor proxy that raises sqlite3 exceptions."""

    def __init__(self, cursor):
        self._cursor = cursor

    def __getattr__(self, name):
        return getattr(self._cursor, name)

    def _call(self, method, *args):
        try:
            return method(*args)
        except ValueError as exc:
            raise _translate_libsql_error(exc) from exc

    def execute(self, *args):
        self._call(self._cursor.execute, *args)
        return self

    def executemany(self, *args):
        self._call(self._cursor.executemany, *args)
        return self

    def fetchone(self):
        return self._call(self._cursor.fetchone)

    def fetchmany(self, *args):
        return self._call(self._cursor.fetchmany, *args)

    def fetchall(self):
        return self._call(self._cursor.fetchall)


class LibsqlConnection:
    """Connection proxy that makes libsql look like sqlite3 to SQLAlchemy."""

    def __init__(self, connection):
        self._connection = connection

    def __getattr__(self, name):
        return getattr(self._connection, name)

    @property
    def isolation_level(self):
        return self._connection.isolation_level

    @isolation_level.setter
    def isolation_level(self, value):
        if value != self._connection.isolation_level:
            raise ValueError(f"unsupported isolation_level for libsql: {value}")

    def cursor(self):
        return LibsqlCursor(self._connection.cursor())

    def commit(self):
        try:
            self._connection.commit()
        except ValueError as exc:
            raise _translate_libsql_error(exc) from exc

    def create_function(self, *args, **kwargs):
        pass  # Prevent SQLAlchemy SQLite dialect from crashing


def _build_engine():
    """Create the SQLAlchemy engine.

    - For local dev (sqlite:///) → standard SQLite engine.
    - For production (libsql://) → use libsql-experimental as a DBAPI
      driver while keeping the SQLite dialect so Alembic/SQLAlchemy work
      without a custom dialect package.

    NullPool is used for Turso so every request gets a brand-new
    libsql connection. The pooler in libsql-experimental is not stable
    enough to be reused across requests — stale connections cause a Rust
    panic (Option::unwrap() on None) when SQLAlchemy tries to reuse them.
    """
    url = settings.database_url

    if settings.is_turso:
        try:
            import libsql_experimental as libsql  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "libsql-experimental is not installed. "
                "Run: pip install libsql-experimental"
            ) from exc

        auth_token = settings.turso_auth_token

        def _creator():
            return LibsqlConnection(libsql.connect(database=url, auth_token=auth_token))

        engine = create_engine(
            "sqlite://",          # use SQLite dialect
            creator=_creator,
            poolclass=NullPool,   # no connection reuse — avoids Rust panic on stale conns
            connect_args={"check_same_thread": False},
        )
    else:
        engine = create_engine(
            url,
            connect_args={"check_same_thread": False},
        )

    return engine


engine = _build_engine()


@event.listens_for(engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, connection_record):  # noqa: ARG001
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        if not settings.is_turso:
            cursor.execute("PRAGMA busy_timeout=5000")
    finally:
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def lock_for_write(db: Session) -> None:
    """Take SQLite's single write lock before reading anything we validate against.

    SQLite ignores SELECT ... FOR UPDATE. Any UPDATE statement takes the write
    lock, even one that matches no rows, so two requests can no longer both pass
    a check and then both save. The lock is released on commit or rollback.
    """
    db.execute(text("UPDATE settings SET value = value WHERE 1 = 0"))


class Base(DeclarativeBase):
    pass
