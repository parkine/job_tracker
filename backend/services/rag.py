"""PDF extraction, recursive chunking, Gemini embeddings, and pgvector similarity search."""

from __future__ import annotations

import io
import logging
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Protocol

from google import genai
from google.genai import types
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.models.db_models import Application, DocumentChunk
from backend.models.schemas import (
    AutoJDUploadResponse,
    DocumentAssignResponse,
    JDDocumentChunkResponse,
    JDDocumentResponse,
    JDLocationExtraction,
    JDMatchResult,
    JDUploadResponse,
    RetrievedChunk,
    UnassignedDocumentResponse,
)
from backend.services.extraction import load_prompt

logger = logging.getLogger(__name__)

_CHARS_PER_TOKEN = 4
_SEPARATORS = ("\n\n", "\n", ". ", " ", "")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_LOCATION_LINE_RE = re.compile(
    r"(?:^|\n)\s*(?:primary\s+location|work(?:place)?\s+location|office\s+location|job\s+location|locations?)\s*[:\-]\s*([^\n;|]{2,120})",
    re.IGNORECASE,
)
_JOB_ID_LINE_RE = re.compile(
    r"\b(?:job\s*(?:requisition\s*)?(?:id|number|no\.?|code|#)|requisition\s*(?:id|number|no\.?|#)?|req\.?\s*(?:id|number|no\.?|#)|req\s*[:\-]|posting\s*(?:id|number|#)|position\s*(?:id|number|#)|reference\s*(?:id|number|code|#))\s*[:#\-]?\s*([A-Za-z0-9][A-Za-z0-9._\-]{1,40})",
    re.IGNORECASE,
)
_FILENAME_JOB_ID_RE = re.compile(
    r"(?<![A-Za-z0-9])((?:REQ|JR|R|JOB|POS)[-_]?\d{3,12})(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_COMP_ANCHOR_RE = re.compile(
    r"(?:\$\s*\d[\d,]*(?:\.\d+)?(?:\s*[kK])?|"
    r"\b(?:salary|compensation|base\s+pay|pay\s+range|pay\s+rate|"
    r"hourly\s+(?:rate|pay|wage)|per\s+hour|/hr|annually|annual\s+base)\b)",
    re.IGNORECASE,
)
_COMP_VALUE_RE = re.compile(
    r"(?:\$\s*\d|\b\d{2,3}\s*[kK]\b|\b\d{2,3},\d{3}\b|\b\d{2,3}(?:\.\d{1,2})?\s*(?:/\s*hr|per\s+hour|hourly))",
    re.IGNORECASE,
)
_EXPLICIT_SALARY_RE = re.compile(
    r"\b(?:base\s+salary(?:\s+range)?|salary\s+range|base\s+pay(?:\s+range)?|"
    r"pay\s+range|pay\s+rate|compensation\s+range|hourly\s+(?:rate|pay|wage)(?:\s+range)?)"
    r"\s*(?:is|of|:|-)?\s*\$\s*([\d,]+(?:\.\d+)?)\s*(k)?"
    r"(?:\s*(?:-|–|—|to)\s*\$?\s*([\d,]+(?:\.\d+)?)\s*(k)?)?",
    re.IGNORECASE,
)


@dataclass(slots=True)
class JDMetadata:
    """Extracted metadata from a JD PDF (Page 1 + full-document compensation snippets)."""

    location: str | None = None
    job_id: str | None = None
    salary_min: int | None = None
    salary_max: int | None = None


def _parse_dollar_int(raw_num: str, has_k: bool) -> int | None:
    try:
        value = float(raw_num.replace(",", ""))
    except ValueError:
        return None
    if has_k:
        value *= 1000.0
    rounded = int(round(value))
    if rounded < 10 or rounded > 2_000_000:
        return None
    return rounded


