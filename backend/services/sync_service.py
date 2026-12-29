"""Email synchronization and idempotent database upsert service."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from sqlalchemy import select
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
_FOLLOWUP_CATEGORIES = frozenset({"Assessment", "Interview", "Rejected"})


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


_LEGAL_SUFFIXES = frozenset(
    {"inc", "llc", "ltd", "corp", "corporation", "co", "company", "plc", "lp", "llp"}
)
_GENERIC_SINGLE_COMPANY_TOKENS = frozenset(
    {
        "global",
        "united",
        "health",
        "capital",
        "systems",
        "digital",
        "solutions",
        "partners",
        "services",
        "analytics",
        "software",
        "financial",
        "american",
        "national",
        "international",
        "technologies",
        "technology",
        "holdings",
        "ventures",
        "consulting",
        "networks",
        "studios",
        "media",
        "group",
        "credit",
        "union",
        "enterprise",
        "enterprises",
    }
)


def _normalize_label(value: str) -> str:
    return " ".join(value.strip().split())


def _company_tokens(name: str) -> list[str]:
    """Normalize company name into lowercase alphanumeric tokens, stripping articles, apostrophes & legal suffixes."""
    cleaned = name.lower().replace("’", "'").replace("‘", "'")
    # Remove apostrophes inside words so "Papa John's" and "Papa Johns" both tokenize as ["papa", "johns"].
    cleaned = cleaned.replace("'", "")
    tokens = re.findall(r"[a-z0-9]+", cleaned)
    if len(tokens) > 1 and tokens[0] == "the":
        tokens.pop(0)
    while len(tokens) > 1 and tokens[-1] in _LEGAL_SUFFIXES:
        tokens.pop()
    return tokens


def _companies_match(name_a: str, name_b: str) -> bool:
    """Return True when two employer names refer to the same company despite punctuation/brand variants."""
    tokens_a = _company_tokens(name_a)
    tokens_b = _company_tokens(name_b)
    if not tokens_a or not tokens_b:
        return name_a.strip().lower() == name_b.strip().lower()

    # Exact match after punctuation/apostrophe/article/legal-suffix normalization
    # (e.g., "Papa John's" == "Papa Johns", "The Walt Disney Company" == "Walt Disney", "Acme, Inc." == "Acme").
    if "".join(tokens_a) == "".join(tokens_b):
        return True

    # Contiguous whole-token subsequence match when shorter name is sufficiently distinctive
    # (e.g., "Disney" in "Walt Disney", "Navy Federal" in "Navy Federal Credit Union",
    # "Barracuda" in "Barracuda Networks"), excluding generic single words like "Global" or "Health".
    shorter, longer = (tokens_a, tokens_b) if len(tokens_a) <= len(tokens_b) else (tokens_b, tokens_a)
    is_distinctive = len(shorter) >= 2 or (
        len(shorter[0]) >= 6 and shorter[0] not in _GENERIC_SINGLE_COMPANY_TOKENS
    )
    if is_distinctive:
        span = len(shorter)
        for idx in range(len(longer) - span + 1):
            if longer[idx : idx + span] == shorter:
                return True

    return False


def _find_matching_application(db: Session, extraction: EmailExtraction) -> Application | None:
    company = _normalize_label(extraction.company)
    role = _normalize_label(extraction.role)
    role_lower = role.lower()
    incoming_job_id = extraction.job_id.strip() if extraction.job_id else None

    all_apps = list(
        db.scalars(
            select(Application).order_by(
                Application.job_id.is_(None).desc(),
                Application.last_updated.desc(),
                Application.id.desc(),
            )
        ).all()
    )
    company_apps = [app for app in all_apps if _companies_match(app.company, company)]

    # 1. Incoming email carries an explicit job_id:
    #    - Match existing row with the same (company, job_id), OR
    #    - Claim an existing ID-less row with the same (company, role) (or role='Unknown'), OR
    #    - Otherwise return None so distinct requisitions with the same title become separate rows.
    if incoming_job_id:
        incoming_id_lower = incoming_job_id.lower()
        for app in company_apps:
            if app.job_id and app.job_id.strip().lower() == incoming_id_lower:
                return app

        for app in company_apps:
            if app.job_id is None and app.role.strip().lower() == role_lower:
                return app

        if role_lower != "unknown":
            for app in company_apps:
                if app.job_id is None and app.role.strip().lower() == "unknown":
                    app.role = role
                    return app

        return None

    # 2. Incoming email has NO job_id: group all ID-less emails for the same (company, role)
    #    under a single application row (preferring an ID-less row if present, else most recent).
    for app in company_apps:
        if app.role.strip().lower() == role_lower:
            return app

    # 3. If incoming email has a concrete role and an existing row for the same company has role='Unknown', upgrade it.
    if role_lower != "unknown":
        for app in company_apps:
            if app.role.strip().lower() == "unknown":
                app.role = role
                return app

    # 4. If a follow-up email (Assessment/Interview/Rejected) omits the role ('Unknown')
    #    and there is uniquely ONE existing application at that company, link them unambiguously.
    if extraction.category in _FOLLOWUP_CATEGORIES and role_lower == "unknown" and len(company_apps) == 1:
        return company_apps[0]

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
            low_confidence = extraction.confidence_score < cfg.email_confidence_threshold

            app, created = _upsert_application(
                db=db,
                extraction=extraction,
                received_at=raw_email.received_at,
                needs_review=low_confidence,
            )

            # Human-in-the-loop safeguard: if an Assessment/Interview/Rejected email created a brand-new
            # row without matching any prior Applied application, flag it for review while preserving
            # its extracted stage so the user can merge/reassign or confirm it.
            orphan_followup = created and extraction.category in _FOLLOWUP_CATEGORIES
            needs_review = low_confidence or orphan_followup

            # If an Applied email arrives later (e.g., across incremental batches) and matches an
            # orphan high-confidence follow-up row, clear the orphan review flag automatically.
            if not created and extraction.category == "Applied" and not low_confidence:
                existing_emails = list(
                    db.scalars(select(Email).where(Email.application_id == app.id)).all()
                )
                for prev_email in existing_emails:
                    if (
                        prev_email.needs_review
                        and prev_email.category in _FOLLOWUP_CATEGORIES
                        and prev_email.confidence_score >= cfg.email_confidence_threshold
                    ):
                        prev_email.needs_review = False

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

            reasoning = extraction.reasoning
            if orphan_followup and not low_confidence:
                reasoning = f"{reasoning} [Flagged for review: no matching Applied application found]"

            items.append(
                SyncEmailItemResult(
                    gmail_id=raw_email.gmail_id,
                    application_id=app.id,
                    company=app.company,
                    role=app.role,
                    category=extraction.category,
                    confidence_score=extraction.confidence_score,
                    needs_review=needs_review,
                    reasoning=reasoning,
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
