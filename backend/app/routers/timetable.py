"""Timetable entries CRUD with hard-conflict detection and soft-warning logic."""
from __future__ import annotations

import json
from typing import List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.deps import get_current_user, get_db, get_write_db, require_admin
from app.models import (
    Batch,
    BatchGroup,
    DayOfWeek,
    Faculty,
    Room,
    Setting,
    Subject,
    SubjectType,
    TimeSlot,
    TimetableEntry,
    User,
)
from app.schemas import (
    ActiveDaysOut,
    ActiveDaysUpdate,
    ConflictingEntry,
    EntryCheckResponse,
    EntryCreate,
    EntryCreateResponse,
    EntryOut,
    EntryUpdate,
    EntryBulkUpdateItem,
)

router = APIRouter(prefix="/timetable", tags=["timetable"])

ACTIVE_DAYS_KEY = "active_days"
DEFAULT_ACTIVE_DAYS = [
    DayOfWeek.Monday,
    DayOfWeek.Tuesday,
    DayOfWeek.Wednesday,
    DayOfWeek.Thursday,
    DayOfWeek.Friday,
]


# ── Helpers ────────────────────────────────────────────────────────────────────

def _fmt_time(t) -> str:
    """Format a time object as '9:00 AM'."""
    if t is None:
        return ""
    if hasattr(t, "strftime"):
        return t.strftime("%I:%M %p").lstrip("0")
    return str(t)


def _active_days(db: Session) -> list[DayOfWeek]:
    row = db.query(Setting).filter(Setting.key == ACTIVE_DAYS_KEY).first()
    return [DayOfWeek(d) for d in json.loads(row.value)] if row else DEFAULT_ACTIVE_DAYS


def _slot_label(slot: TimeSlot) -> str:
    return f"{slot.label} ({_fmt_time(slot.start_time)}–{_fmt_time(slot.end_time)})"