def extract_compensation_snippets(full_text: str, max_total_chars: int = 1200) -> str:
    """Scan all pages/chunks for pay/salary anchors and return merged compact context windows."""
    if not full_text:
        return ""

    windows: list[tuple[int, int]] = []
    text_len = len(full_text)
    for match in _COMP_ANCHOR_RE.finditer(full_text):
        start = max(0, match.start() - 140)
        end = min(text_len, match.end() + 220)
        snippet = full_text[start:end]
        # Skip boilerplate like "Page 1: competitive compensation and benefits" with no actual pay figure.
        if not _COMP_VALUE_RE.search(snippet):
            continue
        if windows and start <= windows[-1][1] + 20:
            windows[-1] = (windows[-1][0], max(windows[-1][1], end))
        else:
            windows.append((start, end))

    if not windows:
        return ""

    parts: list[str] = []
    total = 0
    for start, end in windows:
        chunk = " ".join(full_text[start:end].split())
        if not chunk:
            continue
        if total + len(chunk) > max_total_chars:
            remaining = max_total_chars - total
            if remaining >= 80:
                parts.append(chunk[:remaining].rstrip())
            break
        parts.append(chunk)
        total += len(chunk) + 5

    return "\n---\n".join(parts)


def extract_salary_heuristic(text: str) -> tuple[int | None, int | None]:
    """Conservative deterministic extraction for explicit salary/pay-range labels (keeps raw values as-is)."""
    if not text:
        return None, None
    match = _EXPLICIT_SALARY_RE.search(text)
    if not match:
        return None, None
    first = _parse_dollar_int(match.group(1), bool(match.group(2)))
    if first is None:
        return None, None
    if match.group(3):
        second = _parse_dollar_int(match.group(3), bool(match.group(4)))
        if second is not None:
            return min(first, second), max(first, second)
    return first, first


_STREET_PREFIX_RE = re.compile(r"^\d{1,6}\s+[^,]+,\s*")
_SUITE_PREFIX_RE = re.compile(r"^(?:Suite|Ste\.?|Apt\.?|Unit|Floor|Fl\.?|Bldg\.?)\s+[A-Za-z0-9#-]+,\s*", re.IGNORECASE)
_STATE_ZIP_RE = re.compile(r"\b([A-Z]{2})\s+\d{5}(?:-\d{4})?\b")
_COUNTRY_SUFFIX_RE = re.compile(r",\s*(?:United\s+States(?:\s+of\s+America)?|U\.?S\.?A\.?)\b", re.IGNORECASE)


def normalize_location_text(raw: str) -> str:
    """Trim leading street addresses, ZIP codes, and ', United States' boilerplate to concise 'City, ST'."""
    cleaned = " ".join(raw.strip().strip(".,").split())
    if not cleaned:
        return ""
    cleaned = _STREET_PREFIX_RE.sub("", cleaned)
    cleaned = _SUITE_PREFIX_RE.sub("", cleaned)
    cleaned = _STATE_ZIP_RE.sub(r"\1", cleaned)
    cleaned = _COUNTRY_SUFFIX_RE.sub("", cleaned)
    cleaned = " ".join(cleaned.strip().strip(".,").split())
    return cleaned[:255]


def extract_location_heuristic(text: str) -> str | None:
    """Fast deterministic extraction for explicit 'Location: ...' header lines on JD Page 1."""
    if not text:
        return None
    match = _LOCATION_LINE_RE.search(text[:3500])
    if not match:
        return None
    cleaned = normalize_location_text(match.group(1))
    return cleaned or None


def extract_job_id_heuristic(text: str, filename: str | None = None) -> str | None:
    """Fast deterministic extraction for explicit Job/Requisition ID labels in JD text or filename."""
    if text:
        for match in _JOB_ID_LINE_RE.finditer(text[:3500]):
            candidate = match.group(1).strip().strip(".,;:)]}")
            if len(candidate) < 3 or not any(ch.isdigit() for ch in candidate):
                continue
            if candidate.isdigit() and len(candidate) == 4 and 1990 <= int(candidate) <= 2035:
                continue
            return candidate[:100]

    if filename:
        fname_match = _FILENAME_JOB_ID_RE.search(filename)
        if fname_match:
            return fname_match.group(1).strip()[:100]

    return None


