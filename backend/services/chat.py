"""Hybrid SQL + Vector RAG chatbot agent with Gemini tool calling and grounded citations."""

from __future__ import annotations

import logging
import time
from collections import Counter
from dataclasses import dataclass
from typing import Any

from google import genai
from google.genai import types
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from backend.config import Settings, get_settings
from backend.models.db_models import Application, Email
from backend.models.schemas import ChatCitation, ChatHistoryMessage, ChatResponse
from backend.services.extraction import load_prompt
from backend.services.rag import EmbeddingProvider, GeminiEmbedder, search_job_docs_vector

logger = logging.getLogger(__name__)

_ALLOWED_STATUSES = {
    "Applied",
    "Assessment",
    "Interview",
    "Rejected",
    "Declined",
    "Offer",
    "Needs Review",
}
_ALLOWED_SOURCE_TYPES = {"jd_pdf", "email"}


@dataclass(slots=True)
class ChatExecutionResult:
    """Internal chat execution result with token & latency telemetry for evals."""

    response: ChatResponse
    input_tokens: int = 0
    output_tokens: int = 0


def query_applications_sql(
    db: Session,
    *,
    company: str | None = None,
    role: str | None = None,
    location: str | None = None,
    status: str | None = None,
    has_upcoming_deadline: bool | None = None,
    needs_review_only: bool | None = None,
    include_emails: bool = True,
    limit: int = 25,
) -> tuple[dict[str, Any], list[ChatCitation]]:
    """Strictly parameterized relational query over applications & emails.

    NEVER accepts or executes raw LLM-generated SQL strings (AGENTS.md Rule 5).
    """
    clamped_limit = max(1, min(int(limit or 25), 50))

    stmt = (
        select(Application)
        .options(selectinload(Application.emails))
        .order_by(Application.last_updated.desc(), Application.id.desc())
    )

    if company and company.strip():
        stmt = stmt.where(Application.company.ilike(f"%{company.strip()}%"))

    if role and role.strip():
        stmt = stmt.where(Application.role.ilike(f"%{role.strip()}%"))

    if location and location.strip():
        stmt = stmt.where(Application.location.ilike(f"%{location.strip()}%"))

    if status and status.strip():
        normalized_status = status.strip()
        if normalized_status not in _ALLOWED_STATUSES:
            return (
                {
                    "error": (
                        f"Invalid status '{normalized_status}'. "
                        f"Allowed values: {sorted(_ALLOWED_STATUSES)}."
                    ),
                    "applications": [],
                },
                [],
            )
        if normalized_status == "Needs Review":
            stmt = stmt.where(
                or_(
                    Application.status == "Needs Review",
                    Application.emails.any(Email.needs_review.is_(True)),
                )
            )
        else:
            stmt = stmt.where(Application.status == normalized_status)

    if needs_review_only is True:
        stmt = stmt.where(
            or_(
                Application.status == "Needs Review",
                Application.emails.any(Email.needs_review.is_(True)),
            )
        )

    if has_upcoming_deadline is True:
        stmt = stmt.where(Application.assessment_deadline.is_not(None))
    elif has_upcoming_deadline is False:
        stmt = stmt.where(Application.assessment_deadline.is_(None))

    all_matching = db.scalars(stmt).all()
    status_counts = dict(Counter(a.status for a in all_matching))
    limited_apps = all_matching[:clamped_limit]

    citations: list[ChatCitation] = []
    app_payloads: list[dict[str, Any]] = []

    for app in limited_apps:
        app_citation_label = f"[Application: {app.company} - {app.role}]"
        has_flagged_email = any(e.needs_review for e in app.emails)

        email_entries: list[dict[str, Any]] = []
        if include_emails:
            for email in app.emails[:5]:
                date_str = email.received_at.strftime("%Y-%m-%d")
                email_label = f"[Email: {date_str}]"
                snippet = f"{email.subject}: {email.raw_body[:220]}".strip()
                email_entries.append(
                    {
                        "received_at": email.received_at.isoformat(),
                        "subject": email.subject,
                        "category": email.category,
                        "confidence_score": round(email.confidence_score, 2),
                        "needs_review": email.needs_review,
                        "snippet": email.raw_body[:300],
                        "citation": email_label,
                    }
                )
                citations.append(
                    ChatCitation(
                        label=email_label,
                        source_type="email",
                        company=app.company,
                        role=app.role,
                        filename=email.subject[:120],
                        snippet=snippet[:280],
                    )
                )

        if not email_entries:
            summary_parts = [f"Status: {app.status}"]
            if app.applied_date:
                summary_parts.append(f"Applied: {app.applied_date.strftime('%Y-%m-%d')}")
            if app.assessment_deadline:
                summary_parts.append(f"Deadline: {app.assessment_deadline.isoformat()}")
            if app.salary_min is not None:
                summary_parts.append(
                    f"Salary: ${app.salary_min:,}-${app.salary_max or app.salary_min:,} ({app.salary_source})"
                )
            citations.append(
                ChatCitation(
                    label=app_citation_label,
                    source_type="application",
                    company=app.company,
                    role=app.role,
                    snippet="; ".join(summary_parts),
                )
            )

        app_payloads.append(
            {
                "id": app.id,
                "company": app.company,
                "role": app.role,
                "job_id": app.job_id,
                "status": app.status,
                "salary_min": app.salary_min,
                "salary_max": app.salary_max,
                "salary_source": app.salary_source,
                "applied_date": app.applied_date.isoformat() if app.applied_date else None,
                "assessment_deadline": (
                    app.assessment_deadline.isoformat() if app.assessment_deadline else None
                ),
                "jd_filename": app.jd_filename,
                "portal_url": app.portal_url,
                "location": app.location,
                "memo": app.memo,
                "needs_review": (app.status == "Needs Review" or has_flagged_email),
                "citation": app_citation_label,
                "emails": email_entries,
            }
        )

    result = {
        "total_matching": len(all_matching),
        "returned_count": len(app_payloads),
        "status_counts": status_counts,
        "applications": app_payloads,
    }
    return result, citations


