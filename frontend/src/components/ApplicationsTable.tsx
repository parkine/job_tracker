import { Fragment, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CalendarClock,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileCheck2,
  Hash,
  Mail,
  MapPin,
  Pencil,
  Search,
  StickyNote,
  Upload,
  X,
} from "lucide-react";
import type { Application } from "../types";
import { StatusBadge } from "./StatusBadge";

const FILTER_TABS = [
  "All",
  "Needs Review",
  "Applied",
  "Assessment",
  "Interview",
  "Offer",
  "Rejected",
  "Declined",
] as const;

interface ApplicationsTableProps {
  applications: Application[];
  loading: boolean;
  statusFilter: string;
  searchQuery: string;
  needsReviewCount: number;
  onStatusFilterChange: (status: string) => void;
  onSearchChange: (q: string) => void;
  onEdit: (app: Application) => void;
  onUploadRowJd: (applicationId: number, file: File) => Promise<void>;
  onViewJd: (applicationId: number) => void;
}

function formatDate(iso: string | null): string {
  if (!iso) return "—";
  return iso.slice(0, 10);
}

interface StageDateItem {
  label: string;
  date: string;
  tone: string;
}

function getStageTimeline(app: Application): StageDateItem[] {
  const stageMap = new Map<string, string>();
  if (app.applied_date) {
    stageMap.set("Applied", app.applied_date.slice(0, 10));
  }

  // Walk emails chronologically so each stage shows its earliest/first recorded date.
  const sortedEmails = [...app.emails].sort((a, b) =>
    a.received_at.localeCompare(b.received_at)
  );
  for (const email of sortedEmails) {
    if (email.category === "Other") continue;
    const day = email.received_at.slice(0, 10);
    if (!stageMap.has(email.category)) {
      stageMap.set(email.category, day);
    }
  }

  const ordered: Array<{ key: string; tone: string }> = [
    { key: "Applied", tone: "text-slate-600" },
    { key: "Assessment", tone: "text-amber-700" },
    { key: "Interview", tone: "text-indigo-700" },
    { key: "Rejected", tone: "text-slate-500" },
  ];

  const items: StageDateItem[] = [];
  for (const { key, tone } of ordered) {
    const date = stageMap.get(key);
    if (date) {
      items.push({ label: key, date, tone });
    }
  }
  return items;
}

function formatSalary(app: Application): string {
  if (app.salary_min === null && app.salary_max === null) return "—";
  const fmt = (n: number) => (n >= 1000 ? `$${Math.round(n / 1000)}k` : `$${n}`);
  const minVal = app.salary_min ?? app.salary_max!;
  const maxVal = app.salary_max ?? app.salary_min!;
  const range = minVal === maxVal ? fmt(minVal) : `${fmt(minVal)}–${fmt(maxVal)}`;
  return app.salary_source !== "None" ? `${range} (${app.salary_source})` : range;
}