def extract_jd_metadata(
    page1_text: str,
    *,
    full_text: str | None = None,
    filename: str | None = None,
    settings: Settings | None = None,
    use_llm_fallback: bool = True,
    client: genai.Client | None = None,
) -> JDMetadata:
    """Extract location, job_id, and salary from Page 1 + full-document compensation snippets."""
    search_text = full_text or page1_text
    location = extract_location_heuristic(page1_text)
    job_id = extract_job_id_heuristic(page1_text, filename=filename)
    comp_snippets = extract_compensation_snippets(search_text)
    salary_min, salary_max = extract_salary_heuristic(comp_snippets or search_text)

    needs_salary_llm = salary_min is None and bool(comp_snippets)
    if location and job_id and not needs_salary_llm:
        return JDMetadata(
            location=location,
            job_id=job_id,
            salary_min=salary_min,
            salary_max=salary_max,
        )

    cfg = settings or get_settings()
    if not use_llm_fallback or (client is None and not cfg.gemini_api_key):
        return JDMetadata(
            location=location,
            job_id=job_id,
            salary_min=salary_min,
            salary_max=salary_max,
        )

    try:
        system_prompt = load_prompt(cfg.jd_location_prompt_version, cfg.prompts_dir)
        active_client = client or genai.Client(api_key=cfg.gemini_api_key)
        prompt_sections = [
            f"FILENAME: {filename or 'job_description.pdf'}",
            f"JOB DESCRIPTION PAGE 1 EXCERPT:\n{page1_text[:3500]}",
        ]
        if comp_snippets:
            prompt_sections.append(f"COMPENSATION SNIPPETS FROM FULL JD:\n{comp_snippets}")
        prompt_body = "\n\n".join(prompt_sections)

        response = active_client.models.generate_content(
            model=cfg.gemini_primary_model,
            contents=prompt_body,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=JDLocationExtraction,
            ),
        )
        parsed = getattr(response, "parsed", None)
        extracted: JDLocationExtraction | None = None
        if isinstance(parsed, JDLocationExtraction):
            extracted = parsed
        else:
            raw_json = getattr(response, "text", None)
            if raw_json:
                extracted = JDLocationExtraction.model_validate_json(raw_json)
        if extracted is not None:
            if not location and extracted.location:
                location = extracted.location
            if not job_id and extracted.job_id:
                job_id = extracted.job_id
            if salary_min is None and extracted.salary_min is not None:
                salary_min = extracted.salary_min
                salary_max = (
                    extracted.salary_max
                    if extracted.salary_max is not None
                    else extracted.salary_min
                )
    except Exception as exc:
        logger.warning("JD metadata LLM extraction skipped due to %s: %s", type(exc).__name__, exc)

    return JDMetadata(
        location=location,
        job_id=job_id,
        salary_min=salary_min,
        salary_max=salary_max,
    )


def extract_location_from_jd(
    page1_text: str,
    settings: Settings | None = None,
    use_llm_fallback: bool = True,
) -> str | None:
    """Extract workplace location from JD Page 1 via fast header regex, with optional Gemini fallback."""
    return extract_jd_metadata(
        page1_text,
        settings=settings,
        use_llm_fallback=use_llm_fallback,
    ).location


class EmbeddingProvider(Protocol):
    """Protocol for embedding backends (Gemini live API or deterministic test double)."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class JDMatcherProvider(Protocol):
    """Protocol for matching a JD PDF's page 1 text against tracked applications."""

    def match(
        self,
        filename: str,
        page1_text: str,
        candidates: list[Application],
    ) -> JDMatchResult: ...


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


def extract_pdf_pages(pdf_bytes: bytes) -> tuple[list[str], int]:
    """Extract cleaned per-page text and total page count from a PDF byte stream."""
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

    if not page_texts:
        raise ValueError(
            "No extractable text found in PDF (it may be a scanned image without OCR)."
        )

    return page_texts, page_count


def extract_pdf_text(pdf_bytes: bytes) -> tuple[str, int]:
    """Extract cleaned plain text and page count from a PDF byte stream using pypdf."""
    page_texts, page_count = extract_pdf_pages(pdf_bytes)
    return "\n\n".join(page_texts).strip(), page_count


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


