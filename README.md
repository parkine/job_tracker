# AI Job Application Tracker & Hybrid SQL/Vector RAG Assistant

A local-first, full-stack GenAI application that ingests `job`-labeled Gmail emails through a **strictly read-only MCP server**, extracts structured application metadata into **PostgreSQL 16 + `pgvector`**, indexes Job Description (JD) PDFs with 768-dim embeddings, and provides a **grounded Hybrid SQL + Vector RAG chatbot** alongside a **human-in-the-loop React/TypeScript dashboard**.

---

## Architecture

```mermaid
flowchart LR
    Gmail["Gmail API (gmail.readonly)"] --> MCP["Read-Only Gmail MCP Server (mcp 2.x)"]
    MCP --> Sync["POST /api/sync-emails"]
    Sync --> PII["PII & Header Sanitizer"]
    PII --> Ext["Gemini Structured Extractor (EmailExtraction)"]
    Ext --> PG[("PostgreSQL 16 + pgvector")]

    PDF["JD PDF Upload (Row or Global Auto-Match)"] --> Parse["pypdf + Recursive Chunker (500/100)"]
    Parse --> Emb["Gemini Embeddings (gemini-embedding-001, 768d)"]
    Emb --> PG

    UI["React 18 + TS + Tailwind Dashboard (:3000 / :5173)"] --> API["FastAPI Backend (:8000)"]
    API --> PG
    API --> Agent["HybridChatAgent (Tool Calling)"]
    Agent -->|Structured| SQLTool["query_applications_sql (Parameterized Only)"]
    Agent -->|Unstructured| VecTool["search_job_docs_vector (pgvector <=>)"]
    SQLTool --> PG
    VecTool --> PG
```

---

## Key Capabilities

- **Strictly Read-Only Gmail MCP Ingestion (`nextPageToken` + Incremental Batching):**
  - Bundled `MCPServer` (`backend/mcp_servers/gmail_mcp.py`) enforces `https://www.googleapis.com/auth/gmail.readonly`, paginates large inboxes via `nextPageToken`, and skips already-synced `gmail_id`s before fetching full email bodies.
  - Supports `MCP_TRANSPORT=stdio` (live Gmail), `sse` (external MCP server), or `mock` (zero-credential demo mode).
- **Enterprise-Style Privacy & Security Guardrails:**
  - `backend/services/pii.py` strips SMTP headers, HTML, URL tracking/auth query tokens, SSNs, phone numbers, street addresses, and personal email local-parts *before* calling Gemini and *before* DB storage.
  - Chatbot `query_applications_sql` uses strictly parameterized SQLAlchemy filters and status allowlists—never executing raw LLM-generated SQL strings.
  - Secrets (`secrets/credential.json`, `secrets/token.json`, `.env`) are excluded from both Git and Docker build contexts and mounted read-only at runtime.
- **Hybrid JD PDF Ingestion & Auto-Matching:**
  - Manual row-level upload (`POST /api/applications/{id}/upload-jd`) and global smart auto-matching (`POST /api/upload-jd-auto`).
  - Exact `job_id` Page-1 fast path (`confidence = 1.0`, zero LLM calls) with Gemini `JDMatchResult` fallback: **`>= 0.85`** auto-links; **`< 0.85`** saves embedded chunks with `application_id = NULL` for manual dropdown linking (`PATCH /api/documents/{filename}/assign`).
- **Human-in-the-Loop Dashboard & Grounded Chat UI:**
  - Low-confidence emails (`< 0.75`) are flagged `Needs Review` for one-click review/override (`PATCH /api/applications/{id}`), including manual `portal_url` tracking and a per-stage date timeline (`Applied`, `Assessment`, `Interview`, `Rejected`, `Due`).
  - Chat UI displays tool-routing badges (`SQL Tool` / `Vector RAG`), model latency, inline citations (`[Email: YYYY-MM-DD]`, `[JD Chunk #N]`), and expandable **Grounded Source Cards**—and refuses to hallucinate when no JD PDF is uploaded.
- **Versioned Prompts & Repeatable Evaluations:**
  - All system prompts live under `backend/prompts/` (`extraction_v1.txt`, `chat_agent_v1.txt`, `jd_match_v1.txt`).
  - `evals/run_evals.py` benchmarks models side-by-side against `evals/golden_dataset.json`.

---

## Automated LLM & RAG Benchmark Results

Measured live against [`evals/golden_dataset.json`](evals/golden_dataset.json) (`v1.0.0` — 8 email extraction cases including ATS-forwarded mail, PII redaction, low-confidence ambiguity, and prompt-injection hardening + 5 hybrid SQL/Vector RAG & missing-JD refusal cases):

| Model | Extraction Category Acc | Structured Field Acc | HITL / Guardrail Acc | Tool Routing Acc | RAG Grounding & Citations | Avg Latency | P95 Latency | Est. Cost / 1k Calls |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `gemini-3.5-flash-lite` | 100.0% (8/8) | 100.0% (8/8) | 100.0% (8/8) | 100.0% (5/5) | 100.0% (5/5) | 5896 ms | 18125 ms | $0.2236 |
| `gemini-3.1-flash-lite` | 100.0% (8/8) | 100.0% (8/8) | 100.0% (8/8) | 100.0% (5/5) | 80.0% (4/5) | 3452 ms | 15473 ms | $0.2103 |

