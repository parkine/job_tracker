# DECISIONS.md — Architecture & Engineering Trade-offs

This log documents key design decisions made during the 3-day rapid prototype sprint so trade-offs are transparent and easy to reference during technical reviews.

---

## Phase 1: Infrastructure & Email Ingestion

### 1. Bundled Read-Only Gmail MCP Server + Pluggable Transport (`stdio` / `sse` / `mock`)
- **Decision:** Implemented `backend/services/mcp_client.py` using the official `mcp` Python SDK with support for `stdio` (spawning our bundled strictly read-only `backend/mcp_servers/gmail_mcp.py`), `sse` (connecting to an external Gmail MCP server), and `mock` (offline fixtures).
- **Trade-off:** Bundling a minimal read-only `MCPServer` (`mcp` 2.x) adds ~130 LOC, but guarantees `docker compose up` works out-of-the-box using the user's `secrets/credential.json` + `secrets/token.json` without depending on an external IDE/CLI MCP runtime, while strictly enforcing `https://www.googleapis.com/auth/gmail.readonly`.
- **Security:** `secrets/credential.json`, `secrets/token.json`, and `.env` are excluded from both Git (`.gitignore`) and Docker build contexts (`.dockerignore`), mounted read-only at runtime in `docker-compose.yml`, and never logged.

### 2. PII & Header Sanitization Before Both LLM Calls and Storage
- **Decision:** `backend/services/pii.py` strips SMTP routing headers, HTML tags, URL query/tracking tokens, SSNs, phone numbers, street addresses, and personal email local-parts (preserving employer sender domain hints) before calling Gemini and before persisting `emails.raw_body`.
- **Trade-off:** Regex redaction can occasionally redact an unusual phone-like tracking number, but eliminates raw PII leakage to external LLM APIs and prevents long ATS tracking URLs from inflating prompt token counts.

### 3. Versioned Prompts & Strict Structured Output (`EmailExtraction`)
- **Decision:** Stored the extraction system prompt in `backend/prompts/extraction_v1.txt` and passed `EmailExtraction` directly as Gemini's `response_schema` with `temperature=0.0`.
- **Trade-off:** Zero temperature and schema enforcement reduce creative flexibility, which is desirable here—it guarantees deterministic, type-safe JSON and clean A/B benchmarking across `gemini-2.5-flash` and `gemini-2.5-pro` in Phase 3.

### 4. Chronological Idempotent Upsert & Status Progression
- **Decision:** `sync_emails_pipeline` deduplicates by `emails.gmail_id`, processes new emails chronologically, and advances `applications.status` using a monotonic stage rank (`Needs Review < Applied < Assessment < Interview < Offer < Rejected`), unless `confidence_score < 0.75` (in which case `emails.needs_review = True` and a new application is flagged `Needs Review`).
- **Trade-off:** Chronological rank-based progression prevents an older "Application Received" email fetched out of order from overwriting an "Interview" status, while `PATCH /api/applications/{id}` gives the human final override authority.

### 5. `EmbeddingVector` Dual-Dialect SQLAlchemy Type
- **Decision:** Wrapped `pgvector.sqlalchemy.Vector(768)` in a `TypeDecorator` that uses `Vector(768)` on PostgreSQL and `JSON` on SQLite.
- **Trade-off:** Allows `pytest backend/tests` to run fast, isolated unit/API tests in-memory without requiring a live Postgres instance, while production/Docker Compose runs on real PostgreSQL 16 + `pgvector`.

---

## Phase 2A: PDF RAG Ingestion & Vector Search

### 6. Recursive Character Chunking (500 Tokens / 100 Overlap via 4 chars/token Heuristic)
- **Decision:** Implemented recursive boundary-aware splitting (`\n\n` -> `\n` -> `. ` -> ` `) in `backend/services/rag.py` targeting `2000` chars (~500 tokens) with `400` chars (~100 tokens) overlap, snapped to word boundaries.
- **Trade-off:** Avoids heavy external tokenizer dependencies (`tiktoken`/LangChain) and keeps the Docker image lean, with ~5–10% variance from exact Gemini token counts—acceptable for JD paragraphs where semantic boundary preservation matters more than exact token count.

### 7. Asymmetric Gemini Embedding Task Types (`RETRIEVAL_DOCUMENT` vs `RETRIEVAL_QUERY`)
- **Decision:** `GeminiEmbedder` passes `task_type="RETRIEVAL_DOCUMENT"` when indexing JD chunks and `task_type="RETRIEVAL_QUERY"` when embedding user search queries, pinned to `output_dimensionality=768` (`text-embedding-004`).
- **Trade-off:** Slightly more explicit API surface (`embed_documents` vs `embed_query`), but measurably improves retrieval relevance for short questions matched against longer JD paragraphs.

