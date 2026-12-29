# AGENTS.md — Project Context & Engineering Directives for Antigravity

## Project Purpose (Why We Are Building This)
This is a 3-day rapid prototype portfolio project built to demonstrate readiness for an **AI/ML Engineer (Rapid AI Development)** role.

Every architectural choice, code pattern, and documentation file must reflect the core competencies of this role:
1. **Rapid, Modular AI Prototyping:** Clean, extensible Python/FastAPI and React/TypeScript code—not messy single-file scripts.
2. **GenAI & Agentic Workflows:** Strict Pydantic structured outputs, tool calling (hybrid SQL + Vector RAG), embeddings, and grounded citations.
3. **Repeatable AI Evaluations:** Versioned prompts, a golden evaluation dataset, and automated benchmarking comparing models on **quality, latency, and cost**.
4. **Enterprise Readiness & Human Oversight:** Secure data handling (read-only MCP, PII redaction before LLM calls, parameterized SQL), human-in-the-loop review for low-confidence AI outputs, and clear handoff documentation.

---

## How You Should Work (Agent Rules)
1. **Follow `SPEC.md` Strictly:** Do not invent new frameworks, swap out `pgvector` for another vector DB, or add features listed under "Non-Goals."
2. **Keep Prompts & Configs Versioned:** Never hardcode system prompts inline inside route handlers. Store all LLM prompts in `backend/prompts/` (e.g., `extraction_v1.txt`, `chat_agent_v1.txt`) so they can be versioned and evaluated cleanly.
3. **Prioritize Modularity:** Separate concerns into `backend/routers/`, `backend/services/` (extraction, rag, mcp_client), `backend/models/`, and `backend/prompts/`.
4. **Enforce Type Safety:** Use Pydantic v2 on the backend and strict TypeScript interfaces on the frontend (`frontend/src/types.ts`) that mirror the backend schemas.
5. **Security & Privacy First:**
   - Never log raw API keys or full email PII.
   - Always use parameterized SQL queries in the chatbot's `query_applications_sql` tool (never execute raw LLM-generated SQL strings directly against the database).
6. **Verify Before Moving On:** After completing each phase in `SPEC.md`, write and run a quick `pytest` check or `curl` verification before starting the next phase.
7. **Explain Trade-offs Concisely:** Whenever we make a key design choice (e.g., chunk size, similarity threshold, hybrid routing), briefly note it in `DECISIONS.md` so the user can reference it during technical interviews.
8. **Generalize — Never Overfit:** Design prompts, matching logic, and parsers to work universally across any user's inbox, companies, and role types. Do not add one-off hardcoded rules, company-specific hacks, or narrow domain word lists (e.g., internship/season-specific stop words) tailored only to a single user's data—prefer general invariants and surface genuinely ambiguous edge cases to the human-in-the-loop review flow instead.

---

## Commands
- **Start stack:** `docker compose up --build`
- **Run backend tests:** `pytest backend/tests`
- **Run LLM evals:** `python evals/run_evals.py`
- **Start frontend dev:** `cd frontend && npm run dev`

---

## What Matters Most for the Final Demo
- **Zero-friction local run:** `docker compose up` must work out of the box.
- **Visible AI Grounding:** The chat UI must clearly show *which* email or JD snippet backed the answer.
- **Human-in-the-Loop UX:** Low-confidence email classifications (`< 0.75`) and unmatched JD PDFs (`< 0.85`) must be visibly flagged in the dashboard and editable/assignable by the user.
- **Evaluation Artifact:** `evals/run_evals.py` must produce a clean Markdown summary table comparing `gemini-2.5-flash` vs. `gemini-2.5-pro` (accuracy, grounding, latency, estimated cost) that we can paste directly into `README.md`.