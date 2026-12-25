"""Phase 1 integration tests for POST /api/sync-emails and /api/applications."""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.config import Settings
from backend.db.database import Base, get_db
from backend.main import app
from backend.models.db_models import Application, Email
from backend.models.schemas import EmailExtraction, RawEmail
from backend.routers.sync import get_email_extractor, get_mcp_client
from backend.services.extraction import ExtractionOutput
from backend.services.pii import sanitize_email_text, sanitize_sender


class FakeMCPClient:
    def __init__(self, emails: list[RawEmail]) -> None:
        self._emails = emails

    async def fetch_job_emails(self, query=None, max_results=None) -> list[RawEmail]:
        return self._emails


class FakeEmailExtractor:
    def __init__(self, mapping: dict[str, EmailExtraction]) -> None:
        self._mapping = mapping

    def extract(self, raw_email: RawEmail) -> ExtractionOutput:
        return ExtractionOutput(
            extraction=self._mapping[raw_email.gmail_id],
            sanitized_body=sanitize_email_text(raw_email.body),
            sanitized_sender=sanitize_sender(raw_email.sender),
            model_name="gemini-2.5-flash",
            prompt_version="extraction_v1",
            latency_ms=42.0,
            input_tokens=100,
            output_tokens=40,
        )


@pytest.fixture()
def test_client_and_session(monkeypatch):
    monkeypatch.setattr("backend.main.init_db", lambda: None)
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)

    sample_emails = [
        RawEmail(
            gmail_id="gmail_001",
            subject="Thank you for applying - AI/ML Engineer (REQ-88421)",
            sender="Northstar Careers <careers@northstar-ai.example.com>",
            received_at=datetime(2026, 12, 15, 14, 30, 0),
            body="Thank you for applying to Northstar AI. Salary $130,000 - $155,000.",
        ),
        RawEmail(
            gmail_id="gmail_002",
            subject="Technical Assessment Invite - AI/ML Engineer (REQ-88421)",
            sender="Northstar Recruiting <recruiting@northstar-ai.example.com>",
            received_at=datetime(2026, 12, 18, 10, 0, 0),
            body="Please complete your assessment by 2026-12-26T23:59:00.",
        ),
        RawEmail(
            gmail_id="gmail_003",
            subject="Quick follow-up on engineering opportunities",
            sender="Digest <news@talent-digest.example.com>",
            received_at=datetime(2026, 12, 20, 9, 0, 0),
            body="Checking in on engineering roles in your area.",
        ),
    ]

    extractions = {
        "gmail_001": EmailExtraction(
            company="Northstar AI",
            role="AI/ML Engineer",
            job_id="REQ-88421",
            category="Applied",
            assessment_deadline=None,
            confidence_score=0.96,
            reasoning="Explicit application confirmation with requisition ID.",
            salary_min=130000,
            salary_max=155000,
            salary_source="Company",
            portal_url="https://northstar.wd5.myworkdayjobs.example.com/careers/status",
        ),
        "gmail_002": EmailExtraction(
            company="Northstar AI",
            role="AI/ML Engineer",
            job_id="REQ-88421",
            category="Assessment",
            assessment_deadline=datetime(2026, 12, 26, 23, 59, 0),
            confidence_score=0.94,
            reasoning="Assessment invitation with explicit deadline.",
            salary_min=None,
            salary_max=None,
            salary_source="None",
        ),
        "gmail_003": EmailExtraction(
            company="Talent Digest",
            role="Unknown",
            job_id=None,
            category="Other",
            assessment_deadline=None,
            confidence_score=0.45,
            reasoning="Generic recruiter outreach with no concrete application.",
            salary_min=None,
            salary_max=None,
            salary_source="None",
        ),
    }

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_mcp_client] = lambda: FakeMCPClient(sample_emails)
    app.dependency_overrides[get_email_extractor] = lambda: FakeEmailExtractor(extractions)

    with TestClient(app) as client:
        yield client, TestingSessionLocal

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_health_endpoint(test_client_and_session):
    client, _ = test_client_and_session
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_sync_emails_upserts_deduplicates_and_flags_low_confidence(test_client_and_session):
    client, session_factory = test_client_and_session

    # First sync: ingests all 3 emails into 2 applications (Northstar merged across Applied -> Assessment).
    first = client.post("/api/sync-emails")
    assert first.status_code == 200
    body = first.json()
    assert body["fetched"] == 3
    assert body["processed"] == 3
    assert body["skipped_duplicates"] == 0
    assert body["needs_review_count"] == 1
    assert body["applications_upserted"] == 2
    assert body["errors"] == []

    # Second sync: strictly idempotent — zero duplicates inserted.
    second = client.post("/api/sync-emails")
    assert second.status_code == 200
    second_body = second.json()
    assert second_body["fetched"] == 3
    assert second_body["processed"] == 0
    assert second_body["skipped_duplicates"] == 3

    with session_factory() as db:
        apps = db.scalars(select(Application)).all()
        emails = db.scalars(select(Email)).all()
        assert len(apps) == 2
        assert len(emails) == 3

        northstar = next(a for a in apps if a.company == "Northstar AI")
        assert northstar.status == "Assessment"
        assert northstar.job_id == "REQ-88421"
        assert northstar.salary_min == 130000
        assert northstar.salary_max == 155000
        assert northstar.salary_source == "Company"
        assert northstar.applied_date == datetime(2026, 12, 15, 14, 30, 0)
        assert northstar.assessment_deadline == datetime(2026, 12, 26, 23, 59, 0)
        assert northstar.portal_url == "https://northstar.wd5.myworkdayjobs.example.com/careers/status"

        low_conf_email = next(e for e in emails if e.gmail_id == "gmail_003")
        assert low_conf_email.confidence_score < Settings().email_confidence_threshold
        assert low_conf_email.needs_review is True


