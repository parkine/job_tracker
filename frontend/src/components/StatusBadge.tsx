import type { ApplicationStatus } from "../types";

const STATUS_STYLES: Record<ApplicationStatus, string> = {
  Applied: "bg-blue-50 text-blue-700 ring-blue-600/20",
  Assessment: "bg-amber-50 text-amber-800 ring-amber-600/20",
  Interview: "bg-indigo-50 text-indigo-700 ring-indigo-600/20",
  Offer: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  Rejected: "bg-slate-100 text-slate-600 ring-slate-500/20",
  Declined: "bg-purple-50 text-purple-700 ring-purple-600/20",
  "Needs Review": "bg-rose-50 text-rose-700 ring-rose-600/30",
};

interface StatusBadgeProps {
  status: ApplicationStatus;
}

export function StatusBadge({ status }: StatusBadgeProps) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${STATUS_STYLES[status]}`}
    >
      {status}
    </span>
  );
}
