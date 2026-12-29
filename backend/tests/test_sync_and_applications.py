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
    client, session_factory = test_client_and_session
    client.post("/api/sync-emails")

    # Chronological activity order: Talent Digest (Dec 20) > Northstar AI (latest email Dec 18).
    all_apps = client.get("/api/applications").json()
    assert [a["company"] for a in all_apps] == ["Talent Digest", "Northstar AI"]

    # Adding a newer email (Dec 25) to older-applied Northstar AI moves it to the top.
    northstar_id = next(a["id"] for a in all_apps if a["company"] == "Northstar AI")
    with session_factory() as db:
        db.add(
            Email(
                application_id=northstar_id,
                gmail_id="gmail_004_latest",
                subject="Final decision update",
                sender="Northstar <[REDACTED]@northstar-ai.example.com>",
                received_at=datetime(2026, 12, 25, 12, 0, 0),
                category="Rejected",
                raw_body="Update on your application.",
                confidence_score=0.95,
                needs_review=False,
            )
        )
        db.commit()
    reordered = client.get("/api/applications").json()
    assert [a["company"] for a in reordered] == ["Northstar AI", "Talent Digest"]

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

    # Manual Declined status override + manual workplace location + memo + search by location/memo
    declined_resp = client.patch(
        f"/api/applications/{flagged_id}",
        json={"status": "Declined", "location": "Remote (US)", "memo": "Referred by Alex on LinkedIn"},
    )
    assert declined_resp.status_code == 200
    assert declined_resp.json()["status"] == "Declined"
    assert declined_resp.json()["location"] == "Remote (US)"
    assert declined_resp.json()["memo"] == "Referred by Alex on LinkedIn"
    declined_list = client.get("/api/applications", params={"status": "Declined"}).json()
    assert len(declined_list) == 1
    assert declined_list[0]["id"] == flagged_id
    loc_search = client.get("/api/applications", params={"search": "Remote"}).json()
    assert len(loc_search) == 1
    assert loc_search[0]["id"] == flagged_id
    memo_search = client.get("/api/applications", params={"search": "Referred by Alex"}).json()
    assert len(memo_search) == 1
    assert memo_search[0]["id"] == flagged_id


def test_merge_duplicate_applications_combines_emails_dates_and_deletes_source(
    test_client_and_session,
):
    client, session_factory = test_client_and_session

    with session_factory() as db:
        oracle_app = Application(
            company="Oracle",
            role="Casino Marketing Analytics & AI Automation Intern",
            status="Applied",
            applied_date=datetime(2026, 12, 1, 10, 0, 0),
            portal_url="https://oracle.example.com/status",
            location="Miami, FL (On-site)",
            memo="Applied through Oracle portal",
        )
        holland_app = Application(
            company="Holland America Line",
            role="Casino Marketing Analytics & AI Automation Intern",
            status="Rejected",
            applied_date=datetime(2026, 12, 20, 14, 0, 0),
            memo="Recruiter emailed directly",
        )
        db.add_all([oracle_app, holland_app])
        db.flush()

        db.add_all(
            [
                Email(
                    application_id=oracle_app.id,
                    gmail_id="merge_email_applied",
                    subject="Thank you for applying",
                    sender="Oracle ATS <[REDACTED]@oraclecloud.com>",
                    received_at=datetime(2026, 12, 1, 10, 0, 0),
                    category="Applied",
                    raw_body="Thank you for applying.",
                    confidence_score=0.95,
                    needs_review=False,
                ),
                Email(
                    application_id=holland_app.id,
                    gmail_id="merge_email_rejected",
                    subject="Update on your application",
                    sender="Holland America <[REDACTED]@hollandamerica.com>",
                    received_at=datetime(2026, 12, 20, 14, 0, 0),
                    category="Rejected",
                    raw_body="We will not be moving forward.",
                    confidence_score=0.96,
                    needs_review=False,
                ),
            ]
        )
        db.commit()
        source_id = oracle_app.id
        target_id = holland_app.id

    # Self-merge rejected
    assert (
        client.post(
            f"/api/applications/{source_id}/merge",
            json={"target_application_id": source_id},
        ).status_code
        == 400
    )

    # Merge Oracle (Applied) -> Holland America Line (Rejected)
    merge_resp = client.post(
        f"/api/applications/{source_id}/merge",
        json={"target_application_id": target_id},
    )
    assert merge_resp.status_code == 200
    merged = merge_resp.json()
    assert merged["id"] == target_id
    assert merged["company"] == "Holland America Line"
    assert merged["status"] == "Rejected"
    assert merged["applied_date"] == "2026-12-01T10:00:00"
    assert merged["portal_url"] == "https://oracle.example.com/status"
    assert merged["location"] == "Miami, FL (On-site)"
    assert "Recruiter emailed directly" in merged["memo"]
    assert "Applied through Oracle portal" in merged["memo"]
    assert merged["email_count"] == 2
    assert {e["category"] for e in merged["emails"]} == {"Applied", "Rejected"}

    # Source row is deleted and emails belong solely to target.
    with session_factory() as db:
        assert db.get(Application, source_id) is None
        remaining_emails = db.scalars(
            select(Email).where(Email.application_id == target_id)
        ).all()
        assert len(remaining_emails) == 2


