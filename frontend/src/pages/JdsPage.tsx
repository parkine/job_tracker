import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Check,
  CheckCircle2,
  Copy,
  FileText,
  Hash,
  Layers,
  MapPin,
  Search,
  Trash2,
  Wallet,
  X,
  XCircle,
} from "lucide-react";
import type { AppRoute } from "../App";
import { deleteApplicationJd, deleteUnassignedDocument, fetchJdDocuments } from "../api";
import { PrimaryNav } from "../components/PrimaryNav";
import { StatusBadge } from "../components/StatusBadge";
import type { JDDocument } from "../types";
import { formatJdBlocks, formatJdPlainText } from "../utils/formatJdBlocks";

interface JdsPageProps {
  onNavigate: (route: AppRoute) => void;
  initialApplicationId?: number | null;
}

function docKey(doc: JDDocument): string {
  return `${doc.application_id ?? "unassigned"}::${doc.filename}`;
}

function formatPay(doc: JDDocument): string | null {
  if (doc.salary_min === null && doc.salary_max === null) return null;
  const fmt = (n: number) => (n >= 1000 ? `$${Math.round(n / 1000)}k` : `$${n}`);
  const minVal = doc.salary_min ?? doc.salary_max!;
  const maxVal = doc.salary_max ?? doc.salary_min!;
  return minVal === maxVal ? fmt(minVal) : `${fmt(minVal)}–${fmt(maxVal)}`;
}