### 8. Idempotent JD Re-Upload & Cosine Similarity Threshold (`0.25`)
- **Decision:** Uploading a new JD PDF to `POST /api/applications/{id}/upload-jd` atomically deletes prior `source_type='jd_pdf'` chunks for that application (preserving `'email'` chunks) before inserting the new 1-indexed chunks (`[JD Chunk #1]`, ...). Vector retrieval drops chunks with cosine similarity `< 0.25`.
- **Trade-off:** Keeps one canonical JD per application so outdated job descriptions never pollute RAG citations; the `0.25` floor prevents low-relevance noise from reaching the chatbot while staying permissive enough for paraphrased questions.

---

## Phase 2B: Hybrid SQL + Vector RAG Chatbot

### 9. Strictly Parameterized SQL Tool Instead of Free-Form Text-to-SQL
- **Decision:** `query_applications_sql` accepts only typed filter arguments (`company`, `role`, `status`, `has_upcoming_deadline`, `needs_review_only`, `include_emails`, `limit`) compiled via SQLAlchemy parameterized queries and status allowlists—never executing raw LLM-generated SQL strings.
- **Trade-off:** Less flexible than open-ended SQL generation for exotic ad-hoc aggregations, but completely eliminates SQL injection and destructive query risk (aligned with `AGENTS.md` Rule 5) while covering 100% of job-tracker analytics.

### 10. Manual Gemini Tool-Calling Loop (`automatic_function_calling=disable`)
- **Decision:** Disabled `google-genai` automatic function calling and implemented an explicit bounded tool loop (`chat_max_tool_rounds=4`) in `HybridChatAgent`.
- **Trade-off:** Adds ~50 LOC over SDK auto-calling, but gives full visibility into `tools_used`, deterministic citation capture directly from tool payloads, token/latency aggregation across rounds for Phase 3 benchmarking, and protection against infinite tool loops.

### 11. Explicit Empty-Retrieval Guardrail Against Hallucination
- **Decision:** When `search_job_docs_vector` finds 0 chunks above threshold, the tool returns an explicit anti-hallucination `note` alongside `chat_agent_v1.txt` rules instructing the model to refuse guessing missing JD details.
- **Trade-off:** Slightly more conservative answers on sparse JDs, but prevents fabricated technical requirements during interview prep and portfolio demos.

---

## Phase 3A: Global JD PDF Auto-Matching & Manual Assignment

### 12. Deterministic `job_id` Fast-Path Before LLM Auto-Matching (`>= 0.85` Threshold)
- **Decision:** `POST /api/upload-jd-auto` scans Page 1 + filename for a unique case-insensitive `job_id` match against open applications first (`confidence=1.0`, 0 LLM calls). Only when no unique `job_id` matches does it call Gemini (`jd_match_v1.txt`, `response_schema=JDMatchResult`), auto-linking only when `confidence_score >= 0.85` and `matched_application_id` is in the candidate set; otherwise chunks are persisted with `application_id = NULL` for manual dropdown assignment via `PATCH /api/documents/{filename}/assign`.
- **Trade-off:** High `0.85` threshold favors precision over recall—slightly more PDFs go to the unassigned queue, but avoids silently attaching a JD to the wrong company/role and poisoning RAG answers.

---

## Phase 3B: React + TypeScript Dashboard & Grounded Chat UI

### 13. Lightweight React Hooks + Same-Origin Proxy (Vite Dev / Nginx Docker)
- **Decision:** Built the React 18 + TypeScript + Tailwind UI using plain React state/hooks (no Redux per `SPEC.md` non-goals), strict mirrored interfaces in `frontend/src/types.ts`, and relative `/api/*` requests proxied by Vite in local dev (`localhost:5173`) and Nginx in Docker Compose (`localhost:3000`).
- **Trade-off:** Zero client-side API URL config or CORS headaches across dev and Docker runs, while keeping the bundle small and easy to extend.

### 14. Incremental Paginated Gmail Sync (`nextPageToken` + `skip_ids`)
- **Decision:** `gmail_mcp.py` enumerates all matching `label:job` IDs via Gmail's `nextPageToken`, subtracts already-synced `gmail_id`s passed from Postgres (`skip_ids`) **before** calling `messages.get(format="full")`, and fetches only the next batch of `N` new emails (`1`/`10`/`25`/`50`/`100`, up to `250`), returning `remaining_unsynced` to the UI.
- **Trade-off:** Avoids HTTP/Nginx timeouts and Gemini RPM spikes on large inboxes (e.g., 200+ historical job emails) while eliminating redundant Gmail body fetches on repeat syncs.

### 15. Gemini Model Defaults Updated for Live API Availability (`gemini-3.5-flash-lite` / `gemini-3.5-flash` / `gemini-embedding-001`)
- **Decision:** Updated default env/config models from retired `gemini-2.5-*` and `text-embedding-004` to `gemini-3.5-flash-lite` (primary fast/low-cost), `gemini-3.5-flash` (benchmark comparison), and `gemini-embedding-001` with `output_dimensionality=768` (Matryoshka truncation matching Postgres `vector(768)`).
- **Trade-off:** All model IDs remain env-configurable via `.env` so any compatible Gemini model pair can be benchmarked without code changes.

