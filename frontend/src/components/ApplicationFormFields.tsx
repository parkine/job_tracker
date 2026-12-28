import { ExternalLink } from "lucide-react";
import type { ApplicationStatus, SalarySource } from "../types";

export const ALL_APPLICATION_STATUSES: ApplicationStatus[] = [
  "Applied",
  "Assessment",
  "Interview",
  "Offer",
  "Rejected",
  "Declined",
  "Needs Review",
];

export const SALARY_SOURCES: SalarySource[] = ["Company", "User Expected", "None"];

export interface ApplicationFormValues {
  company: string;
  role: string;
  status: ApplicationStatus;
  jobId: string;
  appliedDate: string;
  location: string;
  portalUrl: string;
  salaryMin: string;
  salaryMax: string;
  salarySource: SalarySource;
  memo: string;
}

interface ApplicationFormFieldsProps {
  values: ApplicationFormValues;
  onChange: <K extends keyof ApplicationFormValues>(
    field: K,
    value: ApplicationFormValues[K]
  ) => void;
  showPortalOpenLink?: boolean;
}

export function ApplicationFormFields({
  values,
  onChange,
  showPortalOpenLink = false,
}: ApplicationFormFieldsProps) {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div>
          <label className="block text-xs font-medium text-slate-700">Company *</label>
          <input
            type="text"
            required
            value={values.company}
            onChange={(e) => onChange("company", e.target.value)}
            placeholder="e.g. Northstar AI"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-700">Role / Job Title *</label>
          <input
            type="text"
            required
            value={values.role}
            onChange={(e) => onChange("role", e.target.value)}
            placeholder="e.g. AI/ML Engineer"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-700">Status</label>
          <select
            value={values.status}
            onChange={(e) => onChange("status", e.target.value as ApplicationStatus)}
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          >
            {ALL_APPLICATION_STATUSES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-700">Applied Date</label>
          <input
            type="date"
            value={values.appliedDate}
            onChange={(e) => onChange("appliedDate", e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-700">
            Requisition / Job ID
          </label>
          <input
            type="text"
            value={values.jobId}
            onChange={(e) => onChange("jobId", e.target.value)}
            placeholder="e.g. REQ-88421"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-700">Workplace Location</label>
          <input
            type="text"
            value={values.location}
            onChange={(e) => onChange("location", e.target.value)}
            placeholder="e.g. Seattle, WA (Hybrid) or Remote (US)"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />
        </div>
      </div>

      <div>
        <label className="block text-xs font-medium text-slate-700">
          Application Status Portal URL (optional)
        </label>
        <div className="mt-1 flex items-center gap-2">
          <input
            type="url"
            value={values.portalUrl}
            onChange={(e) => onChange("portalUrl", e.target.value)}
            placeholder="https://company.myworkdayjobs.com/careers/status"
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />
          {showPortalOpenLink && values.portalUrl.startsWith("http") && (
            <a
              href={values.portalUrl}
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
            value={values.salaryMin}
            onChange={(e) => onChange("salaryMin", e.target.value)}
            placeholder="130000"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-700">Salary Max ($)</label>
          <input
            type="number"
            min={0}
            value={values.salaryMax}
            onChange={(e) => onChange("salaryMax", e.target.value)}
            placeholder="155000"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-700">Salary Source</label>
          <select
            value={values.salarySource}
            onChange={(e) => onChange("salarySource", e.target.value as SalarySource)}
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

      <div>
        <label className="block text-xs font-medium text-slate-700">Memo / Notes (optional)</label>
        <textarea
          rows={3}
          value={values.memo}
          onChange={(e) => onChange("memo", e.target.value)}
          placeholder="Add referral details, recruiter contact notes, interview prep reminders..."
          className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
        />
      </div>
    </div>
  );
}