def test_manual_create_application_endpoint(test_client_and_session):
    client, _ = test_client_and_session

    create_resp = client.post(
        "/api/applications",
        json={
            "company": "Summit AI",
            "role": "Applied AI Engineer",
            "status": "Applied",
            "job_id": "SUM-101",
            "location": "Remote (US)",
            "portal_url": "https://careers.summit-ai.example.com/status",
            "salary_min": 150000,
            "salary_source": "Company",
            "applied_date": "2026-12-27T12:00:00",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["company"] == "Summit AI"
    assert created["role"] == "Applied AI Engineer"
    assert created["salary_min"] == 150000
    assert created["salary_max"] == 150000
    assert created["location"] == "Remote (US)"
    assert created["portal_url"] == "https://careers.summit-ai.example.com/status"

    # Duplicate (company, role, job_id) returns 409 Conflict
    dup_resp = client.post(
        "/api/applications",
        json={"company": "Summit AI", "role": "Applied AI Engineer", "job_id": "SUM-101"},
    )
    assert dup_resp.status_code == 409

    # Same (company, role) with a DIFFERENT job_id succeeds (distinct requisition)
    distinct_req_resp = client.post(
        "/api/applications",
        json={"company": "Summit AI", "role": "Applied AI Engineer", "job_id": "SUM-102"},
    )
    assert distinct_req_resp.status_code == 201
    assert distinct_req_resp.json()["job_id"] == "SUM-102"

    # Duplicate ID-less (company, role) returns 409 Conflict
    assert (
        client.post(
            "/api/applications",
            json={"company": "Summit AI", "role": "Applied AI Engineer"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/applications",
            json={"company": "Summit AI", "role": "Applied AI Engineer"},
        ).status_code
        == 409
    )

    # Invalid URL scheme returns 422
    bad_url = client.post(
        "/api/applications",
        json={"company": "Other Co", "role": "ML Eng", "portal_url": "javascript:alert(1)"},
    )
    assert bad_url.status_code == 422

    # Missing, null, or whitespace-only company/role returns 422
    assert client.post("/api/applications", json={"company": "   ", "role": "ML Eng"}).status_code == 422
    assert client.post("/api/applications", json={"company": None, "role": "ML Eng"}).status_code == 422
    assert client.post("/api/applications", json={"company": "Other Co", "role": "  "}).status_code == 422


def test_delete_application_cascades_emails_and_handles_404(test_client_and_session):
    client, session_factory = test_client_and_session
    client.post("/api/sync-emails")

    apps = client.get("/api/applications").json()
    target = next(a for a in apps if a["company"] == "Northstar AI")
    target_id = target["id"]
    assert target["email_count"] == 2

    del_resp = client.delete(f"/api/applications/{target_id}")
    assert del_resp.status_code == 204

    # Deleting again returns 404
    assert client.delete(f"/api/applications/{target_id}").status_code == 404

    # Application and its linked emails are removed
    remaining_apps = client.get("/api/applications").json()
    assert all(a["id"] != target_id for a in remaining_apps)
    with session_factory() as db:
        assert db.get(Application, target_id) is None
        assert db.scalars(select(Email).where(Email.application_id == target_id)).all() == []


def test_gmail_mcp_paginates_next_page_token_and_skips_synced_ids(monkeypatch):
    import json
    from backend.mcp_servers import gmail_mcp

    fetched_get_ids: list[str] = []

    class FakeExec:
        def __init__(self, payload):
            self._payload = payload

        def execute(self):
            return self._payload

    class FakeMessages:
        def list(self, **kwargs):
            token = kwargs.get("pageToken")
            if token is None:
                return FakeExec(
                    {
                        "messages": [{"id": "m1"}, {"id": "m2"}, {"id": "m3"}],
                        "nextPageToken": "page_2",
                    }
                )
            return FakeExec(
                {
                    "messages": [{"id": "m4"}, {"id": "m5"}],
                }
            )

        def get(self, *, userId, id, format):
            fetched_get_ids.append(id)
            return FakeExec(
                {
                    "id": id,
                    "internalDate": "1765809000000",
                    "snippet": f"Body for {id}",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": f"Subject {id}"},
                            {"name": "From", "value": "jobs@example.com"},
                        ],
                        "body": {},
                    },
                }
            )

    fake_service = type(
        "FakeService",
        (),
        {"users": lambda self: type("U", (), {"messages": lambda self: FakeMessages()})()},
    )()
    monkeypatch.setattr(gmail_mcp, "_load_gmail_service", lambda: fake_service)

    raw_json = gmail_mcp.search_emails(query="label:job", max_results=2, skip_ids=["m1", "m2"])
    data = json.loads(raw_json)

    assert data["total_matched"] == 5
    assert data["skipped_existing"] == 2
    assert data["remaining_unsynced"] == 1
    assert [e["gmail_id"] for e in data["emails"]] == ["m3", "m4"]
    # m1 and m2 must NEVER trigger messages.get()!
    assert fetched_get_ids == ["m3", "m4"]


def test_incremental_batch_sync_walks_through_all_emails(monkeypatch):
    from backend.services.mcp_client import GmailMCPClient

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

    class DynamicMockExtractor:
        def extract(self, raw_email: RawEmail) -> ExtractionOutput:
            return ExtractionOutput(
                extraction=EmailExtraction(
                    company=f"Company-{raw_email.gmail_id}",
                    role="AI Engineer",
                    category="Applied",
                    confidence_score=0.95,
                    reasoning="Mock extraction.",
                ),
                sanitized_body=sanitize_email_text(raw_email.body),
                sanitized_sender=sanitize_sender(raw_email.sender),
                model_name="gemini-2.5-flash",
                prompt_version="extraction_v1",
                latency_ms=10.0,
            )

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    mock_client = GmailMCPClient(settings=Settings(mcp_transport="mock"))
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_mcp_client] = lambda: mock_client
    app.dependency_overrides[get_email_extractor] = lambda: DynamicMockExtractor()

    try:
        with TestClient(app) as client:
            b1 = client.post("/api/sync-emails", json={"max_results": 2}).json()
            assert b1["total_matched"] == 5
            assert b1["processed"] == 2
            assert b1["skipped_duplicates"] == 0
            assert b1["remaining_unsynced"] == 3

            b2 = client.post("/api/sync-emails", json={"max_results": 2}).json()
            assert b2["total_matched"] == 5
            assert b2["processed"] == 2
            assert b2["skipped_duplicates"] == 2
            assert b2["remaining_unsynced"] == 1

            b3 = client.post("/api/sync-emails", json={"max_results": 2}).json()
            assert b3["total_matched"] == 5
            assert b3["processed"] == 1
            assert b3["skipped_duplicates"] == 4
            assert b3["remaining_unsynced"] == 0

            b4 = client.post("/api/sync-emails", json={"max_results": 2}).json()
            assert b4["processed"] == 0
            assert b4["skipped_duplicates"] == 5
            assert b4["remaining_unsynced"] == 0
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)


