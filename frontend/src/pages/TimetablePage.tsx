import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import { CalendarDays, ChevronDown, Download, FileText, RefreshCw, Sheet } from 'lucide-react';
import { getActiveDays, getBatches, getEntries, getTimeSlots } from '../api';
import { TimetableGrid } from '../components/TimetableGrid';
import { useTimetableDownload } from '../hooks/useTimetableDownload';
import { errorMessage } from '../lib/errors';
import type { Batch, DayOfWeek } from '../types';

type FilterMode = 'all' | number;

export function TimetablePage() {
  const [filterBatch, setFilterBatch] = useState<FilterMode>('all');
  const [showBatchMenu, setShowBatchMenu] = useState(false);
  const [showDownloadMenu, setShowDownloadMenu] = useState(false);
  const [isExporting, setIsExporting] = useState(false);

  const batchesQuery = useQuery({ queryKey: ['batches'], queryFn: getBatches });
  const slotsQuery = useQuery({ queryKey: ['time-slots'], queryFn: getTimeSlots });
  const daysQuery = useQuery({ queryKey: ['active-days'], queryFn: getActiveDays });

  const activeDays: DayOfWeek[] = daysQuery.data?.active_days ?? [
    'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday',
  ];

  const entriesQuery = useQuery({
    queryKey: ['timetable-entries', filterBatch],
    queryFn: () => getEntries(filterBatch !== 'all' ? { batch_id: filterBatch } : {}),
    refetchOnWindowFocus: true,
  });

  const queries = [batchesQuery, slotsQuery, daysQuery, entriesQuery];
  const isFetching = queries.some((q) => q.isFetching);
  const isPending = queries.some((q) => q.isPending);
  // Only a problem when there is nothing to show; a failed refresh keeps the old data.
  const failed = queries.find((q) => q.isError && !q.data);
  const refetch = () => queries.forEach((q) => q.refetch());

  const batches = batchesQuery.data ?? [];
  const slots = slotsQuery.data ?? [];
  const entries = entriesQuery.data ?? [];

  const selectedBatch: Batch | undefined = batches.find((b) => b.id === filterBatch);
  const downloadLabel = filterBatch === 'all' ? 'All Batches' : (selectedBatch?.name ?? 'Timetable');

  const { downloadCsv, downloadPdf } = useTimetableDownload({
    entries,
    slots,
    activeDays,
    label: downloadLabel,
  });

  async function handleDownload(type: 'csv' | 'pdf') {
    setShowDownloadMenu(false);
    setIsExporting(true);
    try {
      if (type === 'csv') await downloadCsv();
      else await downloadPdf();
    } catch {
      toast.error('The download failed. Please try again.');
    } finally {
      setIsExporting(false);
    }
  }

  return (
    <div className="min-h-screen p-4 md:p-6 lg:p-8">
      {/* Page header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-6">
        <div>
          <h1 className="text-xl font-bold text-slate-800 flex items-center gap-2">
            <CalendarDays size={22} className="text-brand-600" />
            Weekly Timetable
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Click any cell to add or edit a class entry
          </p>
        </div>

        <div className="flex items-center gap-3">
          {/* Refresh */}
          <button
            onClick={() => refetch()}
            className="btn-ghost p-2 rounded-lg"
            title="Refresh"
          >
            <RefreshCw size={15} className={isFetching ? 'animate-spin text-brand-600' : ''} />
          </button>

          {/* Download */}
          <div className="relative">
            <button
              onClick={() => setShowDownloadMenu(!showDownloadMenu)}
              className="btn btn-secondary flex items-center gap-2"
              title="Download timetable"
              disabled={isExporting || isFetching}
            >
              {isExporting ? (
                <RefreshCw size={14} className="animate-spin" />
              ) : (
                <Download size={14} />
              )}
              <span>{isExporting ? 'Exporting…' : 'Download'}</span>
              <ChevronDown size={12} className={showDownloadMenu ? 'rotate-180' : ''} />
            </button>

            {showDownloadMenu && (
              <div className="absolute right-0 mt-1 w-44 card shadow-xl border-slate-200 z-30 animate-slide-up overflow-hidden">
                <ul className="py-1">
                  <li>
                    <button
                      onClick={() => handleDownload('csv')}
                      disabled={isExporting || isFetching || !!failed}
                      className="w-full px-3 py-2 text-left text-sm flex items-center gap-2.5 text-slate-600 hover:bg-slate-100 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      <Sheet size={14} className="text-green-600" />
                      Download CSV
                    </button>
                  </li>
                  <li>
                    <button
                      onClick={() => handleDownload('pdf')}
                      disabled={isExporting || isFetching || !!failed}
                      className="w-full px-3 py-2 text-left text-sm flex items-center gap-2.5 text-slate-600 hover:bg-slate-100 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      <FileText size={14} className="text-red-500" />
                      Download PDF
                    </button>
                  </li>
                </ul>
              </div>
            )}
          </div>

          {/* Batch filter */}
          <div className="relative">
            <button
              id="batch-filter-btn"
              onClick={() => setShowBatchMenu(!showBatchMenu)}
              className="btn btn-secondary min-w-[160px] justify-between"
              style={selectedBatch ? { borderColor: `${selectedBatch.color}60` } : {}}
            >
              <span className="flex items-center gap-2">
                {selectedBatch && (
                  <span
                    className="w-2.5 h-2.5 rounded-full"
                    style={{ backgroundColor: selectedBatch.color }}
                  />
                )}
                {filterBatch === 'all' ? 'All Batches' : selectedBatch?.name}
              </span>
              <ChevronDown size={13} className={showBatchMenu ? 'rotate-180' : ''} />
            </button>

            {showBatchMenu && (
              <div className="absolute right-0 mt-1 w-52 card shadow-xl border-slate-300 z-30 animate-slide-up overflow-hidden">
                <ul className="py-1">
                  <li>
                    <button
                      onClick={() => { setFilterBatch('all'); setShowBatchMenu(false); setShowDownloadMenu(false); }}
                      className={`w-full px-3 py-2 text-left text-sm transition-colors hover:bg-slate-100
                        ${filterBatch === 'all' ? 'text-brand-600 bg-brand-500/10' : 'text-slate-600'}`}
                    >
                      All Batches
                    </button>
                  </li>
                  {batches.map((b) => (
                    <li key={b.id}>
                      <button
                        onClick={() => { setFilterBatch(b.id); setShowBatchMenu(false); setShowDownloadMenu(false); }}
                        className={`w-full px-3 py-2 text-left text-sm flex items-center gap-2.5
                          transition-colors hover:bg-slate-100
                          ${filterBatch === b.id ? 'text-brand-600 bg-brand-500/10' : 'text-slate-600'}`}
                      >
                        <span
                          className="w-2.5 h-2.5 rounded-full flex-shrink-0"
                          style={{ backgroundColor: b.color }}
                        />
                        {b.name}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Grid */}
      {failed ? (
        <div className="card p-12 text-center" role="alert">
          <p className="text-slate-700 font-medium">The timetable could not be loaded</p>
          <p className="text-slate-500 text-sm mt-1 mb-4">{errorMessage(failed.error, 'Please try again.')}</p>
          <button className="btn btn-primary" onClick={refetch} disabled={isFetching}>
            {isFetching ? 'Trying…' : 'Try again'}
          </button>
        </div>
      ) : isPending ? (
        <div className="card p-12 text-center text-slate-500 text-sm">
          Loading timetable… this can take up to a minute if the server was asleep.
        </div>
      ) : slots.length === 0 ? (
        <div className="card p-12 text-center">
          <CalendarDays size={40} className="text-slate-600 mx-auto mb-3" />
          <p className="text-slate-500 font-medium">No time slots configured</p>
          <p className="text-slate-500 text-sm mt-1">
            Go to <strong>Settings → Time Slots</strong> to add periods first.
          </p>
        </div>
      ) : (
        <TimetableGrid
          entries={entries}
          slots={slots}
          activeDays={activeDays}
          batches={batches}
          filterBatchId={filterBatch === 'all' ? null : filterBatch}
        />
      )}
    </div>
  );
}