class GeminiJDMatcher:
    """Matches a JD PDF's page 1 excerpt against tracked applications via Gemini structured output."""

    def __init__(
        self,
        settings: Settings | None = None,
        model_name: str | None = None,
        prompt_version: str | None = None,
        client: genai.Client | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.model_name = model_name or self.settings.gemini_primary_model
        self.prompt_version = prompt_version or self.settings.jd_match_prompt_version
        self.system_prompt = load_prompt(self.prompt_version, self.settings.prompts_dir)
        self._client = client

    def _get_client(self) -> genai.Client:
        if self._client is None:
            if not self.settings.gemini_api_key:
                raise RuntimeError(
                    "GEMINI_API_KEY is not set. Add it to your .env file before running JD auto-matching."
                )
            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    def match(
        self,
        filename: str,
        page1_text: str,
        candidates: list[Application],
    ) -> JDMatchResult:
        if not candidates:
            return JDMatchResult(
                matched_application_id=None,
                confidence_score=0.0,
                reasoning="No tracked applications exist yet; saved as unassigned.",
            )

        candidate_lines = [
            f"- id={app.id} | company={app.company} | role={app.role} | "
            f"job_id={app.job_id or 'None'} | status={app.status} | "
            f"has_jd={'yes' if app.jd_filename else 'no'}"
            for app in candidates
        ]
        user_message = (
            f"FILENAME: {filename}\n\n"
            f"CANDIDATE APPLICATIONS:\n" + "\n".join(candidate_lines) + "\n\n"
            f"PDF PAGE 1 EXCERPT:\n{page1_text[:3000]}"
        )

        client = self._get_client()
        response = client.models.generate_content(
            model=self.model_name,
            contents=user_message,
            config=types.GenerateContentConfig(
                system_instruction=self.system_prompt,
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=JDMatchResult,
            ),
        )
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, JDMatchResult):
            return parsed
        raw_json = getattr(response, "text", None)
        if not raw_json:
            raise ValueError("Gemini returned an empty response for JDMatchResult.")
        return JDMatchResult.model_validate_json(raw_json)


def _find_exact_job_id_match(
    candidates: list[Application],
    filename: str,
    page1_text: str,
) -> Application | None:
    """Return a unique application whose non-empty job_id appears verbatim in page 1 or filename."""
    haystack = f"{filename}\n{page1_text}"
    matches: list[Application] = []
    for app in candidates:
        job_id = (app.job_id or "").strip()
        if len(job_id) < 3:
            continue
        pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(job_id)}(?![A-Za-z0-9])", re.IGNORECASE)
        if pattern.search(haystack):
            matches.append(app)
    if len(matches) == 1:
        return matches[0]
    return None