def _run_vector_search_tool(
    db: Session,
    *,
    query: str,
    company: str | None = None,
    application_id: int | None = None,
    source_type: str | None = None,
    top_k: int = 5,
    embedder: EmbeddingProvider | None = None,
    settings: Settings | None = None,
) -> tuple[dict[str, Any], list[ChatCitation]]:
    valid_source = source_type if source_type in _ALLOWED_SOURCE_TYPES else None
    hits = search_job_docs_vector(
        db=db,
        query=query,
        company=company,
        application_id=application_id,
        source_type=valid_source,  # type: ignore[arg-type]
        top_k=max(1, min(int(top_k or 5), 10)),
        embedder=embedder,
        settings=settings,
    )

    if not hits:
        note = (
            "No matching JD PDF or email document chunks were found in the database. "
            "Do NOT guess or invent job requirements—explicitly tell the user no matching JD/document was found."
        )
        return {"match_count": 0, "matches": [], "note": note}, []

    citations: list[ChatCitation] = []
    matches_payload: list[dict[str, Any]] = []
    for hit in hits:
        matches_payload.append(
            {
                "citation": hit.citation,
                "company": hit.company,
                "role": hit.role,
                "source_type": hit.source_type,
                "filename": hit.filename,
                "chunk_index": hit.chunk_index,
                "similarity": hit.similarity,
                "content": hit.content,
            }
        )
        citations.append(
            ChatCitation(
                label=hit.citation,
                source_type=hit.source_type,
                company=hit.company,
                role=hit.role,
                filename=hit.filename,
                chunk_index=hit.chunk_index,
                similarity=hit.similarity,
                snippet=hit.content[:280],
            )
        )

    return {"match_count": len(matches_payload), "matches": matches_payload}, citations


