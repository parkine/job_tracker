interface KpiStripProps {
  totalCount: number;
  activeCount: number;
  needsReviewCount: number;
  indexedJdCount: number;
  unassignedCount: number;
}

export function KpiStrip({
  totalCount,
  activeCount,
  needsReviewCount,
  indexedJdCount,
  unassignedCount,
}: KpiStripProps) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="text-xs font-medium text-slate-500">Tracked Applications</div>
        <div className="mt-1 text-2xl font-bold text-slate-900">{totalCount}</div>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="text-xs font-medium text-slate-500">Active Pipeline</div>
        <div className="mt-1 text-2xl font-bold text-indigo-700">{activeCount}</div>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="text-xs font-medium text-slate-500">Needs Human Review</div>
        <div
          className={`mt-1 text-2xl font-bold ${
            needsReviewCount > 0 ? "text-rose-600" : "text-slate-900"
          }`}
        >
          {needsReviewCount}
        </div>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="text-xs font-medium text-slate-500">Indexed JDs (pgvector)</div>
        <div className="mt-1 text-2xl font-bold text-emerald-700">
          {indexedJdCount}
          {unassignedCount > 0 && (
            <span className="ml-1.5 text-xs font-medium text-amber-600">
              (+{unassignedCount} unassigned)
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