def test_list_filter_and_human_in_the_loop_patch(test_client_and_session):
    client, _ = test_client_and_session
    client.post("/api/sync-emails")

    # Filter Needs Review
    flagged_resp = client.get("/api/applications", params={"status": "Needs Review"})
    assert flagged_resp.status_code == 200
    flagged = flagged_resp.json()
    assert len(flagged) == 1
    assert flagged[0]["company"] == "Talent Digest"
    assert flagged[0]["needs_review"] is True

    # Search filter
    search_resp = client.get("/api/applications", params={"search": "REQ-88421"})
    assert search_resp.status_code == 200
    search_results = search_resp.json()
    assert len(search_results) == 1
    assert search_results[0]["company"] == "Northstar AI"

    # Human-in-the-loop PATCH override clears needs_review
    flagged_id = flagged[0]["id"]
    patch_resp = client.patch(
        f"/api/applications/{flagged_id}",
        json={
            "company": "Summit Tech Co",
            "role": "GenAI Engineer",
            "status": "Applied",
            "portal_url": "https://careers.summittech.example.com/my-applications",
            "mark_reviewed": True,
        },
    )
    assert patch_resp.status_code == 200
    updated = patch_resp.json()
    assert updated["company"] == "Summit Tech Co"
    assert updated["role"] == "GenAI Engineer"
    assert updated["status"] == "Applied"
    assert updated["portal_url"] == "https://careers.summittech.example.com/my-applications"
    assert updated["needs_review"] is False
    assert all(e["needs_review"] is False for e in updated["emails"])

    # Invalid URL scheme is rejected cleanly
    bad_url_resp = client.patch(
        f"/api/applications/{flagged_id}",
        json={"portal_url": "javascript:alert(1)"},
    )
    assert bad_url_resp.status_code == 422

    # Needs Review filter should now be empty
    after_review = client.get("/api/applications", params={"status": "Needs Review"})
    assert after_review.status_code == 200
    assert after_review.json() == []