def test_same_company_and_role_split_by_distinct_job_ids_and_grouped_without_id(
    test_client_and_session,
):
    client, _ = test_client_and_session

    emails = [
        RawEmail(
            gmail_id="req_32079_applied",
            subject="Application Received: Summer Associate Internship (Data Scientist) - 32079",
            sender="Harbor Credit Union <careers@harborcu.example.com>",
            received_at=datetime(2026, 12, 10, 10, 0, 0),
            body="Thanks for applying to requisition 32079.",
        ),
        RawEmail(
            gmail_id="req_32081_applied",
            subject="Application Received: Summer Associate Internship (Data Scientist) - 32081",
            sender="Harbor Credit Union <careers@harborcu.example.com>",
            received_at=datetime(2026, 12, 11, 10, 0, 0),
            body="Thanks for applying to requisition 32081.",
        ),
        RawEmail(
            gmail_id="req_32079_rejected",
            subject="Application Update: Summer Associate Internship (Data Scientist) - 32079",
            sender="Harbor Credit Union <careers@harborcu.example.com>",
            received_at=datetime(2026, 12, 15, 10, 0, 0),
            body="We will not move forward for requisition 32079.",
        ),
        RawEmail(
            gmail_id="noid_applied_1",
            subject="Application Received: Data Science Intern",
            sender="Harbor Credit Union <careers@harborcu.example.com>",
            received_at=datetime(2026, 12, 12, 10, 0, 0),
            body="Thanks for applying to Data Science Intern.",
        ),
        RawEmail(
            gmail_id="noid_assessment_2",
            subject="Assessment Invite: Data Science Intern",
            sender="Harbor Credit Union <careers@harborcu.example.com>",
            received_at=datetime(2026, 12, 14, 10, 0, 0),
            body="Please complete the assessment for Data Science Intern.",
        ),
    ]
    extractions = {
        "req_32079_applied": EmailExtraction(
            company="Harbor Credit Union",
            role="Summer Associate Internship (Data Scientist)",
            job_id="32079",
            category="Applied",
            confidence_score=0.95,
            reasoning="Applied to 32079.",
        ),
        "req_32081_applied": EmailExtraction(
            company="Harbor Credit Union",
            role="Summer Associate Internship (Data Scientist)",
            job_id="32081",
            category="Applied",
            confidence_score=0.95,
            reasoning="Applied to 32081.",
        ),
        "req_32079_rejected": EmailExtraction(
            company="Harbor Credit Union",
            role="Summer Associate Internship (Data Scientist)",
            job_id="32079",
            category="Rejected",
            confidence_score=0.96,
            reasoning="Rejected for 32079.",
        ),
        "noid_applied_1": EmailExtraction(
            company="Harbor Credit Union",
            role="Data Science Intern",
            job_id=None,
            category="Applied",
            confidence_score=0.92,
            reasoning="Applied without job ID.",
        ),
        "noid_assessment_2": EmailExtraction(
            company="Harbor Credit Union",
            role="Data Science Intern",
            job_id=None,
            category="Assessment",
            confidence_score=0.93,
            reasoning="Assessment without job ID.",
        ),
    }

    app.dependency_overrides[get_mcp_client] = lambda: FakeMCPClient(emails)
    app.dependency_overrides[get_email_extractor] = lambda: FakeEmailExtractor(extractions)

    resp = client.post("/api/sync-emails", json={"max_results": 10})
    assert resp.status_code == 200
    assert resp.json()["processed"] == 5

    apps = client.get("/api/applications").json()
    assert len(apps) == 3

    by_key = {(a["role"], a["job_id"]): a for a in apps}
    app_32079 = by_key[("Summer Associate Internship (Data Scientist)", "32079")]
    app_32081 = by_key[("Summer Associate Internship (Data Scientist)", "32081")]
    app_noid = by_key[("Data Science Intern", None)]

    assert app_32079["status"] == "Rejected"
    assert app_32079["email_count"] == 2
    assert app_32081["status"] == "Applied"
    assert app_32081["email_count"] == 1
    assert app_noid["status"] == "Assessment"
    assert app_noid["email_count"] == 2


