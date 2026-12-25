"""Migrations must never lose classes or the teachers assigned to them."""
import pytest
from alembic import command
from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import NullPool

from app.database import Base, LibsqlConnection
from app.migrate import alembic_config, init_db


def _sqlite_engine(path):
    engine = create_engine(f"sqlite:///{path}")

    @event.listens_for(engine, "connect")
    def _foreign_keys(dbapi_connection, _):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    return engine


def _libsql_engine(path):
    libsql = pytest.importorskip("libsql_experimental")
    engine = create_engine(
        "sqlite://", creator=lambda: LibsqlConnection(libsql.connect(str(path))), poolclass=NullPool
    )

    @event.listens_for(engine, "connect")
    def _foreign_keys(dbapi_connection, _):
        dbapi_connection.cursor().execute("PRAGMA foreign_keys=ON")

    return engine


@pytest.fixture(params=[_sqlite_engine, _libsql_engine], ids=["sqlite", "libsql"])
def engine(request, tmp_path):
    return request.param(tmp_path / "test.db")


def _run(engine, *statements):
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))


def _rows(engine, statement):
    with engine.connect() as connection:
        return [tuple(row) for row in connection.execute(text(statement))]


def test_new_database_matches_the_models(engine):
    init_db(engine)
    command.check(alembic_config(engine))
    init_db(engine)  # starting again changes nothing


def test_upgrade_keeps_classes_and_teachers(engine):
    config = alembic_config(engine)
    command.upgrade(config, "9666190ae8a8")
    _run(
        engine,
        "INSERT INTO batches VALUES (1, 'B1', '#111111', 1), (2, 'B2', '#111111', 1)",
        "INSERT INTO faculty (id, name) VALUES (1, 'F1'), (2, 'F2')",
        "INSERT INTO subjects (id, batch_id, name, short_code, color) "
        "VALUES (1, 1, 'S', 'S', '#111111'), (2, 2, 'S', 'S', '#111111')",
        "INSERT INTO time_slots VALUES (1, 'P1', '09:00:00', '10:00:00', 1, 0)",
        "INSERT INTO timetable_entries (id, batch_id, subject_id, faculty_id, day, time_slot_id, version) "
        "VALUES (1, 1, 1, 1, 'Monday', 1, 1), (2, 2, 2, 2, 'Monday', 1, 1)",
    )

    init_db(engine)

    assert _rows(engine, "SELECT * FROM timetable_entry_faculty ORDER BY 1") == [(1, 1), (2, 2)]
    rooms = _rows(
        engine,
        "SELECT r.name FROM timetable_entries e JOIN rooms r ON r.id = e.room_id ORDER BY e.id",
    )
    assert rooms == [("Unassigned",), ("Unassigned (shared 2)",)]
    assert len(_rows(engine, "SELECT 1 FROM sqlite_master WHERE type = 'trigger'")) == 2


def test_links_survive_the_last_migration(engine):
    config = alembic_config(engine)
    command.upgrade(config, "202f335c8508")
    _run(
        engine,
        "INSERT INTO batches VALUES (1, 'B1', '#111111', 1)",
        "INSERT INTO faculty (id, name) VALUES (1, 'F1'), (2, 'F2')",
        "INSERT INTO subjects (id, batch_id, name, short_code, color) VALUES (1, 1, 'S', 'S', '#111111')",
        "INSERT INTO time_slots VALUES (1, 'P1', '09:00:00', '10:00:00', 1, 0)",
        "INSERT INTO timetable_entries (id, batch_id, subject_id, day, time_slot_id, version, room_id) "
        "VALUES (1, 1, 1, 'Monday', 1, 1, 1)",
        "INSERT INTO timetable_entry_faculty VALUES (1, 1), (1, 2)",
    )
    init_db(engine)
    assert _rows(engine, "SELECT * FROM timetable_entry_faculty ORDER BY 2") == [(1, 1), (1, 2)]


def test_database_made_without_alembic_is_adopted(engine):
    Base.metadata.create_all(engine)
    _run(engine, "INSERT INTO rooms (name) VALUES ('Lab 1')")
    init_db(engine)
    assert _rows(engine, "SELECT name FROM rooms") == [("Lab 1",)]
    assert _rows(engine, "SELECT version_num FROM alembic_version") == [("7b5d0a9f2c41",)]


def test_incomplete_unversioned_database_is_left_alone(engine):
    _run(engine, "CREATE TABLE batches (id INTEGER PRIMARY KEY, name TEXT)")
    with pytest.raises(RuntimeError, match="Nothing was changed"):
        init_db(engine)
    assert _rows(engine, "SELECT name FROM sqlite_master WHERE type = 'table'") == [("batches",)]


def test_downgrade_works_back_to_the_first_reset(tmp_path):
    engine = _sqlite_engine(tmp_path / "test.db")
    init_db(engine)
    command.downgrade(alembic_config(engine), "a442757cc914")


def test_libsql_reports_duplicates_as_integrity_errors(tmp_path):
    from sqlalchemy.exc import IntegrityError

    engine = _libsql_engine(tmp_path / "test.db")
    init_db(engine)
    _run(engine, "INSERT INTO rooms (name) VALUES ('A')")
    with pytest.raises(IntegrityError):
        _run(engine, "INSERT INTO rooms (name) VALUES ('A')")