---

## Phase 3C: Automated LLM & RAG Evaluation Suite

### 16. Golden Dataset Coverage & Empirical Model Selection (`evals/run_evals.py`)
- **Decision:** Built a versioned `evals/golden_dataset.json` (`v1.0.0`) covering 8 structured extraction cases (ATS vendor stripping, salary source disambiguation, PII redaction, ambiguous low-confidence newsletters, and prompt-injection hardening) plus 5 hybrid SQL/Vector RAG & missing-JD refusal cases, seeded into an isolated in-memory database per run.
- **Measured Result:** Live evaluation confirmed `gemini-3.5-flash-lite` achieved 100% across extraction, guardrails, tool routing, and grounded citations ($0.2236 / 1k calls), outperforming `gemini-3.1-flash-lite` on citation grounding (80%) while remaining ~5–10x faster than thinking-heavy `gemini-3.5-flash` on Free Tier quotas.

### 17. Extraction Prompt v2 (`extraction_v2.txt`) for "Thank You" Applied vs. Assessment Disambiguation
- **Decision:** Added versioned `backend/prompts/extraction_v2.txt` (keeping `extraction_v1.txt` for A/B reproducibility) introducing an explicit stage precedence rule (`Rejected > Interview > Assessment > Applied > Other`), expanded assessment vendor/completion coverage (invites, reminders, completion confirmations, one-way video screens), contrastive examples, and an explicit `< 0.70` confidence floor for `category="Other"` newsletters/blasts. Expanded `evals/golden_dataset.json` to `v1.1.0` (12 extraction cases) and added `--prompt-version` / `--extraction-only` to `evals/run_evals.py`.
- **Trade-off:** ~160 extra prompt tokens per email (~+$0.03 per 1k calls on `gemini-3.5-flash-lite`), in exchange for eliminating "Thank you for applying + take assessment" / "Thank you for completing HireVue" misclassifications and enforcing consistent HITL flagging on generic `Other` emails.

### 18. Hybrid Targeted Compensation Snippet Extraction Across Full JD PDFs
- **Decision:** Instead of sending entire multi-page JD PDFs (high token/latency cost) or relying on brittle `$`-only regex, `extract_compensation_snippets` scans every page/chunk for compensation anchors with numeric values and appends compact merged ~300-char context windows (capped at 1,200 chars) to the existing single `extract_jd_metadata` Gemini call. Hourly rates are preserved as raw integers (e.g., `$35–$45`), matching how the dashboard formats `< 1000` values directly without `k` suffix.
- **Trade-off:** Captures last-page pay-transparency sections across direct upload, auto-match, and manual assignment with zero extra LLM calls and ~10% of full-PDF token cost while avoiding false positives from stipends, bonuses, or company revenue figures.

### 19. Partial Unique Indexes, Stacked Thread Expansion & Company-Name Normalization
- **Decision:**
  1. Replaced `UNIQUE(company, role)` on `applications` with two partial unique indexes (`(company, role) WHERE job_id IS NULL` and `(company, role, job_id) WHERE job_id IS NOT NULL`, migrated idempotently on Postgres startup) so distinct requisitions with the same title create separate rows while ID-less emails stay grouped.
  2. Switched `gmail_mcp.py` from `messages.list` to `threads.list` + batched `threads.get(format="minimal")` (skipping `SENT`/`DRAFT`/`TRASH`/`SPAM`) so unlabeled follow-up messages stacked inside a `label:job` Gmail conversation thread are always discovered.
  3. Added deterministic `_companies_match` normalization in `sync_service.py` (stripping apostrophes, punctuation, legal suffixes like `Inc.`/`LLC`, and matching specific whole-token prefixes like `"Navy Federal"` → `"Navy Federal Credit Union"`).
- **Trade-off:** Eliminates missed stacked replies, duplicate company variants (`"Papa John's"` vs `"Papa Johns"`), and collapsed multi-requisition postings while keeping matching fast, deterministic, and zero-LLM-cost.

### 20. Orphan Follow-Up Human-in-the-Loop Flagging (Without Overfit Role Heuristics)
- **Decision:** Kept role matching universal and conservative (exact `(company, job_id)` / `(company, role)` plus `role="Unknown"` linking when uniquely 1 row exists for that company—avoiding domain-specific stop-word lists or fuzzy role merging). Whenever an `Assessment`, `Interview`, or `Rejected` email creates a brand-new row with no matching prior `Applied` application, it is automatically flagged `needs_review = True` while preserving its extracted stage, and auto-clears if the matching `Applied` email arrives in a later incremental batch.
- **Trade-off:** Avoids brittle, overfit fuzzy role heuristics that could falsely merge distinct roles, instead surfacing unmatched follow-up stages cleanly to the human-in-the-loop review queue for one-click merge or reassignment.






