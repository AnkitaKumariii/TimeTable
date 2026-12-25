import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { X, Trash2, Save, Plus } from 'lucide-react';
import toast from 'react-hot-toast';
import axios from 'axios';

import {
  createBatch, createEntriesBulk, createFaculty, createSubject, createRoom,
  deleteEntry, getBatches, getFaculty, getSubjects, getRooms,
  updateEntriesBulk, getActiveDays, getEntries, getBatchGroups, getTimeSlots,
} from '../api';
import type {
  Batch, ConflictingEntry, DayOfWeek, FacultyMember, FacultyRole, Room,
  Subject, TimetableEntry,
} from '../types';
import { Combobox } from './Combobox';
import { HardConflictAlert, SoftWarningAlert } from './ConflictNotification';
import { ConfirmModal } from './ConfirmModal';
import { errorMessage } from '../lib/errors';
import { getGroupColorTheme } from '../lib/groupStyles';
import { adjacentSlots, findSession, sortSlots } from '../lib/sessions';
import { ALL_DAYS, fmtSlotRange } from '../lib/utils';

// Inline quick-create mini-form
interface QuickCreateProps {
  type: 'batch' | 'subject' | 'faculty' | 'room';
  initialName?: string;
  batchId?: number;
  subjectType?: 'theory' | 'lab';
  facultyRole?: FacultyRole;
  onCreated: (id: number) => void;
  onCancel: () => void;
}

