"""Tests for GET /api/emails and PATCH /api/emails/{id} reassignment endpoints."""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.db.database import Base, get_db
from backend.main import app
from backend.models.db_models import Application, Email


@pytest.fixture()
def client_and_db(monkeypatch):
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

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client, TestingSessionLocal
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)


def _seed_apps_and_emails(session_factory):
    with session_factory() as db:
        app_a = Application(
            company="Acme AI",
            role="ML Engineer",
            status="Applied",
            applied_date=datetime(2026, 12, 10, 9, 0, 0),
        )
        app_b = Application(
            company="Beacon Data",
            role="Analytics Intern",
            status="Applied",
            applied_date=None,
        )
        db.add_all([app_a, app_b])
        db.flush()

        long_body = "Thank you for your interest. " + ("x" * 700)
        e1 = Email(
            application_id=app_a.id,
            gmail_id="gm_001",
            subject="Application received for ML Engineer",
            sender="jobs@acme.example.com",
            received_at=datetime(2026, 12, 10, 9, 0, 0),
            raw_body=long_body,
            category="Applied",
            confidence_score=0.95,
            needs_review=False,
        )
        e2 = Email(
            application_id=app_a.id,
            gmail_id="gm_002",
            subject="Update on your Analytics Intern application",
            sender="noreply@beacon.example.com",
            received_at=datetime(2026, 12, 15, 16, 30, 0),
            raw_body="Unfortunately we will not be moving forward for Analytics Intern.",
            category="Rejected",
            confidence_score=0.62,
            needs_review=True,
        )
        e3 = Email(
            application_id=app_b.id,
            gmail_id="gm_003",
            subject="Weekly job digest",
            sender="digest@board.example.com",
            received_at=datetime(2026, 12, 12, 8, 0, 0),
            raw_body="Check out these new roles in Seattle.",
            category="Other",
            confidence_score=0.45,
            needs_review=True,
        )
        db.add_all([e1, e2, e3])
        db.commit()
        return {
            "app_a_id": app_a.id,
            "app_b_id": app_b.id,
            "e1_id": e1.id,
            "e2_id": e2.id,
            "e3_id": e3.id,
        }


def test_list_emails_ordering_and_filters(client_and_db) -> None:
    client, session_factory = client_and_db
    ids = _seed_apps_and_emails(session_factory)

    resp = client.get("/api/emails")
    assert resp.status_code == 200
    rows = resp.json()
    assert [r["id"] for r in rows] == [ids["e2_id"], ids["e3_id"], ids["e1_id"]]

    # Verify joined application metadata and 600-char body preview truncation
    assert rows[0]["application_company"] == "Acme AI"
    assert rows[0]["application_role"] == "ML Engineer"
    assert rows[0]["needs_review"] is True
    assert len(rows[2]["body_preview"]) == 600

    # Category filter
    rejected = client.get("/api/emails", params={"category": "Rejected"}).json()
    assert [r["id"] for r in rejected] == [ids["e2_id"]]

    # Needs Review filter via category pill and boolean query param
    needs_review_cat = client.get("/api/emails", params={"category": "Needs Review"}).json()
    assert [r["id"] for r in needs_review_cat] == [ids["e2_id"], ids["e3_id"]]

    needs_review_bool = client.get("/api/emails", params={"needs_review": "false"}).json()
    assert [r["id"] for r in needs_review_bool] == [ids["e1_id"]]

    # Search matches sender, company, role, subject, and body
    by_sender_and_company = client.get("/api/emails", params={"search": "Beacon"}).json()
    assert [r["id"] for r in by_sender_and_company] == [ids["e2_id"], ids["e3_id"]]

    by_company = client.get("/api/emails", params={"search": "Beacon Data"}).json()
    assert [r["id"] for r in by_company] == [ids["e3_id"]]

    by_body = client.get("/api/emails", params={"search": "Seattle"}).json()
    assert [r["id"] for r in by_body] == [ids["e3_id"]]

    by_subject = client.get(
        "/api/emails", params={"search": "Update on your Analytics Intern"}
    ).json()
    assert [r["id"] for r in by_subject] == [ids["e2_id"]]


