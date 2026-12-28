"""Applications CRUD & human-in-the-loop review router."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from backend.db.database import get_db
from backend.models.db_models import Application, DocumentChunk, Email
from backend.models.schemas import (
    ApplicationCreate,
    ApplicationMergeRequest,
    ApplicationResponse,
    ApplicationUpdate,
    EmailSummary,
)
from backend.services.sync_service import _STATUS_RANK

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
        memo=app.memo,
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
                Application.memo.ilike(pattern),
            )
        )

    apps = sorted(db.scalars(stmt).all(), key=_application_sort_key, reverse=True)
    return [_to_application_response(app) for app in apps]


@router.post("", response_model=ApplicationResponse, status_code=status.HTTP_201_CREATED)
def create_application(
    payload: ApplicationCreate,
    db: Session = Depends(get_db),
) -> ApplicationResponse:
    """Manually create a job application row when email ingestion did not capture it."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    applied_dt = payload.applied_date
    if applied_dt is not None and applied_dt.tzinfo is not None:
        applied_dt = applied_dt.astimezone(timezone.utc).replace(tzinfo=None)
    if applied_dt is None:
        applied_dt = now

    deadline_dt = payload.assessment_deadline
    if deadline_dt is not None and deadline_dt.tzinfo is not None:
        deadline_dt = deadline_dt.astimezone(timezone.utc).replace(tzinfo=None)

    app = Application(
        company=payload.company,
        role=payload.role,
        job_id=payload.job_id,
        status=payload.status,
        salary_min=payload.salary_min,
        salary_max=payload.salary_max,
        salary_source=payload.salary_source,
        applied_date=applied_dt,
        assessment_deadline=deadline_dt,
        portal_url=payload.portal_url,
        location=payload.location,
        memo=payload.memo,
        last_updated=now,
    )
    db.add(app)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An application with that (company, role, job_id) already exists.",
        ) from exc

    created = db.scalar(
        select(Application)
        .options(selectinload(Application.emails))
        .where(Application.id == app.id)
    )
    assert created is not None
    return _to_application_response(created)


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
            detail=(
                "An application with that (company, role, job_id) already exists. "
                "Use 'Merge into another application' below to combine them."
            ),
        ) from exc

    db.refresh(app)
    return _to_application_response(app)


@router.post("/{source_id}/merge", response_model=ApplicationResponse)
def merge_applications(
    source_id: int,
    payload: ApplicationMergeRequest,
    db: Session = Depends(get_db),
) -> ApplicationResponse:
    """Merge a duplicate source application into target_application_id and delete source."""
    target_id = payload.target_application_id
    if source_id == target_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot merge an application into itself.",
        )

    source = db.scalar(
        select(Application)
        .options(selectinload(Application.emails))
        .where(Application.id == source_id)
    )
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Source application {source_id} not found.",
        )

    target = db.scalar(
        select(Application)
        .options(selectinload(Application.emails))
        .where(Application.id == target_id)
    )
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Target application {target_id} not found.",
        )

    # 1. Reassign all emails from source -> target.
    db.execute(
        update(Email)
        .where(Email.application_id == source_id)
        .values(application_id=target_id)
    )

    # 2. Reassign email chunks; transfer jd_pdf chunks only if target does not already have a JD.
    db.execute(
        update(DocumentChunk)
        .where(
            DocumentChunk.application_id == source_id,
            DocumentChunk.source_type == "email",
        )
        .values(application_id=target_id)
    )
    if not target.jd_filename and source.jd_filename:
        db.execute(
            update(DocumentChunk)
            .where(
                DocumentChunk.application_id == source_id,
                DocumentChunk.source_type == "jd_pdf",
            )
            .values(application_id=target_id)
        )
        target.jd_filename = source.jd_filename
    else:
        db.execute(
            delete(DocumentChunk).where(
                DocumentChunk.application_id == source_id,
                DocumentChunk.source_type == "jd_pdf",
            )
        )

    # 3. Combine metadata onto target (preserving target's company & role).
    if _STATUS_RANK.get(source.status, 0) > _STATUS_RANK.get(target.status, 0):
        target.status = source.status

    if source.applied_date is not None:
        if target.applied_date is None or source.applied_date < target.applied_date:
            target.applied_date = source.applied_date

    if target.assessment_deadline is None and source.assessment_deadline is not None:
        target.assessment_deadline = source.assessment_deadline
    if not target.job_id and source.job_id:
        target.job_id = source.job_id
    if not target.portal_url and source.portal_url:
        target.portal_url = source.portal_url
    if not target.location and source.location:
        target.location = source.location
    if source.memo:
        if not target.memo:
            target.memo = source.memo
        elif source.memo not in target.memo:
            target.memo = f"{target.memo}\n\n{source.memo}"[:4000]

    if source.salary_min is not None:
        if target.salary_min is None or (
            target.salary_source != "Company" and source.salary_source == "Company"
        ):
            target.salary_min = source.salary_min
            target.salary_max = source.salary_max
            target.salary_source = source.salary_source

    target.last_updated = datetime.now(timezone.utc).replace(tzinfo=None)

    # 4. Delete now-empty source application row (use SQL DELETE to avoid ORM cascade deleting moved rows).
    db.execute(delete(Application).where(Application.id == source_id))
    db.commit()

    db.expire_all()
    merged = db.scalar(
        select(Application)
        .options(selectinload(Application.emails))
        .where(Application.id == target_id)
    )
    assert merged is not None
    return _to_application_response(merged)


@router.delete("/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application(
    application_id: int,
    db: Session = Depends(get_db),
) -> Response:
    """Delete an application row and cascade-remove its linked emails and JD chunks."""
    app = db.get(Application, application_id)
    if app is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Application {application_id} not found.",
        )

    db.delete(app)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
