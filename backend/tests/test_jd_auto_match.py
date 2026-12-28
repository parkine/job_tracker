"""Phase 3A tests for global JD PDF auto-matching and manual unassigned document linking."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.db.database import Base, get_db
from backend.main import app
from backend.models.db_models import Application, DocumentChunk
from backend.models.schemas import JDLocationExtraction, JDMatchResult
from backend.routers.documents import get_embedder, get_jd_matcher
from backend.services.extraction import load_prompt
from backend.services.rag import extract_jd_metadata, extract_job_id_heuristic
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


def test_extract_job_id_heuristic_and_llm_metadata_fallback():
    assert extract_job_id_heuristic("Job Requisition ID: JR-2026-104\nRole: ML Intern") == "JR-2026-104"
    assert extract_job_id_heuristic("Req #: 26004812") == "26004812"
    assert extract_job_id_heuristic("Required: 3+ years of Python experience") is None
    assert extract_job_id_heuristic("Job ID: Available immediately") is None
    assert extract_job_id_heuristic("No ID in body", filename="Acme_REQ-99421_JD.pdf") == "REQ-99421"

    # LLM fallback fills prose location and job_id when regex heuristics miss.
    class FakeModels:
        def generate_content(self, *, model, contents, config):
            return SimpleNamespace(
                parsed=JDLocationExtraction(
                    location="Boston, MA (Hybrid)",
                    job_id="R0055123",
                )
            )

    loc, jid = extract_jd_metadata(
        "Join our robotics team in our downtown Boston office three days a week.",
        filename="robotics_intern.pdf",
        use_llm_fallback=True,
        client=SimpleNamespace(models=FakeModels()),  # type: ignore[arg-type]
    )
    assert loc == "Boston, MA (Hybrid)"
    assert jid == "R0055123"


def test_manual_assign_backfills_location_and_job_id_from_unassigned_chunks(auto_match_env):
    client, session_factory, _, stripe_id = auto_match_env
    stub_matcher = StubJDMatcher(
        JDMatchResult(
            matched_application_id=None,
            confidence_score=0.40,
            reasoning="Uploaded before application existed.",
        )
    )
    app.dependency_overrides[get_jd_matcher] = lambda: stub_matcher

    # Put location and job_id after a long intro so they appear past chunk #1's first 500 chars.
    filler = "We build scalable financial infrastructure and machine learning systems. " * 20
    pdf_bytes = _build_minimal_pdf(
        [
            f"Senior ML Engineer\n{filler}\nPrimary Location: Austin, TX (Hybrid)\nJob ID: JR-77890",
        ]
    )
    upload_resp = client.post(
        "/api/upload-jd-auto",
        files={"file": ("preuploaded_jd.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload_resp.status_code == 201
    assert upload_resp.json()["status"] == "unassigned"

    # Manually assign to Stripe (which has location=None and job_id=None).
    assign_resp = client.patch(
        "/api/documents/preuploaded_jd.pdf/assign",
        json={"application_id": stripe_id},
    )
    assert assign_resp.status_code == 200
    body = assign_resp.json()
    assert body["extracted_location"] == "Austin, TX (Hybrid)"
    assert body["extracted_job_id"] == "JR-77890"

    with session_factory() as db:
        stripe_row = db.get(Application, stripe_id)
        assert stripe_row is not None
        assert stripe_row.location == "Austin, TX (Hybrid)"
        assert stripe_row.job_id == "JR-77890"


def test_direct_upload_backfills_job_id_without_overwriting_existing(auto_match_env):
    client, session_factory, northstar_id, stripe_id = auto_match_env

    # Stripe has no job_id or location -> both should be backfilled.
    stripe_pdf = _build_minimal_pdf(
        [
            "Stripe Senior ML Engineer\nLocation: Remote (US)\nRequisition ID: R-44012",
        ]
    )
    resp = client.post(
        f"/api/applications/{stripe_id}/upload-jd",
        files={"file": ("stripe_direct.pdf", stripe_pdf, "application/pdf")},
    )
    assert resp.status_code == 201
    assert resp.json()["extracted_location"] == "Remote (US)"
    assert resp.json()["extracted_job_id"] == "R-44012"

    # Northstar already has job_id="REQ-88421" -> should preserve existing job_id.
    ns_pdf = _build_minimal_pdf(
        [
            "Northstar AI\nLocation: New York, NY (On-site)\nJob ID: DIFFERENT-999",
        ]
    )
    ns_resp = client.post(
        f"/api/applications/{northstar_id}/upload-jd",
        files={"file": ("northstar_direct.pdf", ns_pdf, "application/pdf")},
    )
    assert ns_resp.status_code == 201

    with session_factory() as db:
        stripe_row = db.get(Application, stripe_id)
        ns_row = db.get(Application, northstar_id)
        assert stripe_row is not None and stripe_row.job_id == "R-44012"
        assert stripe_row.location == "Remote (US)"
        assert ns_row is not None and ns_row.job_id == "REQ-88421"
        assert ns_row.location == "New York, NY (On-site)"
