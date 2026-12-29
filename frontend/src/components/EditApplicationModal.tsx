import { useMemo, useState, type FormEvent } from "react";
import { AlertCircle, CheckCircle2, GitMerge, Trash2, X } from "lucide-react";
import { useEscapeKey } from "../hooks/useEscapeKey";
import type { Application, ApplicationUpdate } from "../types";
import {
  ApplicationFormFields,
  type ApplicationFormValues,
} from "./ApplicationFormFields";
import { ApplicationPicker } from "./ApplicationPicker";

interface EditApplicationModalProps {
  application: Application;
  allApplications: Application[];
  onClose: () => void;
  onSave: (applicationId: number, payload: ApplicationUpdate) => Promise<void>;
  onMerge: (sourceId: number, targetId: number) => Promise<void>;
  onDelete: (application: Application) => Promise<void>;
}

export function EditApplicationModal({
  application,
  allApplications,
  onClose,
  onSave,
  onMerge,
  onDelete,
}: EditApplicationModalProps) {
  const [values, setValues] = useState<ApplicationFormValues>({
    company: application.company,
    role: application.role,
    status: application.status,
    jobId: application.job_id ?? "",
    appliedDate: application.applied_date ? application.applied_date.slice(0, 10) : "",
    location: application.location ?? "",
    portalUrl: application.portal_url ?? "",
    salaryMin: application.salary_min !== null ? String(application.salary_min) : "",
    salaryMax: application.salary_max !== null ? String(application.salary_max) : "",
    salarySource: application.salary_source,
    memo: application.memo ?? "",
  });
  const [markReviewed, setMarkReviewed] = useState(application.needs_review);
  const [mergeTargetId, setMergeTargetId] = useState<number | null>(null);
  const [merging, setMerging] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEscapeKey(onClose, saving || merging || deleting);

  const updateField = <K extends keyof ApplicationFormValues>(
    field: K,
    value: ApplicationFormValues[K]
  ) => {
    setValues((prev) => ({ ...prev, [field]: value }));
  };

  const mergeCandidates = useMemo(() => {
    const currentRole = application.role.trim().toLowerCase();
    return allApplications
      .filter((a) => a.id !== application.id)
      .sort((a, b) => {
        const aSameRole = a.role.trim().toLowerCase() === currentRole ? 0 : 1;
        const bSameRole = b.role.trim().toLowerCase() === currentRole ? 0 : 1;
        if (aSameRole !== bSameRole) return aSameRole - bSameRole;
        return a.company.localeCompare(b.company);
      });
  }, [allApplications, application.id, application.role]);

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

  const handleDeleteClick = async () => {
    setError(null);
    setDeleting(true);
    try {
      await onDelete(application);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete application.");
    } finally {
      setDeleting(false);
    }
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSaving(true);
    try {
      const parsedMin = values.salaryMin.trim() ? Number(values.salaryMin.trim()) : null;
      const parsedMax = values.salaryMax.trim() ? Number(values.salaryMax.trim()) : null;

      const payload: ApplicationUpdate = {
        company: values.company.trim(),
        role: values.role.trim(),
        job_id: values.jobId.trim() || null,
        status: values.status,
        applied_date: values.appliedDate ? `${values.appliedDate}T12:00:00` : null,
        salary_min: Number.isFinite(parsedMin) ? parsedMin : null,
        salary_max: Number.isFinite(parsedMax) ? parsedMax : null,
        salary_source: values.salarySource,
        portal_url: values.portalUrl.trim() || null,
        location: values.location.trim() || null,
        memo: values.memo.trim() || null,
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

          <ApplicationFormFields values={values} onChange={updateField} showPortalOpenLink />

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
              <div className="mt-2.5 flex min-w-0 flex-col gap-2 sm:flex-row sm:items-start">
                <ApplicationPicker
                  applications={mergeCandidates}
                  selectedId={mergeTargetId}
                  onChange={setMergeTargetId}
                  placeholder="Select target application..."
                  ariaLabel="Select target application to merge into"
                  tone="amber"
                  dropdownMode="inline"
                  disabled={merging || saving}
                />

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
            </div>
          )}

          <div className="space-y-2 border-t border-slate-200 pt-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {confirmingDelete ? (
                  <>
                    <button
                      type="button"
                      disabled={deleting || saving || merging}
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
                      className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50"
                    >
                      Keep
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    disabled={saving || merging}
                    onClick={() => setConfirmingDelete(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700 hover:bg-rose-100 disabled:opacity-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Delete Row
                  </button>
                )}
              </div>

              <div className="ml-auto flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={saving || deleting || merging}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
                >
                  {saving ? "Saving..." : "Save Changes"}
                </button>
              </div>
            </div>

            {confirmingDelete && application.email_count > 0 && (
              <p className="text-[11px] text-rose-600">
                Removes linked emails too (unlabel in Gmail to avoid re-syncing them).
              </p>
            )}
          </div>
        </form>
      </div>
    </div>
  );
}
