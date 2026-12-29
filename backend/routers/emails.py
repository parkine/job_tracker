"""Emails inspection and manual reassignment router."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from backend.db.database import get_db
from backend.models.db_models import Application, Email
from backend.models.schemas import EmailDetailResponse, EmailUpdateRequest
from backend.services.sync_service import _STATUS_RANK

router = APIRouter(prefix="/api/emails", tags=["emails"])


def _to_email_detail(email: Email) -> EmailDetailResponse:
    app = email.application
    return EmailDetailResponse(
        id=email.id,
        gmail_id=email.gmail_id,
        subject=email.subject,
        sender=email.sender,
        received_at=email.received_at,
        category=email.category,  # type: ignore[arg-type]
        confidence_score=email.confidence_score,
        needs_review=email.needs_review,
        body_preview=email.raw_body[:600],
        application_id=email.application_id,
        application_company=app.company if app else None,
        application_role=app.role if app else None,
        application_status=app.status if app else None,  # type: ignore[arg-type]
    )


@router.get("", response_model=list[EmailDetailResponse])
def list_emails(
    category: str | None = Query(default=None),
    needs_review: bool | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[EmailDetailResponse]:
    """Return all fetched emails newest-first with linked application metadata."""
    stmt = (
        select(Email)
        .outerjoin(Application, Email.application_id == Application.id)
        .options(selectinload(Email.application))
        .order_by(Email.received_at.desc(), Email.id.desc())
    )

    if category and category.strip() and category != "All":
        if category == "Needs Review":
            stmt = stmt.where(Email.needs_review.is_(True))
        else:
            stmt = stmt.where(Email.category == category.strip())

    if needs_review is True:
        stmt = stmt.where(Email.needs_review.is_(True))
    elif needs_review is False:
        stmt = stmt.where(Email.needs_review.is_(False))

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Email.subject.ilike(pattern),
                Email.sender.ilike(pattern),
                Email.raw_body.ilike(pattern),
                Application.company.ilike(pattern),
                Application.role.ilike(pattern),
            )
        )

    rows = db.scalars(stmt).all()
    return [_to_email_detail(e) for e in rows]


@router.patch("/{email_id}", response_model=EmailDetailResponse)
def update_email(
    email_id: int,
    payload: EmailUpdateRequest,
    db: Session = Depends(get_db),
) -> EmailDetailResponse:
    """Reassign an email to another application and/or update its category & review flag."""
    email = db.scalar(
        select(Email).options(selectinload(Email.application)).where(Email.id == email_id)
    )
    if email is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Email {email_id} not found.",
        )

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    updates = payload.model_dump(exclude_unset=True)

    old_app = email.application
    target_app = old_app

    if "application_id" in updates and updates["application_id"] is not None:
        new_app_id = updates["application_id"]
        target_app = db.get(Application, new_app_id)
        if target_app is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Target application {new_app_id} not found.",
            )
        email.application_id = target_app.id

    if "category" in updates and updates["category"] is not None:
        email.category = updates["category"]

    if updates.get("mark_reviewed") is True:
        email.needs_review = False

    # Keep target application dates & status consistent with the reassigned/updated email.
    if target_app is not None:
        if email.category == "Applied":
            if target_app.applied_date is None or email.received_at < target_app.applied_date:
                target_app.applied_date = email.received_at
        elif email.category != "Other" and target_app.applied_date is None:
            target_app.applied_date = email.received_at

        if not email.needs_review and email.category != "Other":
            if _STATUS_RANK.get(email.category, 0) > _STATUS_RANK.get(target_app.status, 0):
                target_app.status = email.category
        target_app.last_updated = now

    if old_app is not None and target_app is not None and old_app.id != target_app.id:
        old_app.last_updated = now

    db.commit()
    db.expire_all()
    refreshed = db.scalar(
        select(Email).options(selectinload(Email.application)).where(Email.id == email_id)
    )
    assert refreshed is not None
    return _to_email_detail(refreshed)


@router.delete("/{email_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_email(
    email_id: int,
    db: Session = Depends(get_db),
) -> Response:
    """Permanently delete a synced email row from the local tracker database."""
    email = db.scalar(
        select(Email).options(selectinload(Email.application)).where(Email.id == email_id)
    )
    if email is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Email {email_id} not found.",
        )

    parent_app = email.application
    db.delete(email)
    if parent_app is not None:
        parent_app.last_updated = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
