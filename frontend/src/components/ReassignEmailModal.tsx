import { useMemo, useState, type FormEvent } from "react";
import { AlertCircle, CheckCircle2, ChevronDown, Link2, Search, X } from "lucide-react";
import type { Application, EmailCategory, EmailDetail, EmailUpdate } from "../types";

const EMAIL_CATEGORIES: EmailCategory[] = [
  "Applied",
  "Assessment",
  "Interview",
  "Rejected",
  "Other",
];

interface ReassignEmailModalProps {
  email: EmailDetail;
  applications: Application[];
  onClose: () => void;
  onSave: (emailId: number, payload: EmailUpdate) => Promise<void>;
}

export function ReassignEmailModal({
  email,
  applications,
  onClose,
  onSave,
}: ReassignEmailModalProps) {
  const [selectedAppId, setSelectedAppId] = useState<number | null>(email.application_id);
  const [category, setCategory] = useState<EmailCategory>(email.category);
  const [markReviewed, setMarkReviewed] = useState<boolean>(email.needs_review);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const sortedApps = useMemo(() => {
    const curCompany = (email.application_company ?? "").toLowerCase();
    return [...applications].sort((a, b) => {
      // Surface same-company or current application first for quick correction.
      const aMatch = curCompany && a.company.toLowerCase().includes(curCompany) ? 0 : 1;
      const bMatch = curCompany && b.company.toLowerCase().includes(curCompany) ? 0 : 1;
      if (aMatch !== bMatch) return aMatch - bMatch;
      return a.company.localeCompare(b.company);
    });
  }, [applications, email.application_company]);

  const filteredApps = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return sortedApps;
    return sortedApps.filter(
      (a) =>
        a.company.toLowerCase().includes(q) ||
        a.role.toLowerCase().includes(q) ||
        (a.job_id ?? "").toLowerCase().includes(q)
    );
  }, [sortedApps, query]);

  const selectedApp = useMemo(
    () => applications.find((a) => a.id === selectedAppId) ?? null,
    [applications, selectedAppId]
  );

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedAppId) {
      setError("Please select a target job application.");
      return;
    }
    setError(null);
    setSaving(true);
    try {
      await onSave(email.id, {
        application_id: selectedAppId,
        category,
        mark_reviewed: email.needs_review ? markReviewed : true,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update email.");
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
              Reassign &amp; Classify Email
            </h2>
            <p className="text-xs text-slate-500">
              Move this fetched email to the right job application or correct its AI category.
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

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-xs">
            <div className="font-semibold text-slate-900">{email.subject}</div>
            <div className="mt-0.5 text-[11px] text-slate-500">
              {email.received_at.slice(0, 10)} · {email.sender ?? "Unknown sender"} · AI confidence{" "}
              {Math.round(email.confidence_score * 100)}%
            </div>
            <p className="mt-2 max-h-28 overflow-y-auto whitespace-pre-wrap break-words rounded border border-slate-200 bg-white p-2.5 text-[11px] text-slate-700">
              {email.body_preview}
            </p>
          </div>

          <div className="space-y-2">
            <label className="block text-xs font-medium text-slate-700">
              Assigned Job Application
            </label>

            <button
              type="button"
              onClick={() => setPickerOpen((open) => !open)}
              className="flex w-full min-w-0 items-center justify-between gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-left text-xs text-slate-800 hover:bg-slate-50 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            >
              <span className="min-w-0 flex-1">
                {selectedApp ? (
                  <span className="block break-words">
                    <span className="font-semibold text-slate-900">{selectedApp.role}</span>{" "}
                    <span className="text-slate-500">({selectedApp.status})</span>
                    <span className="block line-clamp-2 text-[11px] text-slate-600">
                      {selectedApp.company}
                      {selectedApp.job_id ? ` · ${selectedApp.job_id}` : ""}
                    </span>
                  </span>
                ) : (
                  <span className="text-slate-500">Select target job application...</span>
                )}
              </span>
              <ChevronDown
                className={`h-4 w-4 shrink-0 text-slate-400 transition ${
                  pickerOpen ? "rotate-180" : ""
                }`}
              />
            </button>

            {pickerOpen && (
              <div className="overflow-hidden rounded-lg border border-slate-300 bg-white shadow-sm">
                <div className="relative border-b border-slate-200 p-2">
                  <Search className="pointer-events-none absolute left-4 top-4 h-3.5 w-3.5 text-slate-400" />
                  <input
                    type="text"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder="Filter by company, role, or job ID..."
                    className="w-full rounded-md border border-slate-200 py-1.5 pl-7 pr-2.5 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                  />
                </div>
                <div className="max-h-48 divide-y divide-slate-100 overflow-y-auto">
                  {filteredApps.length === 0 ? (
                    <div className="px-3 py-3 text-center text-xs text-slate-500">
                      No matching job applications.
                    </div>
                  ) : (
                    filteredApps.map((app) => {
                      const isSelected = app.id === selectedAppId;
                      return (
                        <button
                          key={app.id}
                          type="button"
                          onClick={() => {
                            setSelectedAppId(app.id);
                            setPickerOpen(false);
                          }}
                          className={`block w-full px-3 py-2 text-left text-xs transition hover:bg-indigo-50/70 ${
                            isSelected ? "bg-indigo-50" : "bg-white"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-slate-900">{app.company}</span>
                            <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                              {app.status}
                            </span>
                          </div>
                          <div className="mt-0.5 line-clamp-2 break-words text-[11px] text-slate-600">
                            {app.role}
                            {app.job_id ? ` · ${app.job_id}` : ""}
                          </div>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-slate-700">Email Category</label>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value as EmailCategory)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              >
                {EMAIL_CATEGORIES.map((cat) => (
                  <option key={cat} value={cat}>
                    {cat}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {email.needs_review && (
            <label className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-xs text-emerald-900">
              <input
                type="checkbox"
                checked={markReviewed}
                onChange={(e) => setMarkReviewed(e.target.checked)}
                className="h-4 w-4 rounded border-emerald-400 text-emerald-600 focus:ring-emerald-500"
              />
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              <span>Mark this email as human-reviewed (clears Needs Review flag)</span>
            </label>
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
              disabled={saving || !selectedAppId}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
            >
              <Link2 className="h-3.5 w-3.5" />
              {saving ? "Saving..." : "Save Reassignment"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
