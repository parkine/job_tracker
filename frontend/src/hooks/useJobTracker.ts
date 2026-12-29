import { useCallback, useEffect, useState } from "react";
import {
  assignUnassignedDocument,
  createApplication,
  deleteApplication,
  deleteUnassignedDocument,
  fetchApplications,
  fetchUnassignedDocuments,
  mergeApplications,
  syncEmails,
  updateApplication,
  uploadApplicationJd,
  uploadJdAuto,
} from "../api";
import type {
  Application,
  ApplicationCreate,
  ApplicationUpdate,
  UnassignedDocument,
} from "../types";

export interface BannerNotice {
  type: "success" | "error";
  message: string;
}

export function useJobTracker() {
  const [applications, setApplications] = useState<Application[]>([]);
  const [allApplications, setAllApplications] = useState<Application[]>([]);
  const [unassignedDocs, setUnassignedDocs] = useState<UnassignedDocument[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("All");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(true);
  const [syncing, setSyncing] = useState<boolean>(false);
  const [autoUploading, setAutoUploading] = useState<boolean>(false);
  const [editingApp, setEditingApp] = useState<Application | null>(null);
  const [createModalOpen, setCreateModalOpen] = useState<boolean>(false);
  const [notice, setNotice] = useState<BannerNotice | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [filtered, fullList, unassigned] = await Promise.all([
        fetchApplications({ status: statusFilter, search: searchQuery }),
        fetchApplications(),
        fetchUnassignedDocuments(),
      ]);
      setApplications(filtered);
      setAllApplications(fullList);
      setUnassignedDocs(unassigned);
    } catch (err) {
      setNotice({
        type: "error",
        message: err instanceof Error ? err.message : "Failed to load tracker data.",
      });
    } finally {
      setLoading(false);
    }
  }, [statusFilter, searchQuery]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleSyncEmails = async (maxResults = 10) => {
    setSyncing(true);
    setNotice(null);
    try {
      const res = await syncEmails(maxResults);
      const remainingText =
        res.remaining_unsynced > 0
          ? ` ${res.remaining_unsynced} remaining unsynced — click Sync Gmail again for the next batch.`
          : " You are all caught up!";
      setNotice({
        type: "success",
        message: `Synced ${res.processed} new email(s) out of ${res.total_matched || res.fetched} matched (${res.skipped_duplicates} already synced, ${res.needs_review_count} flagged for review).${remainingText}`,
      });
      await loadData();
    } catch (err) {
      setNotice({
        type: "error",
        message: err instanceof Error ? err.message : "Gmail sync failed.",
      });
    } finally {
      setSyncing(false);
    }
  };

  const handleGlobalAutoUpload = async (file: File) => {
    setAutoUploading(true);
    setNotice(null);
    try {
      const res = await uploadJdAuto(file);
      if (res.status === "auto_linked") {
        setNotice({
          type: "success",
          message: `Auto-linked "${res.filename}" to ${res.company} — ${res.role} (${Math.round(
            res.confidence_score * 100
          )}% via ${res.match_method}, ${res.chunk_count} chunks indexed).`,
        });
      } else {
        setNotice({
          type: "success",
          message: `"${res.filename}" saved as unassigned (${Math.round(
            res.confidence_score * 100
          )}% confidence). Use the Unassigned JDs banner below to link it manually.`,
        });
      }
      await loadData();
    } catch (err) {
      setNotice({
        type: "error",
        message: err instanceof Error ? err.message : "Failed to auto-upload JD PDF.",
      });
    } finally {
      setAutoUploading(false);
    }
  };

  const handleRowUploadJd = async (applicationId: number, file: File) => {
    setNotice(null);
    try {
      const res = await uploadApplicationJd(applicationId, file);
      setNotice({
        type: "success",
        message: `Indexed "${res.filename}" for ${res.company} — ${res.role} (${res.page_count} pages, ${res.chunk_count} chunks, ${res.embedding_dimensions}-dim vectors).`,
      });
      await loadData();
    } catch (err) {
      setNotice({
        type: "error",
        message: err instanceof Error ? err.message : "Failed to upload JD PDF.",
      });
    }
  };

  const handleAssignUnassigned = async (filename: string, applicationId: number) => {
    setNotice(null);
    try {
      const res = await assignUnassignedDocument(filename, applicationId);
      const extras: string[] = [];
      if (res.extracted_location) extras.push(`Location: ${res.extracted_location}`);
      if (res.extracted_job_id) extras.push(`Job ID: ${res.extracted_job_id}`);
      if (res.extracted_salary_min != null) {
        const fmt = (n: number) => (n >= 1000 ? `$${Math.round(n / 1000)}k` : `$${n}`);
        const maxVal = res.extracted_salary_max ?? res.extracted_salary_min;
        const pay =
          res.extracted_salary_min === maxVal
            ? fmt(res.extracted_salary_min)
            : `${fmt(res.extracted_salary_min)}–${fmt(maxVal)}`;
        extras.push(`Pay: ${pay}`);
      }
      const suffix = extras.length > 0 ? ` (${extras.join(" · ")})` : "";
      setNotice({
        type: "success",
        message: `Linked "${res.filename}" (${res.chunks_linked} chunks) to ${res.company} — ${res.role}${suffix}.`,
      });
      await loadData();
    } catch (err) {
      setNotice({
        type: "error",
        message: err instanceof Error ? err.message : "Failed to assign document.",
      });
    }
  };

  const handleDeleteUnassigned = async (filename: string) => {
    setNotice(null);
    try {
      await deleteUnassignedDocument(filename);
      setNotice({
        type: "success",
        message: `Deleted unassigned JD "${filename}".`,
      });
      await loadData();
    } catch (err) {
      setNotice({
        type: "error",
        message: err instanceof Error ? err.message : "Failed to delete unassigned document.",
      });
    }
  };

  const handleCreateApplication = async (payload: ApplicationCreate) => {
    const created = await createApplication(payload);
    setNotice({
      type: "success",
      message: `Added "${created.company} — ${created.role}" (${created.status}).`,
    });
    await loadData();
  };

  const handleSaveApplication = async (applicationId: number, payload: ApplicationUpdate) => {
    await updateApplication(applicationId, payload);
    setNotice({ type: "success", message: "Application updated." });
    await loadData();
  };

  const handleMergeApplication = async (sourceId: number, targetId: number) => {
    const merged = await mergeApplications(sourceId, targetId);
    setNotice({
      type: "success",
      message: `Merged into "${merged.company} — ${merged.role}" (${merged.email_count} linked email(s), status: ${merged.status}).`,
    });
    await loadData();
  };

  const handleDeleteApplication = async (app: Application) => {
    await deleteApplication(app.id);
    setNotice({
      type: "success",
      message: `Deleted "${app.company} — ${app.role}".`,
    });
    await loadData();
  };

  const needsReviewCount = allApplications.filter((a) => a.needs_review).length;
  const activeCount = allApplications.filter(
    (a) => a.status === "Assessment" || a.status === "Interview" || a.status === "Offer"
  ).length;
  const indexedJdCount = allApplications.filter((a) => Boolean(a.jd_filename)).length;

  return {
    applications,
    allApplications,
    unassignedDocs,
    statusFilter,
    setStatusFilter,
    searchQuery,
    setSearchQuery,
    loading,
    syncing,
    autoUploading,
    editingApp,
    setEditingApp,
    createModalOpen,
    setCreateModalOpen,
    notice,
    dismissNotice: () => setNotice(null),
    needsReviewCount,
    activeCount,
    indexedJdCount,
    handleSyncEmails,
    handleGlobalAutoUpload,
    handleRowUploadJd,
    handleAssignUnassigned,
    handleDeleteUnassigned,
    handleCreateApplication,
    handleSaveApplication,
    handleMergeApplication,
    handleDeleteApplication,
  };
}
