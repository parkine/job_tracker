"""Document ingestion router (manual JD upload, global auto-matching, and manual assignment)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.db.database import get_db
from backend.models.schemas import (
    AutoJDUploadResponse,
    DocumentAssignRequest,
    DocumentAssignResponse,
    JDDocumentResponse,
    JDUploadResponse,
    UnassignedDocumentResponse,
)
from backend.services.rag import (
    EmbeddingProvider,
    GeminiEmbedder,
    GeminiJDMatcher,
    JDMatcherProvider,
    assign_document_to_application,
    delete_application_jd,
    delete_unassigned_document,
    ingest_jd_pdf,
    ingest_jd_pdf_auto,
    list_jd_documents,
    list_unassigned_documents,
)

router = APIRouter(prefix="/api", tags=["documents"])


def get_embedder(settings: Settings = Depends(get_settings)) -> EmbeddingProvider:
    return GeminiEmbedder(settings=settings)


def get_jd_matcher(settings: Settings = Depends(get_settings)) -> JDMatcherProvider:
    return GeminiJDMatcher(settings=settings)


def _validate_pdf_upload(file: UploadFile) -> str:
    filename = file.filename or ""
    content_type = (file.content_type or "").lower()
    if not filename.lower().endswith(".pdf") and content_type != "application/pdf":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF files (.pdf) are supported.",
        )
    return filename or "job_description.pdf"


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
    filename = _validate_pdf_upload(file)
    pdf_bytes = await file.read()
    try:
        return ingest_jd_pdf(
            db=db,
            application_id=application_id,
            filename=filename,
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


@router.post(
    "/upload-jd-auto",
    response_model=AutoJDUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_jd_auto(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    embedder: EmbeddingProvider = Depends(get_embedder),
    matcher: JDMatcherProvider = Depends(get_jd_matcher),
    settings: Settings = Depends(get_settings),
) -> AutoJDUploadResponse:
    """Global JD PDF upload: exact job_id match first, LLM fallback (>= 0.85 auto-links, else unassigned)."""
    filename = _validate_pdf_upload(file)
    pdf_bytes = await file.read()
    try:
        return ingest_jd_pdf_auto(
            db=db,
            filename=filename,
            pdf_bytes=pdf_bytes,
            embedder=embedder,
            matcher=matcher,
            settings=settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.get("/documents", response_model=list[JDDocumentResponse])
def get_all_jd_documents(
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[JDDocumentResponse]:
    """List all uploaded JD PDFs (linked and unassigned) with reconstructed readable text."""
    return list_jd_documents(db, search=search)


@router.get("/documents/unassigned", response_model=list[UnassignedDocumentResponse])
def get_unassigned_documents(
    db: Session = Depends(get_db),
) -> list[UnassignedDocumentResponse]:
    """List JD PDFs saved with application_id = NULL awaiting manual assignment."""
    return list_unassigned_documents(db)


@router.patch("/documents/{filename}/assign", response_model=DocumentAssignResponse)
def assign_unassigned_document(
    filename: str,
    payload: DocumentAssignRequest,
    db: Session = Depends(get_db),
    embedder: EmbeddingProvider = Depends(get_embedder),
    settings: Settings = Depends(get_settings),
) -> DocumentAssignResponse:
    """Manually link an unassigned PDF's chunks to an application_id and backfill location/job_id."""
    try:
        return assign_document_to_application(
            db=db,
            filename=filename,
            application_id=payload.application_id,
            settings=settings,
            use_llm_fallback=isinstance(embedder, GeminiEmbedder),
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.delete(
    "/applications/{application_id}/jd",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_application_jd(
    application_id: int,
    db: Session = Depends(get_db),
) -> Response:
    """Delete an application's indexed JD PDF chunks and clear jd_filename."""
    try:
        delete_application_jd(db=db, application_id=application_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/documents/unassigned/{filename}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_unassigned_document(
    filename: str,
    db: Session = Depends(get_db),
) -> Response:
    """Delete an unassigned JD PDF's embedded chunks from the queue."""
    try:
        delete_unassigned_document(db=db, filename=filename)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
