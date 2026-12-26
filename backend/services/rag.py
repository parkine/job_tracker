"""PDF extraction, recursive chunking, Gemini embeddings, and pgvector similarity search."""

from __future__ import annotations

import io
import logging
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Protocol

from google import genai
from google.genai import types
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.models.db_models import Application, DocumentChunk
from backend.models.schemas import JDUploadResponse, RetrievedChunk

logger = logging.getLogger(__name__)

_CHARS_PER_TOKEN = 4
_SEPARATORS = ("\n\n", "\n", ". ", " ", "")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


class EmbeddingProvider(Protocol):
    """Protocol for embedding backends (Gemini live API or deterministic test double)."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def sanitize_filename(filename: str | None) -> str:
    """Strip directory components and unsafe characters from uploaded filenames."""
    base = Path(filename or "job_description.pdf").name
    cleaned = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip()
    if not cleaned:
        cleaned = "job_description.pdf"
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned}.pdf"
    return cleaned[:255]


def extract_pdf_text(pdf_bytes: bytes) -> tuple[str, int]:
    """Extract cleaned plain text and page count from a PDF byte stream using pypdf."""
    if not pdf_bytes:
        raise ValueError("Uploaded PDF file is empty.")

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
    except (PdfReadError, Exception) as exc:
        raise ValueError(f"Could not parse PDF file: {exc}") from exc

    if reader.is_encrypted:
        raise ValueError("Encrypted PDFs are not supported. Please upload an unlocked PDF.")

    page_count = len(reader.pages)
    if page_count == 0:
        raise ValueError("Uploaded PDF contains no pages.")

    page_texts: list[str] = []
    for page in reader.pages:
        raw = page.extract_text() or ""
        # Strip NUL bytes (rejected by PostgreSQL TEXT columns) and normalize whitespace.
        cleaned = raw.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
        cleaned = _MULTI_SPACE_RE.sub(" ", cleaned)
        cleaned = _MULTI_NEWLINE_RE.sub("\n\n", cleaned).strip()
        if cleaned:
            page_texts.append(cleaned)

    full_text = "\n\n".join(page_texts).strip()
    if not full_text:
        raise ValueError(
            "No extractable text found in PDF (it may be a scanned image without OCR)."
        )

    return full_text, page_count


def _recursive_split(text: str, max_chars: int, separators: tuple[str, ...]) -> list[str]:
    """Recursively split text into segments <= max_chars while respecting semantic boundaries."""
    if len(text) <= max_chars:
        return [text] if text.strip() else []

    if not separators:
        return [text[i : i + max_chars] for i in range(0, len(text), max_chars)]

    sep = separators[0]
    rest = separators[1:]

    if sep == "":
        return [text[i : i + max_chars] for i in range(0, len(text), max_chars)]

    if sep not in text:
        return _recursive_split(text, max_chars, rest)

    parts = text.split(sep)
    segments: list[str] = []
    current = ""

    for idx, part in enumerate(parts):
        piece = part if idx == len(parts) - 1 else part + sep
        if not piece:
            continue

        if len(piece) > max_chars:
            if current.strip():
                segments.append(current.strip())
                current = ""
            segments.extend(_recursive_split(piece, max_chars, rest))
        elif len(current) + len(piece) <= max_chars:
            current += piece
        else:
            if current.strip():
                segments.append(current.strip())
            current = piece

    if current.strip():
        segments.append(current.strip())

    return segments


def recursive_chunk_text(
    text: str,
    chunk_tokens: int = 500,
    overlap_tokens: int = 100,
) -> list[str]:
    """Chunk text recursively to ~chunk_tokens with ~overlap_tokens overlap (SPEC.md Section 4.2)."""
    normalized = text.strip()
    if not normalized:
        return []

    if overlap_tokens >= chunk_tokens:
        raise ValueError("overlap_tokens must be strictly less than chunk_tokens.")

    max_chars = chunk_tokens * _CHARS_PER_TOKEN
    overlap_chars = overlap_tokens * _CHARS_PER_TOKEN

    if len(normalized) <= max_chars:
        return [normalized]

    # Split into atomic pieces smaller than max_chars, then pack with overlap.
    atomic_segments = _recursive_split(normalized, max_chars, _SEPARATORS)
    if not atomic_segments:
        return []

    chunks: list[str] = []
    current_chunk = atomic_segments[0]

    for seg in atomic_segments[1:]:
        candidate = f"{current_chunk}\n\n{seg}"
        if len(candidate) <= max_chars:
            current_chunk = candidate
            continue

        chunks.append(current_chunk.strip())

        if overlap_chars > 0:
            tail = current_chunk[-overlap_chars:].lstrip()
            # Snap overlap start to a word boundary when possible.
            first_space = tail.find(" ")
            if first_space != -1 and len(tail) - first_space > overlap_chars // 2:
                tail = tail[first_space + 1 :]
            if tail and len(tail) + 1 + len(seg) <= max_chars:
                current_chunk = f"{tail} {seg}"
            else:
                current_chunk = seg
        else:
            current_chunk = seg

    if current_chunk.strip():
        chunks.append(current_chunk.strip())

    return chunks


class GeminiEmbedder:
    """Generates 768-dim embeddings via Google Gemini text-embedding-004."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: genai.Client | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.model_name = self.settings.gemini_embedding_model
        self.dimensions = self.settings.rag_embedding_dims
        self._client = client

    def _get_client(self) -> genai.Client:
        if self._client is None:
            if not self.settings.gemini_api_key:
                raise RuntimeError(
                    "GEMINI_API_KEY is not set. Add it to your .env file before embedding documents."
                )
            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    def _embed_batch(self, texts: list[str], task_type: str) -> list[list[float]]:
        if not texts:
            return []
        client = self._get_client()
        response = client.models.embed_content(
            model=self.model_name,
            contents=texts,
            config=types.EmbedContentConfig(
                task_type=task_type,
                output_dimensionality=self.dimensions,
            ),
        )
        embeddings = getattr(response, "embeddings", None) or []
        vectors: list[list[float]] = []
        for emb in embeddings:
            values = list(getattr(emb, "values", []) or [])
            if len(values) != self.dimensions:
                raise ValueError(
                    f"Expected {self.dimensions}-dim embedding from {self.model_name}, got {len(values)}."
                )
            vectors.append([float(v) for v in values])

        if len(vectors) != len(texts):
            raise ValueError(
                f"Embedding count mismatch: sent {len(texts)} texts, received {len(vectors)} vectors."
            )
        return vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed_batch(texts, task_type="RETRIEVAL_DOCUMENT")

    def embed_query(self, text: str) -> list[float]:
        vectors = self._embed_batch([text], task_type="RETRIEVAL_QUERY")
        return vectors[0]


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (norm_a * norm_b)))


