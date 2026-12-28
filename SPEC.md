# SPEC.md — AI Job Application Tracker & RAG Assistant

## 1. Overview & Goal
Build a full-stack, local-first AI application that tracks job applications by ingesting Gmail emails via MCP, storing structured application statuses and unstructured job description (JD) PDFs in PostgreSQL (`pgvector`), and providing a hybrid SQL + RAG chatbot with a dashboard UI.

**Timeline:** 3-day rapid prototype sprint.
**Success Criteria:** Runs locally via `docker compose up`, ingests real `job`-labeled emails, answers both structured ("When did I apply to X?") and unstructured ("What are the requirements for X?") questions with citations, and includes an automated LLM evaluation suite.

---

## 2. Explicit Non-Goals (Scope Guardrails)
To ship in 3 days, DO NOT build:
- User authentication, OAuth login flows, or multi-tenant support (single-user local app).
- Cloud deployment scripts (Terraform/AWS/GCP) — local Docker Compose only.
- Email sending/replying (strictly read-only Gmail MCP access).
- Custom fine-tuning of LLMs.
- Complex state management libraries (no Redux; use React state/hooks).

---

## 3. Tech Stack (Locked)
- **Backend:** Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy (async or sync), `pypdf`.
- **Database:** PostgreSQL 16 with `pgvector` extension (`pgvector/pgvector:pg16`).
- **AI / LLM:** Gemini API (`google-genai` SDK) — `gemini-2.5-flash` (primary/fast) and `gemini-2.5-pro` (benchmark comparison); `text-embedding-004` (768 dims) for embeddings.
- **Ingestion:** Gmail MCP server (already connected by user).
- **Frontend:** React 18+, TypeScript, Vite, Tailwind CSS.
- **Testing & Evals:** `pytest` for unit tests and automated LLM/RAG evaluations.
- **Containerization:** Docker & Docker Compose.

---

## 4. Architecture & Data Flow
1. **Email Sync:** Backend triggers Gmail MCP to fetch emails with label `job` -> PII/header sanitization -> LLM structured extraction (Pydantic) -> Upsert into `applications` and `emails` tables.
2. **JD PDF Ingestion (Hybrid Matching):**
   - **Manual (Day 2 Baseline):** User uploads PDF to a specific application row -> `pypdf` extracts text -> Recursive character chunking (500 tokens, 100 overlap) -> Embed via `text-embedding-004` -> Store in `document_chunks` linked to `application_id`.
   - **Auto-Match (Day 3 Enhancement):** User drops PDF into global uploader -> Extract page 1 metadata (`company`, `role`, `job_id`) -> Check exact `job_id` match first; otherwise LLM matches against open `applications`. If `confidence >= 0.85`, auto-link; if `< 0.85`, save with `application_id = NULL` for manual dropdown assignment in the UI.
3. **Hybrid Chatbot (Tool Calling):** User asks a question -> LLM agent selects between:
   - `query_applications_sql`: Queries relational tables for dates, statuses, deadlines, and counts (parameterized SQL only).
   - `search_job_docs_vector`: Performs cosine similarity search in `pgvector` (optionally filtered by `company` or `application_id`) to retrieve relevant JD/email chunks.
   - Response MUST include inline citations (e.g., `[Email: 2026-12-15]` or `[JD Chunk #3]`).

---

## 5. Data Contracts

### 5.1 Database Schema (PostgreSQL + pgvector)
```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE applications (
    id SERIAL PRIMARY KEY,
    company VARCHAR(255) NOT NULL,
    role VARCHAR(255) NOT NULL,
    job_id VARCHAR(100),
    status VARCHAR(50) NOT NULL CHECK (status IN ('Applied', 'Assessment', 'Interview', 'Rejected', 'Declined', 'Offer', 'Needs Review')),
    salary_min INTEGER, -- Annualized base salary; NULL if none
    salary_max INTEGER, -- Same as salary_min if single number
    salary_source VARCHAR(50) NOT NULL DEFAULT 'None' CHECK (salary_source IN ('Company', 'User Expected', 'None')),
    applied_date TIMESTAMP,
    assessment_deadline TIMESTAMP,
    jd_filename VARCHAR(255),
    portal_url VARCHAR(500),
    location VARCHAR(255),
    memo TEXT,
    last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(company, role)
);

CREATE TABLE emails (
    id SERIAL PRIMARY KEY,
    application_id INTEGER REFERENCES applications(id) ON DELETE CASCADE,
    gmail_id VARCHAR(255) UNIQUE NOT NULL,
    subject TEXT NOT NULL,
    sender VARCHAR(255),
    received_at TIMESTAMP NOT NULL,
    category VARCHAR(50) NOT NULL CHECK (category IN ('Applied', 'Assessment', 'Interview', 'Rejected', 'Other')),
    raw_body TEXT NOT NULL,
    confidence_score FLOAT NOT NULL,
    needs_review BOOLEAN DEFAULT FALSE
);

CREATE TABLE document_chunks (
    id SERIAL PRIMARY KEY,
    application_id INTEGER REFERENCES applications(id) ON DELETE CASCADE, -- NULL if unassigned
    source_type VARCHAR(50) NOT NULL CHECK (source_type IN ('jd_pdf', 'email')),
    filename VARCHAR(255),
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding vector(768)
);
```

