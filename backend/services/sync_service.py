"""Email synchronization and idempotent database upsert service."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.models.db_models import Application, Email
from backend.models.schemas import (
    EmailExtraction,
    RawEmail,
    SyncEmailItemResult,
    SyncEmailsResponse,
)
from backend.services.extraction import EmailExtractor
from backend.services.mcp_client import GmailMCPClient
from backend.services.pii import sanitize_email_text

logger = logging.getLogger(__name__)

# Status progression priority so older "Applied" emails don't downgrade an "Interview" or "Offer".
_STATUS_RANK: dict[str, int] = {
    "Needs Review": 0,
    "Applied": 1,
    "Assessment": 2,
    "Interview": 3,
    "Offer": 4,
    "Rejected": 5,
    "Declined": 6,
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _normalize_label(value: str) -> str:
    return " ".join(value.strip().split())


def _find_matching_application(db: Session, extraction: EmailExtraction) -> Application | None:
    company = _normalize_label(extraction.company)
    role = _normalize_label(extraction.role)

    # 1. Exact job_id match first (when provided and company aligns).
    if extraction.job_id:
        by_job_id = db.scalar(
            select(Application).where(
                func.lower(Application.job_id) == extraction.job_id.strip().lower(),
                func.lower(Application.company) == company.lower(),
            )
        )
        if by_job_id is not None:
            return by_job_id

    # 2. Case-insensitive (company, role) match matching UNIQUE(company, role).
    by_company_role = db.scalar(
        select(Application).where(
            func.lower(Application.company) == company.lower(),
            func.lower(Application.role) == role.lower(),
        )
    )
    if by_company_role is not None:
        return by_company_role

    # 3. If incoming email has a concrete role and an existing row for the same company has role='Unknown', upgrade it.
    if role.lower() != "unknown":
        unknown_role_app = db.scalar(
            select(Application).where(
                func.lower(Application.company) == company.lower(),
                func.lower(Application.role) == "unknown",
            )
        )
        if unknown_role_app is not None:
            unknown_role_app.role = role
            return unknown_role_app

    return None


def _derive_application_status(
    current_status: str | None,
    extraction: EmailExtraction,
    needs_review: bool,
) -> str:
    if current_status is None:
        if needs_review:
            return "Needs Review"
        if extraction.category == "Other":
            return "Needs Review"
        return extraction.category

    if needs_review or extraction.category == "Other":
        return current_status

    incoming_rank = _STATUS_RANK.get(extraction.category, 0)
    current_rank = _STATUS_RANK.get(current_status, 0)
    if incoming_rank >= current_rank:
        return extraction.category
    return current_status


def _upsert_application(
    db: Session,
    extraction: EmailExtraction,
    received_at: datetime,
    needs_review: bool,
) -> tuple[Application, bool]:
    company = _normalize_label(extraction.company)
    role = _normalize_label(extraction.role)
    app = _find_matching_application(db, extraction)
    created = False

    if app is None:
        created = True
        app = Application(
            company=company,
            role=role,
            job_id=extraction.job_id.strip() if extraction.job_id else None,
            status=_derive_application_status(None, extraction, needs_review),
            salary_min=extraction.salary_min,
            salary_max=extraction.salary_max,
            salary_source=extraction.salary_source,
            applied_date=received_at if extraction.category != "Other" else None,
            assessment_deadline=extraction.assessment_deadline,
            portal_url=extraction.portal_url,
            location=extraction.location,
            last_updated=_utcnow(),
        )
        db.add(app)
        db.flush()
    else:
        app.status = _derive_application_status(app.status, extraction, needs_review)
        if extraction.job_id and not app.job_id:
            app.job_id = extraction.job_id.strip()
        if extraction.category == "Applied":
            if app.applied_date is None or received_at < app.applied_date:
                app.applied_date = received_at
        elif extraction.category != "Other" and app.applied_date is None:
            app.applied_date = received_at
        if extraction.assessment_deadline is not None:
            app.assessment_deadline = extraction.assessment_deadline
        if extraction.portal_url and not app.portal_url:
            app.portal_url = extraction.portal_url
        if extraction.location and not app.location:
            app.location = extraction.location
        if extraction.salary_min is not None:
            # Prefer employer-listed salary over candidate-expected or None.
            if app.salary_source != "Company" or extraction.salary_source == "Company":
                app.salary_min = extraction.salary_min
                app.salary_max = extraction.salary_max
                app.salary_source = extraction.salary_source
        app.last_updated = _utcnow()
        db.flush()

    return app, created


async def sync_emails_pipeline(
    db: Session,
    mcp_client: GmailMCPClient | None = None,
    extractor: EmailExtractor | None = None,
    settings: Settings | None = None,
    query: str | None = None,
    max_results: int | None = None,
) -> SyncEmailsResponse:
    """Fetch emails via Gmail MCP, extract structured data, and persist idempotently."""
    cfg = settings or get_settings()
    client = mcp_client or GmailMCPClient(settings=cfg)
    llm_extractor = extractor or EmailExtractor(settings=cfg)

    existing_ids = set(db.scalars(select(Email.gmail_id)).all())

    if hasattr(client, "fetch_job_emails_batch"):
        batch_result = await client.fetch_job_emails_batch(
            query=query,
            max_results=max_results,
            skip_ids=existing_ids,
        )
        raw_emails = batch_result.emails
        total_matched = batch_result.total_matched
        skipped_duplicates = batch_result.skipped_existing
        remaining_unsynced = batch_result.remaining_unsynced
    else:
        raw_emails = await client.fetch_job_emails(
            query=query,
            max_results=max_results,
        )
        total_matched = len(raw_emails)
        skipped_duplicates = 0
        remaining_unsynced = 0

    processed = 0
    needs_review_count = 0
    upserted_app_ids: set[int] = set()
    errors: list[str] = []
    items: list[SyncEmailItemResult] = []

    # Process chronologically so status progression and applied_date are deterministic.
    for raw_email in sorted(raw_emails, key=lambda e: e.received_at):
        if raw_email.gmail_id in existing_ids:
            skipped_duplicates += 1
            continue

        try:
            output = llm_extractor.extract(raw_email)
            extraction = output.extraction
            needs_review = extraction.confidence_score < cfg.email_confidence_threshold

            app, _ = _upsert_application(
                db=db,
                extraction=extraction,
                received_at=raw_email.received_at,
                needs_review=needs_review,
            )

            email_record = Email(
                application_id=app.id,
                gmail_id=raw_email.gmail_id,
                subject=sanitize_email_text(raw_email.subject, max_chars=500),
                sender=output.sanitized_sender,
                received_at=raw_email.received_at,
                category=extraction.category,
                raw_body=output.sanitized_body,
                confidence_score=extraction.confidence_score,
                needs_review=needs_review,
            )
            db.add(email_record)
            db.commit()

            existing_ids.add(raw_email.gmail_id)
            processed += 1
            upserted_app_ids.add(app.id)
            if needs_review:
                needs_review_count += 1

            items.append(
                SyncEmailItemResult(
                    gmail_id=raw_email.gmail_id,
                    application_id=app.id,
                    company=app.company,
                    role=app.role,
                    category=extraction.category,
                    confidence_score=extraction.confidence_score,
                    needs_review=needs_review,
                    reasoning=extraction.reasoning,
                )
            )
        except Exception as exc:
            db.rollback()
            logger.exception("Failed processing gmail_id=%s", raw_email.gmail_id)
            errors.append(f"gmail_id={raw_email.gmail_id}: {type(exc).__name__}: {exc}")

    return SyncEmailsResponse(
        fetched=len(raw_emails),
        processed=processed,
        skipped_duplicates=skipped_duplicates,
        total_matched=total_matched,
        remaining_unsynced=remaining_unsynced,
        needs_review_count=needs_review_count,
        applications_upserted=len(upserted_app_ids),
        errors=errors,
        items=items,
    )