def _build_tool_declarations() -> list[types.Tool]:
    query_sql_decl = types.FunctionDeclaration(
        name="query_applications_sql",
        description=(
            "Query the relational job applications and emails database using safe parameterized filters. "
            "Use for structured questions about application counts, statuses, applied dates, assessment "
            "deadlines, salary ranges, status portal URLs, Needs Review items, and email timelines."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "company": types.Schema(
                    type=types.Type.STRING,
                    description="Optional company name substring filter (case-insensitive).",
                ),
                "role": types.Schema(
                    type=types.Type.STRING,
                    description="Optional job role/title substring filter (case-insensitive).",
                ),
                "location": types.Schema(
                    type=types.Type.STRING,
                    description="Optional workplace location substring filter (e.g. 'Remote', 'Seattle', 'Hybrid').",
                ),
                "status": types.Schema(
                    type=types.Type.STRING,
                    description=(
                        "Optional status filter: Applied, Assessment, Interview, Rejected, Declined, Offer, or Needs Review."
                    ),
                ),
                "has_upcoming_deadline": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Set true to filter only applications with an assessment/interview deadline.",
                ),
                "needs_review_only": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Set true to return only applications flagged for human review.",
                ),
                "include_emails": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Whether to include linked email metadata and snippets (default true).",
                ),
                "limit": types.Schema(
                    type=types.Type.INTEGER,
                    description="Maximum number of applications to return (1 to 50, default 25).",
                ),
            },
        ),
    )

    search_vector_decl = types.FunctionDeclaration(
        name="search_job_docs_vector",
        description=(
            "Perform semantic cosine similarity search in pgvector over uploaded Job Description PDFs "
            "and indexed emails. Use for unstructured questions about required skills, tech stack, "
            "qualifications, responsibilities, benefits, or details inside a JD."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Natural language semantic search query.",
                ),
                "company": types.Schema(
                    type=types.Type.STRING,
                    description="Optional company name filter (case-insensitive substring).",
                ),
                "application_id": types.Schema(
                    type=types.Type.INTEGER,
                    description="Optional exact application ID filter.",
                ),
                "source_type": types.Schema(
                    type=types.Type.STRING,
                    description="Optional document source filter: 'jd_pdf' or 'email'.",
                ),
                "top_k": types.Schema(
                    type=types.Type.INTEGER,
                    description="Number of top matching chunks to return (1 to 10, default 5).",
                ),
            },
            required=["query"],
        ),
    )

    return [types.Tool(function_declarations=[query_sql_decl, search_vector_decl])]


def _dedupe_and_prioritize_citations(
    citations: list[ChatCitation],
    answer_text: str,
) -> list[ChatCitation]:
    seen: set[tuple[str, str, str | None, int | None]] = set()
    unique: list[ChatCitation] = []
    for c in citations:
        key = (c.label, c.source_type, c.company, c.chunk_index)
        if key not in seen:
            seen.add(key)
            unique.append(c)

    referenced = [c for c in unique if c.label in answer_text]
    if referenced:
        return referenced[:8]
    return unique[:6]


