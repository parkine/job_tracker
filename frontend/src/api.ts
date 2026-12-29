import type {
  Application,
  ApplicationCreate,
  ApplicationUpdate,
  AutoJDUploadResponse,
  ChatRequest,
  ChatResponse,
  DocumentAssignResponse,
  EmailDetail,
  EmailUpdate,
  JDDocument,
  JDUploadResponse,
  SyncEmailsResponse,
  UnassignedDocument,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "";

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = (await res.json()) as { detail?: string };
      if (data.detail) {
        detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export async function fetchApplications(params?: {
  status?: string;
  search?: string;
}): Promise<Application[]> {
  const qs = new URLSearchParams();
  if (params?.status && params.status !== "All") {
    qs.set("status", params.status);
  }
  if (params?.search && params.search.trim()) {
    qs.set("search", params.search.trim());
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const res = await fetch(`${API_BASE}/api/applications${suffix}`);
  return handleResponse<Application[]>(res);
}

export async function syncEmails(maxResults = 25): Promise<SyncEmailsResponse> {
  const res = await fetch(`${API_BASE}/api/sync-emails`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ max_results: maxResults }),
  });
  return handleResponse<SyncEmailsResponse>(res);
}

export async function createApplication(payload: ApplicationCreate): Promise<Application> {
  const res = await fetch(`${API_BASE}/api/applications`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<Application>(res);
}

export async function updateApplication(
  applicationId: number,
  payload: ApplicationUpdate
): Promise<Application> {
  const res = await fetch(`${API_BASE}/api/applications/${applicationId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<Application>(res);
}

export async function mergeApplications(
  sourceId: number,
  targetApplicationId: number
): Promise<Application> {
  const res = await fetch(`${API_BASE}/api/applications/${sourceId}/merge`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ target_application_id: targetApplicationId }),
  });
  return handleResponse<Application>(res);
}

async function handleVoidResponse(res: Response): Promise<void> {
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = (await res.json()) as { detail?: string };
      if (data.detail) {
        detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(detail);
  }
}

export async function deleteApplication(applicationId: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/applications/${applicationId}`, {
    method: "DELETE",
  });
  await handleVoidResponse(res);
}

export async function deleteApplicationJd(applicationId: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/applications/${applicationId}/jd`, {
    method: "DELETE",
  });
  await handleVoidResponse(res);
}

export async function deleteUnassignedDocument(filename: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/documents/unassigned/${encodeURIComponent(filename)}`, {
    method: "DELETE",
  });
  await handleVoidResponse(res);
}

export async function uploadApplicationJd(
  applicationId: number,
  file: File
): Promise<JDUploadResponse> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${API_BASE}/api/applications/${applicationId}/upload-jd`, {
    method: "POST",
    body: form,
  });
  return handleResponse<JDUploadResponse>(res);
}

export async function uploadJdAuto(file: File): Promise<AutoJDUploadResponse> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${API_BASE}/api/upload-jd-auto`, {
    method: "POST",
    body: form,
  });
  return handleResponse<AutoJDUploadResponse>(res);
}

export async function fetchJdDocuments(search?: string): Promise<JDDocument[]> {
  const qs = new URLSearchParams();
  if (search && search.trim()) {
    qs.set("search", search.trim());
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const res = await fetch(`${API_BASE}/api/documents${suffix}`);
  return handleResponse<JDDocument[]>(res);
}

export async function fetchUnassignedDocuments(): Promise<UnassignedDocument[]> {
  const res = await fetch(`${API_BASE}/api/documents/unassigned`);
  return handleResponse<UnassignedDocument[]>(res);
}

export async function assignUnassignedDocument(
  filename: string,
  applicationId: number
): Promise<DocumentAssignResponse> {
  const res = await fetch(`${API_BASE}/api/documents/${encodeURIComponent(filename)}/assign`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ application_id: applicationId }),
  });
  return handleResponse<DocumentAssignResponse>(res);
}

export async function sendChatMessage(payload: ChatRequest): Promise<ChatResponse> {
  const res = await fetch(`${API_BASE}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<ChatResponse>(res);
}

export async function fetchEmails(params?: {
  category?: string;
  search?: string;
}): Promise<EmailDetail[]> {
  const qs = new URLSearchParams();
  if (params?.category && params.category !== "All") {
    qs.set("category", params.category);
  }
  if (params?.search && params.search.trim()) {
    qs.set("search", params.search.trim());
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const res = await fetch(`${API_BASE}/api/emails${suffix}`);
  return handleResponse<EmailDetail[]>(res);
}

export async function updateEmail(
  emailId: number,
  payload: EmailUpdate
): Promise<EmailDetail> {
  const res = await fetch(`${API_BASE}/api/emails/${emailId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<EmailDetail>(res);
}

export async function deleteEmail(emailId: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/emails/${emailId}`, {
    method: "DELETE",
  });
  await handleVoidResponse(res);
}