### 5.2 Pydantic Extraction & Matching Schemas (Strict Structured Output)
```python
from pydantic import BaseModel, Field
from typing import Literal, Optional
from datetime import datetime

class EmailExtraction(BaseModel):
    company: str = Field(..., description="Normalized company name")
    role: str = Field(..., description="Job title; 'Unknown' if not stated")
    job_id: Optional[str] = Field(None, description="Requisition or Job ID if mentioned")
    category: Literal["Applied", "Assessment", "Interview", "Rejected", "Other"]
    assessment_deadline: Optional[datetime] = Field(None, description="ISO timestamp if an assessment/interview deadline is mentioned")
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    reasoning: str = Field(..., description="Brief 1-sentence justification for classification")
    salary_min: Optional[int] = Field(None, description="Minimum annual salary as integer, e.g. 110000")
    salary_max: Optional[int] = Field(None, description="Maximum annual salary as integer; same as salary_min if a single number")
    salary_source: Literal["Company", "User Expected", "None"] = Field("None", description="'Company' if listed by employer, 'User Expected' if candidate stated it, else 'None'")
    portal_url: Optional[str] = Field(None, description="Candidate portal or application status URL if explicitly provided in the email")
    location: Optional[str] = Field(None, description="Workplace location or work mode if stated, e.g. 'Seattle, WA (Hybrid)' or 'Remote (US)'")

class JDMatchResult(BaseModel):
    matched_application_id: Optional[int] = Field(None, description="ID of matching application, or null if no confident match")
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    reasoning: str = Field(..., description="Brief 1-sentence justification for match")
```
*Rules:*
- If `EmailExtraction.confidence_score < 0.75`, set `emails.needs_review = TRUE` and flag the row in the UI for human-in-the-loop confirmation.
- If `JDMatchResult.confidence_score < 0.85` (or no match), store chunks with `application_id = NULL` and prompt the user to assign the PDF manually in the UI.

---

## 6. API Endpoints
- `POST /api/sync-emails` — Fetches unread/new `job`-labeled emails via MCP, runs extraction, upserts DB.
- `GET /api/applications` — Returns all applications (supports `?status=` and `?search=` filters).
- `PATCH /api/applications/{id}` — Human-in-the-loop manual override for status/role/company.
- `POST /api/applications/{id}/upload-jd` — Manual row-level PDF upload; chunks, embeds, and stores in `document_chunks`.
- `POST /api/upload-jd-auto` — Global PDF upload; checks exact `job_id` match first, falls back to LLM matching (`>= 0.85` auto-links; `< 0.85` saves as unassigned).
- `PATCH /api/documents/{filename}/assign` — Manually links an unassigned PDF's chunks to an `application_id`.
- `POST /api/chat` — Accepts `{ "message": str, "history": list }`, executes tool calling, streams or returns `{ "answer": str, "citations": list }`.

---

## 7. Phased Build Order & Acceptance Criteria

### Phase 1: Infrastructure & Ingestion (Day 1)
- [ ] `docker-compose.yml` spins up Postgres (`pgvector`) + FastAPI backend cleanly.
- [ ] `POST /api/sync-emails` parses sample/real emails into valid `EmailExtraction` JSON and persists them without duplicating `gmail_id`.
- [ ] Low-confidence emails (`< 0.75`) are flagged `needs_review = True`.

### Phase 2: PDF RAG & Hybrid Chatbot (Day 2)
- [ ] `POST /api/applications/{id}/upload-jd` parses a PDF and writes 768-dim vectors to `document_chunks`.
- [ ] `POST /api/chat` accurately routes structured questions to SQL tool and unstructured questions to Vector tool.
- [ ] Chatbot refuses to hallucinate when a JD is missing and cites sources when present.

### Phase 3: Frontend UI, Auto-Matching & Automated Evals (Day 3)
- [ ] React + TypeScript UI displays application table, status badges, "Needs Review" filter, PDF upload button, and interactive Chat panel.
- [ ] Global PDF uploader auto-links high-confidence matches (`>= 0.85`) and flags low-confidence/unmatched PDFs for manual assignment in the UI.
- [ ] `evals/run_evals.py` evaluates extraction accuracy and RAG grounding on a versioned golden dataset (`evals/golden_dataset.json`), outputting a comparison table (Accuracy, Latency, Cost) across 2 models.

---

## 8. Commands
- Start stack: `docker compose up --build`
- Run backend tests: `pytest backend/tests`
- Run LLM evals: `python evals/run_evals.py`
- Start frontend dev: `cd frontend && npm run dev`