export function JdsPage({ onNavigate, initialApplicationId = null }: JdsPageProps) {
  const [docs, setDocs] = useState<JDDocument[]>([]);
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(true);
  const [notice, setNotice] = useState<{ type: "success" | "error"; message: string } | null>(
    null
  );
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<"full" | "chunks">("full");
  const [copied, setCopied] = useState<boolean>(false);
  const [confirmingDelete, setConfirmingDelete] = useState<boolean>(false);
  const [deleting, setDeleting] = useState<boolean>(false);

  const loadDocuments = useCallback(async () => {
    setLoading(true);
    try {
      const items = await fetchJdDocuments(searchQuery);
      setDocs(items);
    } catch (err) {
      setNotice({
        type: "error",
        message: err instanceof Error ? err.message : "Failed to load Job Descriptions.",
      });
    } finally {
      setLoading(false);
    }
  }, [searchQuery]);

  useEffect(() => {
    void loadDocuments();
  }, [loadDocuments]);

  useEffect(() => {
    if (docs.length === 0) {
      setSelectedKey(null);
      return;
    }
    if (initialApplicationId != null) {
      const target = docs.find((d) => d.application_id === initialApplicationId);
      if (target) {
        setSelectedKey(docKey(target));
        return;
      }
    }
    setSelectedKey((prev) => {
      if (prev && docs.some((d) => docKey(d) === prev)) return prev;
      return docKey(docs[0]);
    });
  }, [docs, initialApplicationId]);

  const selectedDoc = useMemo(
    () => docs.find((d) => docKey(d) === selectedKey) ?? null,
    [docs, selectedKey]
  );

  useEffect(() => {
    setConfirmingDelete(false);
  }, [selectedKey]);

  const formattedBlocks = useMemo(
    () => (selectedDoc ? formatJdBlocks(selectedDoc.full_text) : []),
    [selectedDoc]
  );

  const handleCopyText = async () => {
    if (!selectedDoc) return;
    try {
      await navigator.clipboard.writeText(formatJdPlainText(selectedDoc.full_text));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API may be unavailable in non-HTTPS contexts
    }
  };

  const handleDeleteJd = async () => {
    if (!selectedDoc) return;
    setDeleting(true);
    setNotice(null);
    try {
      if (selectedDoc.application_id !== null) {
        await deleteApplicationJd(selectedDoc.application_id);
      } else {
        await deleteUnassignedDocument(selectedDoc.filename);
      }
      setConfirmingDelete(false);
      setNotice({
        type: "success",
        message: `Deleted JD "${selectedDoc.filename}"${
          selectedDoc.company ? ` from ${selectedDoc.company} — ${selectedDoc.role}` : ""
        }.`,
      });
      await loadDocuments();
    } catch (err) {
      setNotice({
        type: "error",
        message: err instanceof Error ? err.message : "Failed to delete JD.",
      });
    } finally {
      setDeleting(false);
    }
  };

  const linkedCount = docs.filter((d) => d.application_id !== null).length;
  const unassignedCount = docs.length - linkedCount;

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-[1440px] flex-col gap-3 px-4 py-4 sm:px-6 xl:grid xl:grid-cols-[1fr_auto_1fr] xl:items-center xl:gap-4">
          <div className="flex min-w-0 items-center gap-3 xl:justify-self-start">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-900 text-white shadow-sm">
              <FileText className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <h1 className="text-lg font-bold tracking-tight text-slate-900">
                Job Descriptions Library
              </h1>
              <p className="text-xs text-slate-500">
                Read full extracted text and inspect indexed pgvector RAG chunks for every uploaded JD
              </p>
            </div>
          </div>

          <PrimaryNav activeRoute="/jds" onNavigate={onNavigate} />

          <div className="flex items-center gap-3 text-xs text-slate-600 xl:justify-self-end">
            <span className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-medium">
              {docs.length} JD{docs.length === 1 ? "" : "s"} indexed
            </span>
            {unassignedCount > 0 && (
              <span className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 font-semibold text-amber-800">
                {unassignedCount} unassigned
              </span>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1440px] space-y-4 px-4 py-6 sm:px-6">
        {notice && (
          <div
            className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium ${
              notice.type === "success"
                ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                : "border-rose-200 bg-rose-50 text-rose-800"
            }`}
          >
            <div className="flex items-center gap-2">
              {notice.type === "success" ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              ) : (
                <XCircle className="h-4 w-4 shrink-0 text-rose-600" />
              )}
              <span>{notice.message}</span>
            </div>
            <button
              type="button"
              onClick={() => setNotice(null)}
              className="text-xs underline opacity-75 hover:opacity-100"
            >
              Dismiss
            </button>
          </div>
        )}

        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Left Master List */}
          <section className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm lg:col-span-4 lg:h-[calc(100vh-170px)]">
            <div className="border-b border-slate-200 p-3.5">
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search role, company, skill, or keyword..."
                  className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                />
                {searchQuery && (
                  <button
                    type="button"
                    aria-label="Clear JD search"
                    onClick={() => setSearchQuery("")}
                    className="absolute right-2 top-2 rounded-md p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                  >
                    <X className="h-4 w-4" />
                  </button>
                )}
              </div>
            </div>

            <div className="flex-1 divide-y divide-slate-100 overflow-y-auto">
              {loading ? (
                <div className="px-4 py-10 text-center text-xs text-slate-500">
                  Loading uploaded JDs...
                </div>
              ) : docs.length === 0 ? (
                <div className="px-4 py-10 text-center text-xs text-slate-500">
                  {searchQuery
                    ? "No Job Descriptions match your search."
                    : "No JD PDFs uploaded yet. Upload one from the Applications tab."}
                </div>
              ) : (
                docs.map((doc) => {
                  const key = docKey(doc);
                  const active = key === selectedKey;
                  const pay = formatPay(doc);
                  return (
                    <button
                      key={key}
                      type="button"
                      onClick={() => setSelectedKey(key)}
                      className={`block w-full px-4 py-3.5 text-left transition ${
                        active
                          ? "border-l-4 border-l-indigo-600 bg-indigo-50/70"
                          : "border-l-4 border-l-transparent hover:bg-slate-50"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="line-clamp-2 break-words text-xs font-semibold text-slate-900">
                            {doc.role ?? doc.filename}
                          </div>
                          <div className="mt-0.5 truncate text-[11px] font-medium text-slate-600">
                            {doc.company ?? "Unassigned JD"}
                          </div>
                        </div>
                        {doc.status ? (
                          <StatusBadge status={doc.status} />
                        ) : (
                          <span className="shrink-0 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-800">
                            Unassigned
                          </span>
                        )}
                      </div>

                      <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
                        {doc.location && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                            <MapPin className="h-3 w-3 shrink-0" />
                            <span className="max-w-[140px] truncate">{doc.location}</span>
                          </span>
                        )}
                        {pay && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-emerald-50 px-1.5 py-0.5 font-medium text-emerald-700">
                            <Wallet className="h-3 w-3 shrink-0" />
                            {pay}
                          </span>
                        )}
                        <span className="ml-auto text-[10px] text-slate-400">
                          {doc.chunk_count} chunk{doc.chunk_count === 1 ? "" : "s"}
                        </span>
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          </section>

          {/* Right JD Reader Pane */}
          <section className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm lg:col-span-8 lg:h-[calc(100vh-170px)]">
            {!selectedDoc ? (
              <div className="flex flex-1 flex-col items-center justify-center px-6 py-16 text-center text-slate-400">
                <FileText className="mb-3 h-10 w-10 text-slate-300" />
                <p className="text-sm font-medium text-slate-600">
                  Select a Job Description to read
                </p>
                <p className="mt-1 max-w-sm text-xs text-slate-400">
                  Uploaded JD PDFs are stored as clean extracted text and pgvector chunks so you can
                  review them anytime.
                </p>
              </div>
            ) : (
              <>
                <div className="border-b border-slate-200 bg-slate-50/70 px-5 py-4">
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="break-words text-base font-bold text-slate-900">
                          {selectedDoc.role ?? selectedDoc.filename}
                        </h2>
                        {selectedDoc.status && <StatusBadge status={selectedDoc.status} />}
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-600">
                        {selectedDoc.company && (
                          <span className="font-semibold text-slate-800">
                            {selectedDoc.company}
                          </span>
                        )}
                        {selectedDoc.job_id && (
                          <span className="inline-flex items-center gap-1 text-slate-500">
                            <Hash className="h-3.5 w-3.5" />
                            {selectedDoc.job_id}
                          </span>
                        )}
                        {selectedDoc.location && (
                          <span className="inline-flex items-center gap-1 text-slate-500">
                            <MapPin className="h-3.5 w-3.5" />
                            {selectedDoc.location}
                          </span>
                        )}
                        {formatPay(selectedDoc) && (
                          <span className="inline-flex items-center gap-1 font-medium text-emerald-700">
                            <Wallet className="h-3.5 w-3.5" />
                            {formatPay(selectedDoc)}
                          </span>
                        )}
                      </div>
                      <div className="mt-1.5 text-[11px] text-slate-400">
                        Source file: <span className="font-mono">{selectedDoc.filename}</span> ·{" "}
                        {selectedDoc.chunk_count} pgvector chunk
                        {selectedDoc.chunk_count === 1 ? "" : "s"}
                      </div>
                    </div>

                    <div className="flex flex-wrap shrink-0 items-center gap-2">
                      <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs font-medium">
                        <button
                          type="button"
                          onClick={() => setViewMode("full")}
                          className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 transition ${
                            viewMode === "full"
                              ? "bg-white text-slate-900 shadow-sm"
                              : "text-slate-600 hover:text-slate-900"
                          }`}
                        >
                          <FileText className="h-3.5 w-3.5" />
                          Full Text
                        </button>
                        <button
                          type="button"
                          onClick={() => setViewMode("chunks")}
                          className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 transition ${
                            viewMode === "chunks"
                              ? "bg-white text-slate-900 shadow-sm"
                              : "text-slate-600 hover:text-slate-900"
                          }`}
                        >
                          <Layers className="h-3.5 w-3.5" />
                          RAG Chunks ({selectedDoc.chunk_count})
                        </button>
                      </div>

                      <button
                        type="button"
                        onClick={() => void handleCopyText()}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        {copied ? (
                          <>
                            <Check className="h-3.5 w-3.5 text-emerald-600" />
                            Copied
                          </>
                        ) : (
                          <>
                            <Copy className="h-3.5 w-3.5" />
                            Copy
                          </>
                        )}
                      </button>

                      {confirmingDelete ? (
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={deleting}
                            onClick={() => void handleDeleteJd()}
                            className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-2.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-rose-700 disabled:opacity-50"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                            {deleting ? "Deleting..." : "Confirm Delete"}
                          </button>
                          <button
                            type="button"
                            disabled={deleting}
                            onClick={() => setConfirmingDelete(false)}
                            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                          >
                            Keep
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setConfirmingDelete(true)}
                          className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-100"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          Delete
                        </button>
                      )}
                    </div>
                  </div>
                </div>

                <div className="flex-1 overflow-y-auto px-6 py-5">
                  {viewMode === "full" ? (
                    <article className="max-w-3xl space-y-4 text-sm leading-7 text-slate-800">
                      {formattedBlocks.map((block, idx) => {
                        if (block.type === "heading") {
                          return (
                            <h3
                              key={idx}
                              className="border-b border-slate-100 pb-1 pt-3 text-sm font-bold tracking-tight text-slate-900 first:pt-0"
                            >
                              {block.text}
                            </h3>
                          );
                        }
                        if (block.type === "bullets") {
                          return (
                            <ul
                              key={idx}
                              className="list-disc space-y-2 pl-5 text-sm leading-6 text-slate-700 marker:text-indigo-500"
                            >
                              {block.items.map((item, itemIdx) => (
                                <li key={itemIdx} className="break-words pl-1">
                                  {item}
                                </li>
                              ))}
                            </ul>
                          );
                        }
                        return (
                          <p key={idx} className="break-words text-sm leading-7 text-slate-700">
                            {block.text}
                          </p>
                        );
                      })}
                    </article>
                  ) : (
                    <div className="space-y-3">
                      {selectedDoc.chunks.map((chunk) => (
                        <div
                          key={chunk.chunk_index}
                          className="rounded-xl border border-slate-200 bg-slate-50/70 p-4"
                        >
                          <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-indigo-600">
                            [JD Chunk #{chunk.chunk_index}]
                          </div>
                          <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-slate-700">
                            {chunk.content}
                          </p>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
