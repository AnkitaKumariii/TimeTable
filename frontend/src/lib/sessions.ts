import type { TimeSlot, TimetableEntry } from '../types';

export function sortSlots(slots: TimeSlot[]): TimeSlot[] {
  return [...slots].sort((a, b) => a.sort_order - b.sort_order);
}

/** Slots directly after (or before) a slot, stopping at a break or a gap in the order. */
export function adjacentSlots(sorted: TimeSlot[], slotId: number, direction: 1 | -1): TimeSlot[] {
  const run: TimeSlot[] = [];
  let index = sorted.findIndex((s) => s.id === slotId);
  if (index === -1) return run;
  for (;;) {
    const current = sorted[index];
    const next = sorted[index + direction];
    if (!next || next.is_break || next.sort_order !== current.sort_order + direction) return run;
    run.push(next);
    index += direction;
  }
}

function sameSession(a: TimetableEntry, b: TimetableEntry): boolean {
  const teachers = (e: TimetableEntry) => e.faculties.map((f) => f.id).sort((x, y) => x - y).join();
  return (
    a.day === b.day &&
    a.batch_id === b.batch_id &&
    a.subject_id === b.subject_id &&
    (a.group_id ?? null) === (b.group_id ?? null) &&
    a.room_id === b.room_id &&
    teachers(a) === teachers(b)
  );
}

/**
 * All periods of the multi-period class that `entry` belongs to, in order.
 * Neighbouring classes with another teacher or room are separate classes.
 * The backend applies the same rule in `_get_contiguous_session_entries`.
 */
export function findSession(
  entry: TimetableEntry, entries: TimetableEntry[], sorted: TimeSlot[],
): TimetableEntry[] {
  const bySlot = new Map(
    entries.filter((e) => sameSession(e, entry)).map((e) => [e.time_slot_id, e]),
  );
  const collect = (direction: 1 | -1) => {
    const found: TimetableEntry[] = [];
    for (const slot of adjacentSlots(sorted, entry.time_slot_id, direction)) {
      const match = bySlot.get(slot.id);
      if (!match) break;
      found.push(match);
    }
    return found;
  };
  return [...collect(-1).reverse(), entry, ...collect(1)];
}