def test_reassign_email_moves_link_and_updates_target_application(client_and_db) -> None:
    client, session_factory = client_and_db
    ids = _seed_apps_and_emails(session_factory)

    # e2 was mistakenly attached to Acme AI; reassign to Beacon Data and mark reviewed
    resp = client.patch(
        f"/api/emails/{ids['e2_id']}",
        json={
            "application_id": ids["app_b_id"],
            "category": "Rejected",
            "mark_reviewed": True,
        },
    )
    assert resp.status_code == 200
    updated = resp.json()
    assert updated["application_id"] == ids["app_b_id"]
    assert updated["application_company"] == "Beacon Data"
    assert updated["application_role"] == "Analytics Intern"
    assert updated["application_status"] == "Rejected"
    assert updated["needs_review"] is False

    # Confirm target application status advanced and applied_date backfilled
    apps = client.get("/api/applications").json()
    app_by_id = {a["id"]: a for a in apps}
    assert app_by_id[ids["app_b_id"]]["status"] == "Rejected"
    assert app_by_id[ids["app_b_id"]]["applied_date"] is not None
    assert ids["e2_id"] in [e["id"] for e in app_by_id[ids["app_b_id"]]["emails"]]
    assert ids["e2_id"] not in [e["id"] for e in app_by_id[ids["app_a_id"]]["emails"]]


def test_reassign_earlier_applied_email_updates_target_applied_date(client_and_db) -> None:
    client, session_factory = client_and_db
    with session_factory() as db:
        app_a = Application(
            company="Alpha",
            role="Engineer",
            status="Applied",
            applied_date=datetime(2026, 12, 1, 10, 0, 0),
        )
        app_b = Application(
            company="Beta",
            role="Engineer",
            status="Interview",
            applied_date=datetime(2026, 12, 20, 10, 0, 0),
        )
        db.add_all([app_a, app_b])
        db.flush()
        early_email = Email(
            application_id=app_a.id,
            gmail_id="gm_early",
            subject="Thanks for applying to Beta",
            sender="jobs@beta.example.com",
            received_at=datetime(2026, 12, 5, 11, 0, 0),
            raw_body="We received your application.",
            category="Applied",
            confidence_score=0.9,
            needs_review=False,
        )
        db.add(early_email)
        db.commit()
        email_id, app_b_id = early_email.id, app_b.id

    resp = client.patch(
        f"/api/emails/{email_id}",
        json={"application_id": app_b_id, "mark_reviewed": False},
    )
    assert resp.status_code == 200
    assert resp.json()["needs_review"] is False
    # Target app keeps higher status ("Interview") while backfilling earlier applied_date
    apps = client.get("/api/applications").json()
    target = next(a for a in apps if a["id"] == app_b_id)
    assert target["status"] == "Interview"
    assert target["applied_date"].startswith("2026-12-05")


def test_update_email_category_only_and_404_cases(client_and_db) -> None:
    client, session_factory = client_and_db
    ids = _seed_apps_and_emails(session_factory)

    # Category + review update without changing application_id
    resp = client.patch(
        f"/api/emails/{ids['e3_id']}",
        json={"category": "Assessment", "mark_reviewed": True},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["application_id"] == ids["app_b_id"]
    assert body["category"] == "Assessment"
    assert body["needs_review"] is False
    assert body["application_status"] == "Assessment"

    # Nonexistent email
    missing_email = client.patch("/api/emails/99999", json={"mark_reviewed": True})
    assert missing_email.status_code == 404

    # Nonexistent target application
    missing_app = client.patch(
        f"/api/emails/{ids['e1_id']}",
        json={"application_id": 99999},
    )
    assert missing_app.status_code == 404


def test_delete_email_removes_row_and_handles_404(client_and_db) -> None:
    client, _ = client_and_db
    ids = _seed_apps_and_emails(client_and_db[1])

    del_resp = client.delete(f"/api/emails/{ids['e3_id']}")
    assert del_resp.status_code == 204

    # Second delete returns 404
    assert client.delete(f"/api/emails/{ids['e3_id']}").status_code == 404

    # Remaining emails list excludes deleted email while parent application stays intact
    remaining = client.get("/api/emails").json()
    assert ids["e3_id"] not in [e["id"] for e in remaining]
    assert len(remaining) == 2

    apps = client.get("/api/applications").json()
    assert any(a["id"] == ids["app_b_id"] for a in apps)
