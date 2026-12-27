import { useRef } from "react";
import { Briefcase, FileUp, RefreshCw } from "lucide-react";

interface HeaderBarProps {
  syncing: boolean;
  autoUploading: boolean;
  onSyncEmails: () => Promise<void>;
  onAutoUploadJd: (file: File) => Promise<void>;
}

export function HeaderBar({
  syncing,
  autoUploading,
  onSyncEmails,
  onAutoUploadJd,
}: HeaderBarProps) {
  const globalPdfInputRef = useRef<HTMLInputElement | null>(null);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) {
      void onAutoUploadJd(file);
    }
  };

  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-[1440px] flex-col gap-3 px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-900 text-white shadow-sm">
            <Briefcase className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-bold tracking-tight text-slate-900">
              AI Job Application Tracker
            </h1>
            <p className="text-xs text-slate-500">
              Read-Only Gmail MCP · PostgreSQL + pgvector · Grounded Hybrid RAG
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <input
            ref={globalPdfInputRef}
            type="file"
            accept=".pdf,application/pdf"
            className="hidden"
            onChange={handleFileChange}
          />
          <button
            type="button"
            disabled={autoUploading}
            onClick={() => globalPdfInputRef.current?.click()}
            className="inline-flex items-center gap-2 rounded-lg border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
          >
            <FileUp className="h-4 w-4" />
            {autoUploading ? "Matching JD..." : "Auto-Match JD PDF"}
          </button>

          <button
            type="button"
            disabled={syncing}
            onClick={() => void onSyncEmails()}
            className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-slate-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${syncing ? "animate-spin" : ""}`} />
            {syncing ? "Syncing Gmail..." : "Sync Gmail"}
          </button>
        </div>
      </div>
    </header>
  );
}