def _check_conflicts(
    db: Session,
    faculty_ids: list[int],
    batch_id: int,
    day: DayOfWeek,
    time_slot_id: int,
    subject_id: int,
    room_id: int,
    group_id: Optional[int] = None,
    exclude_entry_id: Optional[int] = None,
) -> EntryCheckResponse:
    """Run conflict + adjacency + limit checks. Returns structured result."""

    faculties = db.query(Faculty).filter(Faculty.id.in_(faculty_ids)).all()
    current_slot = db.query(TimeSlot).filter(TimeSlot.id == time_slot_id).first()
    
    subject = db.query(Subject).filter(Subject.id == subject_id).first()
    room = db.query(Room).filter(Room.id == room_id).first()

    if not faculties or not current_slot or not subject or not room:
        return EntryCheckResponse(status="ok")

    # Slots can no longer overlap, but older databases may still contain some.
    clashing_slot_ids = [
        slot_id
        for (slot_id,) in db.query(TimeSlot.id).filter(
            TimeSlot.start_time < current_slot.end_time,
            TimeSlot.end_time > current_slot.start_time,
        )
    ]

    # ── 0. Weekly Limit Check ──────────────────────────────────────────────────
    if subject.type == SubjectType.lab and group_id is not None:
        # Lab hours_per_week is the limit PER GROUP, not globally.
        # Count only entries for this specific group.
        group_usage_q = db.query(TimetableEntry).filter(
            TimetableEntry.subject_id == subject_id,
            TimetableEntry.group_id == group_id,
        )
        if exclude_entry_id:
            group_usage_q = group_usage_q.filter(TimetableEntry.id != exclude_entry_id)
        group_usage_count = group_usage_q.count()
        if group_usage_count >= subject.hours_per_week:
            return EntryCheckResponse(
                status="conflict",
                message=(
                    f"⚠️ Cannot add: {subject.name} already has {group_usage_count} of "
                    f"{subject.hours_per_week} allowed lab hours per week for this group."
                )
            )
    else:
        # Theory: hours_per_week is a global limit across all entries.
        usage_q = db.query(TimetableEntry).filter(TimetableEntry.subject_id == subject_id)
        if exclude_entry_id:
            usage_q = usage_q.filter(TimetableEntry.id != exclude_entry_id)
        usage_count = usage_q.count()
        if usage_count >= subject.hours_per_week:
            return EntryCheckResponse(
                status="conflict",
                message=(
                    f"⚠️ Cannot add: {subject.name} exceeds its limit of {subject.hours_per_week} hours per week. "
                    f"(Currently allotted: {usage_count})"
                )
            )


    # ── 1. Hard conflict: same faculty + same slot (any batch) ────────────────
    q = (
        db.query(TimetableEntry)
        .options(
            joinedload(TimetableEntry.batch),
            joinedload(TimetableEntry.subject),
            joinedload(TimetableEntry.time_slot),
            joinedload(TimetableEntry.room),
        )
        .filter(
            TimetableEntry.faculties.any(Faculty.id.in_(faculty_ids)),
            TimetableEntry.day == day,
            TimetableEntry.time_slot_id.in_(clashing_slot_ids),
        )
    )
    if exclude_entry_id:
        q = q.filter(TimetableEntry.id != exclude_entry_id)

    conflict = q.first()
    if conflict:
        return EntryCheckResponse(
            status="conflict",
            message=(
                f"⚠️ One or more selected faculties are already assigned to "
                f"{conflict.subject.name} for {conflict.batch.name} at this time."
            ),
            conflicting_entry=ConflictingEntry(
                batch=conflict.batch.name,
                subject=conflict.subject.name,
                time_slot=_slot_label(conflict.time_slot),
                day=conflict.day.value,
                room=conflict.room.name,
            ),
        )

    # ── 1.5. Hard conflict: same room + same slot (regardless of batch/faculty) ─
    room_q = (
        db.query(TimetableEntry)
        .options(
            joinedload(TimetableEntry.batch),
            joinedload(TimetableEntry.subject),
            joinedload(TimetableEntry.time_slot),
        )
        .filter(
            TimetableEntry.room_id == room_id,
            TimetableEntry.day == day,
            TimetableEntry.time_slot_id.in_(clashing_slot_ids),
        )
    )
    if exclude_entry_id:
        room_q = room_q.filter(TimetableEntry.id != exclude_entry_id)

    room_conflict = room_q.first()
    if room_conflict:
        return EntryCheckResponse(
            status="conflict",
            message=(
                f"⚠️ Room {room.name} is already occupied by "
                f"{room_conflict.subject.name} for {room_conflict.batch.name} at this time."
            ),
            conflicting_entry=ConflictingEntry(
                batch=room_conflict.batch.name,
                subject=room_conflict.subject.name,
                time_slot=_slot_label(room_conflict.time_slot),
                day=room_conflict.day.value,
                room=room.name,
            ),
        )

    # ── 2. Soft warning: back-to-back across different sessions or batches ─────
    same_session_cond = and_(
        TimetableEntry.batch_id == batch_id,
        TimetableEntry.subject_id == subject_id,
        (TimetableEntry.group_id == group_id) if group_id is not None else TimetableEntry.group_id.is_(None),
    )

    # Check PREVIOUS slot (sort_order - 1, skip breaks)
    prev_slot = (
        db.query(TimeSlot)
        .filter(
            TimeSlot.sort_order < current_slot.sort_order,
            TimeSlot.is_break == False,  # noqa: E712
        )
        .order_by(TimeSlot.sort_order.desc())
        .first()
    )
    if prev_slot:
        adj_q = (
            db.query(TimetableEntry)
            .options(
                joinedload(TimetableEntry.batch),
                joinedload(TimetableEntry.subject),
                joinedload(TimetableEntry.time_slot),
                joinedload(TimetableEntry.room),
            )
            .filter(
                TimetableEntry.faculties.any(Faculty.id.in_(faculty_ids)),
                TimetableEntry.day == day,
                TimetableEntry.time_slot_id == prev_slot.id,
                ~same_session_cond,
            )
        )
        if exclude_entry_id:
            adj_q = adj_q.filter(TimetableEntry.id != exclude_entry_id)

        # Only warn if immediately adjacent (sort_order consecutive)
        if prev_slot.sort_order == current_slot.sort_order - 1:
            adj = adj_q.first()
            if adj:
                return EntryCheckResponse(
                    status="warning",
                    message=(
                        f"⏰ Heads up: One or more selected faculties are already teaching "
                        f"{adj.subject.name} for {adj.batch.name} during "
                        f"{_slot_label(prev_slot)}. You're now assigning them "
                        f"at {_slot_label(current_slot)} — "
                        f"back to back with no gap."
                    ),
                    conflicting_entry=ConflictingEntry(
                        batch=adj.batch.name,
                        subject=adj.subject.name,
                        time_slot=_slot_label(prev_slot),
                        day=adj.day.value,
                        room=adj.room.name,
                    ),
                )

    # Check NEXT slot (sort_order + 1, skip breaks)
    next_slot = (
        db.query(TimeSlot)
        .filter(
            TimeSlot.sort_order > current_slot.sort_order,
            TimeSlot.is_break == False,  # noqa: E712
        )
        .order_by(TimeSlot.sort_order.asc())
        .first()
    )
    if next_slot and next_slot.sort_order == current_slot.sort_order + 1:
        adj_q2 = (
            db.query(TimetableEntry)
            .options(
                joinedload(TimetableEntry.batch),
                joinedload(TimetableEntry.subject),
                joinedload(TimetableEntry.time_slot),
                joinedload(TimetableEntry.room),
            )
            .filter(
                TimetableEntry.faculties.any(Faculty.id.in_(faculty_ids)),
                TimetableEntry.day == day,
                TimetableEntry.time_slot_id == next_slot.id,
                ~same_session_cond,
            )
        )
        if exclude_entry_id:
            adj_q2 = adj_q2.filter(TimetableEntry.id != exclude_entry_id)
        adj2 = adj_q2.first()
        if adj2:
            return EntryCheckResponse(
                status="warning",
                message=(
                    f"⏰ Heads up: One or more selected faculties are already teaching "
                    f"{adj2.subject.name} for {adj2.batch.name} during "
                    f"{_slot_label(next_slot)}. Assigning them at "
                    f"{_slot_label(current_slot)} will be back to back."
                ),
                conflicting_entry=ConflictingEntry(
                    batch=adj2.batch.name,
                    subject=adj2.subject.name,
                    time_slot=_slot_label(next_slot),
                    day=adj2.day.value,
                    room=adj2.room.name,
                ),
            )

    return EntryCheckResponse(status="ok")