def ingest_jd_pdf_auto(
    db: Session,
    filename: str,
    pdf_bytes: bytes,
    embedder: EmbeddingProvider | None = None,
    matcher: JDMatcherProvider | None = None,
    settings: Settings | None = None,
) -> AutoJDUploadResponse:
    """Global PDF upload: exact job_id match first, LLM fallback (>= 0.85 auto-links, else unassigned)."""
    cfg = settings or get_settings()
    if len(pdf_bytes) > cfg.rag_max_pdf_bytes:
        raise ValueError(
            f"PDF exceeds maximum allowed size of {cfg.rag_max_pdf_bytes // (1024 * 1024)} MB."
        )

    safe_name = sanitize_filename(filename)
    page_texts, page_count = extract_pdf_pages(pdf_bytes)
    page1_text = page_texts[0]
    full_text = "\n\n".join(page_texts).strip()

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

    # Include all applications (open & without JD prioritized first, keeping Rejected/Declined matchable).
    all_apps = list(
        db.scalars(
            select(Application).order_by(Application.last_updated.desc(), Application.id.desc())
        ).all()
    )
    candidates = sorted(
        all_apps,
        key=lambda a: (
            1 if a.status in ("Rejected", "Declined") else 0,
            1 if a.jd_filename else 0,
        ),
    )
    candidate_by_id = {app.id: app for app in candidates}

    matched_app: Application | None = None
    match_method: Literal["exact_job_id", "llm_match", "none"] = "none"
    confidence_score = 0.0
    reasoning = "No tracked applications exist yet; saved as unassigned for manual linking."
    extracted_location: str | None = None
    extracted_job_id: str | None = None

    if candidates:
        exact_match = _find_exact_job_id_match(candidates, safe_name, full_text)
        if exact_match is not None:
            matched_app = exact_match
            match_method = "exact_job_id"
            confidence_score = 1.0
            extracted_job_id = exact_match.job_id
            reasoning = (
                f"Exact job_id match '{exact_match.job_id}' found on Page 1 "
                f"for {exact_match.company} - {exact_match.role}."
            )
        else:
            active_matcher = matcher or GeminiJDMatcher(settings=cfg)
            llm_result = active_matcher.match(safe_name, page1_text, candidates)
            match_method = "llm_match"
            confidence_score = llm_result.confidence_score
            reasoning = llm_result.reasoning
            extracted_location = llm_result.location
            extracted_job_id = llm_result.job_id
            if (
                llm_result.matched_application_id is not None
                and llm_result.matched_application_id in candidate_by_id
                and llm_result.confidence_score >= cfg.jd_match_confidence_threshold
            ):
                matched_app = candidate_by_id[llm_result.matched_application_id]

    extracted_salary_min: int | None = None
    extracted_salary_max: int | None = None
    fallback_meta = extract_jd_metadata(
        page1_text,
        full_text=full_text,
        filename=safe_name,
        settings=cfg,
        use_llm_fallback=isinstance(active_embedder, GeminiEmbedder),
    )
    if not extracted_location:
        extracted_location = fallback_meta.location
    if not extracted_job_id:
        extracted_job_id = fallback_meta.job_id
    extracted_salary_min = fallback_meta.salary_min
    extracted_salary_max = fallback_meta.salary_max

    if matched_app is not None:
        # Auto-linked: replace prior jd_pdf chunks for this application.
        db.execute(
            delete(DocumentChunk).where(
                DocumentChunk.application_id == matched_app.id,
                DocumentChunk.source_type == "jd_pdf",
            )
        )
        for idx, (chunk_text, vector) in enumerate(zip(chunks, vectors), start=1):
            db.add(
                DocumentChunk(
                    application_id=matched_app.id,
                    source_type="jd_pdf",
                    filename=safe_name,
                    chunk_index=idx,
                    content=chunk_text,
                    embedding=vector,
                )
            )
        matched_app.jd_filename = safe_name
        if extracted_location and not matched_app.location:
            matched_app.location = extracted_location
        if extracted_job_id and not matched_app.job_id:
            matched_app.job_id = extracted_job_id
        if extracted_salary_min is not None and (
            matched_app.salary_min is None or matched_app.salary_source != "Company"
        ):
            matched_app.salary_min = extracted_salary_min
            matched_app.salary_max = (
                extracted_salary_max
                if extracted_salary_max is not None
                else extracted_salary_min
            )
            matched_app.salary_source = "Company"
        matched_app.last_updated = _utcnow()
        db.commit()

        logger.info(
            "Auto-linked JD PDF filename=%s application_id=%d method=%s confidence=%.2f location=%r job_id=%r salary=%r-%r",
            safe_name,
            matched_app.id,
            match_method,
            confidence_score,
            extracted_location,
            extracted_job_id,
            extracted_salary_min,
            extracted_salary_max,
        )
        return AutoJDUploadResponse(
            status="auto_linked",
            match_method=match_method,
            matched_application_id=matched_app.id,
            company=matched_app.company,
            role=matched_app.role,
            filename=safe_name,
            page_count=page_count,
            chunk_count=len(chunks),
            embedding_dimensions=cfg.rag_embedding_dims,
            confidence_score=confidence_score,
            reasoning=reasoning,
            extracted_location=extracted_location,
            extracted_job_id=extracted_job_id,
            extracted_salary_min=extracted_salary_min,
            extracted_salary_max=extracted_salary_max,
            preview=chunks[0][:240],
        )

    # Unassigned (< 0.85 confidence or no match): replace prior unassigned chunks for same filename.
    db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.application_id.is_(None),
            DocumentChunk.source_type == "jd_pdf",
            DocumentChunk.filename == safe_name,
        )
    )
    for idx, (chunk_text, vector) in enumerate(zip(chunks, vectors), start=1):
        db.add(
            DocumentChunk(
                application_id=None,
                source_type="jd_pdf",
                filename=safe_name,
                chunk_index=idx,
                content=chunk_text,
                embedding=vector,
            )
        )
    db.commit()

    logger.info(
        "Saved unassigned JD PDF filename=%s method=%s confidence=%.2f chunks=%d",
        safe_name,
        match_method,
        confidence_score,
        len(chunks),
    )
    return AutoJDUploadResponse(
        status="unassigned",
        match_method=match_method,
        matched_application_id=None,
        company=None,
        role=None,
        filename=safe_name,
        page_count=page_count,
        chunk_count=len(chunks),
        embedding_dimensions=cfg.rag_embedding_dims,
        confidence_score=confidence_score,
        reasoning=reasoning,
        extracted_location=extracted_location,
        extracted_job_id=extracted_job_id,
        extracted_salary_min=extracted_salary_min,
        extracted_salary_max=extracted_salary_max,
        preview=chunks[0][:240],
    )


