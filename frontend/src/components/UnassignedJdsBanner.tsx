import { useState } from "react";
import { AlertTriangle, FileText, Link2 } from "lucide-react";
import type { Application, UnassignedDocument } from "../types";

interface UnassignedJdsBannerProps {
  documents: UnassignedDocument[];
  applications: Application[];
  onAssign: (filename: string, applicationId: number) => Promise<void>;
}

export function UnassignedJdsBanner({
  documents,
  applications,
  onAssign,
}: UnassignedJdsBannerProps) {
  const [selectedMap, setSelectedMap] = useState<Record<string, number>>({});
  const [busyFile, setBusyFile] = useState<string | null>(null);

  if (documents.length === 0) {
    return null;
  }

  const handleAssignClick = async (filename: string) => {
    const appId = selectedMap[filename];
    if (!appId) return;
    setBusyFile(filename);
    try {
      await onAssign(filename, appId);
    } finally {
      setBusyFile(null);
    }
  };

  return (
    <section className="rounded-xl border border-amber-300 bg-amber-50/80 p-4 shadow-sm">
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold text-amber-950">
            Unassigned Job Descriptions ({documents.length}) — Human-in-the-Loop Assignment
          </h2>
          <p className="mt-0.5 text-xs text-amber-800">
            These uploaded PDFs scored below the 85% auto-match confidence threshold. Select the
            matching application to link their already-embedded chunks.
          </p>

          <div className="mt-3 space-y-2.5">
            {documents.map((doc) => {
              const selectedId = selectedMap[doc.filename] ?? "";
              const isBusy = busyFile === doc.filename;
              return (
                <div
                  key={doc.filename}
                  className="flex flex-col gap-2 rounded-lg border border-amber-200 bg-white p-3 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <FileText className="h-4 w-4 shrink-0 text-amber-600" />
                      <span className="truncate text-sm font-medium text-slate-900">
                        {doc.filename}
                      </span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
                        {doc.chunk_count} chunk{doc.chunk_count === 1 ? "" : "s"}
                      </span>
                    </div>
                    <p className="mt-1 line-clamp-2 text-xs text-slate-600">{doc.preview}</p>
                  </div>

                  <div className="flex shrink-0 items-center gap-2">
                    <select
                      aria-label={`Assign ${doc.filename} to application`}
                      value={selectedId}
                      onChange={(e) =>
                        setSelectedMap((prev) => ({
                          ...prev,
                          [doc.filename]: Number(e.target.value),
                        }))
                      }
                      className="max-w-[230px] rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                    >
                      <option value="">Select application...</option>
                      {applications.map((app) => (
                        <option key={app.id} value={app.id}>
                          {app.company} — {app.role}
                          {app.job_id ? ` (${app.job_id})` : ""}
                        </option>
                      ))}
                    </select>

                    <button
                      type="button"
                      disabled={!selectedId || isBusy}
                      onClick={() => void handleAssignClick(doc.filename)}
                      className="inline-flex items-center gap-1 rounded-md bg-amber-600 px-3 py-1.5 text-xs font-medium text-white shadow-sm hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Link2 className="h-3.5 w-3.5" />
                      {isBusy ? "Linking..." : "Assign"}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </section>
  );
}