def test_gmail_mcp_expands_stacked_thread_messages_and_skips_sent(monkeypatch):
    import json
    from backend.mcp_servers import gmail_mcp

    fetched_get_ids: list[str] = []

    class FakeExec:
        def __init__(self, payload):
            self._payload = payload

        def execute(self):
            return self._payload

    class FakeThreads:
        def list(self, **kwargs):
            return FakeExec({"threads": [{"id": "thread_stacked"}]})

        def get(self, *, userId, id, format, fields=None):
            return FakeExec(
                {
                    "id": id,
                    "messages": [
                        {"id": "m_1", "labelIds": ["INBOX", "Label_job"]},
                        {"id": "m_2", "labelIds": ["INBOX", "CATEGORY_PERSONAL"]},
                        {"id": "m_3", "labelIds": ["INBOX", "CATEGORY_PERSONAL"]},
                        {"id": "m_sent", "labelIds": ["SENT"]},
                    ],
                }
            )

    class FakeMessages:
        def get(self, *, userId, id, format):
            fetched_get_ids.append(id)
            return FakeExec(
                {
                    "id": id,
                    "internalDate": "1765809000000",
                    "snippet": f"Body for {id}",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": f"Subject {id}"},
                            {"name": "From", "value": "careers@example.com"},
                        ],
                        "body": {},
                    },
                }
            )

    fake_users = type(
        "U",
        (),
        {"threads": lambda self: FakeThreads(), "messages": lambda self: FakeMessages()},
    )()
    fake_service = type("FakeService", (), {"users": lambda self: fake_users})()
    monkeypatch.setattr(gmail_mcp, "_load_gmail_service", lambda: fake_service)

    raw_json = gmail_mcp.search_emails(query="label:job", max_results=10, skip_ids=["m_1"])
    data = json.loads(raw_json)
    assert data["total_matched"] == 3
    assert data["skipped_existing"] == 1
    assert data["remaining_unsynced"] == 0
    assert fetched_get_ids == ["m_2", "m_3"]


