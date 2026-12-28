import { useMemo, useState, type FormEvent } from "react";
import { AlertCircle, CheckCircle2, ChevronDown, ExternalLink, GitMerge, Search, X } from "lucide-react";
import type {
  Application,
  ApplicationStatus,
  ApplicationUpdate,
  SalarySource,
} from "../types";

const ALL_STATUSES: ApplicationStatus[] = [
  "Applied",
  "Assessment",
  "Interview",
  "Offer",
  "Rejected",
  "Declined",
  "Needs Review",
];

const SALARY_SOURCES: SalarySource[] = ["Company", "User Expected", "None"];

interface EditApplicationModalProps {
  application: Application;
  allApplications: Application[];
  onClose: () => void;
  onSave: (applicationId: number, payload: ApplicationUpdate) => Promise<void>;
  onMerge: (sourceId: number, targetId: number) => Promise<void>;
}

export function EditApplicationModal({
  application,
  allApplications,
  onClose,
  onSave,
  onMerge,
}: EditApplicationModalProps) {
  const [company, setCompany] = useState(application.company);
  const [role, setRole] = useState(application.role);
  const [jobId, setJobId] = useState(application.job_id ?? "");
  const [status, setStatus] = useState<ApplicationStatus>(application.status);
  const [salaryMin, setSalaryMin] = useState(
    application.salary_min !== null ? String(application.salary_min) : ""
  );
  const [salaryMax, setSalaryMax] = useState(
    application.salary_max !== null ? String(application.salary_max) : ""
  );
  const [salarySource, setSalarySource] = useState<SalarySource>(application.salary_source);
  const [portalUrl, setPortalUrl] = useState(application.portal_url ?? "");
  const [location, setLocation] = useState(application.location ?? "");
  const [markReviewed, setMarkReviewed] = useState(application.needs_review);
  const [mergeTargetId, setMergeTargetId] = useState<number | null>(null);
  const [mergePickerOpen, setMergePickerOpen] = useState(false);
  const [mergeQuery, setMergeQuery] = useState("");
  const [merging, setMerging] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const mergeCandidates = useMemo(() => {
    const currentRole = application.role.trim().toLowerCase();
    return allApplications
      .filter((a) => a.id !== application.id)
      .sort((a, b) => {
        // Put exact or overlapping role matches right at the top for fast selection.
        const aSameRole = a.role.trim().toLowerCase() === currentRole ? 0 : 1;
        const bSameRole = b.role.trim().toLowerCase() === currentRole ? 0 : 1;
        if (aSameRole !== bSameRole) return aSameRole - bSameRole;
        return a.company.localeCompare(b.company);
      });
  }, [allApplications, application.id, application.role]);

  const filteredMergeCandidates = useMemo(() => {
    const q = mergeQuery.trim().toLowerCase();
    if (!q) return mergeCandidates;
    return mergeCandidates.filter(
      (a) =>
        a.company.toLowerCase().includes(q) ||
        a.role.toLowerCase().includes(q) ||
        (a.job_id ?? "").toLowerCase().includes(q)
    );
  }, [mergeCandidates, mergeQuery]);

  const selectedMergeTarget = useMemo(
    () => mergeCandidates.find((a) => a.id === mergeTargetId) ?? null,
    [mergeCandidates, mergeTargetId]
  );

  const handleMergeClick = async () => {
    if (!mergeTargetId) return;
    setError(null);
    setMerging(true);
    try {
      await onMerge(application.id, mergeTargetId);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to merge applications.");
    } finally {
      setMerging(false);
    }
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSaving(true);
    try {
      const parsedMin = salaryMin.trim() ? Number(salaryMin.trim()) : null;
      const parsedMax = salaryMax.trim() ? Number(salaryMax.trim()) : null;

      const payload: ApplicationUpdate = {
        company: company.trim(),
        role: role.trim(),
        job_id: jobId.trim() || null,
        status,
        salary_min: Number.isFinite(parsedMin) ? parsedMin : null,
        salary_max: Number.isFinite(parsedMax) ? parsedMax : null,
        salary_source: salarySource,
        portal_url: portalUrl.trim() || null,
        location: location.trim() || null,
        mark_reviewed: markReviewed,
      };
      await onSave(application.id, payload);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save changes.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-x-hidden overflow-y-auto rounded-2xl bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Review &amp; Edit Application
            </h2>
            <p className="text-xs text-slate-500">
              Human-in-the-loop override for AI-extracted metadata &amp; status portal link.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4 px-6 py-5">
          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-slate-700">Company</label>
              <input
                type="text"
                required
                value={company}
                onChange={(e) => setCompany(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">Role / Job Title</label>
              <input
                type="text"
                required
                value={role}
                onChange={(e) => setRole(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">Status</label>
              <select
                value={status}
                onChange={(e) => setStatus(e.target.value as ApplicationStatus)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              >
                {ALL_STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">
                Requisition / Job ID
              </label>
              <input
                type="text"
                value={jobId}
                onChange={(e) => setJobId(e.target.value)}
                placeholder="e.g. REQ-88421"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">
              Workplace Location (auto-extracted from JD or manual)
            </label>
            <input
              type="text"
              value={location}
              onChange={(e) => setLocation(e.target.value)}
              placeholder="e.g. Seattle, WA (Hybrid) or Remote (US)"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">
              Application Status Portal URL (optional)
            </label>
            <div className="mt-1 flex items-center gap-2">
              <input
                type="url"
                value={portalUrl}
                onChange={(e) => setPortalUrl(e.target.value)}
                placeholder="https://company.myworkdayjobs.com/careers/status"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              />
              {portalUrl.startsWith("http") && (
                <a
                  href={portalUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Open
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label className="block text-xs font-medium text-slate-700">Salary Min ($)</label>
              <input
                type="number"
                min={0}
                value={salaryMin}
                onChange={(e) => setSalaryMin(e.target.value)}
                placeholder="130000"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">Salary Max ($)</label>
              <input
                type="number"
                min={0}
                value={salaryMax}
                onChange={(e) => setSalaryMax(e.target.value)}
                placeholder="155000"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">Salary Source</label>
              <select
                value={salarySource}
                onChange={(e) => setSalarySource(e.target.value as SalarySource)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              >
                {SALARY_SOURCES.map((src) => (
                  <option key={src} value={src}>
                    {src}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {application.needs_review && (
            <label className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-xs text-emerald-900">
              <input
                type="checkbox"
                checked={markReviewed}
                onChange={(e) => setMarkReviewed(e.target.checked)}
                className="h-4 w-4 rounded border-emerald-400 text-emerald-600 focus:ring-emerald-500"
              />
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              <span>
                Mark low-confidence emails as human-reviewed and clear the Needs Review flag
              </span>
            </label>
          )}

          {application.emails.length > 0 && (
            <div className="border-t border-slate-200 pt-4">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Linked Emails ({application.emails.length})
              </h3>
              <div className="mt-2 max-h-40 space-y-2 overflow-y-auto pr-1">
                {application.emails.map((email) => (
                  <div
                    key={email.id}
                    className={`rounded-lg border px-3 py-2 text-xs ${
                      email.needs_review
                        ? "border-rose-200 bg-rose-50/70"
                        : "border-slate-200 bg-slate-50"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-medium text-slate-800">{email.subject}</span>
                      <span
                        className={`shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium ${
                          email.confidence_score < 0.75
                            ? "bg-rose-100 text-rose-700"
                            : "bg-emerald-100 text-emerald-700"
                        }`}
                      >
                        {email.category} · {Math.round(email.confidence_score * 100)}%
                      </span>
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-500">
                      {email.received_at.slice(0, 10)} · {email.sender ?? "Unknown sender"}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {mergeCandidates.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-3.5">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-950">
                <GitMerge className="h-4 w-4 text-amber-700" />
                <span>Duplicate row? Merge into another application</span>
              </div>
              <p className="mt-1 text-[11px] text-amber-800">
                Moves all emails, JD, and missing dates/fields from{" "}
                <span className="font-medium">
                  {application.company} — {application.role}
                </span>{" "}
                into the selected target application, then removes this duplicate row.
              </p>
              <div className="mt-2.5 space-y-2">
                <div className="flex min-w-0 flex-col gap-2 sm:flex-row sm:items-start">
                  <button
                    type="button"
                    onClick={() => setMergePickerOpen((open) => !open)}
                    className="flex min-w-0 flex-1 items-center justify-between gap-2 rounded-lg border border-amber-300 bg-white px-3 py-2 text-left text-xs text-slate-800 hover:bg-amber-50/40 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                  >
                    <span className="min-w-0 flex-1">
                      {selectedMergeTarget ? (
                        <span className="block break-words">
                          <span className="font-semibold text-slate-900">
                            {selectedMergeTarget.company}
                          </span>{" "}
                          <span className="text-slate-500">({selectedMergeTarget.status})</span>
                          <span className="block line-clamp-2 text-[11px] text-slate-600">
                            {selectedMergeTarget.role}
                          </span>
                        </span>
                      ) : (
                        <span className="text-slate-500">Select target application...</span>
                      )}
                    </span>
                    <ChevronDown
                      className={`h-4 w-4 shrink-0 text-slate-400 transition ${
                        mergePickerOpen ? "rotate-180" : ""
                      }`}
                    />
                  </button>

                  <button
                    type="button"
                    disabled={!mergeTargetId || merging || saving}
                    onClick={() => void handleMergeClick()}
                    className="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-amber-600 px-3.5 text-xs font-semibold text-white shadow-sm hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <GitMerge className="h-3.5 w-3.5" />
                    {merging ? "Merging..." : "Merge Row"}
                  </button>
                </div>

                {mergePickerOpen && (
                  <div className="overflow-hidden rounded-lg border border-amber-300 bg-white shadow-sm">
                    <div className="relative border-b border-slate-200 p-2">
                      <Search className="pointer-events-none absolute left-4 top-4 h-3.5 w-3.5 text-slate-400" />
                      <input
                        type="text"
                        value={mergeQuery}
                        onChange={(e) => setMergeQuery(e.target.value)}
                        placeholder="Filter by company, role, or job ID..."
                        className="w-full rounded-md border border-slate-200 py-1.5 pl-7 pr-2.5 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                      />
                    </div>
                    <div className="max-h-44 divide-y divide-slate-100 overflow-y-auto">
                      {filteredMergeCandidates.length === 0 ? (
                        <div className="px-3 py-3 text-center text-xs text-slate-500">
                          No matching applications.
                        </div>
                      ) : (
                        filteredMergeCandidates.map((cand) => {
                          const selected = cand.id === mergeTargetId;
                          return (
                            <button
                              key={cand.id}
                              type="button"
                              onClick={() => {
                                setMergeTargetId(cand.id);
                                setMergePickerOpen(false);
                              }}
                              className={`block w-full px-3 py-2 text-left text-xs transition hover:bg-amber-50 ${
                                selected ? "bg-amber-100/70" : "bg-white"
                              }`}
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-semibold text-slate-900">{cand.company}</span>
                                <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                                  {cand.status}
                                </span>
                              </div>
                              <div className="mt-0.5 line-clamp-2 break-words text-[11px] text-slate-600">
                                {cand.role}
                              </div>
                            </button>
                          );
                        })
                      )}
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}

          <div className="flex items-center justify-end gap-2 border-t border-slate-200 pt-4">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
            >
              {saving ? "Saving..." : "Save Changes"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
