import { useState, type FormEvent } from "react";
import { AlertCircle, Plus, X } from "lucide-react";
import { useEscapeKey } from "../hooks/useEscapeKey";
import type { ApplicationCreate } from "../types";
import {
  ApplicationFormFields,
  type ApplicationFormValues,
} from "./ApplicationFormFields";

interface AddApplicationModalProps {
  onClose: () => void;
  onCreate: (payload: ApplicationCreate) => Promise<void>;
}

function todayDateInput(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function AddApplicationModal({ onClose, onCreate }: AddApplicationModalProps) {
  const [values, setValues] = useState<ApplicationFormValues>({
    company: "",
    role: "",
    status: "Applied",
    jobId: "",
    appliedDate: todayDateInput(),
    location: "",
    portalUrl: "",
    salaryMin: "",
    salaryMax: "",
    salarySource: "None",
    memo: "",
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEscapeKey(onClose, saving);

  const updateField = <K extends keyof ApplicationFormValues>(
    field: K,
    value: ApplicationFormValues[K]
  ) => {
    setValues((prev) => ({ ...prev, [field]: value }));
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSaving(true);
    try {
      const parsedMin = values.salaryMin.trim() ? Number(values.salaryMin.trim()) : null;
      const parsedMax = values.salaryMax.trim() ? Number(values.salaryMax.trim()) : null;

      const payload: ApplicationCreate = {
        company: values.company.trim(),
        role: values.role.trim(),
        status: values.status,
        job_id: values.jobId.trim() || null,
        applied_date: values.appliedDate ? `${values.appliedDate}T12:00:00` : null,
        location: values.location.trim() || null,
        portal_url: values.portalUrl.trim() || null,
        salary_min: Number.isFinite(parsedMin) ? parsedMin : null,
        salary_max: Number.isFinite(parsedMax) ? parsedMax : null,
        salary_source: values.salarySource,
        memo: values.memo.trim() || null,
      };
      await onCreate(payload);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create application.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-x-hidden overflow-y-auto rounded-2xl bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">Add Job Application</h2>
            <p className="text-xs text-slate-500">
              Manually track an application when no confirmation email was sent or detected.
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

          <ApplicationFormFields values={values} onChange={updateField} />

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
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" />
              {saving ? "Adding..." : "Add Job"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
