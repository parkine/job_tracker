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