def test_company_name_normalization_merges_punctuation_and_suffix_variants(test_client_and_session):
    from backend.services.sync_service import _companies_match

    assert _companies_match("Papa John's", "Papa Johns")
    assert _companies_match("Papa John’s International, Inc.", "Papa Johns")
    assert _companies_match("Harbor Credit Union", "Harbor Credit Union LLC")
    assert _companies_match("Navy Federal", "Navy Federal Credit Union")
    assert _companies_match("Disney", "The Walt Disney Company")
    assert _companies_match("Disney", "Walt Disney")
    assert _companies_match("Walt Disney", "The Walt Disney Company")
    assert _companies_match("Disney", "Walt Disney World")
    assert _companies_match("7-Eleven", "7 Eleven")
    assert not _companies_match("Stripe", "Northstar AI")
    assert not _companies_match("AI", "Airbnb")
    assert not _companies_match("Global", "Global Payments")
    assert not _companies_match("Health", "Beacon Health")

    client, _ = test_client_and_session
    emails = [
        RawEmail(
            gmail_id="pj_1",
            subject="Thank you for applying - Data Analyst Intern",
            sender="Papa John's <careers@papajohns.example.com>",
            received_at=datetime(2026, 12, 10, 9, 0, 0),
            body="Thanks for applying to Papa John's for Data Analyst Intern.",
        ),
        RawEmail(
            gmail_id="pj_2",
            subject="Update on your application - Data Analyst Intern",
            sender="Papa Johns <careers@papajohns.example.com>",
            received_at=datetime(2026, 12, 14, 9, 0, 0),
            body="Update from Papa Johns regarding Data Analyst Intern: not moving forward.",
        ),
    ]
    extractions = {
        "pj_1": EmailExtraction(
            company="Papa John's",
            role="Data Analyst Intern",
            job_id=None,
            category="Applied",
            confidence_score=0.95,
            reasoning="Applied to Papa John's.",
        ),
        "pj_2": EmailExtraction(
            company="Papa Johns",
            role="Data Analyst Intern",
            job_id=None,
            category="Rejected",
            confidence_score=0.96,
            reasoning="Rejected by Papa Johns.",
        ),
    }

    app.dependency_overrides[get_mcp_client] = lambda: FakeMCPClient(emails)
    app.dependency_overrides[get_email_extractor] = lambda: FakeEmailExtractor(extractions)

    resp = client.post("/api/sync-emails", json={"max_results": 10})
    assert resp.status_code == 200
    apps = client.get("/api/applications").json()
    assert len(apps) == 1
    assert apps[0]["status"] == "Rejected"
    assert apps[0]["email_count"] == 2