**Takeaway:** `gemini-3.5-flash-lite` is selected as the default model—achieving **100%** across extraction accuracy, prompt-injection/HITL guardrails, hybrid tool routing, and grounded citations at ~$0.22 per 1,000 calls, whereas `gemini-3.1-flash-lite` trades ~41% lower average latency (`3.45s` vs `5.90s`) for slightly weaker inline citation adherence (`80%`).

Re-run the benchmark on any Gemini models configured in `.env`:
```bash
python evals/run_evals.py --models gemini-3.5-flash-lite gemini-3.1-flash-lite --delay-seconds 2.5 --output-md evals/results.md
```

---

## Quickstart (Local Docker Compose)

### 1. Configure Environment
```bash
cp .env.example .env
# Add your GEMINI_API_KEY in .env
```
- **Zero-credential demo mode:** set `MCP_TRANSPORT=mock` in `.env` to sync realistic sample job emails without Gmail OAuth.
- **Live Gmail (`label:job`):** place your Google OAuth Desktop client file at `secrets/credential.json` and run once locally to generate `secrets/token.json`:
  ```bash
  uv sync --dev
  .venv/bin/python -m backend.mcp_servers.gmail_auth
  ```

### 2. Start the Full Stack
```bash
docker compose up --build
```
- **Dashboard UI:** http://localhost:3000
- **FastAPI Backend & Swagger UI:** http://localhost:8000 / http://localhost:8000/docs
- **PostgreSQL 16 + `pgvector`:** `localhost:5432` (`jobtracker` / `jobtracker` / `jobtracker`)

### 3. Local Development Commands
```bash
# Run backend unit & API tests (55 tests)
pytest backend/tests -v

# Run frontend dev server with hot reload (proxies /api -> localhost:8000)
cd frontend && npm install && npm run dev

# Run automated LLM & RAG benchmark
python evals/run_evals.py
```

---

## API Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Service health check |
| `POST` | `/api/sync-emails` | Paginated Gmail MCP sync → PII redaction → Gemini extraction → idempotent upsert |
| `GET` | `/api/applications` | List applications ordered by latest email activity (`?status=`, `?search=`) |
| `POST` | `/api/applications` | Manually create a job application row |
| `PATCH` | `/api/applications/{id}` | Human-in-the-loop override (`status`, `company`, `role`, `location`, salary, `portal_url`, `applied_date`, `mark_reviewed`) |
| `POST` | `/api/applications/{id}/merge` | Merge a duplicate application row into a target application |
| `DELETE` | `/api/applications/{id}` | Delete an accidentally ingested/created application row (cascades linked emails & JD chunks) |
| `GET` | `/api/emails` | List all fetched emails newest-first with linked application metadata (`?category=`, `?needs_review=`, `?search=`) |
| `PATCH` | `/api/emails/{id}` | Reassign a fetched email to another application and/or update its category & review status |
| `DELETE` | `/api/emails/{id}` | Delete an unwanted synced email row from the local tracker |
| `POST` | `/api/applications/{id}/upload-jd` | Manual row-level JD PDF upload, recursive chunking, and 768-dim `pgvector` indexing |
| `DELETE` | `/api/applications/{id}/jd` | Delete an application's indexed JD PDF chunks (preserving email chunks) and clear `jd_filename` |
| `POST` | `/api/upload-jd-auto` | Global JD PDF upload: exact `job_id` match first, LLM fallback (`>= 0.85` auto-link vs unassigned) |
| `GET` | `/api/documents` | List all uploaded JD PDFs (linked & unassigned) with stitched full text and RAG chunks (`?search=`) |
| `GET` | `/api/documents/unassigned` | List unassigned JD PDFs (`application_id IS NULL`) awaiting dropdown linking |
| `PATCH` | `/api/documents/{filename}/assign` | Link an unassigned PDF's embedded chunks to an `application_id` |
| `DELETE` | `/api/documents/unassigned/{filename}` | Delete an unassigned JD PDF's embedded chunks from the queue |
| `POST` | `/api/chat` | Hybrid SQL + Vector RAG assistant returning `{ answer, citations, tools_used, model_name, latency_ms }` |

---

## Project Layout & Docs

- [`SPEC.md`](SPEC.md) — System specification, database schema, Pydantic data contracts, and phased milestones
- [`DECISIONS.md`](DECISIONS.md) — Architecture Decision Records & engineering trade-offs across every phase
- `backend/` — Modular FastAPI routers, services (`pii`, `mcp_client`, `extraction`, `sync_service`, `rag`, `chat`), read-only `mcp_servers/`, SQLAlchemy models, Pydantic schemas, versioned `prompts/`, and `tests/`
- `frontend/` — React 18 + TypeScript + Vite + Tailwind dashboard (`types.ts`, `api.ts`, `hooks/`, `pages/`, `components/`)
- `evals/` — Versioned `golden_dataset.json`, `run_evals.py` benchmark harness, and latest `results.md`
- `.github/workflows/ci.yml` — Automated CI running backend `pytest`, secret hygiene guard, `docker compose config`, and frontend `tsc --noEmit && vite build` on PRs and merges to `dev` and `main`