function QuickCreate({ type, initialName = '', batchId, subjectType, facultyRole = 'professor', onCreated, onCancel }: QuickCreateProps) {
  const [name, setName] = useState(initialName);
  const [shortCode, setShortCode] = useState('');
  const [color, setColor] = useState('#6366f1');
  const [hoursPerWeek, setHoursPerWeek] = useState('4');
  const [loading, setLoading] = useState(false);
  const qc = useQueryClient();

  async function handleCreate() {
    setLoading(true);
    try {
      let created: Batch | Subject | FacultyMember | Room;
      if (type === 'batch') {
        created = await createBatch({ name, color });
        qc.invalidateQueries({ queryKey: ['batches'] });
      } else if (type === 'subject') {
        if (!batchId) throw new Error("Batch required");
        const hpw = Number(hoursPerWeek);
        if (hoursPerWeek.trim() === '' || !Number.isInteger(hpw) || hpw < 1 || hpw > 12) {
          toast.error('Hours per week must be a whole number from 1 to 12.');
          return;
        }
        created = await createSubject({ batch_id: batchId, name, short_code: shortCode || name.slice(0, 6).toUpperCase(), color, hours_per_week: hpw, type: subjectType || 'theory' });
        qc.invalidateQueries({ queryKey: ['subjects'] });
      } else if (type === 'room') {
        created = await createRoom({ name });
        qc.invalidateQueries({ queryKey: ['rooms'] });
      } else {
        created = await createFaculty({ name, role: facultyRole });
        qc.invalidateQueries({ queryKey: ['faculty'] });
      }
      onCreated(created.id);
    } catch (err: unknown) {
      toast.error(errorMessage(err, 'Failed to create'));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mt-1 p-3 rounded-lg bg-white border border-brand-500/40 animate-slide-up">
      <p className="text-xs font-semibold text-brand-600 mb-2">
        Quick-create {type === 'faculty' && facultyRole === 'teaching_assistant' ? 'teaching assistant' : type}
      </p>
      <div className="space-y-2">
        <input
          className="input text-xs h-8"
          value={name}
          onChange={(e) => setName(e.target.value)}
          maxLength={type === 'subject' || type === 'faculty' ? 200 : 100}
          placeholder={`${type === 'faculty' ? 'Full name' : 'Name'}…`}
          autoFocus
        />
        {type === 'subject' && (
          <div className="space-y-2">
            <input
              className="input text-xs h-8 w-full"
              value={shortCode}
              onChange={(e) => setShortCode(e.target.value.toUpperCase())}
              placeholder="Short code (e.g. PAIML)…"
              maxLength={10}
            />
            <div className="flex items-center justify-between gap-2">
              <label htmlFor="qc-hpw" className="text-xs text-slate-500">Hours per week</label>
              <input
                id="qc-hpw"
                type="number"
                min="1"
                max="12"
                className="input text-xs h-8 w-16"
                value={hoursPerWeek}
                onChange={(e) => setHoursPerWeek(e.target.value)}
              />
            </div>
            <div className="flex items-center gap-2">
              <span className="text-xs text-slate-500">Type</span>
              <span
                className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold ${
                  (subjectType ?? 'theory') === 'lab'
                    ? 'bg-violet-100 text-violet-700'
                    : 'bg-sky-100 text-sky-700'
                }`}
              >
                {(subjectType ?? 'theory') === 'lab' ? '🔬 Lab' : '📖 Theory'}
              </span>
              <span className="text-xs text-slate-400">(inherited from slot)</span>
            </div>
          </div>
        )}
        {type !== 'faculty' && type !== 'room' && (
          <div className="flex items-center gap-2">
            <label className="text-xs text-slate-500">Color</label>
            <input
              type="color"
              value={color}
              onChange={(e) => setColor(e.target.value)}
              className="w-8 h-6 rounded cursor-pointer bg-transparent border-0"
            />
          </div>
        )}
      </div>
      <div className="flex gap-2 mt-3">
        <button
          type="button"
          onClick={handleCreate}
          disabled={loading || !name.trim()}
          className="btn btn-sm btn-primary flex-1"
        >
          {loading ? 'Creating…' : 'Create'}
        </button>
        <button type="button" onClick={onCancel} className="btn btn-sm btn-secondary">
          Cancel
        </button>
      </div>
    </div>
  );
}

type QuickCreateState =
  | { type: 'batch' | 'subject' | 'room'; initial: string }
  /** `index` is the teacher box that the new person goes into */
  | { type: 'faculty'; initial: string; role: FacultyRole; index: number };

// ── Main modal ────────────────────────────────────────────────────────────────

interface EntryModalProps {
  /** Null = new entry in an empty cell */
  existingEntry?: TimetableEntry | null;
  /** Pre-filled if clicking an empty cell */
  defaultDay?: DayOfWeek;
  defaultSlotId?: number;
  defaultBatchId?: number;
  /** Pre-select a lab group when opening from a group skeleton */
  defaultGroupId?: number;
  defaultType?: 'theory' | 'lab';
  onClose: () => void;
  onSaved: () => void;
}

type SaveStatus = 'idle' | 'saving' | 'saved' | 'error';
type ConflictState =
  | { kind: 'none' }
  | { kind: 'hard'; message: string; conflicting?: ConflictingEntry | null }
  | { kind: 'warning'; message: string; conflicting?: ConflictingEntry | null };

/**
 * Lab entries show teachers in fixed boxes: 0–1 professors, 2–3 TAs, 4+ anyone.
 * Put each teacher in a box that lists their role, so nobody is hidden on edit.
 */
function arrangeFaculty(faculties: FacultyMember[], isLab: boolean): (number | null)[] {
  if (!isLab) return faculties.map((f) => f.id);
  const professors = faculties.filter((f) => f.role === 'professor').map((f) => f.id);
  const assistants = faculties.filter((f) => f.role === 'teaching_assistant').map((f) => f.id);
  return [
    professors[0] ?? null, professors[1] ?? null,
    assistants[0] ?? null, assistants[1] ?? null,
    ...professors.slice(2), ...assistants.slice(2),
  ];
}

export function EntryModal({
  existingEntry,
  defaultDay,
  defaultSlotId,
  defaultBatchId,
  defaultGroupId,
  defaultType,
  onClose,
  onSaved,
}: EntryModalProps) {
  const qc = useQueryClient();
  const isEditing = !!existingEntry;

  const { data: batches = [] } = useQuery({ queryKey: ['batches'], queryFn: getBatches });
  const { data: subjects = [] } = useQuery({ queryKey: ['subjects'], queryFn: () => getSubjects() });
  const { data: faculty = [] } = useQuery({ queryKey: ['faculty'], queryFn: getFaculty });
  const { data: rooms = [] } = useQuery({ queryKey: ['rooms'], queryFn: getRooms });
  const { data: entries = [], isSuccess: entriesLoaded } = useQuery({ queryKey: ['timetable-entries'], queryFn: () => getEntries() });
  const { data: slots = [], isSuccess: slotsLoaded } = useQuery({ queryKey: ['time-slots'], queryFn: getTimeSlots });
  const { data: activeDays } = useQuery({ queryKey: ['active-days'], queryFn: getActiveDays });

  const [batchId, setBatchId] = useState<number | null>(existingEntry?.batch_id ?? defaultBatchId ?? null);
  const [groupId, setGroupId] = useState<number | null>(existingEntry?.group_id ?? defaultGroupId ?? null);
  const [subjectId, setSubjectId] = useState<number | null>(existingEntry?.subject_id ?? null);

  const { data: groups = [] } = useQuery({
    queryKey: ['batch-groups', batchId],
    queryFn: () => batchId ? getBatchGroups(batchId) : Promise.resolve([]),
    enabled: !!batchId,
  });

  const selectedSubject = subjects.find(s => s.id === subjectId);
  const isLab = selectedSubject?.type === 'lab';
  const [facultyIds, setFacultyIds] = useState<(number | null)[]>(
    () => arrangeFaculty(existingEntry?.faculties ?? [], existingEntry?.subject.type === 'lab')
  );
  // Count of extra slots beyond the fixed 2 Profs + 2 TAs
  const [extraSlots, setExtraSlots] = useState(Math.max(0, facultyIds.length - 4));
  const [roomId, setRoomId] = useState<number | null>(existingEntry?.room_id ?? null);
  const [day, setDay] = useState<DayOfWeek>(existingEntry?.day ?? defaultDay ?? 'Monday');
  const [slotId, setSlotId] = useState<number | null>(existingEntry?.time_slot_id ?? defaultSlotId ?? null);
  /** Length of a new lab; null = as long as possible */
  const [chosenPeriods, setChosenPeriods] = useState<number | null>(null);
  /** For a class spanning several periods: change all of it, or only the clicked period */
  const [scope, setScope] = useState<'session' | 'single'>('session');

  const [conflict, setConflict] = useState<ConflictState>({ kind: 'none' });
  const [saveStatus, setSaveStatus] = useState<SaveStatus>('idle');
  const [quickCreate, setQuickCreate] = useState<QuickCreateState | null>(null);
  const [deletePending, setDeletePending] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const slotSelectRef = useRef<HTMLSelectElement>(null);

  const sortedSlots = useMemo(() => sortSlots(slots), [slots]);
  const session = useMemo(
    () => (existingEntry ? findSession(existingEntry, entries, sortedSlots) : []),
    [existingEntry, entries, sortedSlots],
  );
  const isMultiPeriod = session.length > 1;
  const edited = useMemo(
    () => (existingEntry && scope === 'single' ? [existingEntry] : session),
    [existingEntry, scope, session],
  );
  const editedIds = useMemo(() => new Set(edited.map((e) => e.id)), [edited]);
  // A whole multi-period session keeps its place; anything else can be moved
  const canMove = edited.length <= 1;

  // ── Weekly hours and group availability ─────────────────────────────────────
  const otherEntries = entries.filter((e) => !editedIds.has(e.id));
  const groupHoursLeft = (id: number) =>
    (selectedSubject?.hours_per_week ?? 0) -
    otherEntries.filter((e) => e.subject_id === subjectId && e.group_id === id).length;
  const busyGroupIds = new Set(
    otherEntries
      .filter((e) => e.batch_id === batchId && e.day === day && e.time_slot_id === slotId)
      .map((e) => e.group_id),
  );

  const consecutiveAvailable = slotId == null ? 1 : 1 + adjacentSlots(sortedSlots, slotId, 1).length;
  const maxPeriods = Math.max(1, Math.min(
    consecutiveAvailable,
    groupId != null ? groupHoursLeft(groupId) : (selectedSubject?.hours_per_week ?? 1),
  ));
  const periodCount = isLab ? Math.min(chosenPeriods ?? maxPeriods, maxPeriods) : 1;

  const groupIsFull =
    isLab && groupId != null && groupHoursLeft(groupId) < (isEditing ? edited.length : 1);

  const selectedFacultyIds = [...new Set(facultyIds.filter((id): id is number => id != null))];
  const isComplete =
    entriesLoaded && slotsLoaded &&
    batchId != null &&
    subjectId != null &&
    selectedFacultyIds.length > 0 &&
    roomId != null &&
    slotId != null &&
    selectedSubject != null &&
    (!isLab || (groupId != null && !groupIsFull));

  const lockedType = existingEntry?.subject?.type ?? defaultType;
  const filteredSubjects = batchId
    ? subjects.filter((s) => s.batch_id === batchId && (!lockedType || s.type === lockedType))
    : [];

  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape' && !e.defaultPrevented && !confirmDelete) onClose();
    }
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [confirmDelete, onClose]);

  function clearConflict() {
    setConflict({ kind: 'none' });
  }

  function handleBatchChange(newBatchId: string | number) {
    const id = newBatchId as number;
    if (id !== batchId) { setSubjectId(null); setGroupId(null); }
    setBatchId(id);
    clearConflict();
  }

  function setFacultyAt(index: number, id: number | null) {
    setFacultyIds((ids) => {
      const next = Array.from({ length: Math.max(ids.length, index + 1) }, (_, i) => ids[i] ?? null);
      next[index] = id;
      return next;
    });
    clearConflict();
  }

  function handleScopeChange(next: 'session' | 'single') {
    setScope(next);
    if (next === 'session' && existingEntry) {
      setDay(existingEntry.day);
      setSlotId(existingEntry.time_slot_id);
    }
    clearConflict();
  }

  async function save(force = false) {
    if (!isComplete) return;
    setSaveStatus('saving');
    clearConflict();

    const base = {
      batch_id: batchId!,
      group_id: isLab ? groupId : null,
      subject_id: subjectId!,
      faculty_ids: isLab ? selectedFacultyIds : selectedFacultyIds.slice(0, 1),
      room_id: roomId!,
    };

    try {
      let res;
      let successMessage: string;
      if (isEditing) {
        res = await updateEntriesBulk(edited.map((entry) => ({
          ...base,
          id: entry.id,
          day: canMove ? day : entry.day,
          time_slot_id: canMove ? slotId! : entry.time_slot_id,
          version: entry.version,
        })), force);
        successMessage = edited.length > 1 ? `Class updated (${edited.length} periods)` : 'Class updated';
      } else {
        // One request for all periods, so that either all of them are saved or none
        const slotIds = [
          slotId!,
          ...adjacentSlots(sortedSlots, slotId!, 1).slice(0, periodCount - 1).map((s) => s.id),
        ];
        res = await createEntriesBulk(slotIds.map((id) => ({ ...base, day, time_slot_id: id })), force);
        successMessage = slotIds.length > 1 ? `Lab scheduled (${slotIds.length} periods)` : 'Class added';
      }

      // Not saved yet: the backend wants the warning confirmed first
      if (!Array.isArray(res) && res.status === 'warning') {
        setSaveStatus('idle');
        setConflict({ kind: 'warning', message: res.message, conflicting: res.conflicting_entry });
        return;
      }

      setSaveStatus('saved');
      qc.invalidateQueries({ queryKey: ['timetable-entries'] });
      toast.success(successMessage);
      onSaved();
    } catch (err: unknown) {
      setSaveStatus('error');
      const message = errorMessage(err, 'Failed to save. Please try again.');
      if (axios.isAxiosError(err) && err.response?.status === 409) {
        setConflict({ kind: 'hard', message });
        qc.invalidateQueries({ queryKey: ['timetable-entries'] });
      } else {
        toast.error(message);
      }
    }
  }

  async function handleDelete() {
    if (!existingEntry) return;
    setDeletePending(true);
    try {
      await deleteEntry(existingEntry.id, scope === 'session');
      qc.invalidateQueries({ queryKey: ['timetable-entries'] });
      toast.success(edited.length > 1 ? `Class deleted (${edited.length} periods)` : 'Class deleted');
      onClose();
    } catch (err: unknown) {
      toast.error(errorMessage(err, 'Failed to delete class'));
    } finally {
      setDeletePending(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-label={isEditing ? 'Edit class' : 'Add class'} className="modal-panel !max-w-xl !max-h-[98vh] min-h-[600px]">
        {/* Header */}
        <div className="flex items-center justify-between mb-5">
          <h2 className="text-base font-semibold text-slate-800">
            {isEditing ? 'Edit Entry' : 'Add Entry'}
          </h2>
          <button aria-label="Close" onClick={onClose} className="btn-ghost p-1 rounded-lg">
            <X size={16} />
          </button>
        </div>

        <div className="space-y-4">
          {isMultiPeriod && (
            <fieldset className="rounded-lg border border-slate-200 p-3">
              <legend className="label px-1 !mb-0">This class runs for {session.length} periods</legend>
              <div className="flex flex-wrap gap-4 text-sm text-slate-700">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input type="radio" name="scope" checked={scope === 'session'} onChange={() => handleScopeChange('session')} />
                  Change all {session.length} periods
                </label>
                <label className="flex items-center gap-2 cursor-pointer">
                  <input type="radio" name="scope" checked={scope === 'single'} onChange={() => handleScopeChange('single')} />
                  Only {existingEntry?.time_slot.label}
                </label>
              </div>
            </fieldset>
          )}

          {/* When */}
          {canMove && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="modal-day" className="label">Day</label>
                <select id="modal-day" className="input text-sm" value={day} onChange={(e) => { setDay(e.target.value as DayOfWeek); clearConflict(); }}>
                  {ALL_DAYS.filter((d) => d === day || !activeDays || activeDays.active_days.includes(d)).map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="modal-slot" className="label">{isLab && !isEditing ? 'First period' : 'Period'}</label>
                <select id="modal-slot" ref={slotSelectRef} className="input text-sm" value={slotId ?? ''} onChange={(e) => { setSlotId(Number(e.target.value)); clearConflict(); }}>
                  {sortedSlots.filter((s) => !s.is_break || s.id === slotId).map((s) => (
                    <option key={s.id} value={s.id}>{s.label} ({fmtSlotRange(s.start_time, s.end_time)})</option>
                  ))}
                </select>
              </div>
            </div>
          )}

          {/* Batch */}
          {(!defaultBatchId && !existingEntry) && (
            <div>
              <label className="label">Batch</label>
              <Combobox
                id="modal-batch"
                options={batches.map((b) => ({ value: b.id, label: b.name, color: b.color }))}
                value={batchId}
                onChange={handleBatchChange}
                placeholder="Select batch…"
                onAddNew={(q) => setQuickCreate({ type: 'batch', initial: q })}
                addNewLabel="Add new batch"
              />
              {quickCreate?.type === 'batch' && (
                <QuickCreate
                  type="batch"
                  initialName={quickCreate.initial}
                  onCreated={(id) => { handleBatchChange(id); setQuickCreate(null); }}
                  onCancel={() => setQuickCreate(null)}
                />
              )}
            </div>
          )}

          {/* Subject */}
          <div className={!batchId ? "opacity-50 pointer-events-none" : ""}>
            <label className="label">Subject {!batchId && "(Select a batch first)"}</label>
            <div className="flex flex-wrap gap-2">
              {filteredSubjects.map((s) => {
                const isSelected = subjectId === s.id;
                const usageCount = entries.filter((e) => e.subject_id === s.id && !editedIds.has(e.id)).length;
                // Labs: each group has its own hours_per_week quota, so total capacity = hours × groups.
                // Theory: global limit = hours_per_week.
                const numGroups = s.type === 'lab' ? (groups.length || 1) : 1;
                const effectiveLimit = s.hours_per_week * numGroups;
                const isOverLimit = usageCount >= effectiveLimit;

                return (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => { setSubjectId(s.id); clearConflict(); if (s.type === 'theory') setGroupId(null); }}
                    className={`flex flex-col items-start px-3 py-2 rounded-lg border transition-all text-left min-w-[100px]
                      ${isSelected
                        ? 'border-brand-500/60 ring-1 ring-brand-500/60'
                        : isOverLimit
                          ? 'border-red-200 bg-red-50/30 hover:border-red-300'
                          : 'border-slate-200 hover:border-slate-300 hover:bg-slate-50'
                      }`}
                    style={isSelected ? { borderColor: s.color, backgroundColor: `${s.color}15`, outlineColor: s.color } : {}}
                  >
                    <span className="text-xs font-bold" style={{ color: isSelected ? s.color : 'inherit' }}>{s.short_code}</span>
                    <span className="text-[10px] text-slate-500 truncate max-w-[120px]">{s.name}</span>
                    <span className={`text-[9px] mt-1 px-1.5 py-0.5 rounded font-mono ${isOverLimit && !isSelected ? 'bg-red-100 text-red-600' : 'bg-slate-100 text-slate-500'}`}>
                      {usageCount}/{effectiveLimit} hrs{numGroups > 1 ? ` (${s.hours_per_week}×${numGroups})` : ''}
                    </span>
                  </button>
                );
              })}
              {batchId && (
                <button
                  type="button"
                  onClick={() => setQuickCreate({ type: 'subject', initial: '' })}
                  className="flex items-center justify-center gap-1 px-3 py-2 rounded-lg border border-dashed border-slate-300 text-slate-500 hover:text-brand-600 hover:border-brand-300 hover:bg-brand-50 transition-all text-xs min-h-[46px]"
                >
                  <Plus size={14} />
                  <span>New Subject</span>
                </button>
              )}
            </div>
            {quickCreate?.type === 'subject' && batchId && (
              <div className="mt-3">
                <QuickCreate
                  type="subject"
                  initialName={quickCreate.initial}
                  batchId={batchId}
                  subjectType={lockedType}
                  onCreated={(id) => { setSubjectId(id); setQuickCreate(null); }}
                  onCancel={() => setQuickCreate(null)}
                />
              </div>
            )}
          </div>

          {/* Lab Group */}
          {selectedSubject?.type === 'lab' && (
            <div className="animate-slide-up">
              <label className="label">Lab Group</label>
              {groups.length === 0 ? (
                <p className="text-xs text-amber-600 mt-1">No groups available in this batch. Add groups in Settings.</p>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {groups.map((g) => {
                    const isSelected = groupId === g.id;
                    const hoursLeft = groupHoursLeft(g.id);
                    const isFull = hoursLeft <= 0;
                    const isBusy = busyGroupIds.has(g.id);
                    // An existing class keeps its group; delete it to give it to another one
                    const isLockedOut = isEditing && !isSelected;
                    const isDisabled = !isSelected && (isFull || isBusy || isLockedOut);
                    const theme = getGroupColorTheme(g.name);

                    return (
                      <button
                        key={g.id}
                        type="button"
                        onClick={() => {
                          if (!isDisabled) {
                            setGroupId(g.id);
                            clearConflict();
                          }
                        }}
                        disabled={isDisabled}
                        title={
                          isLockedOut
                            ? 'The group of an existing class cannot be changed'
                            : isBusy
                              ? 'This group already has a class in this period'
                              : isFull
                                ? 'All weekly hours of this lab are scheduled'
                                : undefined
                        }
                        className={`flex flex-col items-start px-3 py-2 rounded-lg border transition-all text-left min-w-[95px]
                          ${
                            isSelected
                              ? `${theme.selectedCard} font-semibold shadow-sm`
                              : isDisabled
                                ? 'border-slate-200 bg-slate-50 opacity-40 cursor-not-allowed pointer-events-none'
                                : `${theme.unselectedCard}`
                          }`}
                      >
                        <span className="text-xs font-bold flex items-center gap-1.5">
                          <span className={`w-2 h-2 rounded-full ${isDisabled ? 'bg-slate-300' : theme.dot}`} />
                          <span className={isSelected ? 'font-bold' : isDisabled ? 'text-slate-400' : theme.text}>
                            {g.name}
                          </span>
                        </span>
                        <span className={`text-[9px] mt-1 px-1.5 py-0.5 rounded font-mono font-medium ${isSelected ? `border ${theme.badge}` : 'bg-slate-100 text-slate-500'}`}>
                          {isBusy && !isSelected
                            ? 'Busy now'
                            : isFull
                              ? '✓ All hours set'
                              : `${hoursLeft} hr${hoursLeft === 1 ? '' : 's'} left`}
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* Length of a new lab */}
          {isLab && !isEditing && (
            <div>
              <label htmlFor="modal-periods" className="label">Length</label>
              <select id="modal-periods" className="input text-sm" value={periodCount} onChange={(e) => { setChosenPeriods(Number(e.target.value)); clearConflict(); }}>
                {Array.from({ length: maxPeriods }, (_, i) => i + 1).map((n) => (
                  <option key={n} value={n}>{n} {n === 1 ? 'period' : 'periods in a row'}</option>
                ))}
              </select>
              {selectedSubject && periodCount < selectedSubject.hours_per_week && (
                <p className="text-[11px] text-slate-500 mt-1">
                  This lab needs {selectedSubject.hours_per_week} hours a week per group. Add the rest as another session.
                </p>
              )}
            </div>
          )}

          {/* Faculty */}
          <div>
            <label className="label">
              Faculty
            </label>
            
            {selectedSubject?.type === 'lab' ? (
              <div className="space-y-4">

                {/* ── Professors (role-filtered) ────────────────────── */}
                <div className="space-y-2">
                  <p className="text-[10px] font-semibold uppercase tracking-wide text-indigo-500 flex items-center gap-1.5">
                    <span className="inline-block w-1.5 h-1.5 rounded-full bg-indigo-400" />
                    Professors
                  </p>
                  {[0, 1].map((index) => (
                    <Combobox
                      key={`prof-${index}`}
                      id={`modal-faculty-prof-${index}`}
                      options={faculty
                        .filter(f => f.role === 'professor')
                        .map(f => ({ value: f.id, label: f.name, sublabel: 'Prof.' }))}
                      value={facultyIds[index] ?? null}
                      onChange={(v) => setFacultyAt(index, v as number)}
                      onClear={() => setFacultyAt(index, null)}
                      placeholder={`Professor ${index + 1}…`}
                      onAddNew={(q) => setQuickCreate({ type: 'faculty', initial: q, role: 'professor', index })}
                      addNewLabel="Add new professor"
                    />
                  ))}
                </div>

                {/* ── Teaching Assistants (role-filtered) ───────────── */}
                <div className="space-y-2">
                  <p className="text-[10px] font-semibold uppercase tracking-wide text-amber-500 flex items-center gap-1.5">
                    <span className="inline-block w-1.5 h-1.5 rounded-full bg-amber-400" />
                    Teaching Assistants
                  </p>
                  {[2, 3].map((index) => (
                    <Combobox
                      key={`ta-${index}`}
                      id={`modal-faculty-ta-${index - 2}`}
                      options={faculty
                        .filter(f => f.role === 'teaching_assistant')
                        .map(f => ({ value: f.id, label: f.name, sublabel: 'TA' }))}
                      value={facultyIds[index] ?? null}
                      onChange={(v) => setFacultyAt(index, v as number)}
                      onClear={() => setFacultyAt(index, null)}
                      placeholder={`Teaching Assistant ${index - 1}…`}
                      onAddNew={(q) => setQuickCreate({ type: 'faculty', initial: q, role: 'teaching_assistant', index })}
                      addNewLabel="Add new TA"
                    />
                  ))}
                </div>

                {/* ── Additional faculty (optional, any role) ────────── */}
                {extraSlots > 0 && (
                  <div className="space-y-2">
                    <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400 flex items-center gap-1.5">
                      <span className="inline-block w-1.5 h-1.5 rounded-full bg-slate-300" />
                      Additional Faculty
                    </p>
                    {Array.from({ length: extraSlots }).map((_, i) => {
                      const index = 4 + i;
                      return (
                        <Combobox
                          key={`extra-${index}`}
                          id={`modal-faculty-extra-${i}`}
                          options={faculty.map(f => ({
                            value: f.id,
                            label: f.name,
                            sublabel: f.role === 'teaching_assistant' ? 'TA' : 'Prof.',
                          }))}
                          value={facultyIds[index] ?? null}
                          onChange={(v) => setFacultyAt(index, v as number)}
                      onClear={() => setFacultyAt(index, null)}
                          placeholder={`Additional faculty ${i + 1}…`}
                          onAddNew={(q) => setQuickCreate({ type: 'faculty', initial: q, role: 'professor', index })}
                          addNewLabel="Add new faculty"
                        />
                      );
                    })}
                  </div>
                )}

                <button
                  type="button"
                  onClick={() => setExtraSlots(s => s + 1)}
                  className="text-xs text-brand-600 hover:text-brand-700 font-medium flex items-center gap-1"
                >
                  <Plus className="w-3 h-3" />
                  Add more faculty
                </button>
              </div>
            ) : (
              <Combobox
                id="modal-faculty"
                options={faculty.map((f) => ({
                  value: f.id,
                  label: f.name,
                  sublabel: f.role === 'teaching_assistant' ? 'TA' : 'Prof.',
                }))}
                value={facultyIds[0] ?? null}
                onChange={(v) => { 
                  setFacultyIds([v as number]); 
                  clearConflict(); 
                }}
                placeholder="Select faculty…"
                onAddNew={(q) => setQuickCreate({ type: 'faculty', initial: q, role: 'professor', index: 0 })}
                addNewLabel="Add new faculty"
              />
            )}

            {quickCreate?.type === 'faculty' && (
              <QuickCreate
                key={quickCreate.index}
                type="faculty"
                initialName={quickCreate.initial}
                facultyRole={quickCreate.role}
                onCreated={(id) => { setFacultyAt(quickCreate.index, id); setQuickCreate(null); }}
                onCancel={() => setQuickCreate(null)}
              />
            )}
          </div>

          {/* Room */}
          <div>
            <label className="label">Room</label>
            <Combobox
              id="modal-room"
              options={rooms.map((r) => ({
                value: r.id,
                label: r.name,
              }))}
              value={roomId}
              onChange={(v) => { setRoomId(v as number); clearConflict(); }}
              placeholder="Select room…"
              onAddNew={(q) => setQuickCreate({ type: 'room', initial: q })}
              addNewLabel="Add new room"
            />
            {quickCreate?.type === 'room' && (
              <QuickCreate
                type="room"
                initialName={quickCreate.initial}
                onCreated={(id) => { setRoomId(id); setQuickCreate(null); }}
                onCancel={() => setQuickCreate(null)}
              />
            )}
          </div>

          {/* Conflict / warning notifications */}
          {conflict.kind === 'hard' && (
            <HardConflictAlert
              message={conflict.message}
              conflicting={conflict.conflicting}
              onClose={() => clearConflict()}
            />
          )}
          {conflict.kind === 'warning' && (
            <SoftWarningAlert
              message={conflict.message}
              conflicting={conflict.conflicting}
              loading={saveStatus === 'saving'}
              onAddAnyway={() => save(true)}
              chooseLabel={canMove ? 'Choose Different Slot' : 'Go Back'}
              onChooseDifferent={() => { clearConflict(); slotSelectRef.current?.focus(); }}
            />
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between mt-6 pt-4 border-t border-slate-200">
          <div>
            {isEditing && (
              <button
                type="button"
                onClick={() => setConfirmDelete(true)}
                disabled={deletePending}
                className="btn btn-sm btn-danger"
              >
                <Trash2 size={13} />
                {deletePending ? 'Deleting…' : edited.length > 1 ? `Delete All ${edited.length} Periods` : isMultiPeriod ? 'Delete This Period' : 'Delete'}
              </button>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button type="button" onClick={onClose} className="btn btn-sm btn-secondary">
              Cancel
            </button>
            <button
              type="button"
              onClick={() => save(false)}
              disabled={!isComplete || saveStatus === 'saving' || conflict.kind === 'hard'}
              className="btn btn-sm btn-primary"
            >
              <Save size={13} />
              {saveStatus === 'saving' ? 'Saving…' : isEditing ? 'Update' : 'Save'}
            </button>
          </div>
        </div>
      </div>

      {confirmDelete && (
        <ConfirmModal
          title="Delete Class"
          message={
            edited.length > 1
              ? `This deletes all ${edited.length} periods of ${existingEntry?.subject.name}${existingEntry?.group ? ` for ${existingEntry.group.name}` : ''} on ${existingEntry?.day}. To delete one period, go back and choose "Only ${existingEntry?.time_slot.label}".`
              : `Delete ${existingEntry?.subject.name} on ${existingEntry?.day}, ${existingEntry?.time_slot.label}? This cannot be undone.`
          }
          confirmText={edited.length > 1 ? `Delete All ${edited.length} Periods` : 'Delete'}
          danger={true}
          onConfirm={() => {
            setConfirmDelete(false);
            handleDelete();
          }}
          onCancel={() => setConfirmDelete(false)}
        />
      )}
    </div>
  );
}