def stitch_overlapping_chunks(
    contents: list[str],
    max_overlap: int = 600,
    min_overlap: int = 20,
) -> str:
    """Reconstruct readable JD text from overlapping chunks without duplicating overlap."""
    if not contents:
        return ""
    stitched = contents[0].strip()
    for raw_next in contents[1:]:
        nxt = raw_next.strip()
        if not nxt:
            continue
        tail = stitched[-max_overlap:]
        head = nxt[:max_overlap]
        overlap_len = 0
        max_k = min(len(tail), len(head))
        for k in range(max_k, min_overlap - 1, -1):
            if tail.endswith(head[:k]):
                overlap_len = k
                break
        if overlap_len > 0:
            stitched = stitched + nxt[overlap_len:]
        else:
            stitched = stitched + "\n\n" + nxt
    return stitched


def list_jd_documents(
    db: Session,
    *,
    search: str | None = None,
) -> list[JDDocumentResponse]:
    """Return all stored JD PDF documents (linked and unassigned) with reconstructed full text."""
    rows = db.execute(
        select(DocumentChunk, Application)
        .outerjoin(Application, DocumentChunk.application_id == Application.id)
        .where(DocumentChunk.source_type == "jd_pdf")
        .order_by(
            DocumentChunk.application_id.asc(),
            DocumentChunk.filename.asc(),
            DocumentChunk.chunk_index.asc(),
        )
    ).all()

    grouped: dict[tuple[int | None, str], tuple[Application | None, list[DocumentChunk]]] = {}
    for chunk, app in rows:
        fname = chunk.filename or (app.jd_filename if app else None) or "job_description.pdf"
        key = (chunk.application_id, fname)
        if key not in grouped:
            grouped[key] = (app, [])
        grouped[key][1].append(chunk)

    q = (search or "").strip().lower()
    results: list[tuple[tuple[int, float, str], JDDocumentResponse]] = []
    epoch = datetime(1970, 1, 1)

    for (app_id, fname), (app, chunks) in grouped.items():
        ordered = sorted(chunks, key=lambda c: c.chunk_index)
        full_text = stitch_overlapping_chunks([c.content for c in ordered])
        doc = JDDocumentResponse(
            filename=fname,
            application_id=app_id,
            company=app.company if app else None,
            role=app.role if app else None,
            job_id=app.job_id if app else None,
            status=app.status if app else None,  # type: ignore[arg-type]
            location=app.location if app else None,
            salary_min=app.salary_min if app else None,
            salary_max=app.salary_max if app else None,
            salary_source=app.salary_source if app else None,  # type: ignore[arg-type]
            chunk_count=len(ordered),
            preview=ordered[0].content[:240],
            full_text=full_text,
            chunks=[
                JDDocumentChunkResponse(chunk_index=c.chunk_index, content=c.content)
                for c in ordered
            ],
        )

        if q:
            haystack = " ".join(
                filter(
                    None,
                    [
                        doc.filename,
                        doc.company,
                        doc.role,
                        doc.job_id,
                        doc.location,
                        doc.full_text,
                    ],
                )
            ).lower()
            if q not in haystack:
                continue

        # Sort linked applications newest-updated first, then unassigned JDs by filename.
        sort_key = (
            0 if app is not None else 1,
            -(app.last_updated - epoch).total_seconds() if (app and app.last_updated) else 0.0,
            fname.lower(),
        )
        results.append((sort_key, doc))

    results.sort(key=lambda item: item[0])
    return [doc for _, doc in results]


