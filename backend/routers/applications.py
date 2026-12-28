"""Applications CRUD & human-in-the-loop review router."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from backend.db.database import get_db
from backend.models.db_models import Application, Email
from backend.models.schemas import ApplicationResponse, ApplicationUpdate, EmailSummary

router = APIRouter(prefix="/api/applications", tags=["applications"])


def _to_application_response(app: Application) -> ApplicationResponse:
    emails = [EmailSummary.model_validate(e) for e in app.emails]
    has_flagged_email = any(e.needs_review for e in app.emails)
    return ApplicationResponse(
        id=app.id,
        company=app.company,
        role=app.role,
        job_id=app.job_id,
        status=app.status,  # type: ignore[arg-type]
        salary_min=app.salary_min,
        salary_max=app.salary_max,
        salary_source=app.salary_source,  # type: ignore[arg-type]
        applied_date=app.applied_date,
        assessment_deadline=app.assessment_deadline,
        jd_filename=app.jd_filename,
        portal_url=app.portal_url,
        location=app.location,
        last_updated=app.last_updated,
        needs_review=(app.status == "Needs Review" or has_flagged_email),
        email_count=len(emails),
        emails=emails,
    )


def _application_sort_key(app: Application) -> tuple[datetime, int]:
    """Chronological activity sort key: most recent email/status activity on top."""
    if app.emails:
        latest_email = max(e.received_at for e in app.emails)
        return (latest_email, app.id)
    if app.applied_date is not None:
        return (app.applied_date, app.id)
    return (app.last_updated, app.id)


@router.get("", response_model=list[ApplicationResponse])
def list_applications(
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[ApplicationResponse]:
    """Return all tracked applications ordered newest-applied first, with optional filters."""
    stmt = select(Application).options(selectinload(Application.emails))

    if status_filter:
        if status_filter == "Needs Review":
            stmt = stmt.where(
                or_(
                    Application.status == "Needs Review",
                    Application.emails.any(Email.needs_review.is_(True)),
                )
            )
        else:
            stmt = stmt.where(Application.status == status_filter)

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Application.company.ilike(pattern),
                Application.role.ilike(pattern),
                Application.job_id.ilike(pattern),
                Application.location.ilike(pattern),
            )
        )

    apps = sorted(db.scalars(stmt).all(), key=_application_sort_key, reverse=True)
    return [_to_application_response(app) for app in apps]


@router.patch("/{application_id}", response_model=ApplicationResponse)
def update_application(
    application_id: int,
    payload: ApplicationUpdate,
    db: Session = Depends(get_db),
) -> ApplicationResponse:
    """Human-in-the-loop manual override for status, role, company, or metadata."""
    app = db.scalar(
        select(Application)
        .options(selectinload(Application.emails))
        .where(Application.id == application_id)
    )
    if app is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Application {application_id} not found.",
        )

    updates = payload.model_dump(exclude_unset=True)
    mark_reviewed = updates.pop("mark_reviewed", None)

    for field, value in updates.items():
        setattr(app, field, value)

    if mark_reviewed is True or (
        "status" in updates and updates["status"] != "Needs Review" and mark_reviewed is not False
    ):
        for email in app.emails:
            email.needs_review = False

    app.last_updated = datetime.now(timezone.utc).replace(tzinfo=None)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An application with that (company, role) already exists.",
        ) from exc

    db.refresh(app)
    return _to_application_response(app)
