import { useState, type FormEvent } from "react";
import { AlertCircle, CheckCircle2, ExternalLink, X } from "lucide-react";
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
  onClose: () => void;
  onSave: (applicationId: number, payload: ApplicationUpdate) => Promise<void>;
}

export function EditApplicationModal({
  application,
  onClose,
  onSave,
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
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white shadow-xl">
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