def _format_citation(source_type: str, chunk_index: int, filename: str | None) -> str:
    if source_type == "jd_pdf":
        return f"[JD Chunk #{chunk_index}]"
    if filename:
        return f"[Email: {filename}]"
    return f"[Email Chunk #{chunk_index}]"


def ingest_jd_pdf(
    db: Session,
    application_id: int,
    filename: str,
    pdf_bytes: bytes,
    embedder: EmbeddingProvider | None = None,
    settings: Settings | None = None,
) -> JDUploadResponse:
    """Extract, chunk, embed, and store a JD PDF for an existing application."""
    cfg = settings or get_settings()
    if len(pdf_bytes) > cfg.rag_max_pdf_bytes:
        raise ValueError(
            f"PDF exceeds maximum allowed size of {cfg.rag_max_pdf_bytes // (1024 * 1024)} MB."
        )

    app = db.get(Application, application_id)
    if app is None:
        raise LookupError(f"Application {application_id} not found.")

    safe_name = sanitize_filename(filename)
    full_text, page_count = extract_pdf_text(pdf_bytes)
    chunks = recursive_chunk_text(
        full_text,
        chunk_tokens=cfg.rag_chunk_tokens,
        overlap_tokens=cfg.rag_chunk_overlap_tokens,
    )
    if not chunks:
        raise ValueError("PDF did not produce any text chunks.")

    active_embedder = embedder or GeminiEmbedder(settings=cfg)
    vectors = active_embedder.embed_documents(chunks)
    if len(vectors) != len(chunks):
        raise ValueError("Embedder returned a mismatched number of vectors.")
    for vec in vectors:
        if len(vec) != cfg.rag_embedding_dims:
            raise ValueError(
                f"Invalid embedding dimensionality: expected {cfg.rag_embedding_dims}, got {len(vec)}."
            )

    # Replace prior JD PDF chunks for this application (preserving email chunks).
    db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.application_id == application_id,
            DocumentChunk.source_type == "jd_pdf",
        )
    )

    for idx, (chunk_text, vector) in enumerate(zip(chunks, vectors), start=1):
        db.add(
            DocumentChunk(
                application_id=application_id,
                source_type="jd_pdf",
                filename=safe_name,
                chunk_index=idx,
                content=chunk_text,
                embedding=vector,
            )
        )

    app.jd_filename = safe_name
    app.last_updated = _utcnow()
    db.commit()

    logger.info(
        "Ingested JD PDF application_id=%d filename=%s pages=%d chunks=%d",
        application_id,
        safe_name,
        page_count,
        len(chunks),
    )

    return JDUploadResponse(
        application_id=app.id,
        company=app.company,
        role=app.role,
        filename=safe_name,
        page_count=page_count,
        chunk_count=len(chunks),
        embedding_dimensions=cfg.rag_embedding_dims,
        preview=chunks[0][:240],
    )