export function ApplicationsTable({
  applications,
  loading,
  statusFilter,
  searchQuery,
  needsReviewCount,
  onStatusFilterChange,
  onSearchChange,
  onEdit,
  onUploadRowJd,
  onViewJd,
}: ApplicationsTableProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [uploadTargetId, setUploadTargetId] = useState<number | null>(null);
  const [uploadingId, setUploadingId] = useState<number | null>(null);
  const [pageSize, setPageSize] = useState<number>(25);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set());

  const toggleExpanded = (applicationId: number) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(applicationId)) {
        next.delete(applicationId);
      } else {
        next.add(applicationId);
      }
      return next;
    });
  };

  useEffect(() => {
    setCurrentPage(1);
  }, [statusFilter, searchQuery, pageSize]);

  const totalPages = Math.max(1, Math.ceil(applications.length / pageSize));
  const safePage = Math.min(currentPage, totalPages);
  const startIdx = (safePage - 1) * pageSize;
  const paginatedApplications = applications.slice(startIdx, startIdx + pageSize);
  const rangeStart = applications.length === 0 ? 0 : startIdx + 1;
  const rangeEnd = Math.min(startIdx + pageSize, applications.length);

  const triggerRowUpload = (applicationId: number) => {
    setUploadTargetId(applicationId);
    fileInputRef.current?.click();
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || uploadTargetId === null) return;
    setUploadingId(uploadTargetId);
    try {
      await onUploadRowJd(uploadTargetId, file);
    } finally {
      setUploadingId(null);
      setUploadTargetId(null);
    }
  };

  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
      <input
        ref={fileInputRef}
        type="file"
        accept=".pdf,application/pdf"
        className="hidden"
        onChange={(e) => void handleFileChange(e)}
      />

      <div className="flex flex-col gap-3 border-b border-slate-200 p-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="relative flex-1 sm:max-w-xs">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder="Search company, role, location, or job ID..."
              className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-8 text-sm text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            />
            {searchQuery && (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => onSearchChange("")}
                className="absolute right-2 top-2 rounded-md p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {FILTER_TABS.map((tab) => {
              const active = statusFilter === tab;
              const isReview = tab === "Needs Review";
              return (
                <button
                  key={tab}
                  type="button"
                  onClick={() => onStatusFilterChange(tab)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                    active
                      ? isReview
                        ? "bg-rose-600 text-white shadow-sm"
                        : "bg-slate-900 text-white shadow-sm"
                      : isReview && needsReviewCount > 0
                        ? "bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-300 hover:bg-rose-100"
                        : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                  }`}
                >
                  {isReview && <AlertTriangle className="h-3.5 w-3.5" />}
                  {tab}
                  {isReview && needsReviewCount > 0 && (
                    <span
                      className={`rounded-full px-1.5 py-0.2 text-[10px] font-semibold ${
                        active ? "bg-white/20 text-white" : "bg-rose-600 text-white"
                      }`}
                    >
                      {needsReviewCount}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[840px] table-fixed divide-y divide-slate-200 text-left text-sm">
          <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
            <tr>
              <th className="w-[28%] px-4 py-3 text-left">Role &amp; Company</th>
              <th className="w-[12%] px-4 py-3 text-left">Status</th>
              <th className="w-[12%] px-4 py-3 text-left">Salary</th>
              <th className="w-[16%] px-4 py-3 text-left">Dates</th>
              <th className="w-[14%] px-4 py-3 text-left">Portal &amp; JD</th>
              <th className="w-[18%] px-4 py-3 text-left">Actions</th>
            </tr>
          </thead>

          <tbody className="divide-y divide-slate-100 bg-white">
            {loading ? (
              <tr>
                <td colSpan={6} className="px-4 py-10 text-center text-sm text-slate-500">
                  Loading applications...
                </td>
              </tr>
            ) : applications.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-10 text-center text-sm text-slate-500">
                  No applications match the current filter. Click{" "}
                  <span className="font-medium text-slate-700">Sync Gmail</span> above to ingest
                  job-labeled emails.
                </td>
              </tr>
            ) : (
              paginatedApplications.map((app) => {
                const isUploading = uploadingId === app.id;
                const isExpanded = expandedIds.has(app.id);
                return (
                  <Fragment key={app.id}>
                  <tr
                    className={`transition hover:bg-slate-50/80 ${
                      app.needs_review ? "bg-rose-50/30" : ""
                    } ${isExpanded ? "bg-indigo-50/30" : ""}`}
                  >
                    <td className="px-4 py-3.5 align-top">
                      <div className="min-w-0 break-words">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => toggleExpanded(app.id)}
                            aria-expanded={isExpanded}
                            className="group inline-flex items-start gap-1 text-left font-semibold text-slate-900 hover:text-indigo-700 focus:outline-none"
                          >
                            {isExpanded ? (
                              <ChevronDown className="mt-0.5 h-4 w-4 shrink-0 text-indigo-600 transition" />
                            ) : (
                              <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-slate-400 transition group-hover:text-indigo-600" />
                            )}
                            <span className="underline-offset-2 group-hover:underline">
                              {app.role}
                            </span>
                          </button>
                          {app.needs_review && (
                            <span
                              title="Low-confidence AI extraction (< 0.75) — click Edit to confirm"
                              className="inline-flex items-center gap-1 rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700"
                            >
                              <AlertTriangle className="h-3 w-3" />
                              Review
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 pl-5 text-xs text-slate-600">{app.company}</div>
                      </div>
                    </td>

                    <td className="whitespace-nowrap px-4 py-3.5 align-top">
                      <StatusBadge status={app.status} />
                    </td>

                    <td className="break-words px-4 py-3.5 align-top text-xs text-slate-700">
                      {formatSalary(app)}
                    </td>

                    <td className="whitespace-nowrap px-4 py-3.5 align-top text-xs text-slate-600">
                      {(() => {
                        const timeline = getStageTimeline(app);
                        return (
                          <div className="space-y-0.5">
                            {timeline.length > 0 ? (
                              timeline.map((item) => (
                                <div key={item.label} className={item.tone}>
                                  <span className="font-medium">{item.label}:</span> {item.date}
                                </div>
                              ))
                            ) : (
                              <div className="text-slate-400">
                                Updated: {formatDate(app.last_updated)}
                              </div>
                            )}
                            {app.assessment_deadline && (
                              <div className="mt-0.5 inline-flex items-center gap-1 font-medium text-amber-700">
                                <CalendarClock className="h-3.5 w-3.5" />
                                Due: {formatDate(app.assessment_deadline)}
                              </div>
                            )}
                          </div>
                        );
                      })()}
                    </td>

                    <td className="px-4 py-3.5 align-top text-xs">
                      <div className="flex min-w-0 flex-col gap-1">
                        {app.jd_filename ? (
                          <button
                            type="button"
                            onClick={() => onViewJd(app.id)}
                            title={`Read ${app.jd_filename}`}
                            className="inline-flex max-w-full items-center gap-1 truncate text-left text-emerald-700 hover:text-emerald-900 hover:underline"
                          >
                            <FileCheck2 className="h-3.5 w-3.5 shrink-0" />
                            <span className="truncate">{app.jd_filename}</span>
                          </button>
                        ) : (
                          <span className="text-slate-400">No JD uploaded</span>
                        )}

                        {app.portal_url ? (
                          <a
                            href={app.portal_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-indigo-600 hover:text-indigo-800 hover:underline"
                          >
                            Status portal
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        ) : (
                          <button
                            type="button"
                            onClick={() => onEdit(app)}
                            className="w-fit text-[11px] text-slate-400 hover:text-indigo-600 hover:underline"
                          >
                            + Add portal link
                          </button>
                        )}
                      </div>
                    </td>

                    <td className="px-4 py-3.5 align-top text-left">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          disabled={isUploading}
                          onClick={() => triggerRowUpload(app.id)}
                          className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                        >
                          <Upload className="h-3.5 w-3.5" />
                          {isUploading ? "Indexing..." : app.jd_filename ? "Replace JD" : "Upload JD"}
                        </button>
                        <button
                          type="button"
                          onClick={() => onEdit(app)}
                          className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1.5 text-xs font-medium ${
                            app.needs_review
                              ? "bg-rose-600 text-white hover:bg-rose-700"
                              : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                          }`}
                        >
                          <Pencil className="h-3.5 w-3.5" />
                          {app.needs_review ? "Review" : "Edit"}
                        </button>
                      </div>
                    </td>
                  </tr>

                  {isExpanded && (
                    <tr className="bg-slate-50/90">
                      <td colSpan={6} className="px-6 py-4">
                        <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
                          <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
                            <div className="flex items-start gap-2">
                              <MapPin className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />
                              <div className="min-w-0">
                                <div className="text-[11px] font-medium uppercase tracking-wide text-slate-400">
                                  Workplace Location
                                </div>
                                <div className="mt-0.5 break-words font-medium text-slate-800">
                                  {app.location || "Not specified"}
                                </div>
                              </div>
                            </div>

                            <div className="flex items-start gap-2">
                              <Hash className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />
                              <div className="min-w-0">
                                <div className="text-[11px] font-medium uppercase tracking-wide text-slate-400">
                                  Requisition / Job ID
                                </div>
                                <div className="mt-0.5 break-words font-medium text-slate-800">
                                  {app.job_id || "—"}
                                </div>
                              </div>
                            </div>

                            <div className="flex items-start gap-2">
                              <Mail className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />
                              <div className="min-w-0">
                                <div className="text-[11px] font-medium uppercase tracking-wide text-slate-400">
                                  Linked Emails
                                </div>
                                <div className="mt-0.5 font-medium text-slate-800">
                                  {app.email_count} email{app.email_count === 1 ? "" : "s"}
                                </div>
                              </div>
                            </div>
                          </div>

                          <div className="border-t border-slate-100 pt-3">
                            <div className="flex items-start gap-2 text-xs">
                              <StickyNote className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" />
                              <div className="min-w-0 flex-1">
                                <div className="text-[11px] font-medium uppercase tracking-wide text-slate-400">
                                  Memo
                                </div>
                                {app.memo ? (
                                  <p className="mt-0.5 whitespace-pre-wrap break-words text-slate-700">
                                    {app.memo}
                                  </p>
                                ) : (
                                  <button
                                    type="button"
                                    onClick={() => onEdit(app)}
                                    className="mt-0.5 text-[11px] text-slate-400 hover:text-indigo-600 hover:underline"
                                  >
                                    + Add a memo
                                  </button>
                                )}
                              </div>
                            </div>
                          </div>

                          {app.emails.length > 0 && (
                            <div className="border-t border-slate-100 pt-3">
                              <div className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                                Email Activity ({app.emails.length})
                              </div>
                              <div className="space-y-1.5">
                                {app.emails.map((email) => (
                                  <div
                                    key={email.id}
                                    className={`flex flex-col gap-1 rounded-lg border px-3 py-2 text-xs sm:flex-row sm:items-center sm:justify-between ${
                                      email.needs_review
                                        ? "border-rose-200 bg-rose-50/60"
                                        : "border-slate-200 bg-slate-50/70"
                                    }`}
                                  >
                                    <div className="min-w-0">
                                      <div className="truncate font-medium text-slate-800">
                                        {email.subject}
                                      </div>
                                      <div className="truncate text-[11px] text-slate-500">
                                        {email.received_at.slice(0, 10)} ·{" "}
                                        {email.sender ?? "Unknown sender"}
                                      </div>
                                    </div>
                                    <span
                                      className={`w-fit shrink-0 rounded px-2 py-0.5 text-[11px] font-medium ${
                                        email.confidence_score < 0.75
                                          ? "bg-rose-100 text-rose-700"
                                          : "bg-emerald-100 text-emerald-700"
                                      }`}
                                    >
                                      {email.category} · {Math.round(email.confidence_score * 100)}%
                                    </span>
                                  </div>
                                ))}
                              </div>
                            </div>
                          )}
                        </div>
                      </td>
                    </tr>
                  )}
                  </Fragment>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {!loading && applications.length > 0 && (
        <div className="flex flex-col gap-2 border-t border-slate-200 bg-slate-50/70 px-4 py-3 text-xs text-slate-600 sm:flex-row sm:items-center sm:justify-between">
          <div>
            Showing <span className="font-semibold text-slate-900">{rangeStart}</span>–
            <span className="font-semibold text-slate-900">{rangeEnd}</span> of{" "}
            <span className="font-semibold text-slate-900">{applications.length}</span>{" "}
            application{applications.length === 1 ? "" : "s"}
          </div>

          <div className="flex items-center gap-3">
            <label className="inline-flex items-center gap-1.5">
              <span className="text-slate-500">Rows:</span>
              <select
                aria-label="Applications per page"
                value={pageSize}
                onChange={(e) => setPageSize(Number(e.target.value))}
                className="h-8 rounded-md border border-slate-300 bg-white px-2 text-xs font-medium text-slate-700 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              >
                <option value={10}>10</option>
                <option value={25}>25</option>
                <option value={50}>50</option>
                <option value={100}>100</option>
              </select>
            </label>

            <div className="inline-flex items-center gap-1">
              <button
                type="button"
                disabled={safePage <= 1}
                onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                className="inline-flex h-8 items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                Prev
              </button>
              <span className="px-2 text-xs font-medium text-slate-700">
                Page {safePage} of {totalPages}
              </span>
              <button
                type="button"
                disabled={safePage >= totalPages}
                onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                className="inline-flex h-8 items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Next
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
