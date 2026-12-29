import { useMemo, useState } from "react";
import { AlertTriangle, FileText, Link2, Trash2 } from "lucide-react";
import type { Application, UnassignedDocument } from "../types";
import { ApplicationPicker } from "./ApplicationPicker";

interface UnassignedJdsBannerProps {
  documents: UnassignedDocument[];
  applications: Application[];
  onAssign: (filename: string, applicationId: number) => Promise<void>;
  onDelete: (filename: string) => Promise<void>;
}

export function UnassignedJdsBanner({
  documents,
  applications,
  onAssign,
  onDelete,
}: UnassignedJdsBannerProps) {
  const [selectedMap, setSelectedMap] = useState<Record<string, number>>({});
  const [busyFile, setBusyFile] = useState<string | null>(null);
  const [confirmDeleteFile, setConfirmDeleteFile] = useState<string | null>(null);

  // Surface applications that don't yet have a JD attached first for faster manual linking.
  const orderedApplications = useMemo(() => {
    return [...applications].sort((a, b) => {
      const aHasJd = a.jd_filename ? 1 : 0;
      const bHasJd = b.jd_filename ? 1 : 0;
      if (aHasJd !== bHasJd) return aHasJd - bHasJd;
      return a.company.localeCompare(b.company);
    });
  }, [applications]);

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

  const handleDeleteClick = async (filename: string) => {
    setBusyFile(filename);
    try {
      await onDelete(filename);
      setConfirmDeleteFile(null);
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
            These uploaded PDFs scored below the 85% auto-match confidence threshold. Search and
            select the matching application to link their already-embedded chunks.
          </p>

          <div className="mt-3 space-y-2.5">
            {documents.map((doc) => {
              const selectedId = selectedMap[doc.filename] ?? null;
              const isBusy = busyFile === doc.filename;
              return (
                <div
                  key={doc.filename}
                  className="flex flex-col gap-3 rounded-lg border border-amber-200 bg-white p-3 lg:flex-row lg:items-start lg:justify-between"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <FileText className="h-4 w-4 shrink-0 text-amber-600" />
                      <span className="truncate text-sm font-medium text-slate-900">
                        {doc.filename}
                      </span>
                      <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
                        {doc.chunk_count} chunk{doc.chunk_count === 1 ? "" : "s"}
                      </span>
                    </div>
                    <p className="mt-1 line-clamp-2 text-xs text-slate-600">{doc.preview}</p>
                  </div>

                  <div className="flex w-full shrink-0 items-start gap-2 lg:w-[440px]">
                    <ApplicationPicker
                      applications={orderedApplications}
                      selectedId={selectedId}
                      onChange={(appId) =>
                        setSelectedMap((prev) => ({
                          ...prev,
                          [doc.filename]: appId,
                        }))
                      }
                      placeholder="Select matching application..."
                      ariaLabel={`Assign ${doc.filename} to application`}
                      tone="amber"
                      dropdownMode="floating"
                      disabled={isBusy}
                    />

                    <button
                      type="button"
                      disabled={!selectedId || isBusy}
                      onClick={() => void handleAssignClick(doc.filename)}
                      className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 text-xs font-semibold text-white shadow-sm hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Link2 className="h-3.5 w-3.5" />
                      {isBusy ? "Linking..." : "Assign"}
                    </button>

                    {confirmDeleteFile === doc.filename ? (
                      <div className="inline-flex shrink-0 items-center gap-1">
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void handleDeleteClick(doc.filename)}
                          className="inline-flex h-9 items-center rounded-lg bg-rose-600 px-2.5 text-xs font-semibold text-white shadow-sm hover:bg-rose-700 disabled:opacity-50"
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => setConfirmDeleteFile(null)}
                          className="inline-flex h-9 items-center rounded-lg border border-slate-300 bg-white px-2 text-xs font-medium text-slate-600 hover:bg-slate-50"
                        >
                          Keep
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        disabled={isBusy}
                        title={`Delete ${doc.filename}`}
                        aria-label={`Delete unassigned JD ${doc.filename}`}
                        onClick={() => setConfirmDeleteFile(doc.filename)}
                        className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100 disabled:opacity-50"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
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
