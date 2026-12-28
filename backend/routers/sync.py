"""Email synchronization router."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.db.database import get_db
from backend.models.schemas import SyncEmailsRequest, SyncEmailsResponse
from backend.services.extraction import EmailExtractor
from backend.services.mcp_client import GmailMCPClient
from backend.services.sync_service import sync_emails_pipeline

router = APIRouter(prefix="/api", tags=["sync"])


def get_mcp_client(settings: Settings = Depends(get_settings)) -> GmailMCPClient:
    return GmailMCPClient(settings=settings)


def get_email_extractor(settings: Settings = Depends(get_settings)) -> EmailExtractor:
    return EmailExtractor(settings=settings)


@router.post("/sync-emails", response_model=SyncEmailsResponse)
async def sync_emails(
    payload: SyncEmailsRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    mcp_client: GmailMCPClient = Depends(get_mcp_client),
    extractor: EmailExtractor = Depends(get_email_extractor),
    settings: Settings = Depends(get_settings),
) -> SyncEmailsResponse:
    """Fetch job-labeled emails via Gmail MCP, extract structured data, and upsert DB."""
    req = payload or SyncEmailsRequest()
    try:
        return await sync_emails_pipeline(
            db=db,
            mcp_client=mcp_client,
            extractor=extractor,
            settings=settings,
            query=req.query,
            max_results=req.max_results,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
