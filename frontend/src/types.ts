/**
 * Strict TypeScript interfaces mirroring backend/models/schemas.py (Pydantic v2).
 */

export type ApplicationStatus =
  | "Applied"
  | "Assessment"
  | "Interview"
  | "Rejected"
  | "Declined"
  | "Offer"
  | "Needs Review";

export type EmailCategory = "Applied" | "Assessment" | "Interview" | "Rejected" | "Other";

export type SalarySource = "Company" | "User Expected" | "None";

export interface EmailSummary {
  id: number;
  gmail_id: string;
  subject: string;
  sender: string | null;
  received_at: string;
  category: EmailCategory;
  confidence_score: number;
  needs_review: boolean;
}

export interface EmailDetail extends EmailSummary {
  body_preview: string;
  application_id: number | null;
  application_company: string | null;
  application_role: string | null;
  application_status: ApplicationStatus | null;
}

export interface EmailUpdate {
  application_id?: number;
  category?: EmailCategory;
  mark_reviewed?: boolean;
}

export interface Application {
  id: number;
  company: string;
  role: string;
  job_id: string | null;
  status: ApplicationStatus;
  salary_min: number | null;
  salary_max: number | null;
  salary_source: SalarySource;
  applied_date: string | null;
  assessment_deadline: string | null;
  jd_filename: string | null;
  portal_url: string | null;
  location: string | null;
  memo: string | null;
  last_updated: string;
  needs_review: boolean;
  email_count: number;
  emails: EmailSummary[];
}

export interface ApplicationCreate {
  company: string;
  role: string;
  job_id?: string | null;
  status?: ApplicationStatus;
  salary_min?: number | null;
  salary_max?: number | null;
  salary_source?: SalarySource;
  applied_date?: string | null;
  assessment_deadline?: string | null;
  portal_url?: string | null;
  location?: string | null;
  memo?: string | null;
}

export interface ApplicationUpdate {
  company?: string;
  role?: string;
  job_id?: string | null;
  status?: ApplicationStatus;
  salary_min?: number | null;
  salary_max?: number | null;
  salary_source?: SalarySource;
  applied_date?: string | null;
  assessment_deadline?: string | null;
  portal_url?: string | null;
  location?: string | null;
  memo?: string | null;
  mark_reviewed?: boolean;
}

export interface SyncEmailItemResult {
  gmail_id: string;
  application_id: number;
  company: string;
  role: string;
  category: EmailCategory;
  confidence_score: number;
  needs_review: boolean;
  reasoning: string;
}

export interface SyncEmailsResponse {
  fetched: number;
  processed: number;
  skipped_duplicates: number;
  total_matched: number;
  remaining_unsynced: number;
  needs_review_count: number;
  applications_upserted: number;
  errors: string[];
  items: SyncEmailItemResult[];
}

export interface JDUploadResponse {
  application_id: number;
  company: string;
  role: string;
  filename: string;
  page_count: number;
  chunk_count: number;
  embedding_dimensions: number;
  extracted_location?: string | null;
  extracted_job_id?: string | null;
  extracted_salary_min?: number | null;
  extracted_salary_max?: number | null;
  preview: string;
}

export interface AutoJDUploadResponse {
  status: "auto_linked" | "unassigned";
  match_method: "exact_job_id" | "llm_match" | "none";
  matched_application_id: number | null;
  company: string | null;
  role: string | null;
  filename: string;
  page_count: number;
  chunk_count: number;
  embedding_dimensions: number;
  confidence_score: number;
  reasoning: string;
  extracted_location?: string | null;
  extracted_job_id?: string | null;
  extracted_salary_min?: number | null;
  extracted_salary_max?: number | null;
  preview: string;
}

export interface UnassignedDocument {
  filename: string;
  chunk_count: number;
  preview: string;
}

export interface JDDocumentChunk {
  chunk_index: number;
  content: string;
}

export interface JDDocument {
  filename: string;
  application_id: number | null;
  company: string | null;
  role: string | null;
  job_id: string | null;
  status: ApplicationStatus | null;
  location: string | null;
  salary_min: number | null;
  salary_max: number | null;
  salary_source: SalarySource | null;
  chunk_count: number;
  preview: string;
  full_text: string;
  chunks: JDDocumentChunk[];
}

export interface DocumentAssignResponse {
  filename: string;
  application_id: number;
  company: string;
  role: string;
  chunks_linked: number;
  extracted_location?: string | null;
  extracted_job_id?: string | null;
  extracted_salary_min?: number | null;
  extracted_salary_max?: number | null;
}

export interface ChatHistoryMessage {
  role: "user" | "assistant" | "model";
  content: string;
}

export interface ChatRequest {
  message: string;
  history: ChatHistoryMessage[];
}

export interface ChatCitation {
  label: string;
  source_type: "jd_pdf" | "email" | "application";
  company: string | null;
  role: string | null;
  filename: string | null;
  chunk_index: number | null;
  similarity: number | null;
  snippet: string;
}

export interface ChatResponse {
  answer: string;
  citations: ChatCitation[];
  tools_used: string[];
  model_name: string;
  latency_ms: number;
}

export interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: ChatCitation[];
  tools_used?: string[];
  model_name?: string;
  latency_ms?: number;
}