def _load_entry(db: Session, entry_id: int) -> TimetableEntry:
    entry = (
        db.query(TimetableEntry)
        .options(
            joinedload(TimetableEntry.batch),
            joinedload(TimetableEntry.group),
            joinedload(TimetableEntry.subject),
            joinedload(TimetableEntry.faculties),
            joinedload(TimetableEntry.time_slot),
            joinedload(TimetableEntry.room),
        )
        .filter(TimetableEntry.id == entry_id)
        .first()
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")
    return entry


def _validate_assignment(
    db: Session,
    *,
    faculty_ids: list[int],
    batch_id: int,
    group_id: Optional[int],
    subject_id: int,
    day: DayOfWeek,
    time_slot_id: int,
    room_id: int,
    current: Optional[TimetableEntry] = None,
) -> list[Faculty]:
    """Check everything that does not depend on other people's classes, plus
    whether the batch or group is free. Shared by create, update and check.

    `current` is the entry being edited, if any. Returns the faculty records.
    """
    if not faculty_ids:
        raise HTTPException(status_code=422, detail="Select at least one faculty member")
    faculties = db.query(Faculty).filter(Faculty.id.in_(faculty_ids)).all()
    if len(faculties) != len(faculty_ids):
        raise HTTPException(status_code=404, detail="One or more Faculty not found")

    if not db.get(Batch, batch_id):
        raise HTTPException(status_code=404, detail="Batch not found")
    subject = db.get(Subject, subject_id)
    if not subject:
        raise HTTPException(status_code=404, detail="Subject not found")
    slot = db.get(TimeSlot, time_slot_id)
    if not slot:
        raise HTTPException(status_code=404, detail="Time slot not found")
    if not db.get(Room, room_id):
        raise HTTPException(status_code=404, detail="Room not found")

    # A class already sitting on a hidden day or break may still be edited in place.
    if (current is None or current.day != day) and day not in _active_days(db):
        raise HTTPException(
            status_code=422,
            detail=f"{day.value} is not an active day. Turn it on in Settings first.",
        )
    if slot.is_break and (current is None or current.time_slot_id != time_slot_id):
        raise HTTPException(
            status_code=422, detail=f"'{slot.label}' is a break, so no class can be scheduled in it"
        )

    if group_id is not None:
        group = db.get(BatchGroup, group_id)
        if not group:
            raise HTTPException(status_code=404, detail="Batch group not found")
        if group.batch_id != batch_id:
            raise HTTPException(status_code=422, detail="Group does not belong to the selected batch")

    if subject.batch_id != batch_id:
        raise HTTPException(status_code=422, detail="Subject does not belong to the selected batch")
    if subject.type == SubjectType.theory and group_id is not None:
        raise HTTPException(status_code=422, detail="Theory subjects cannot be assigned to a specific group")
    if subject.type == SubjectType.lab and group_id is None:
        raise HTTPException(status_code=422, detail="Lab subjects must be assigned to a specific group")
    if subject.type == SubjectType.theory and len(faculty_ids) > 1:
        raise HTTPException(status_code=422, detail="Theory subjects can only have one assigned faculty")

    # The batch (theory) or group (lab) must be free in this slot
    existing_q = db.query(TimetableEntry).filter(
        TimetableEntry.batch_id == batch_id,
        TimetableEntry.day == day,
        TimetableEntry.time_slot_id == time_slot_id,
    )
    if current is not None:
        existing_q = existing_q.filter(TimetableEntry.id != current.id)

    if existing_q.filter(TimetableEntry.group_id.is_(None)).first():
        raise HTTPException(status_code=409, detail="This batch already has a theory class at this slot")
    if group_id is None:
        if existing_q.first():
            raise HTTPException(status_code=409, detail="This batch already has lab sessions running at this slot")
    elif existing_q.filter(TimetableEntry.group_id == group_id).first():
        raise HTTPException(status_code=409, detail="This group already has a class at this slot")

    return faculties


def _warning_response(message: str, conflicting: Optional[ConflictingEntry]) -> JSONResponse:
    """HTTP 200 answer meaning: nothing was saved, confirm with force=true."""
    return JSONResponse(
        status_code=200,
        content={
            "status": "warning",
            "message": message,
            "conflicting_entry": conflicting.model_dump() if conflicting else None,
            "entry": None,
        },
    )


# ── Entries endpoints ──────────────────────────────────────────────────────────

@router.get("/entries", response_model=List[EntryOut])
def list_entries(
    batch_id: Optional[int] = Query(default=None),
    day: Optional[DayOfWeek] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    q = db.query(TimetableEntry).options(
        joinedload(TimetableEntry.batch),
        joinedload(TimetableEntry.group),
        joinedload(TimetableEntry.subject),
        joinedload(TimetableEntry.faculties),
        joinedload(TimetableEntry.time_slot),
        joinedload(TimetableEntry.room),
    )
    if batch_id is not None:
        q = q.filter(TimetableEntry.batch_id == batch_id)
    if day is not None:
        q = q.filter(TimetableEntry.day == day)
    return q.all()


@router.post(
    "/entries/check",
    response_model=EntryCheckResponse,
    summary="Check for conflicts without saving",
)
def check_entry(
    payload: EntryCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Pre-flight check — does NOT create anything."""
    try:
        _validate_assignment(db, **payload.model_dump())
    except HTTPException as exc:
        return EntryCheckResponse(status="conflict", message=exc.detail)
    return _check_conflicts(
        db,
        faculty_ids=payload.faculty_ids,
        batch_id=payload.batch_id,
        day=payload.day,
        time_slot_id=payload.time_slot_id,
        subject_id=payload.subject_id,
        room_id=payload.room_id,
        group_id=payload.group_id,
    )


@router.post(
    "/entries",
    response_model=EntryCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_entry(
    payload: EntryCreate,
    force: bool = Query(default=False, description="Set true to save despite a warning"),
    db: Session = Depends(get_write_db),
    _: User = Depends(require_admin),
):
    entry_response = _create_single_entry(db, payload, force)
    
    # If it's a warning and we're not forcing, entry is not created
    if entry_response.status == "warning" and not force:
        return _warning_response(entry_response.message, entry_response.conflicting_entry)
        
    db.commit()
    
    # Load relationships for the response
    full = _load_entry(db, entry_response.entry.id)
    entry_response.entry = EntryOut.model_validate(full)
    return entry_response

def _create_single_entry(db: Session, payload: EntryCreate, force: bool) -> EntryCreateResponse:
    faculties = _validate_assignment(db, **payload.model_dump())
    check = _check_conflicts(
        db,
        faculty_ids=payload.faculty_ids,
        batch_id=payload.batch_id,
        day=payload.day,
        time_slot_id=payload.time_slot_id,
        subject_id=payload.subject_id,
        room_id=payload.room_id,
        group_id=payload.group_id,
    )

    # Hard conflict → block
    if check.status == "conflict":
        raise HTTPException(status_code=409, detail=check.message)

    # Soft warning → return warning info unless forced
    if check.status == "warning" and not force:
        return EntryCreateResponse(
            status="warning",
            entry=None, # type: ignore
            message=check.message,
            conflicting_entry=check.conflicting_entry,
        )

    payload_dump = payload.model_dump(exclude={"faculty_ids"})
    entry = TimetableEntry(**payload_dump)
    entry.faculties = faculties
    db.add(entry)
    try:
        db.flush() # flush so it's visible to subsequent checks in the same transaction (e.g. bulk insert)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Timetable entry conflicts with an existing entry")

    return EntryCreateResponse(
        status=check.status if check.status == "warning" else "ok",
        entry=entry, # type: ignore
        message=check.message,
        conflicting_entry=check.conflicting_entry,
    )

@router.post(
    "/entries/bulk",
    response_model=List[EntryCreateResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create multiple entries in a single transaction",
)
def create_entries_bulk(
    payloads: List[EntryCreate] = Body(..., min_length=1, max_length=12),
    force: bool = Query(default=False, description="Set true to save despite a warning"),
    db: Session = Depends(get_write_db),
    _: User = Depends(require_admin),
):
    """
    Creates multiple entries. If any entry has a hard conflict (409), the entire
    transaction is rolled back and an HTTPException is raised.
    If there's a warning and force=False, returns the warning without committing.
    """
    try:
        responses = []
        for idx, payload in enumerate(payloads):
            slot = db.query(TimeSlot).filter(TimeSlot.id == payload.time_slot_id).first()
            slot_name = _slot_label(slot) if slot else f"Period #{idx + 1}"
            try:
                resp = _create_single_entry(db, payload, force)
            except HTTPException as exc:
                db.rollback()
                if len(payloads) > 1:
                    detail_msg = f"Cannot schedule {len(payloads)}-period session (all slots rolled back): conflict in {slot_name} — {exc.detail}"
                    raise HTTPException(status_code=exc.status_code, detail=detail_msg)
                raise exc

            if resp.status == "warning" and not force:
                db.rollback()
                warning_msg = f"Session warning at {slot_name}: {resp.message}" if len(payloads) > 1 else resp.message
                return _warning_response(warning_msg, resp.conflicting_entry)
            responses.append(resp)
            
        db.commit()
        
        # Load relationships for all inserted entries
        final_responses = []
        for resp in responses:
            full = _load_entry(db, resp.entry.id)
            resp.entry = EntryOut.model_validate(full)
            final_responses.append(resp)
            
        return final_responses
    except Exception:
        db.rollback()
        raise


def _update_single_entry(
    db: Session,
    entry_id: int,
    payload: EntryUpdate,
    force: bool,
) -> EntryCreateResponse:
    entry = db.query(TimetableEntry).filter(TimetableEntry.id == entry_id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    # Optimistic concurrency check
    if entry.version != payload.version:
        raise HTTPException(
            status_code=409,
            detail="This entry was changed elsewhere — please refresh and retry.",
        )

    update_data = payload.model_dump(exclude_unset=True, exclude={"version", "id"})

    # Determine effective values for conflict check
    eff_faculty_ids = update_data.get("faculty_ids", [f.id for f in entry.faculties])
    eff_batch_id = update_data.get("batch_id", entry.batch_id)
    eff_subject_id = update_data.get("subject_id", entry.subject_id)
    eff_day = update_data.get("day", entry.day)
    eff_slot_id = update_data.get("time_slot_id", entry.time_slot_id)
    eff_room_id = update_data.get("room_id", entry.room_id)
    eff_group_id = update_data.get("group_id", entry.group_id)

    updated_faculties = _validate_assignment(
        db,
        faculty_ids=eff_faculty_ids,
        batch_id=eff_batch_id,
        group_id=eff_group_id,
        subject_id=eff_subject_id,
        day=eff_day,
        time_slot_id=eff_slot_id,
        room_id=eff_room_id,
        current=entry,
    )

    check = _check_conflicts(
        db,
        faculty_ids=eff_faculty_ids,
        batch_id=eff_batch_id,
        day=eff_day,
        time_slot_id=eff_slot_id,
        subject_id=eff_subject_id,
        room_id=eff_room_id,
        group_id=eff_group_id,
        exclude_entry_id=entry_id,
    )

    if check.status == "conflict":
        raise HTTPException(status_code=409, detail=check.message)

    if check.status == "warning" and not force:
        return EntryCreateResponse(
            status="warning",
            entry=None, # type: ignore
            message=check.message,
            conflicting_entry=check.conflicting_entry,
        )

    update_data.pop("faculty_ids", None)
    try:
        # The double-booking trigger compares the teachers currently linked to
        # this entry, so detach them before moving it to another slot.
        entry.faculties = []
        db.flush()
        for field, value in update_data.items():
            setattr(entry, field, value)
        entry.faculties = updated_faculties
        entry.version += 1
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Timetable entry conflicts with an existing entry")

    return EntryCreateResponse(
        status=check.status if check.status == "warning" else "ok",
        entry=entry, # type: ignore
        message=check.message,
        conflicting_entry=check.conflicting_entry,
    )


@router.put("/entries/bulk", response_model=List[EntryCreateResponse])
def update_entries_bulk(
    payloads: List[EntryBulkUpdateItem] = Body(..., min_length=1, max_length=12),
    force: bool = Query(default=False, description="Set true to save despite a warning"),
    db: Session = Depends(get_write_db),
    _: User = Depends(require_admin),
):
    """
    Updates multiple entries in a single atomic transaction.
    If any entry has a hard conflict (409) or an unforced warning, all updates
    are rolled back without committing, preserving entry versions and preventing partial state.
    """
    try:
        responses = []
        for idx, item in enumerate(payloads):
            slot = db.query(TimeSlot).filter(TimeSlot.id == item.time_slot_id).first() if item.time_slot_id else None
            slot_name = _slot_label(slot) if slot else f"Period #{idx + 1}"
            try:
                resp = _update_single_entry(db, item.id, item, force)
            except HTTPException as exc:
                db.rollback()
                if len(payloads) > 1:
                    detail_msg = f"Cannot update {len(payloads)}-period session (all changes rolled back): conflict in {slot_name} — {exc.detail}"
                    raise HTTPException(status_code=exc.status_code, detail=detail_msg)
                raise exc

            if resp.status == "warning" and not force:
                db.rollback()
                warning_msg = f"Session update warning at {slot_name}: {resp.message}" if len(payloads) > 1 else resp.message
                return _warning_response(warning_msg, resp.conflicting_entry)
            responses.append(resp)

        db.commit()

        final_responses = []
        for resp in responses:
            full = _load_entry(db, resp.entry.id)
            resp.entry = EntryOut.model_validate(full)
            final_responses.append(resp)

        return final_responses
    except Exception:
        db.rollback()
        raise


@router.put("/entries/{entry_id}", response_model=EntryCreateResponse)
def update_entry(
    entry_id: int,
    payload: EntryUpdate,
    force: bool = Query(default=False),
    db: Session = Depends(get_write_db),
    _: User = Depends(require_admin),
):
    try:
        resp = _update_single_entry(db, entry_id, payload, force)
        if resp.status == "warning" and not force:
            db.rollback()
            return _warning_response(resp.message, resp.conflicting_entry)
        db.commit()
        full = _load_entry(db, entry_id)
        resp.entry = EntryOut.model_validate(full)
        return resp
    except Exception:
        db.rollback()
        raise


def _get_contiguous_session_entries(db: Session, entry: TimetableEntry) -> List[TimetableEntry]:
    """Finds all contiguous entries on the same day belonging to the same class/lab session chain."""
    all_slots = db.query(TimeSlot).order_by(TimeSlot.sort_order).all()
    current_idx = next((i for i, s in enumerate(all_slots) if s.id == entry.time_slot_id), None)
    if current_idx is None:
        return [entry]

    query = db.query(TimetableEntry).filter(
        TimetableEntry.batch_id == entry.batch_id,
        TimetableEntry.subject_id == entry.subject_id,
        TimetableEntry.day == entry.day,
    )
    if entry.group_id is None:
        query = query.filter(TimetableEntry.group_id.is_(None))
    else:
        query = query.filter(TimetableEntry.group_id == entry.group_id)

    # Neighbouring classes of the same subject are only one session when they
    # also share the room and the teachers.
    faculty_ids = {f.id for f in entry.faculties}
    sibling_entries = [
        e
        for e in query.filter(TimetableEntry.room_id == entry.room_id)
        if {f.id for f in e.faculties} == faculty_ids
    ]
    entry_by_slot_id = {e.time_slot_id: e for e in sibling_entries}

    chain = [entry]

    # Walk backwards to find earlier contiguous slots
    i = current_idx - 1
    last_order = all_slots[current_idx].sort_order
    while i >= 0:
        prev_slot = all_slots[i]
        if prev_slot.is_break or prev_slot.sort_order != last_order - 1:
            break
        prev_entry = entry_by_slot_id.get(prev_slot.id)
        if not prev_entry:
            break
        chain.append(prev_entry)
        last_order = prev_slot.sort_order
        i -= 1

    # Walk forwards to find later contiguous slots
    i = current_idx + 1
    last_order = all_slots[current_idx].sort_order
    while i < len(all_slots):
        next_slot = all_slots[i]
        if next_slot.is_break or next_slot.sort_order != last_order + 1:
            break
        next_entry = entry_by_slot_id.get(next_slot.id)
        if not next_entry:
            break
        chain.append(next_entry)
        last_order = next_slot.sort_order
        i += 1

    return chain


@router.delete("/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(
    entry_id: int,
    delete_consecutive: bool = Query(
        default=True,
        description="Delete all contiguous slots of this session (default true for multi-slot classes)",
    ),
    db: Session = Depends(get_write_db),
    _: User = Depends(require_admin),
):
    entry = db.query(TimetableEntry).filter(TimetableEntry.id == entry_id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    if delete_consecutive:
        entries_to_delete = _get_contiguous_session_entries(db, entry)
    else:
        entries_to_delete = [entry]

    for e in entries_to_delete:
        db.delete(e)
    db.commit()


# ── Active days config ─────────────────────────────────────────────────────────

@router.get("/active-days", response_model=ActiveDaysOut)
def get_active_days(
    db: Session = Depends(get_db), _: User = Depends(get_current_user)
):
    return ActiveDaysOut(active_days=_active_days(db))


@router.put("/active-days", response_model=ActiveDaysOut)
def set_active_days(
    payload: ActiveDaysUpdate,
    db: Session = Depends(get_write_db),
    _: User = Depends(require_admin),
):
    for day in set(_active_days(db)) - set(payload.active_days):
        count = db.query(TimetableEntry).filter(TimetableEntry.day == day).count()
        if count:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"{day.value} still has {count} scheduled class period(s), which would be "
                    "hidden. Move or delete them first."
                ),
            )

    row = db.query(Setting).filter(Setting.key == ACTIVE_DAYS_KEY).first()
    serialised = json.dumps([d.value for d in payload.active_days])
    if row:
        row.value = serialised
    else:
        db.add(Setting(key=ACTIVE_DAYS_KEY, value=serialised))
    db.commit()
    return ActiveDaysOut(active_days=payload.active_days)
