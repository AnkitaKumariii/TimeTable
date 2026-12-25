"""Simultaneous requests against a real database file, without shared sessions."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.main import app

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday"]


@pytest.fixture
def api():
    with TestClient(app) as client:
        token = client.post("/api/auth/login", json={"username": "admin", "password": "changeme"})
        client.headers["Authorization"] = f"Bearer {token.json()['access_token']}"
        yield client


def _together(calls):
    with ThreadPoolExecutor(len(calls)) as pool:
        return [f.result().status_code for f in [pool.submit(call) for call in calls]]


def test_limits_and_versions_hold_under_simultaneous_requests(api):
    def make(path, **body):
        response = api.post(f"/api{path}", json=body)
        assert response.status_code == 201, response.text
        return response.json()["id"]

    slot = make("/time-slots", label="P1", start_time="09:00", end_time="10:00", sort_order=1)
    rooms = [make("/rooms", name=f"Race {i}") for i in range(4)]
    teacher = make("/faculty", name="Racer")

    for attempt in range(8):
        batch = make("/batches", name=f"Race {attempt}")
        subject = make("/subjects", batch_id=batch, name="One hour", short_code="ONE", hours_per_week=1)
        body = {"batch_id": batch, "subject_id": subject, "faculty_ids": [teacher], "time_slot_id": slot}

        created = _together([
            lambda day=day: api.post("/api/timetable/entries", json={**body, "day": day, "room_id": rooms[0]})
            for day in DAYS
        ])
        assert sorted(created) == [201, 409, 409, 409]

        [entry] = api.get(f"/api/timetable/entries?batch_id={batch}").json()
        updated = _together([
            lambda room=room: api.put(f"/api/timetable/entries/{entry['id']}", json={"version": 1, "room_id": room})
            for room in rooms[1:]
        ])
        assert sorted(updated) == [200, 409, 409]
        api.delete(f"/api/batches/{batch}")