def search_job_docs_vector(
    db: Session,
    query: str,
    *,
    company: str | None = None,
    application_id: int | None = None,
    source_type: Literal["jd_pdf", "email"] | None = None,
    top_k: int = 5,
    min_similarity: float | None = None,
    embedder: EmbeddingProvider | None = None,
    settings: Settings | None = None,
) -> list[RetrievedChunk]:
    """Perform cosine similarity search over document_chunks (pgvector on Postgres, exact cosine on SQLite)."""
    cfg = settings or get_settings()
    if not query or not query.strip():
        return []

    threshold = cfg.rag_similarity_threshold if min_similarity is None else min_similarity
    clamped_k = max(1, min(top_k, 20))

    active_embedder = embedder or GeminiEmbedder(settings=cfg)
    query_vec = active_embedder.embed_query(query.strip())

    dialect_name = db.get_bind().dialect.name

    if dialect_name == "postgresql":
        distance_expr = DocumentChunk.embedding.cosine_distance(query_vec)
        stmt = (
            select(DocumentChunk, Application, distance_expr.label("distance"))
            .outerjoin(Application, DocumentChunk.application_id == Application.id)
            .where(DocumentChunk.embedding.is_not(None))
        )
        if application_id is not None:
            stmt = stmt.where(DocumentChunk.application_id == application_id)
        if company and company.strip():
            stmt = stmt.where(Application.company.ilike(f"%{company.strip()}%"))
        if source_type is not None:
            stmt = stmt.where(DocumentChunk.source_type == source_type)

        stmt = stmt.order_by(distance_expr.asc()).limit(clamped_k)
        rows = db.execute(stmt).all()

        results: list[RetrievedChunk] = []
        for chunk, app, distance in rows:
            similarity = max(-1.0, min(1.0, 1.0 - float(distance)))
            if similarity < threshold:
                continue
            results.append(
                RetrievedChunk(
                    chunk_id=chunk.id,
                    application_id=chunk.application_id,
                    company=app.company if app else None,
                    role=app.role if app else None,
                    source_type=chunk.source_type,  # type: ignore[arg-type]
                    filename=chunk.filename,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    similarity=round(similarity, 4),
                    citation=_format_citation(chunk.source_type, chunk.chunk_index, chunk.filename),
                )
            )
        return results

    # SQLite fallback for unit tests: exact cosine similarity in Python.
    stmt = (
        select(DocumentChunk, Application)
        .outerjoin(Application, DocumentChunk.application_id == Application.id)
        .where(DocumentChunk.embedding.is_not(None))
    )
    if application_id is not None:
        stmt = stmt.where(DocumentChunk.application_id == application_id)
    if company and company.strip():
        stmt = stmt.where(Application.company.ilike(f"%{company.strip()}%"))
    if source_type is not None:
        stmt = stmt.where(DocumentChunk.source_type == source_type)

    scored: list[tuple[float, DocumentChunk, Application | None]] = []
    for chunk, app in db.execute(stmt).all():
        if not chunk.embedding:
            continue
        sim = _cosine_similarity(query_vec, list(chunk.embedding))
        if sim >= threshold:
            scored.append((sim, chunk, app))

    scored.sort(key=lambda item: item[0], reverse=True)

    return [
        RetrievedChunk(
            chunk_id=chunk.id,
            application_id=chunk.application_id,
            company=app.company if app else None,
            role=app.role if app else None,
            source_type=chunk.source_type,  # type: ignore[arg-type]
            filename=chunk.filename,
            chunk_index=chunk.chunk_index,
            content=chunk.content,
            similarity=round(sim, 4),
            citation=_format_citation(chunk.source_type, chunk.chunk_index, chunk.filename),
        )
        for sim, chunk, app in scored[:clamped_k]
    ]
