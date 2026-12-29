import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, Search, X } from "lucide-react";
import type { Application } from "../types";

interface ApplicationPickerProps {
  applications: Application[];
  selectedId: number | null;
  onChange: (applicationId: number) => void;
  placeholder?: string;
  ariaLabel?: string;
  tone?: "indigo" | "amber";
  dropdownMode?: "inline" | "floating";
  disabled?: boolean;
}

/**
 * Reusable searchable 2-line application selector shared across
 * UnassignedJdsBanner, EditApplicationModal (merge), and ReassignEmailModal.
 */
export function ApplicationPicker({
  applications,
  selectedId,
  onChange,
  placeholder = "Select target application...",
  ariaLabel = "Select target application",
  tone = "indigo",
  dropdownMode = "inline",
  disabled = false,
}: ApplicationPickerProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopImmediatePropagation();
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown, true);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown, true);
    };
  }, [open]);

  const filteredApps = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return applications;
    return applications.filter(
      (a) =>
        a.company.toLowerCase().includes(q) ||
        a.role.toLowerCase().includes(q) ||
        (a.job_id ?? "").toLowerCase().includes(q) ||
        (a.location ?? "").toLowerCase().includes(q)
    );
  }, [applications, query]);

  const selectedApp = useMemo(
    () => applications.find((a) => a.id === selectedId) ?? null,
    [applications, selectedId]
  );

  const isAmber = tone === "amber";
  const borderClass = isAmber ? "border-amber-300" : "border-slate-300";
  const triggerHoverClass = isAmber ? "hover:bg-amber-50/40" : "hover:bg-slate-50";
  const itemHoverClass = isAmber ? "hover:bg-amber-50" : "hover:bg-indigo-50/70";
  const itemSelectedClass = isAmber ? "bg-amber-100/70" : "bg-indigo-50";

  return (
    <div ref={containerRef} className="relative min-w-0 flex-1">
      <button
        type="button"
        disabled={disabled}
        aria-label={ariaLabel}
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
        className={`flex w-full min-w-0 items-center justify-between gap-2 rounded-lg border ${borderClass} bg-white px-3 py-2 text-left text-xs text-slate-800 ${triggerHoverClass} focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:cursor-not-allowed disabled:opacity-50`}
      >
        <span className="min-w-0 flex-1">
          {selectedApp ? (
            <span className="block break-words">
              <span className="font-semibold text-slate-900">{selectedApp.role}</span>{" "}
              <span className="text-slate-500">({selectedApp.status})</span>
              <span className="block line-clamp-2 text-[11px] text-slate-600">
                {selectedApp.company}
                {selectedApp.job_id ? ` · ${selectedApp.job_id}` : ""}
              </span>
            </span>
          ) : (
            <span className="text-slate-500">{placeholder}</span>
          )}
        </span>
        <ChevronDown
          className={`h-4 w-4 shrink-0 text-slate-400 transition ${open ? "rotate-180" : ""}`}
        />
      </button>

      {open && (
        <div
          className={`overflow-hidden rounded-lg border ${borderClass} bg-white shadow-lg ${
            dropdownMode === "floating"
              ? "absolute right-0 z-30 mt-1.5 w-full min-w-[280px] sm:w-[380px]"
              : "mt-2 w-full shadow-sm"
          }`}
        >
          <div className="relative border-b border-slate-200 p-2">
            <Search className="pointer-events-none absolute left-4 top-4 h-3.5 w-3.5 text-slate-400" />
            <input
              type="text"
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter by role, company, job ID, or location..."
              className="w-full rounded-md border border-slate-200 py-1.5 pl-7 pr-7 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            />
            {query && (
              <button
                type="button"
                aria-label="Clear filter"
                onClick={() => setQuery("")}
                className="absolute right-3.5 top-3.5 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          <div className="max-h-56 divide-y divide-slate-100 overflow-y-auto">
            {filteredApps.length === 0 ? (
              <div className="px-3 py-3 text-center text-xs text-slate-500">
                No matching applications.
              </div>
            ) : (
              filteredApps.map((app) => {
                const isSelected = app.id === selectedId;
                return (
                  <button
                    key={app.id}
                    type="button"
                    onClick={() => {
                      onChange(app.id);
                      setOpen(false);
                    }}
                    className={`block w-full px-3 py-2 text-left text-xs transition ${itemHoverClass} ${
                      isSelected ? itemSelectedClass : "bg-white"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="line-clamp-2 break-words font-semibold text-slate-900">
                        {app.role}
                      </span>
                      <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                        {app.status}
                      </span>
                    </div>
                    <div className="mt-0.5 truncate text-[11px] text-slate-600">
                      {app.company}
                      {app.job_id ? ` · ${app.job_id}` : ""}
                      {app.location ? ` · ${app.location}` : ""}
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
