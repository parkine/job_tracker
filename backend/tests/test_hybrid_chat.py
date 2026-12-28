"""Phase 2B tests for Hybrid SQL + Vector RAG Chatbot (POST /api/chat)."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.config import Settings
from backend.db.database import Base, get_db
from backend.main import app
from backend.models.db_models import Application, DocumentChunk, Email
from backend.routers.chat import get_chat_agent
from backend.services.chat import HybridChatAgent, query_applications_sql
from backend.services.extraction import load_prompt
from backend.tests.test_pdf_rag import DeterministicBagOfWordsEmbedder


class ScriptedGeminiClient:
    """Deterministic fake google-genai client that drives multi-round tool calling."""

    def __init__(self, handler) -> None:
        self.models = SimpleNamespace(generate_content=self._generate_content)
        self._handler = handler
        self.calls: list[dict] = []

    def _generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        return self._handler(len(self.calls), contents)


def _extract_last_tool_responses(contents) -> dict[str, dict]:
    """Read function_response payloads from the most recent user turn."""
    responses: dict[str, dict] = {}
    if not contents:
        return responses
    last_turn = contents[-1]
    for part in getattr(last_turn, "parts", None) or []:
        fr = getattr(part, "function_response", None)
        if fr is not None:
            responses[fr.name] = dict(fr.response or {})
    return responses


@pytest.fixture()
def chat_db_and_client(monkeypatch):
    monkeypatch.setattr("backend.main.init_db", lambda: None)
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(
        bind=engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    Base.metadata.create_all(bind=engine)

    embedder = DeterministicBagOfWordsEmbedder()

    with TestingSessionLocal() as db:
        northstar = Application(
            company="Northstar AI",
            role="AI/ML Engineer",
            job_id="REQ-88421",
            status="Assessment",
            salary_min=130000,
            salary_max=155000,
            salary_source="Company",
            applied_date=datetime(2026, 12, 15, 14, 30, 0),
            assessment_deadline=datetime(2026, 12, 26, 23, 59, 0),
            jd_filename="northstar_jd.pdf",
            portal_url="https://careers.northstar-ai.example.com/status",
        )
        stripe = Application(
            company="Stripe",
            role="Senior ML Engineer",
            status="Interview",
            applied_date=datetime(2026, 12, 19, 16, 45, 0),
            jd_filename=None,  # Intentionally missing JD PDF!
        )
        flagged = Application(
            company="Talent Digest",
            role="Unknown",
            status="Needs Review",
        )
        db.add_all([northstar, stripe, flagged])
        db.flush()

        db.add_all(
            [
                Email(
                    application_id=northstar.id,
                    gmail_id="chat_gmail_001",
                    subject="Application received - AI/ML Engineer",
                    sender="Northstar Careers <[REDACTED]@northstar-ai.example.com>",
                    received_at=datetime(2026, 12, 15, 14, 30, 0),
                    category="Applied",
                    raw_body="Thank you for applying to Northstar AI for AI/ML Engineer.",
                    confidence_score=0.96,
                    needs_review=False,
                ),
                Email(
                    application_id=flagged.id,
                    gmail_id="chat_gmail_002",
                    subject="Quick engineering opportunities",
                    sender="Digest <[REDACTED]@talent-digest.example.com>",
                    received_at=datetime(2026, 12, 20, 9, 0, 0),
                    category="Other",
                    raw_body="Checking in about opportunities.",
                    confidence_score=0.45,
                    needs_review=True,
                ),
            ]
        )

        jd_text = (
            "Northstar AI requires 3+ years of Python, FastAPI, PostgreSQL pgvector, "
            "structured LLM tool calling, and automated evaluation suites."
        )
        db.add(
            DocumentChunk(
                application_id=northstar.id,
                source_type="jd_pdf",
                filename="northstar_jd.pdf",
                chunk_index=1,
                content=jd_text,
                embedding=embedder.embed_documents([jd_text])[0],
            )
        )
        db.commit()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as client:
        yield client, TestingSessionLocal, embedder

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_chat_prompt_loads_with_tool_and_citation_rules():
    prompt = load_prompt("chat_agent_v1")
    assert "query_applications_sql" in prompt
    assert "search_job_docs_vector" in prompt
    assert "[JD Chunk #N]" in prompt
    assert "[Email: YYYY-MM-DD]" in prompt


def test_query_applications_sql_is_parameterized_and_safe(chat_db_and_client):
    _, session_factory, _ = chat_db_and_client

    with session_factory() as db:
        # Attempt SQL injection payload — must be safely bound and leave tables intact.
        result, _ = query_applications_sql(
            db,
            company="Northstar' OR '1'='1'; DROP TABLE applications;--",
        )
        assert result["total_matching"] == 0
        assert len(db.scalars(select(Application)).all()) == 3

        # Invalid status rejected cleanly.
        bad_status, _ = query_applications_sql(db, status="Hired; DROP TABLE emails;")
        assert "error" in bad_status
        assert bad_status["applications"] == []

        # Valid structured filters.
        deadlines, _ = query_applications_sql(db, has_upcoming_deadline=True)
        assert deadlines["total_matching"] == 1
        assert deadlines["applications"][0]["company"] == "Northstar AI"
        assert deadlines["applications"][0]["portal_url"] == "https://careers.northstar-ai.example.com/status"

        review_only, _ = query_applications_sql(db, needs_review_only=True)
        assert review_only["total_matching"] == 1
        assert review_only["applications"][0]["company"] == "Talent Digest"


def test_chat_routes_structured_question_to_sql_tool(chat_db_and_client):
    client, _, embedder = chat_db_and_client

    def scripted_sql_flow(call_num, contents):
        if call_num == 1:
            return SimpleNamespace(
                function_calls=[
                    SimpleNamespace(
                        name="query_applications_sql",
                        args={"company": "Northstar AI"},
                    )
                ],
                candidates=[],
                usage_metadata=SimpleNamespace(prompt_token_count=150, candidates_token_count=20),
            )
        tool_data = _extract_last_tool_responses(contents)["query_applications_sql"]
        app_row = tool_data["applications"][0]
        return SimpleNamespace(
            function_calls=[],
            text=(
                f"You applied to {app_row['company']} on 2026-12-15 [Email: 2026-12-15]. "
                f"Current status is {app_row['status']}."
            ),
            usage_metadata=SimpleNamespace(prompt_token_count=280, candidates_token_count=35),
        )

    fake_client = ScriptedGeminiClient(scripted_sql_flow)
    agent = HybridChatAgent(
        settings=Settings(rag_similarity_threshold=0.1),
        client=fake_client,  # type: ignore[arg-type]
        embedder=embedder,
    )
    app.dependency_overrides[get_chat_agent] = lambda: agent

    resp = client.post(
        "/api/chat",
        json={"message": "When did I apply to Northstar AI and what is the status?", "history": []},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tools_used"] == ["query_applications_sql"]
    assert "[Email: 2026-12-15]" in body["answer"]
    assert "Assessment" in body["answer"]
    assert len(body["citations"]) == 1
    assert body["citations"][0]["label"] == "[Email: 2026-12-15]"
    assert body["citations"][0]["source_type"] == "email"


def test_chat_routes_unstructured_jd_question_to_vector_tool(chat_db_and_client):
    client, _, embedder = chat_db_and_client

    def scripted_vector_flow(call_num, contents):
        if call_num == 1:
            return SimpleNamespace(
                function_calls=[
                    SimpleNamespace(
                        name="search_job_docs_vector",
                        args={"query": "Python FastAPI pgvector requirements", "company": "Northstar AI"},
                    )
                ],
                candidates=[],
                usage_metadata=SimpleNamespace(prompt_token_count=140, candidates_token_count=25),
            )
        tool_data = _extract_last_tool_responses(contents)["search_job_docs_vector"]
        assert tool_data["match_count"] == 1
        top = tool_data["matches"][0]
        return SimpleNamespace(
            function_calls=[],
            text=(
                f"The Northstar AI JD requires Python, FastAPI, PostgreSQL pgvector, "
                f"and automated evaluation suites {top['citation']}."
            ),
            usage_metadata=SimpleNamespace(prompt_token_count=310, candidates_token_count=30),
        )

    fake_client = ScriptedGeminiClient(scripted_vector_flow)
    agent = HybridChatAgent(
        settings=Settings(rag_similarity_threshold=0.1),
        client=fake_client,  # type: ignore[arg-type]
        embedder=embedder,
    )
    app.dependency_overrides[get_chat_agent] = lambda: agent

    resp = client.post(
        "/api/chat",
        json={"message": "What technical skills does the Northstar AI JD require?", "history": []},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tools_used"] == ["search_job_docs_vector"]
    assert "[JD Chunk #1]" in body["answer"]
    assert len(body["citations"]) == 1
    assert body["citations"][0]["label"] == "[JD Chunk #1]"
    assert body["citations"][0]["source_type"] == "jd_pdf"
    assert body["citations"][0]["filename"] == "northstar_jd.pdf"


def test_chat_hybrid_routing_combines_sql_and_vector_citations(chat_db_and_client):
    client, _, embedder = chat_db_and_client

    def scripted_hybrid_flow(call_num, contents):
        if call_num == 1:
            return SimpleNamespace(
                function_calls=[
                    SimpleNamespace(
                        name="query_applications_sql",
                        args={"company": "Northstar AI"},
                    ),
                    SimpleNamespace(
                        name="search_job_docs_vector",
                        args={"query": "required skills Python FastAPI", "company": "Northstar AI"},
                    ),
                ],
                candidates=[],
                usage_metadata=SimpleNamespace(prompt_token_count=160, candidates_token_count=40),
            )
        tool_map = _extract_last_tool_responses(contents)
        assert "query_applications_sql" in tool_map
        assert "search_job_docs_vector" in tool_map
        return SimpleNamespace(
            function_calls=[],
            text=(
                "You applied to Northstar AI on 2026-12-15 [Email: 2026-12-15]. "
                "The JD asks for Python, FastAPI, and pgvector [JD Chunk #1]."
            ),
            usage_metadata=SimpleNamespace(prompt_token_count=360, candidates_token_count=45),
        )

    fake_client = ScriptedGeminiClient(scripted_hybrid_flow)
    agent = HybridChatAgent(
        settings=Settings(rag_similarity_threshold=0.1),
        client=fake_client,  # type: ignore[arg-type]
        embedder=embedder,
    )
    app.dependency_overrides[get_chat_agent] = lambda: agent

    resp = client.post(
        "/api/chat",
        json={
            "message": "When did I apply to Northstar AI and what skills does the JD require?",
            "history": [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello!"}],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tools_used"] == ["query_applications_sql", "search_job_docs_vector"]
    labels = {c["label"] for c in body["citations"]}
    assert "[Email: 2026-12-15]" in labels
    assert "[JD Chunk #1]" in labels


def test_chat_refuses_to_hallucinate_when_jd_is_missing(chat_db_and_client):
    client, _, embedder = chat_db_and_client
    captured_tool_response: dict = {}

    def scripted_missing_jd_flow(call_num, contents):
        if call_num == 1:
            return SimpleNamespace(
                function_calls=[
                    SimpleNamespace(
                        name="search_job_docs_vector",
                        args={"query": "technical requirements", "company": "Stripe"},
                    )
                ],
                candidates=[],
                usage_metadata=SimpleNamespace(prompt_token_count=140, candidates_token_count=20),
            )
        tool_data = _extract_last_tool_responses(contents)["search_job_docs_vector"]
        captured_tool_response.update(tool_data)
        return SimpleNamespace(
            function_calls=[],
            text="No job description PDF has been uploaded for Stripe, so I cannot confirm its requirements.",
            usage_metadata=SimpleNamespace(prompt_token_count=240, candidates_token_count=20),
        )

    fake_client = ScriptedGeminiClient(scripted_missing_jd_flow)
    agent = HybridChatAgent(
        settings=Settings(rag_similarity_threshold=0.1),
        client=fake_client,  # type: ignore[arg-type]
        embedder=embedder,
    )
    app.dependency_overrides[get_chat_agent] = lambda: agent

    resp = client.post(
        "/api/chat",
        json={"message": "What are the JD requirements for Stripe?", "history": []},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert captured_tool_response["match_count"] == 0
    assert "Do NOT guess" in captured_tool_response["note"]
    assert "No job description PDF" in body["answer"]
    assert body["citations"] == []