def test_orphan_followup_flagged_for_review_and_unknown_role_links_unique_company(
    test_client_and_session,
):
    client, _ = test_client_and_session

    batch1_emails = [
        RawEmail(
            gmail_id="acme_applied",
            subject="Application Received: Software Engineer",
            sender="Acme Analytics <careers@acme-analytics.example.com>",
            received_at=datetime(2026, 12, 10, 9, 0, 0),
            body="Thank you for applying to Software Engineer.",
        ),
        RawEmail(
            gmail_id="acme_unknown_role_assessment",
            subject="Online Assessment Invitation - Acme Analytics",
            sender="Acme Analytics <assessments@acme-analytics.example.com>",
            received_at=datetime(2026, 12, 12, 9, 0, 0),
            body="Please complete your coding assessment for your recent application at Acme Analytics.",
        ),
        RawEmail(
            gmail_id="orphan_assessment",
            subject="Complete your HireVue assessment",
            sender="HireVue <donotreply@hirevue.example.com>",
            received_at=datetime(2026, 12, 13, 9, 0, 0),
            body="Complete your video assessment for Cloud ML Intern at Nimbus Labs.",
        ),
    ]
    batch1_extractions = {
        "acme_applied": EmailExtraction(
            company="Acme Analytics",
            role="Software Engineer",
            job_id=None,
            category="Applied",
            confidence_score=0.95,
            reasoning="Applied to Acme Analytics.",
        ),
        "acme_unknown_role_assessment": EmailExtraction(
            company="Acme Analytics",
            role="Unknown",
            job_id=None,
            category="Assessment",
            confidence_score=0.94,
            reasoning="Assessment invite from Acme Analytics without role title.",
        ),
        "orphan_assessment": EmailExtraction(
            company="Nimbus Labs",
            role="Cloud ML Intern",
            job_id=None,
            category="Assessment",
            confidence_score=0.93,
            reasoning="Assessment invite from Nimbus Labs.",
        ),
    }

    app.dependency_overrides[get_mcp_client] = lambda: FakeMCPClient(batch1_emails)
    app.dependency_overrides[get_email_extractor] = lambda: FakeEmailExtractor(batch1_extractions)

    r1 = client.post("/api/sync-emails", json={"max_results": 10})
    assert r1.status_code == 200
    assert r1.json()["needs_review_count"] == 1

    apps = client.get("/api/applications").json()
    assert len(apps) == 2

    # Follow-up with role='Unknown' linked unambiguously to the single Acme Analytics application.
    acme = next(a for a in apps if a["company"] == "Acme Analytics")
    assert acme["status"] == "Assessment"
    assert acme["email_count"] == 2
    assert acme["needs_review"] is False

    # Orphan assessment with no matching Applied row keeps its Assessment stage AND flags Needs Review.
    nimbus = next(a for a in apps if a["company"] == "Nimbus Labs")
    assert nimbus["status"] == "Assessment"
    assert nimbus["email_count"] == 1
    assert nimbus["needs_review"] is True

    flagged = client.get("/api/applications", params={"status": "Needs Review"}).json()
    assert [a["company"] for a in flagged] == ["Nimbus Labs"]

    # Later batch brings the matching Applied email -> attaches and auto-clears orphan review flag.
    batch2_emails = [
        RawEmail(
            gmail_id="nimbus_applied_later",
            subject="Thanks for applying - Cloud ML Intern at Nimbus Labs",
            sender="Nimbus Labs <careers@nimbuslabs.example.com>",
            received_at=datetime(2026, 12, 8, 9, 0, 0),
            body="We received your application for Cloud ML Intern.",
        ),
    ]
    batch2_extractions = {
        "nimbus_applied_later": EmailExtraction(
            company="Nimbus Labs",
            role="Cloud ML Intern",
            job_id=None,
            category="Applied",
            confidence_score=0.96,
            reasoning="Applied to Nimbus Labs.",
        ),
    }
    app.dependency_overrides[get_mcp_client] = lambda: FakeMCPClient(batch2_emails)
    app.dependency_overrides[get_email_extractor] = lambda: FakeEmailExtractor(batch2_extractions)

    r2 = client.post("/api/sync-emails", json={"max_results": 10})
    assert r2.status_code == 200

    apps_after = client.get("/api/applications").json()
    nimbus_after = next(a for a in apps_after if a["company"] == "Nimbus Labs")
    assert nimbus_after["status"] == "Assessment"
    assert nimbus_after["email_count"] == 2
    assert nimbus_after["applied_date"].startswith("2026-12-08")
    assert nimbus_after["needs_review"] is False
