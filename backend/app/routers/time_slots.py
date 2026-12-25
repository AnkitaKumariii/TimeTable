from __future__ import annotations

from datetime import time
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_db, get_write_db, require_admin
from app.models import TimeSlot, User
from app.schemas import TimeSlotCreate, TimeSlotOut, TimeSlotUpdate

router = APIRouter(prefix="/time-slots", tags=["time-slots"])


def _reject_overlap(
    db: Session, start: time, end: time, exclude_id: Optional[int] = None
) -> None:
    """Conflicts are checked per slot, so two slots must never cover the same minutes."""
    query = db.query(TimeSlot).filter(TimeSlot.start_time < end, TimeSlot.end_time > start)
    if exclude_id is not None:
        query = query.filter(TimeSlot.id != exclude_id)
    other = query.first()
    if other:
        raise HTTPException(
            status_code=409,
            detail=(
                f"These times overlap with '{other.label}' "
                f"({other.start_time:%H:%M}–{other.end_time:%H:%M})."
            ),
        )


@router.get("", response_model=List[TimeSlotOut])
def list_time_slots(
    db: Session = Depends(get_db), _: User = Depends(get_current_user)
):
    return db.query(TimeSlot).order_by(TimeSlot.sort_order).all()


@router.post("", response_model=TimeSlotOut, status_code=status.HTTP_201_CREATED)
def create_time_slot(
    payload: TimeSlotCreate,
    db: Session = Depends(get_write_db),
    _: User = Depends(require_admin),
):
    if db.query(TimeSlot).filter(TimeSlot.sort_order == payload.sort_order).first():
        raise HTTPException(status_code=409, detail="sort_order already taken")
    _reject_overlap(db, payload.start_time, payload.end_time)
    slot = TimeSlot(**payload.model_dump())
    db.add(slot)
    db.commit()
    db.refresh(slot)
    return slot


@router.get("/{slot_id}", response_model=TimeSlotOut)
def get_time_slot(
    slot_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    slot = db.query(TimeSlot).filter(TimeSlot.id == slot_id).first()
    if not slot:
        raise HTTPException(status_code=404, detail="Time slot not found")
    return slot


@router.patch("/{slot_id}", response_model=TimeSlotOut)
def update_time_slot(
    slot_id: int,
    payload: TimeSlotUpdate,
    db: Session = Depends(get_write_db),
    _: User = Depends(require_admin),
):
    slot = db.query(TimeSlot).filter(TimeSlot.id == slot_id).first()
    if not slot:
        raise HTTPException(status_code=404, detail="Time slot not found")
    data = payload.model_dump(exclude_unset=True)
    effective_start = data.get("start_time", slot.start_time)
    effective_end = data.get("end_time", slot.end_time)
    if effective_end <= effective_start:
        raise HTTPException(status_code=422, detail="end_time must be after start_time")

    if (effective_start, effective_end) != (slot.start_time, slot.end_time):
        _reject_overlap(db, effective_start, effective_end, exclude_id=slot_id)
    if data.get("is_break") and not slot.is_break and slot.entries:
        raise HTTPException(
            status_code=409,
            detail=(
                f"'{slot.label}' has {len(slot.entries)} scheduled class period(s), which a break "
                "would hide. Move or delete them first."
            ),
        )

    # If sort_order changes, ensure it's not taken by another slot
    if "sort_order" in data:
        conflict = (
            db.query(TimeSlot)
            .filter(TimeSlot.sort_order == data["sort_order"], TimeSlot.id != slot_id)
            .first()
        )
        if conflict:
            raise HTTPException(
                status_code=409,
                detail=f"sort_order {data['sort_order']} is already used by '{conflict.label}'",
            )
    for field, value in data.items():
        setattr(slot, field, value)
    db.commit()
    db.refresh(slot)
    return slot


@router.delete("/{slot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_time_slot(
    slot_id: int,
    db: Session = Depends(get_write_db),
    _: User = Depends(require_admin),
):
    slot = db.query(TimeSlot).filter(TimeSlot.id == slot_id).first()
    if not slot:
        raise HTTPException(status_code=404, detail="Time slot not found")
    if slot.entries:
        raise HTTPException(
            status_code=409,
            detail=(
                f"'{slot.label}' still has {len(slot.entries)} scheduled class period(s). "
                "Move or delete them first."
            ),
        )
    db.delete(slot)
    db.commit()