def list_unassigned_documents(db: Session) -> list[UnassignedDocumentResponse]:
    """Return all unassigned JD PDFs (application_id IS NULL) awaiting manual linking."""
    rows = db.scalars(
        select(DocumentChunk)
        .where(
            DocumentChunk.application_id.is_(None),
            DocumentChunk.source_type == "jd_pdf",
            DocumentChunk.filename.is_not(None),
        )
        .order_by(DocumentChunk.filename.asc(), DocumentChunk.chunk_index.asc())
    ).all()

    grouped: dict[str, list[DocumentChunk]] = {}
    for row in rows:
        fname = row.filename or "unknown.pdf"
        grouped.setdefault(fname, []).append(row)

    return [
        UnassignedDocumentResponse(
            filename=fname,
            chunk_count=len(chunks),
            preview=chunks[0].content[:240],
        )
        for fname, chunks in grouped.items()
    ]


def assign_document_to_application(
    db: Session,
    filename: str,
    application_id: int,
    *,
    settings: Settings | None = None,
    use_llm_fallback: bool = True,
) -> DocumentAssignResponse:
    """Manually link an unassigned PDF's chunks to a target application and backfill JD metadata."""
    safe_name = sanitize_filename(filename)
    app = db.get(Application, application_id)
    if app is None:
        raise LookupError(f"Application {application_id} not found.")

    unassigned_chunks = db.scalars(
        select(DocumentChunk)
        .where(
            DocumentChunk.application_id.is_(None),
            DocumentChunk.source_type == "jd_pdf",
            DocumentChunk.filename == safe_name,
        )
        .order_by(DocumentChunk.chunk_index.asc())
    ).all()
    if not unassigned_chunks:
        raise LookupError(f"No unassigned PDF chunks found for filename '{safe_name}'.")

    # Replace any previous jd_pdf chunks on the target application (preserving email chunks).
    db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.application_id == application_id,
            DocumentChunk.source_type == "jd_pdf",
        )
    )
    db.execute(
        update(DocumentChunk)
        .where(
            DocumentChunk.application_id.is_(None),
            DocumentChunk.source_type == "jd_pdf",
            DocumentChunk.filename == safe_name,
        )
        .values(application_id=application_id)
    )
    app.jd_filename = safe_name

    extracted_location: str | None = None
    extracted_job_id: str | None = None
    extracted_salary_min: int | None = None
    extracted_salary_max: int | None = None
    needs_salary = app.salary_min is None or app.salary_source != "Company"
    if (not app.location or not app.job_id or needs_salary) and unassigned_chunks:
        # Top chunks cover Page 1 for location/job_id; full_text covers last-page pay ranges.
        excerpt = "\n\n".join(c.content for c in unassigned_chunks[:3])[:3500]
        full_doc_text = "\n\n".join(c.content for c in unassigned_chunks)
        meta = extract_jd_metadata(
            excerpt,
            full_text=full_doc_text,
            filename=safe_name,
            settings=settings,
            use_llm_fallback=use_llm_fallback,
        )
        extracted_location = meta.location
        extracted_job_id = meta.job_id
        extracted_salary_min = meta.salary_min
        extracted_salary_max = meta.salary_max
        if not app.location and extracted_location:
            app.location = extracted_location
        if not app.job_id and extracted_job_id:
            app.job_id = extracted_job_id
        if needs_salary and extracted_salary_min is not None:
            app.salary_min = extracted_salary_min
            app.salary_max = (
                extracted_salary_max
                if extracted_salary_max is not None
                else extracted_salary_min
            )
            app.salary_source = "Company"

    app.last_updated = _utcnow()
    db.commit()

    logger.info(
        "Manually assigned JD PDF filename=%s to application_id=%d (%d chunks, location=%r, job_id=%r, salary=%r-%r)",
        safe_name,
        application_id,
        len(unassigned_chunks),
        extracted_location,
        extracted_job_id,
        extracted_salary_min,
        extracted_salary_max,
    )
    return DocumentAssignResponse(
        filename=safe_name,
        application_id=app.id,
        company=app.company,
        role=app.role,
        chunks_linked=len(unassigned_chunks),
        extracted_location=extracted_location,
        extracted_job_id=extracted_job_id,
        extracted_salary_min=extracted_salary_min,
        extracted_salary_max=extracted_salary_max,
    )