class HybridChatAgent:
    """Tool-calling Gemini agent routing between parameterized SQL and pgvector RAG."""

    def __init__(
        self,
        settings: Settings | None = None,
        model_name: str | None = None,
        prompt_version: str | None = None,
        client: genai.Client | None = None,
        embedder: EmbeddingProvider | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.model_name = model_name or self.settings.gemini_primary_model
        self.prompt_version = prompt_version or self.settings.chat_prompt_version
        self.system_prompt = load_prompt(self.prompt_version, self.settings.prompts_dir)
        self._client = client
        self._embedder = embedder
        self._tools = _build_tool_declarations()

    def _get_client(self) -> genai.Client:
        if self._client is None:
            if not self.settings.gemini_api_key:
                raise RuntimeError(
                    "GEMINI_API_KEY is not set. Add it to your .env file before using /api/chat."
                )
            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    def _get_embedder(self) -> EmbeddingProvider:
        if self._embedder is None:
            self._embedder = GeminiEmbedder(settings=self.settings, client=self._client)
        return self._embedder

    def _build_initial_contents(
        self,
        message: str,
        history: list[ChatHistoryMessage],
    ) -> list[types.Content]:
        contents: list[types.Content] = []
        for turn in history:
            gemini_role = "model" if turn.role in ("assistant", "model") else "user"
            contents.append(
                types.Content(
                    role=gemini_role,
                    parts=[types.Part.from_text(text=turn.content)],
                )
            )
        contents.append(
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=message)],
            )
        )
        return contents

    def _execute_tool(
        self,
        db: Session,
        tool_name: str,
        tool_args: dict[str, Any],
    ) -> tuple[dict[str, Any], list[ChatCitation]]:
        if tool_name == "query_applications_sql":
            return query_applications_sql(
                db=db,
                company=tool_args.get("company"),
                role=tool_args.get("role"),
                location=tool_args.get("location"),
                status=tool_args.get("status"),
                has_upcoming_deadline=tool_args.get("has_upcoming_deadline"),
                needs_review_only=tool_args.get("needs_review_only"),
                include_emails=tool_args.get("include_emails", True),
                limit=tool_args.get("limit", 25),
            )

        if tool_name == "search_job_docs_vector":
            query = str(tool_args.get("query") or "").strip()
            if not query:
                return {"error": "Missing required parameter 'query'.", "matches": []}, []
            return _run_vector_search_tool(
                db=db,
                query=query,
                company=tool_args.get("company"),
                application_id=tool_args.get("application_id"),
                source_type=tool_args.get("source_type"),
                top_k=tool_args.get("top_k", 5),
                embedder=self._get_embedder(),
                settings=self.settings,
            )

        return {"error": f"Unknown tool '{tool_name}'."}, []

    def run_with_metrics(
        self,
        db: Session,
        message: str,
        history: list[ChatHistoryMessage] | None = None,
    ) -> ChatExecutionResult:
        client = self._get_client()
        contents = self._build_initial_contents(message, history or [])
        config = types.GenerateContentConfig(
            system_instruction=self.system_prompt,
            temperature=0.1,
            tools=self._tools,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )

        collected_citations: list[ChatCitation] = []
        tools_used: list[str] = []
        total_input_tokens = 0
        total_output_tokens = 0
        answer_text = ""

        start = time.perf_counter()

        for _round in range(self.settings.chat_max_tool_rounds + 1):
            response = client.models.generate_content(
                model=self.model_name,
                contents=contents,
                config=config,
            )

            usage = getattr(response, "usage_metadata", None)
            total_input_tokens += int(getattr(usage, "prompt_token_count", 0) or 0)
            total_output_tokens += int(getattr(usage, "candidates_token_count", 0) or 0)

            function_calls = list(getattr(response, "function_calls", None) or [])
            if not function_calls:
                answer_text = (getattr(response, "text", None) or "").strip()
                break

            # Preserve the model's function-call turn in conversation history.
            candidates = getattr(response, "candidates", None) or []
            if candidates and getattr(candidates[0], "content", None) is not None:
                contents.append(candidates[0].content)
            else:
                contents.append(
                    types.Content(
                        role="model",
                        parts=[
                            types.Part.from_function_call(
                                name=fc.name,
                                args=dict(fc.args or {}),
                            )
                            for fc in function_calls
                        ],
                    )
                )

            response_parts: list[types.Part] = []
            for fc in function_calls:
                tool_name = str(fc.name)
                tool_args = dict(fc.args or {})
                tools_used.append(tool_name)

                tool_payload, new_citations = self._execute_tool(db, tool_name, tool_args)
                collected_citations.extend(new_citations)
                response_parts.append(
                    types.Part.from_function_response(
                        name=tool_name,
                        response=tool_payload,
                    )
                )

            contents.append(types.Content(role="user", parts=response_parts))

        if not answer_text:
            answer_text = (
                "I could not generate a grounded answer within the tool-calling limit. "
                "Please rephrase or narrow your question to a specific company or role."
            )

        latency_ms = round((time.perf_counter() - start) * 1000.0, 1)
        final_citations = _dedupe_and_prioritize_citations(collected_citations, answer_text)

        logger.info(
            "Chat completed model=%s prompt=%s tools=%s citations=%d latency_ms=%.1f",
            self.model_name,
            self.prompt_version,
            tools_used,
            len(final_citations),
            latency_ms,
        )

        chat_response = ChatResponse(
            answer=answer_text,
            citations=final_citations,
            tools_used=tools_used,
            model_name=self.model_name,
            latency_ms=latency_ms,
        )
        return ChatExecutionResult(
            response=chat_response,
            input_tokens=total_input_tokens,
            output_tokens=total_output_tokens,
        )

    def chat(
        self,
        db: Session,
        message: str,
        history: list[ChatHistoryMessage] | None = None,
    ) -> ChatResponse:
        return self.run_with_metrics(db=db, message=message, history=history).response
