import { Fragment, useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeftRight,
  Briefcase,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Mail,
  Search,
  X,
  XCircle,
} from "lucide-react";
import type { AppRoute } from "../App";
import { fetchApplications, fetchEmails, updateEmail } from "../api";
import { ReassignEmailModal } from "../components/ReassignEmailModal";
import { StatusBadge } from "../components/StatusBadge";
import type { Application, EmailDetail, EmailUpdate } from "../types";

const EMAIL_FILTER_TABS = [
  "All",
  "Needs Review",
  "Applied",
  "Assessment",
  "Interview",
  "Rejected",
  "Other",
] as const;

interface EmailsPageProps {
  onNavigate: (route: AppRoute) => void;
}

export function EmailsPage({ onNavigate }: EmailsPageProps) {
  const [emails, setEmails] = useState<EmailDetail[]>([]);
  const [allEmails, setAllEmails] = useState<EmailDetail[]>([]);
  const [applications, setApplications] = useState<Application[]>([]);
  const [categoryFilter, setCategoryFilter] = useState<string>("All");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(true);
  const [pageSize, setPageSize] = useState<number>(25);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set());
  const [editingEmail, setEditingEmail] = useState<EmailDetail | null>(null);
  const [notice, setNotice] = useState<{ type: "success" | "error"; message: string } | null>(
    null
  );

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [filteredEmails, fullEmails, allApps] = await Promise.all([
        fetchEmails({ category: categoryFilter, search: searchQuery }),
        fetchEmails(),
        fetchApplications(),
      ]);
      setEmails(filteredEmails);
      setAllEmails(fullEmails);
      setApplications(allApps);
    } catch (err) {
      setNotice({
        type: "error",
        message: err instanceof Error ? err.message : "Failed to load fetched emails.",
      });
    } finally {
      setLoading(false);
    }
  }, [categoryFilter, searchQuery]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    setCurrentPage(1);
  }, [categoryFilter, searchQuery, pageSize]);

  const toggleExpanded = (emailId: number) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(emailId)) next.delete(emailId);
      else next.add(emailId);
      return next;
    });
  };

  const handleSaveReassignment = async (emailId: number, payload: EmailUpdate) => {
    const updated = await updateEmail(emailId, payload);
    setNotice({
      type: "success",
      message: `Assigned "${updated.subject}" to ${updated.application_company ?? "application"} — ${updated.application_role ?? ""} (${updated.category}).`,
    });
    await loadData();
  };

  const needsReviewCount = allEmails.filter((e) => e.needs_review).length;
  const totalPages = Math.max(1, Math.ceil(emails.length / pageSize));
  const safePage = Math.min(currentPage, totalPages);
  const startIdx = (safePage - 1) * pageSize;
  const paginatedEmails = emails.slice(startIdx, startIdx + pageSize);
  const rangeStart = emails.length === 0 ? 0 : startIdx + 1;
  const rangeEnd = Math.min(startIdx + pageSize, emails.length);

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-[1440px] flex-col gap-3 px-4 py-4 sm:px-6 xl:grid xl:grid-cols-[1fr_auto_1fr] xl:items-center xl:gap-4">
          <div className="flex min-w-0 items-center gap-3 xl:justify-self-start">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-900 text-white shadow-sm">
              <Mail className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <h1 className="text-lg font-bold tracking-tight text-slate-900">
                Fetched Emails Manager
              </h1>
              <p className="text-xs text-slate-500">
                Inspect synced Gmail messages and reassign mislinked emails to any job application
              </p>
            </div>
          </div>

          <nav
            aria-label="Primary views"
            className="inline-flex h-9 w-fit items-center self-center rounded-lg border border-slate-200 bg-slate-100 p-1 text-xs font-medium xl:justify-self-center"
          >
            <button
              type="button"
              onClick={() => onNavigate("/")}
              className="inline-flex h-full items-center justify-center gap-1.5 rounded-md px-3 leading-none text-slate-600 transition hover:text-slate-900"
            >
              <Briefcase className="h-3.5 w-3.5 shrink-0" />
              <span>Applications</span>
            </button>
            <button
              type="button"
              onClick={() => onNavigate("/emails")}
              className="inline-flex h-full items-center justify-center gap-1.5 rounded-md bg-white px-3 leading-none text-slate-900 shadow-sm transition"
            >
              <Mail className="h-3.5 w-3.5 shrink-0" />
              <span>Emails</span>
            </button>
          </nav>

          <div className="flex items-center gap-3 text-xs text-slate-600 xl:justify-self-end">
            <span className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-medium">
              {allEmails.length} fetched email{allEmails.length === 1 ? "" : "s"}
            </span>
            {needsReviewCount > 0 && (
              <span className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 font-semibold text-rose-700">
                {needsReviewCount} needs review
              </span>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1440px] space-y-5 px-4 py-6 sm:px-6">
        {notice && (
          <div
            className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium ${
              notice.type === "success"
                ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                : "border-rose-200 bg-rose-50 text-rose-800"
            }`}
          >
            <div className="flex items-center gap-2">
              {notice.type === "success" ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              ) : (
                <XCircle className="h-4 w-4 shrink-0 text-rose-600" />
              )}
              <span>{notice.message}</span>
            </div>
            <button
              type="button"
              onClick={() => setNotice(null)}
              className="text-xs underline opacity-75 hover:opacity-100"
            >
              Dismiss
            </button>
          </div>
        )}

        <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="flex flex-col gap-3 border-b border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="relative flex-1 sm:max-w-sm">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search subject, sender, company, role, or body..."
                className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-8 text-sm text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              />
              {searchQuery && (
                <button
                  type="button"
                  aria-label="Clear email search"
                  onClick={() => setSearchQuery("")}
                  className="absolute right-2 top-2 rounded-md p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              {EMAIL_FILTER_TABS.map((tab) => {
                const active = categoryFilter === tab;
                const isReview = tab === "Needs Review";
                return (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setCategoryFilter(tab)}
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

          <div className="overflow-x-auto">
            <table className="w-full min-w-[920px] table-fixed divide-y divide-slate-200 text-left text-sm">
              <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="w-[11%] px-4 py-3 text-left">Received</th>
                  <th className="w-[32%] px-4 py-3 text-left">Email Subject &amp; Sender</th>
                  <th className="w-[17%] px-4 py-3 text-left">Category &amp; AI</th>
                  <th className="w-[27%] px-4 py-3 text-left">Assigned Job Application</th>
                  <th className="w-[13%] px-4 py-3 text-left">Action</th>
                </tr>
              </thead>

              <tbody className="divide-y divide-slate-100 bg-white">
                {loading ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-10 text-center text-sm text-slate-500">
                      Loading fetched emails...
                    </td>
                  </tr>
                ) : emails.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-10 text-center text-sm text-slate-500">
                      No fetched emails match your current filter.
                    </td>
                  </tr>
                ) : (
                  paginatedEmails.map((email) => {
                    const isExpanded = expandedIds.has(email.id);
                    return (
                      <Fragment key={email.id}>
                        <tr
                          className={`transition hover:bg-slate-50/80 ${
                            email.needs_review ? "bg-rose-50/30" : ""
                          } ${isExpanded ? "bg-indigo-50/30" : ""}`}
                        >
                          <td className="whitespace-nowrap px-4 py-3.5 align-top text-xs text-slate-600">
                            {email.received_at.slice(0, 10)}
                          </td>

                          <td className="px-4 py-3.5 align-top">
                            <div className="min-w-0 break-words">
                              <button
                                type="button"
                                onClick={() => toggleExpanded(email.id)}
                                aria-expanded={isExpanded}
                                className="group inline-flex items-start gap-1 text-left text-xs font-semibold text-slate-900 hover:text-indigo-700"
                              >
                                {isExpanded ? (
                                  <ChevronDown className="mt-0.5 h-3.5 w-3.5 shrink-0 text-indigo-600" />
                                ) : (
                                  <ChevronRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400 group-hover:text-indigo-600" />
                                )}
                                <span className="line-clamp-2 underline-offset-2 group-hover:underline">
                                  {email.subject}
                                </span>
                              </button>
                              <div className="mt-0.5 truncate pl-4 text-[11px] text-slate-500">
                                {email.sender ?? "Unknown sender"}
                              </div>
                            </div>
                          </td>

                          <td className="px-4 py-3.5 align-top">
                            <div className="grid grid-cols-[6rem_auto] items-center gap-2">
                              <span className="w-fit rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                                {email.category}
                              </span>
                              <span
                                className={`w-fit rounded px-1.5 py-0.5 text-[11px] font-medium tabular-nums ${
                                  email.confidence_score < 0.75 || email.needs_review
                                    ? "bg-rose-100 text-rose-700"
                                    : "bg-emerald-100 text-emerald-700"
                                }`}
                              >
                                {Math.round(email.confidence_score * 100)}%
                              </span>
                            </div>
                          </td>

                          <td className="px-4 py-3.5 align-top text-xs">
                            {email.application_id ? (
                              <div className="min-w-0 break-words">
                                <div className="font-semibold text-slate-900">
                                  {email.application_role}
                                </div>
                                <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-600">
                                  <span>{email.application_company}</span>
                                  {email.application_status && (
                                    <StatusBadge status={email.application_status} />
                                  )}
                                </div>
                              </div>
                            ) : (
                              <span className="text-slate-400">Unlinked</span>
                            )}
                          </td>

                          <td className="px-4 py-3.5 align-top text-left">
                            <button
                              type="button"
                              onClick={() => setEditingEmail(email)}
                              className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                            >
                              <ArrowLeftRight className="h-3.5 w-3.5" />
                              Reassign
                            </button>
                          </td>
                        </tr>

                        {isExpanded && (
                          <tr className="bg-slate-50/90">
                            <td colSpan={5} className="px-6 py-4">
                              <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs shadow-xs">
                                <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                                  Sanitized Email Preview (gmail_id: {email.gmail_id})
                                </div>
                                <p className="whitespace-pre-wrap break-words leading-relaxed text-slate-700">
                                  {email.body_preview}
                                </p>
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

          {!loading && emails.length > 0 && (
            <div className="flex flex-col gap-2 border-t border-slate-200 bg-slate-50/70 px-4 py-3 text-xs text-slate-600 sm:flex-row sm:items-center sm:justify-between">
              <div>
                Showing <span className="font-semibold text-slate-900">{rangeStart}</span>–
                <span className="font-semibold text-slate-900">{rangeEnd}</span> of{" "}
                <span className="font-semibold text-slate-900">{emails.length}</span> email
                {emails.length === 1 ? "" : "s"}
              </div>

              <div className="flex items-center gap-3">
                <label className="inline-flex items-center gap-1.5">
                  <span className="text-slate-500">Rows:</span>
                  <select
                    aria-label="Emails per page"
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
      </main>

      {editingEmail && (
        <ReassignEmailModal
          email={editingEmail}
          applications={applications}
          onClose={() => setEditingEmail(null)}
          onSave={handleSaveReassignment}
        />
      )}
    </div>
  );
}
