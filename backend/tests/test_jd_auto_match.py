"""Phase 3A tests for global JD PDF auto-matching and manual unassigned document linking."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.db.database import Base, get_db
from backend.main import app
from backend.models.db_models import Application, DocumentChunk
from backend.models.schemas import JDMatchResult
from backend.routers.documents import get_embedder, get_jd_matcher
from backend.services.extraction import load_prompt
from backend.tests.test_pdf_rag import DeterministicBagOfWordsEmbedder, _build_minimal_pdf


class StubJDMatcher:
    def __init__(self, result: JDMatchResult) -> None:
        self._result = result
        self.call_count = 0

    def match(self, filename, page1_text, candidates) -> JDMatchResult:
        self.call_count += 1
        return self._result


@pytest.fixture()
def auto_match_env(monkeypatch):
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

    with TestingSessionLocal() as db:
        northstar = Application(
            company="Northstar AI",
            role="AI/ML Engineer",
            job_id="REQ-88421",
            status="Applied",
        )
        stripe = Application(
            company="Stripe",
            role="Senior ML Engineer",
            job_id=None,
            status="Interview",
        )
        db.add_all([northstar, stripe])
        db.commit()
        northstar_id = northstar.id
        stripe_id = stripe.id

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_embedder] = lambda: DeterministicBagOfWordsEmbedder()

    with TestClient(app) as client:
        yield client, TestingSessionLocal, northstar_id, stripe_id

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_jd_match_prompt_loads():
    prompt = load_prompt("jd_match_v1")
    assert "0.85" in prompt
    assert "matched_application_id" in prompt


def test_upload_jd_auto_exact_job_id_skips_llm_and_links(auto_match_env):
    client, session_factory, northstar_id, _ = auto_match_env
    stub_matcher = StubJDMatcher(
        JDMatchResult(matched_application_id=None, confidence_score=0.0, reasoning="Should not run")
    )
    app.dependency_overrides[get_jd_matcher] = lambda: stub_matcher

    pdf_bytes = _build_minimal_pdf(
        [
            "Northstar AI - AI/ML Engineer (Requisition: REQ-88421)\nPython, FastAPI, pgvector.",
        ]
    )
    resp = client.post(
        "/api/upload-jd-auto",
        files={"file": ("generic_jd.pdf", pdf_bytes, "application/pdf")},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "auto_linked"
    assert body["match_method"] == "exact_job_id"
    assert body["matched_application_id"] == northstar_id
    assert body["company"] == "Northstar AI"
    assert body["confidence_score"] == 1.0
    assert stub_matcher.call_count == 0

    with session_factory() as db:
        app_row = db.get(Application, northstar_id)
        assert app_row is not None and app_row.jd_filename == "generic_jd.pdf"
        chunks = db.scalars(
            select(DocumentChunk).where(DocumentChunk.application_id == northstar_id)
        ).all()
        assert len(chunks) == body["chunk_count"]


def test_upload_jd_auto_llm_high_confidence_links_application(auto_match_env):
    client, session_factory, _, stripe_id = auto_match_env
    stub_matcher = StubJDMatcher(
        JDMatchResult(
            matched_application_id=stripe_id,
            confidence_score=0.93,
            reasoning="Page 1 clearly matches Stripe Senior ML Engineer.",
            location="San Francisco, CA (Hybrid)",
        )
    )
    app.dependency_overrides[get_jd_matcher] = lambda: stub_matcher

    pdf_bytes = _build_minimal_pdf(
        [
            "Stripe - Senior ML Engineer\nBuild fraud detection and payment risk models.",
        ]
    )
    resp = client.post(
        "/api/upload-jd-auto",
        files={"file": ("stripe_ml.pdf", pdf_bytes, "application/pdf")},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "auto_linked"
    assert body["match_method"] == "llm_match"
    assert body["matched_application_id"] == stripe_id
    assert body["confidence_score"] == 0.93
    assert body["extracted_location"] == "San Francisco, CA (Hybrid)"
    assert stub_matcher.call_count == 1

    with session_factory() as db:
        stripe_row = db.get(Application, stripe_id)
        assert stripe_row is not None and stripe_row.jd_filename == "stripe_ml.pdf"
        assert stripe_row.location == "San Francisco, CA (Hybrid)"


def test_upload_jd_auto_low_confidence_saves_unassigned_and_manual_assign_links(auto_match_env):
    client, session_factory, _, stripe_id = auto_match_env
    stub_matcher = StubJDMatcher(
        JDMatchResult(
            matched_application_id=stripe_id,
            confidence_score=0.62,
            reasoning="Ambiguous company header; below auto-link threshold.",
        )
    )
    app.dependency_overrides[get_jd_matcher] = lambda: stub_matcher

    pdf_bytes = _build_minimal_pdf(
        [
            "Staff Machine Learning Engineer\nDistributed inference systems and Python.",
        ]
    )
    upload_resp = client.post(
        "/api/upload-jd-auto",
        files={"file": ("ambiguous_role.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload_resp.status_code == 201
    upload_body = upload_resp.json()
    assert upload_body["status"] == "unassigned"
    assert upload_body["matched_application_id"] is None
    assert upload_body["confidence_score"] == 0.62

    # Unassigned list exposes the pending PDF for UI dropdown assignment.
    unassigned_resp = client.get("/api/documents/unassigned")
    assert unassigned_resp.status_code == 200
    unassigned = unassigned_resp.json()
    assert len(unassigned) == 1
    assert unassigned[0]["filename"] == "ambiguous_role.pdf"
    assert unassigned[0]["chunk_count"] == upload_body["chunk_count"]

    # Manual assignment links chunks to Stripe and clears unassigned queue.
    assign_resp = client.patch(
        "/api/documents/ambiguous_role.pdf/assign",
        json={"application_id": stripe_id},
    )
    assert assign_resp.status_code == 200
    assigned = assign_resp.json()
    assert assigned["application_id"] == stripe_id
    assert assigned["company"] == "Stripe"
    assert assigned["chunks_linked"] == upload_body["chunk_count"]

    assert client.get("/api/documents/unassigned").json() == []

    with session_factory() as db:
        stripe_row = db.get(Application, stripe_id)
        assert stripe_row is not None and stripe_row.jd_filename == "ambiguous_role.pdf"
        linked_chunks = db.scalars(
            select(DocumentChunk).where(DocumentChunk.application_id == stripe_id)
        ).all()
        assert len(linked_chunks) == upload_body["chunk_count"]


def test_upload_jd_auto_rejects_hallucinated_application_id_to_unassigned(auto_match_env):
    client, _, _, _ = auto_match_env
    stub_matcher = StubJDMatcher(
        JDMatchResult(
            matched_application_id=999999,
            confidence_score=0.99,
            reasoning="Hallucinated ID.",
        )
    )
    app.dependency_overrides[get_jd_matcher] = lambda: stub_matcher

    pdf_bytes = _build_minimal_pdf(["Unknown Company AI Engineer"])
    resp = client.post(
        "/api/upload-jd-auto",
        files={"file": ("unknown_co.pdf", pdf_bytes, "application/pdf")},
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "unassigned"
    assert resp.json()["matched_application_id"] is None

    # Assigning nonexistent file or nonexistent application returns 404.
    assert (
        client.patch("/api/documents/missing.pdf/assign", json={"application_id": 1}).status_code
        == 404
    )
    assert (
        client.patch(
            "/api/documents/unknown_co.pdf/assign", json={"application_id": 999999}
        ).status_code
        == 404
    )
