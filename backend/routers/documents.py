"""Document ingestion router (JD PDF uploads & assignment)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.db.database import get_db
from backend.models.schemas import JDUploadResponse
from backend.services.rag import EmbeddingProvider, GeminiEmbedder, ingest_jd_pdf

router = APIRouter(prefix="/api", tags=["documents"])


def get_embedder(settings: Settings = Depends(get_settings)) -> EmbeddingProvider:
    return GeminiEmbedder(settings=settings)


@router.post(
    "/applications/{application_id}/upload-jd",
    response_model=JDUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_application_jd(
    application_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    embedder: EmbeddingProvider = Depends(get_embedder),
    settings: Settings = Depends(get_settings),
) -> JDUploadResponse:
    """Upload a Job Description PDF for a specific application, chunk, embed, and store vectors."""
    filename = file.filename or ""
    content_type = (file.content_type or "").lower()
    if not filename.lower().endswith(".pdf") and content_type != "application/pdf":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF files (.pdf) are supported.",
        )

    pdf_bytes = await file.read()
    try:
        return ingest_jd_pdf(
            db=db,
            application_id=application_id,
            filename=filename or "job_description.pdf",
            pdf_bytes=pdf_bytes,
            embedder=embedder,
            settings=settings,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
