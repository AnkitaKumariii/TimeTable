"""Scheduling rules and protection against losing classes by accident."""
from types import SimpleNamespace

import pytest


@pytest.fixture
def school(auth_client):
    api = auth_client

    def make(path, **body):
        response = api.post(f"/api{path}", json=body)
        assert response.status_code == 201, response.text
        return response.json()["id"]

    s = SimpleNamespace(api=api, make=make)
    s.slots = [
        make("/time-slots", label=f"P{i}", start_time=f"{i + 8:02d}:00", end_time=f"{i + 9:02d}:00", sort_order=i)
        for i in range(1, 4)
    ]
    s.batch, s.other_batch = make("/batches", name="B1"), make("/batches", name="B2")
    s.teachers = [make("/faculty", name=f"T{i}", email=f"t{i}@x.io") for i in range(3)]
    s.rooms = [make("/rooms", name=f"R{i}") for i in range(3)]
    s.theory = make("/subjects", batch_id=s.batch, name="Theory", short_code="TH")
    s.other_theory = make("/subjects", batch_id=s.other_batch, name="Theory", short_code="TH")

    def book(batch, subject, teacher, room, slot, day="Monday"):
        return api.post("/api/timetable/entries?force=true", json={
            "batch_id": batch, "subject_id": subject, "faculty_ids": [teacher],
            "room_id": room, "time_slot_id": slot, "day": day,
        })

    s.book = book
    return s


def test_time_slot_with_classes_cannot_be_deleted_or_hidden(school):
    school.book(school.batch, school.theory, school.teachers[0], school.rooms[0], school.slots[0])
    url = f"/api/time-slots/{school.slots[0]}"
    response = school.api.delete(url)
    assert response.status_code == 409
    assert "1 scheduled" in response.json()["detail"]
    assert school.api.patch(url, json={"is_break": True}).status_code == 409
    assert len(school.api.get("/api/timetable/entries").json()) == 1


def test_teacher_and_room_with_classes_cannot_be_deleted(school):
    school.book(school.batch, school.theory, school.teachers[0], school.rooms[0], school.slots[0])
    assert school.api.delete(f"/api/faculty/{school.teachers[0]}").status_code == 409
    assert school.api.delete(f"/api/rooms/{school.rooms[0]}").status_code == 409
    assert school.api.delete(f"/api/faculty/{school.teachers[1]}").status_code == 204


def test_deleting_a_class_keeps_a_neighbour_with_another_teacher(school):
    first = school.book(school.batch, school.theory, school.teachers[0], school.rooms[0], school.slots[0])
    second = school.book(school.batch, school.theory, school.teachers[1], school.rooms[0], school.slots[1])
    school.api.delete(f"/api/timetable/entries/{first.json()['entry']['id']}")
    left = [e["id"] for e in school.api.get("/api/timetable/entries").json()]
    assert left == [second.json()["entry"]["id"]]


def test_no_classes_on_inactive_days_or_in_breaks(school):
    lunch = school.make("/time-slots", label="Lunch", start_time="13:00", end_time="14:00", sort_order=9, is_break=True)
    args = (school.batch, school.theory, school.teachers[0], school.rooms[0])
    assert school.book(*args, school.slots[0], day="Saturday").status_code == 422
    assert school.book(*args, lunch).status_code == 422


def test_day_with_classes_cannot_be_turned_off(school):
    school.book(school.batch, school.theory, school.teachers[0], school.rooms[0], school.slots[0], day="Friday")
    days = ["Monday", "Tuesday", "Wednesday", "Thursday"]
    response = school.api.put("/api/timetable/active-days", json={"active_days": days})
    assert response.status_code == 409
    assert "Friday" in response.json()["detail"]
    assert school.api.put("/api/timetable/active-days", json={"active_days": [*days, "Friday", "Saturday"]}).status_code == 200


def test_time_slots_cannot_overlap(school):
    new = {"label": "X", "start_time": "09:30", "end_time": "10:30", "sort_order": 20}
    assert school.api.post("/api/time-slots", json=new).status_code == 409
    touching = {**new, "start_time": "12:00", "end_time": "13:00"}
    created = school.api.post("/api/time-slots", json=touching)
    assert created.status_code == 201
    url = f"/api/time-slots/{created.json()['id']}"
    assert school.api.patch(url, json={"start_time": "11:30"}).status_code == 409
    assert school.api.patch(url, json={"end_time": "13:30"}).status_code == 200


def test_class_can_move_while_changing_teacher(school):
    """The old teacher being busy in the new slot must not matter."""
    entry = school.book(school.batch, school.theory, school.teachers[0], school.rooms[0], school.slots[0]).json()["entry"]
    school.book(school.other_batch, school.other_theory, school.teachers[0], school.rooms[1], school.slots[1])
    response = school.api.put(f"/api/timetable/entries/{entry['id']}?force=true", json={
        "version": 1, "time_slot_id": school.slots[1], "faculty_ids": [school.teachers[1]],
    })
    assert response.status_code == 200, response.text
    assert [f["id"] for f in response.json()["entry"]["faculties"]] == [school.teachers[1]]


def test_check_agrees_with_create(school):
    school.book(school.batch, school.theory, school.teachers[0], school.rooms[0], school.slots[0])
    body = {
        "batch_id": school.batch, "subject_id": school.theory, "faculty_ids": [school.teachers[1]],
        "room_id": school.rooms[1], "time_slot_id": school.slots[0], "day": "Monday",
    }
    assert school.api.post("/api/timetable/entries/check", json=body).json()["status"] == "conflict"
    assert school.api.post("/api/timetable/entries", json=body).status_code == 409


def test_duplicate_names_and_nulls_are_explained(school):
    batch, teacher = f"/api/batches/{school.other_batch}", f"/api/faculty/{school.teachers[1]}"
    assert school.api.patch(batch, json={"name": "B1"}).status_code == 409
    assert school.api.patch(batch, json={"name": "B2"}).status_code == 200
    assert school.api.patch(teacher, json={"email": "t0@x.io"}).status_code == 409
    assert school.api.patch(batch, json={"name": None}).status_code == 422
    assert school.api.patch(f"/api/time-slots/{school.slots[0]}", json={"start_time": None}).status_code == 422
    assert school.api.put("/api/timetable/entries/1", json={"version": 1, "faculty_ids": None}).status_code == 422


def test_email_can_be_cleared(school):
    response = school.api.patch(f"/api/faculty/{school.teachers[0]}", json={"email": None})
    assert response.status_code == 200
    assert response.json()["email"] is None
