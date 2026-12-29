import { useMemo, useState, type FormEvent } from "react";
import { AlertCircle, CheckCircle2, Link2, Trash2, X } from "lucide-react";
import { useEscapeKey } from "../hooks/useEscapeKey";
import type { Application, EmailCategory, EmailDetail, EmailUpdate } from "../types";
import { ApplicationPicker } from "./ApplicationPicker";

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
  onDelete: (email: EmailDetail) => Promise<void>;
}

export function ReassignEmailModal({
  email,
  applications,
  onClose,
  onSave,
  onDelete,
}: ReassignEmailModalProps) {
  const [selectedAppId, setSelectedAppId] = useState<number | null>(email.application_id);
  const [category, setCategory] = useState<EmailCategory>(email.category);
  const [markReviewed, setMarkReviewed] = useState<boolean>(email.needs_review);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEscapeKey(onClose, saving || deleting);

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

  const handleDeleteClick = async () => {
    setError(null);
    setDeleting(true);
    try {
      await onDelete(email);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete email.");
    } finally {
      setDeleting(false);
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

            <ApplicationPicker
              applications={sortedApps}
              selectedId={selectedAppId}
              onChange={setSelectedAppId}
              placeholder="Select target job application..."
              ariaLabel="Assigned job application"
              tone="indigo"
              dropdownMode="inline"
              disabled={saving}
            />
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

          <div className="space-y-2 border-t border-slate-200 pt-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {confirmingDelete ? (
                  <>
                    <button
                      type="button"
                      disabled={deleting || saving}
                      onClick={() => void handleDeleteClick()}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-2 text-xs font-semibold text-white shadow-sm hover:bg-rose-700 disabled:opacity-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      {deleting ? "Deleting..." : "Confirm Delete"}
                    </button>
                    <button
                      type="button"
                      disabled={deleting}
                      onClick={() => setConfirmingDelete(false)}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    >
                      Keep
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => setConfirmingDelete(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700 hover:bg-rose-100 disabled:opacity-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Delete Email
                  </button>
                )}
              </div>

              <div className="ml-auto flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  disabled={saving || deleting}
                  onClick={onClose}
                  className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={saving || deleting || !selectedAppId}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
                >
                  <Link2 className="h-3.5 w-3.5" />
                  {saving ? "Saving..." : "Save Reassignment"}
                </button>
              </div>
            </div>

            {confirmingDelete && (
              <p className="text-[11px] text-rose-700">
                Removes this email from your local tracker (unlabel in Gmail to avoid re-syncing it).
              </p>
            )}
          </div>
        </form>
      </div>
    </div>
  );
}