def delete_application_jd(db: Session, application_id: int) -> int:
    """Remove all indexed JD PDF chunks for an application (preserving email chunks) and clear jd_filename."""
    app = db.get(Application, application_id)
    if app is None:
        raise LookupError(f"Application {application_id} not found.")

    chunks = db.scalars(
        select(DocumentChunk).where(
            DocumentChunk.application_id == application_id,
            DocumentChunk.source_type == "jd_pdf",
        )
    ).all()
    if not chunks and not app.jd_filename:
        raise LookupError(f"Application {application_id} has no uploaded JD.")

    db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.application_id == application_id,
            DocumentChunk.source_type == "jd_pdf",
        )
    )
    app.jd_filename = None
    app.last_updated = _utcnow()
    db.commit()
    logger.info("Deleted JD PDF for application_id=%d (%d chunks)", application_id, len(chunks))
    return len(chunks)


def delete_unassigned_document(db: Session, filename: str) -> int:
    """Remove all unassigned (application_id IS NULL) JD PDF chunks for a given filename."""
    safe_name = sanitize_filename(filename)
    chunks = db.scalars(
        select(DocumentChunk).where(
            DocumentChunk.application_id.is_(None),
            DocumentChunk.source_type == "jd_pdf",
            DocumentChunk.filename == safe_name,
        )
    ).all()
    if not chunks:
        raise LookupError(f"No unassigned JD found for filename '{safe_name}'.")

    db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.application_id.is_(None),
            DocumentChunk.source_type == "jd_pdf",
            DocumentChunk.filename == safe_name,
        )
    )
    db.commit()
    logger.info("Deleted unassigned JD PDF filename=%s (%d chunks)", safe_name, len(chunks))
    return len(chunks)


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
    page_texts, page_count = extract_pdf_pages(pdf_bytes)
    page1_text = page_texts[0]
    full_text = "\n\n".join(page_texts).strip()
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

    meta = extract_jd_metadata(
        page1_text,
        full_text=full_text,
        filename=safe_name,
        settings=cfg,
        use_llm_fallback=isinstance(active_embedder, GeminiEmbedder),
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
    if meta.location and not app.location:
        app.location = meta.location
    if meta.job_id and not app.job_id:
        app.job_id = meta.job_id
    if meta.salary_min is not None and (app.salary_min is None or app.salary_source != "Company"):
        app.salary_min = meta.salary_min
        app.salary_max = meta.salary_max if meta.salary_max is not None else meta.salary_min
        app.salary_source = "Company"
    app.last_updated = _utcnow()
    db.commit()

    logger.info(
        "Ingested JD PDF application_id=%d filename=%s pages=%d chunks=%d location=%r job_id=%r salary=%r-%r",
        application_id,
        safe_name,
        page_count,
        len(chunks),
        meta.location,
        meta.job_id,
        meta.salary_min,
        meta.salary_max,
    )

    return JDUploadResponse(
        application_id=app.id,
        company=app.company,
        role=app.role,
        filename=safe_name,
        page_count=page_count,
        chunk_count=len(chunks),
        embedding_dimensions=cfg.rag_embedding_dims,
        extracted_location=meta.location,
        extracted_job_id=meta.job_id,
        extracted_salary_min=meta.salary_min,
        extracted_salary_max=meta.salary_max,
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
