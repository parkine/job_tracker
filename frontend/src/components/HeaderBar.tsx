import { useRef, useState } from "react";
import { Briefcase, FileUp, Mail, Plus, RefreshCw } from "lucide-react";
import type { AppRoute } from "../App";

interface HeaderBarProps {
  activeRoute: AppRoute;
  onNavigate: (route: AppRoute) => void;
  syncing: boolean;
  autoUploading: boolean;
  onAddApplication: () => void;
  onSyncEmails: (maxResults: number) => Promise<void>;
  onAutoUploadJd: (file: File) => Promise<void>;
}

export function HeaderBar({
  activeRoute,
  onNavigate,
  syncing,
  autoUploading,
  onAddApplication,
  onSyncEmails,
  onAutoUploadJd,
}: HeaderBarProps) {
  const globalPdfInputRef = useRef<HTMLInputElement | null>(null);
  const [batchSize, setBatchSize] = useState<number>(10);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) {
      void onAutoUploadJd(file);
    }
  };

  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-[1440px] flex-col gap-3 px-4 py-4 sm:px-6 xl:grid xl:grid-cols-[1fr_auto_1fr] xl:items-center xl:gap-4">
        <div className="flex min-w-0 items-center gap-3 xl:justify-self-start">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-900 text-white shadow-sm">
            <Briefcase className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <h1 className="text-lg font-bold tracking-tight text-slate-900">
              AI Job Application Tracker
            </h1>
            <p className="text-xs text-slate-500">
              Read-Only Gmail MCP · PostgreSQL + pgvector · Grounded Hybrid RAG
            </p>
          </div>
        </div>

        <nav
          aria-label="Primary views"
          className="inline-flex h-9 w-fit items-center self-center rounded-lg border border-slate-200 bg-slate-100 p-1 text-xs font-medium xl:justify-self-center"
        >
          <button
            type="button"
            onClick={() => onNavigate("/")}
            className={`inline-flex h-full items-center justify-center gap-1.5 rounded-md px-3 leading-none transition ${
              activeRoute === "/"
                ? "bg-white text-slate-900 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Briefcase className="h-3.5 w-3.5 shrink-0" />
            <span>Applications</span>
          </button>
          <button
            type="button"
            onClick={() => onNavigate("/emails")}
            className={`inline-flex h-full items-center justify-center gap-1.5 rounded-md px-3 leading-none transition ${
              activeRoute === "/emails"
                ? "bg-white text-slate-900 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Mail className="h-3.5 w-3.5 shrink-0" />
            <span>Emails</span>
          </button>
        </nav>

        <div className="flex flex-wrap items-center gap-2 xl:justify-self-end">
          <input
            ref={globalPdfInputRef}
            type="file"
            accept=".pdf,application/pdf"
            className="hidden"
            onChange={handleFileChange}
          />
          <button
            type="button"
            onClick={onAddApplication}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 text-xs font-semibold text-slate-700 shadow-xs hover:bg-slate-50"
          >
            <Plus className="h-4 w-4" />
            Add Job
          </button>

          <button
            type="button"
            disabled={autoUploading}
            onClick={() => globalPdfInputRef.current?.click()}
            className="inline-flex h-9 items-center gap-2 rounded-lg border border-indigo-200 bg-indigo-50 px-3.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
          >
            <FileUp className="h-4 w-4" />
            {autoUploading ? "Matching JD..." : "Auto-Match JD PDF"}
          </button>

          <select
            aria-label="Emails per sync batch"
            value={batchSize}
            disabled={syncing}
            onChange={(e) => setBatchSize(Number(e.target.value))}
            className="h-9 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-700 shadow-xs focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:opacity-50"
          >
            <option value={1}>1 email</option>
            <option value={10}>10 emails</option>
            <option value={25}>25 emails</option>
            <option value={50}>50 emails</option>
            <option value={100}>100 emails</option>
          </select>

          <button
            type="button"
            disabled={syncing}
            onClick={() => void onSyncEmails(batchSize)}
            className="inline-flex h-9 items-center gap-2 rounded-lg bg-slate-900 px-3.5 text-xs font-semibold text-white shadow-sm hover:bg-slate-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${syncing ? "animate-spin" : ""}`} />
            {syncing ? "Syncing Gmail..." : "Sync Gmail"}
          </button>
        </div>
      </div>
    </header>
  );
}
