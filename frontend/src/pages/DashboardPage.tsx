import { CheckCircle2, XCircle } from "lucide-react";
import type { AppRoute } from "../App";
import { AddApplicationModal } from "../components/AddApplicationModal";
import { ApplicationsTable } from "../components/ApplicationsTable";
import { ChatPanel } from "../components/ChatPanel";
import { EditApplicationModal } from "../components/EditApplicationModal";
import { HeaderBar } from "../components/HeaderBar";
import { KpiStrip } from "../components/KpiStrip";
import { UnassignedJdsBanner } from "../components/UnassignedJdsBanner";
import { useJobTracker } from "../hooks/useJobTracker";

interface DashboardPageProps {
  onNavigate: (route: AppRoute) => void;
  onViewJd: (applicationId: number) => void;
}

export function DashboardPage({ onNavigate, onViewJd }: DashboardPageProps) {
  const {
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
    dismissNotice,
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
  } = useJobTracker();

  return (
    <div className="min-h-screen bg-slate-50">
      <HeaderBar
        activeRoute="/"
        onNavigate={onNavigate}
        syncing={syncing}
        autoUploading={autoUploading}
        onAddApplication={() => setCreateModalOpen(true)}
        onSyncEmails={handleSyncEmails}
        onAutoUploadJd={handleGlobalAutoUpload}
      />

      <main className="mx-auto max-w-[1440px] space-y-5 px-4 py-6 sm:px-6">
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
              onClick={dismissNotice}
              className="text-xs underline opacity-75 hover:opacity-100"
            >
              Dismiss
            </button>
          </div>
        )}

        <KpiStrip
          totalCount={allApplications.length}
          activeCount={activeCount}
          needsReviewCount={needsReviewCount}
          indexedJdCount={indexedJdCount}
          unassignedCount={unassignedDocs.length}
        />

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="space-y-5 lg:col-span-8">
            <UnassignedJdsBanner
              documents={unassignedDocs}
              applications={allApplications}
              onAssign={handleAssignUnassigned}
              onDelete={handleDeleteUnassigned}
            />

            <ApplicationsTable
              applications={applications}
              loading={loading}
              statusFilter={statusFilter}
              searchQuery={searchQuery}
              needsReviewCount={needsReviewCount}
              onStatusFilterChange={setStatusFilter}
              onSearchChange={setSearchQuery}
              onEdit={setEditingApp}
              onUploadRowJd={handleRowUploadJd}
              onViewJd={onViewJd}
            />
          </div>

          <div className="lg:col-span-4">
            <ChatPanel />
          </div>
        </div>
      </main>

      {createModalOpen && (
        <AddApplicationModal
          onClose={() => setCreateModalOpen(false)}
          onCreate={handleCreateApplication}
        />
      )}

      {editingApp && (
        <EditApplicationModal
          application={editingApp}
          allApplications={allApplications}
          onClose={() => setEditingApp(null)}
          onSave={handleSaveApplication}
          onMerge={handleMergeApplication}
          onDelete={handleDeleteApplication}
        />
      )}
    </div>
  );
}
