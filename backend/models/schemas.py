"""Pydantic v2 schemas for structured LLM outputs and API contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ApplicationStatus = Literal[
    "Applied",
    "Assessment",
    "Interview",
    "Rejected",
    "Declined",
    "Offer",
    "Needs Review",
]
EmailCategory = Literal["Applied", "Assessment", "Interview", "Rejected", "Other"]
SalarySource = Literal["Company", "User Expected", "None"]


class EmailExtraction(BaseModel):
    """Strict structured output schema from SPEC.md Section 5.2."""

    company: str = Field(..., min_length=1, description="Normalized company name")
    role: str = Field(..., min_length=1, description="Job title; 'Unknown' if not stated")
    job_id: Optional[str] = Field(None, description="Requisition or Job ID if mentioned")
    category: EmailCategory
    assessment_deadline: Optional[datetime] = Field(
        None,
        description="ISO timestamp if an assessment/interview deadline is mentioned",
    )
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    reasoning: str = Field(..., description="Brief 1-sentence justification for classification")
    salary_min: Optional[int] = Field(
        None,
        ge=0,
        description="Minimum annual salary as integer, e.g. 110000",
    )
    salary_max: Optional[int] = Field(
        None,
        ge=0,
        description="Maximum annual salary as integer; same as salary_min if a single number",
    )
    salary_source: SalarySource = Field(
        "None",
        description="'Company' if listed by employer, 'User Expected' if candidate stated it, else 'None'",
    )
    portal_url: Optional[str] = Field(
        None,
        max_length=500,
        description="Candidate portal or application status URL if explicitly provided in the email",
    )
    location: Optional[str] = Field(
        None,
        max_length=255,
        description="Concise workplace location or work mode if stated, e.g. 'Seattle, WA (Hybrid)' or 'Remote (US)'",
    )

    @field_validator("job_id", mode="before")
    @classmethod
    def normalize_extraction_job_id(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = " ".join(str(value).strip().split())
        return cleaned[:100] if cleaned else None

    @field_validator("portal_url", mode="before")
    @classmethod
    def sanitize_portal_url(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        if not cleaned:
            return None
        if not (cleaned.startswith("https://") or cleaned.startswith("http://")):
            return None
        return cleaned[:500]

    @model_validator(mode="after")
    def normalize_salary_fields(self) -> "EmailExtraction":
        if self.salary_min is not None and self.salary_max is None:
            self.salary_max = self.salary_min
        if self.salary_max is not None and self.salary_min is None:
            self.salary_min = self.salary_max
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_min > self.salary_max
        ):
            self.salary_min, self.salary_max = self.salary_max, self.salary_min
        if self.salary_min is None and self.salary_max is None:
            self.salary_source = "None"
        return self


class JDMatchResult(BaseModel):
    """Strict structured output schema for Day 3 JD auto-matching (SPEC.md Section 5.2)."""

    matched_application_id: Optional[int] = Field(
        None,
        description="ID of matching application, or null if no confident match",
    )
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    reasoning: str = Field(..., description="Brief 1-sentence justification for match")
    location: Optional[str] = Field(
        None,
        max_length=255,
        description="Concise workplace location extracted from the JD Page 1, e.g. 'Seattle, WA (Hybrid)' or 'Remote (US)'",
    )
    job_id: Optional[str] = Field(
        None,
        max_length=100,
        description="Explicit requisition or job ID extracted from the JD Page 1 or filename, or null if not stated",
    )

    @field_validator("location", "job_id", mode="before")
    @classmethod
    def normalize_match_metadata(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = " ".join(str(value).strip().split())
        return cleaned or None


class JDLocationExtraction(BaseModel):
    """Structured output for extracting workplace location, job ID, and salary from a JD PDF."""

    location: Optional[str] = Field(
        None,
        max_length=255,
        description="Concise workplace location or work mode from the JD, e.g. 'Austin, TX (Hybrid)' or 'Remote (US)', or null if not stated",
    )
    job_id: Optional[str] = Field(
        None,
        max_length=100,
        description="Explicit job/requisition/posting ID from the JD, e.g. 'REQ-88421' or 'JR-2026-104', or null if not stated",
    )
    salary_min: Optional[int] = Field(
        None,
        ge=0,
        description="Minimum stated base salary or hourly rate as integer USD as-is (e.g. 130000 or 35), or null",
    )
    salary_max: Optional[int] = Field(
        None,
        ge=0,
        description="Maximum stated base salary or hourly rate as integer USD as-is (e.g. 155000 or 45), or null",
    )

    @field_validator("location", "job_id", mode="before")
    @classmethod
    def normalize_extracted_fields(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = " ".join(str(value).strip().split())
        return cleaned or None

    @model_validator(mode="after")
    def normalize_jd_salary(self) -> "JDLocationExtraction":
        if self.salary_min is not None and self.salary_max is None:
            self.salary_max = self.salary_min
        if self.salary_max is not None and self.salary_min is None:
            self.salary_min = self.salary_max
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_min > self.salary_max
        ):
            self.salary_min, self.salary_max = self.salary_max, self.salary_min
        return self


class RawEmail(BaseModel):
    """Normalized email payload returned by the Gmail MCP client."""

    gmail_id: str = Field(..., min_length=1)
    subject: str
    sender: Optional[str] = None
    received_at: datetime
    body: str


class EmailSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    gmail_id: str
    subject: str
    sender: Optional[str] = None
    received_at: datetime
    category: EmailCategory
    confidence_score: float
    needs_review: bool


class EmailDetailResponse(BaseModel):
    """Full email view with linked application context for GET /api/emails."""

    id: int
    gmail_id: str
    subject: str
    sender: Optional[str] = None
    received_at: datetime
    category: EmailCategory
    confidence_score: float
    needs_review: bool
    body_preview: str
    application_id: Optional[int] = None
    application_company: Optional[str] = None
    application_role: Optional[str] = None
    application_status: Optional[ApplicationStatus] = None


class EmailUpdateRequest(BaseModel):
    """Reassign an email to another application and/or correct its category/review flag."""

    application_id: Optional[int] = Field(None, ge=1)
    category: Optional[EmailCategory] = None
    mark_reviewed: Optional[bool] = None


class ApplicationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company: str
    role: str
    job_id: Optional[str] = None
    status: ApplicationStatus
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_source: SalarySource
    applied_date: Optional[datetime] = None
    assessment_deadline: Optional[datetime] = None
    jd_filename: Optional[str] = None
    portal_url: Optional[str] = None
    location: Optional[str] = None
    memo: Optional[str] = None
    last_updated: datetime
    needs_review: bool = False
    email_count: int = 0
    emails: list[EmailSummary] = Field(default_factory=list)


class ApplicationCreate(BaseModel):
    """Manual creation payload for POST /api/applications."""

    company: str = Field(..., min_length=1, max_length=255)
    role: str = Field(..., min_length=1, max_length=255)
    job_id: Optional[str] = Field(None, max_length=100)
    status: ApplicationStatus = "Applied"
    salary_min: Optional[int] = Field(None, ge=0)
    salary_max: Optional[int] = Field(None, ge=0)
    salary_source: SalarySource = "None"
    applied_date: Optional[datetime] = None
    assessment_deadline: Optional[datetime] = None
    portal_url: Optional[str] = Field(None, max_length=500)
    location: Optional[str] = Field(None, max_length=255)
    memo: Optional[str] = Field(None, max_length=4000)

    @field_validator("company", "role", mode="before")
    @classmethod
    def normalize_required_text(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return " ".join(value.strip().split())

    @field_validator("job_id", "location", mode="before")
    @classmethod
    def normalize_optional_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = " ".join(str(value).strip().split())
        return cleaned or None

    @field_validator("memo", mode="before")
    @classmethod
    def normalize_create_memo(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned[:4000] if cleaned else None

    @field_validator("portal_url", mode="before")
    @classmethod
    def validate_create_portal_url(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        if not cleaned:
            return None
        if not (cleaned.startswith("https://") or cleaned.startswith("http://")):
            raise ValueError("portal_url must start with http:// or https://")
        return cleaned

    @model_validator(mode="after")
    def normalize_create_salary(self) -> "ApplicationCreate":
        if self.salary_min is not None and self.salary_max is None:
            self.salary_max = self.salary_min
        if self.salary_max is not None and self.salary_min is None:
            self.salary_min = self.salary_max
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_min > self.salary_max
        ):
            self.salary_min, self.salary_max = self.salary_max, self.salary_min
        if self.salary_min is None and self.salary_max is None:
            self.salary_source = "None"
        return self


class ApplicationUpdate(BaseModel):
    """Human-in-the-loop manual override payload for PATCH /api/applications/{id}."""

    company: Optional[str] = Field(None, min_length=1, max_length=255)
    role: Optional[str] = Field(None, min_length=1, max_length=255)
    job_id: Optional[str] = Field(None, max_length=100)
    status: Optional[ApplicationStatus] = None
    salary_min: Optional[int] = Field(None, ge=0)
    salary_max: Optional[int] = Field(None, ge=0)
    salary_source: Optional[SalarySource] = None
    applied_date: Optional[datetime] = None
    assessment_deadline: Optional[datetime] = None
    portal_url: Optional[str] = Field(
        None,
        max_length=500,
        description="Candidate portal or application status URL (http:// or https://); pass empty string to clear",
    )
    location: Optional[str] = Field(
        None,
        max_length=255,
        description="Workplace location or work mode (e.g. 'Seattle, WA (Hybrid)'); pass empty string to clear",
    )
    memo: Optional[str] = Field(
        None,
        max_length=4000,
        description="Free-form user notes/memo for this application; pass empty string to clear",
    )
    mark_reviewed: Optional[bool] = Field(
        None,
        description="When true, clears needs_review on associated emails after human confirmation",
    )

    @field_validator("job_id", mode="before")
    @classmethod
    def normalize_update_job_id(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = " ".join(str(value).strip().split())
        return cleaned[:100] if cleaned else None

    @field_validator("location", mode="before")
    @classmethod
    def normalize_location(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = " ".join(str(value).strip().split())
        return cleaned[:255] if cleaned else None

    @field_validator("memo", mode="before")
    @classmethod
    def normalize_memo(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned[:4000] if cleaned else None

    @field_validator("portal_url", mode="before")
    @classmethod
    def validate_portal_url(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        if not cleaned:
            return None
        if not (cleaned.startswith("https://") or cleaned.startswith("http://")):
            raise ValueError("portal_url must start with http:// or https://")
        return cleaned


class ApplicationMergeRequest(BaseModel):
    """Request payload for POST /api/applications/{source_id}/merge."""

    target_application_id: int = Field(..., ge=1)


class SyncEmailsRequest(BaseModel):
    query: Optional[str] = Field(None, description="Optional Gmail search query override (defaults to label:job)")
    max_results: Optional[int] = Field(None, ge=1, le=250)


class SyncEmailItemResult(BaseModel):
    gmail_id: str
    application_id: int
    company: str
    role: str
    category: EmailCategory
    confidence_score: float
    needs_review: bool
    reasoning: str


class SyncEmailsResponse(BaseModel):
    fetched: int
    processed: int
    skipped_duplicates: int
    total_matched: int = 0
    remaining_unsynced: int = 0
    needs_review_count: int
    applications_upserted: int
    errors: list[str] = Field(default_factory=list)
    items: list[SyncEmailItemResult] = Field(default_factory=list)


class JDUploadResponse(BaseModel):
    """Response returned by POST /api/applications/{id}/upload-jd."""

    application_id: int
    company: str
    role: str
    filename: str
    page_count: int
    chunk_count: int
    embedding_dimensions: int
    extracted_location: Optional[str] = None
    extracted_job_id: Optional[str] = None
    extracted_salary_min: Optional[int] = None
    extracted_salary_max: Optional[int] = None
    preview: str


class AutoJDUploadResponse(BaseModel):
    """Response returned by POST /api/upload-jd-auto."""

    status: Literal["auto_linked", "unassigned"]
    match_method: Literal["exact_job_id", "llm_match", "none"]
    matched_application_id: Optional[int] = None
    company: Optional[str] = None
    role: Optional[str] = None
    filename: str
    page_count: int
    chunk_count: int
    embedding_dimensions: int
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    reasoning: str
    extracted_location: Optional[str] = None
    extracted_job_id: Optional[str] = None
    extracted_salary_min: Optional[int] = None
    extracted_salary_max: Optional[int] = None
    preview: str


class UnassignedDocumentResponse(BaseModel):
    """Summary of an unassigned JD PDF awaiting manual human-in-the-loop linking."""

    filename: str
    chunk_count: int
    preview: str


class JDDocumentChunkResponse(BaseModel):
    """Single indexed text chunk belonging to a stored JD document."""

    chunk_index: int
    content: str


class JDDocumentResponse(BaseModel):
    """Full readable JD document reconstructed from stored pgvector chunks."""

    filename: str
    application_id: Optional[int] = None
    company: Optional[str] = None
    role: Optional[str] = None
    job_id: Optional[str] = None
    status: Optional[ApplicationStatus] = None
    location: Optional[str] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_source: Optional[SalarySource] = None
    chunk_count: int
    preview: str
    full_text: str
    chunks: list[JDDocumentChunkResponse] = Field(default_factory=list)


class DocumentAssignRequest(BaseModel):
    """Request body for PATCH /api/documents/{filename}/assign."""

    application_id: int = Field(..., ge=1)


class DocumentAssignResponse(BaseModel):
    """Response returned by PATCH /api/documents/{filename}/assign."""

    filename: str
    application_id: int
    company: str
    role: str
    chunks_linked: int
    extracted_location: Optional[str] = None
    extracted_job_id: Optional[str] = None
    extracted_salary_min: Optional[int] = None
    extracted_salary_max: Optional[int] = None


class RetrievedChunk(BaseModel):
    """Vector similarity search match returned by search_job_docs_vector."""

    chunk_id: int
    application_id: Optional[int] = None
    company: Optional[str] = None
    role: Optional[str] = None
    source_type: Literal["jd_pdf", "email"]
    filename: Optional[str] = None
    chunk_index: int
    content: str
    similarity: float = Field(..., ge=-1.0, le=1.0)
    citation: str


class ChatHistoryMessage(BaseModel):
    """Single prior conversation turn sent in POST /api/chat."""

    role: Literal["user", "assistant", "model"]
    content: str = Field(..., min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    """Request payload for POST /api/chat (SPEC.md Section 6)."""

    message: str = Field(..., min_length=1, max_length=4000)
    history: list[ChatHistoryMessage] = Field(default_factory=list, max_length=20)


class ChatCitation(BaseModel):
    """Grounded evidence snippet surfaced alongside the chatbot's answer."""

    label: str = Field(..., description="Inline citation tag, e.g. '[JD Chunk #3]' or '[Email: 2026-12-15]'")
    source_type: Literal["jd_pdf", "email", "application"]
    company: Optional[str] = None
    role: Optional[str] = None
    filename: Optional[str] = None
    chunk_index: Optional[int] = None
    similarity: Optional[float] = None
    snippet: str


class ChatResponse(BaseModel):
    """Response payload for POST /api/chat (SPEC.md Section 6)."""

    answer: str
    citations: list[ChatCitation] = Field(default_factory=list)
    tools_used: list[str] = Field(default_factory=list)
    model_name: str = ""
    latency_ms: float = 0.0
