"""Phase 2A tests for PDF extraction, recursive chunking, 768-dim embeddings, and vector search."""

from __future__ import annotations

import hashlib
import math
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.db.database import Base, get_db
from backend.main import app
from backend.models.db_models import Application, DocumentChunk
from backend.routers.documents import get_embedder
from backend.services.rag import (
    GeminiEmbedder,
    extract_pdf_text,
    recursive_chunk_text,
    search_job_docs_vector,
)


def _build_minimal_pdf(pages: list[str]) -> bytes:
    """Create a valid minimal PDF 1.4 byte buffer readable by pypdf without external dependencies."""
    objects: list[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    # Reserve 1 = Catalog, 2 = Pages, 3 = Font
    add_obj(b"<< /Type /Catalog /Pages 2 0 R >>")
    add_obj(b"")  # placeholder for /Pages
    add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    page_ids: list[int] = []
    for text in pages:
        escaped = (
            text.replace("\\", "\\\\")
            .replace("(", "\\(")
            .replace(")", "\\)")
        )
        lines = [line.strip() for line in escaped.splitlines() if line.strip()]
        commands = ["BT", "/F1 11 Tf", "50 750 Td", "14 TL"]
        for i, line in enumerate(lines):
            if i == 0:
                commands.append(f"({line}) Tj")
            else:
                commands.append(f"T* ({line}) Tj")
        commands.append("ET")
        stream = "\n".join(commands).encode("latin-1", errors="replace")

        content_id = add_obj(
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream"
        )
        page_id = add_obj(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")

    xref_offset = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))

    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


class DeterministicBagOfWordsEmbedder:
    """768-dim deterministic embedder using hashed token projections for repeatable cosine tests."""

    dims = 768

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dims
        tokens = [t.strip(".,:;!?()[]").lower() for t in text.split() if len(t) > 2]
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:2], "big") % self.dims
            vec[idx] += 1.0
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [v / norm for v in vec]
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed_one(text)


@pytest.fixture()
def rag_client_and_session(monkeypatch):
    monkeypatch.setattr("backend.main.init_db", lambda: None)
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(
        bind=engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        app_northstar = Application(
            company="Northstar AI",
            role="AI/ML Engineer",
            job_id="REQ-88421",
            status="Applied",
        )
        app_stripe = Application(
            company="Stripe",
            role="Senior ML Engineer",
            status="Interview",
        )
        db.add_all([app_northstar, app_stripe])
        db.commit()
        northstar_id = app_northstar.id
        stripe_id = app_stripe.id

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    embedder = DeterministicBagOfWordsEmbedder()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_embedder] = lambda: embedder

    with TestClient(app) as client:
        yield client, TestingSessionLocal, embedder, northstar_id, stripe_id

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_extract_pdf_text_parses_multipage_pdf():
    pdf_bytes = _build_minimal_pdf(
        [
            "Northstar AI - AI/ML Engineer\nRequirements: Python, FastAPI, PostgreSQL, pgvector.",
            "Responsibilities: Build GenAI RAG agents and automated LLM evaluation pipelines.",
        ]
    )
    text, page_count = extract_pdf_text(pdf_bytes)
    assert page_count == 2
    assert "FastAPI" in text
    assert "pgvector" in text
    assert "evaluation pipelines" in text


def test_extract_pdf_text_rejects_corrupt_or_empty_pdf():
    with pytest.raises(ValueError, match="empty"):
        extract_pdf_text(b"")
    with pytest.raises(ValueError, match="Could not parse PDF"):
        extract_pdf_text(b"not a valid pdf file")


def test_recursive_chunk_text_creates_overlapping_chunks():
    paragraph = (
        "Candidate must have strong experience building FastAPI microservices, "
        "PostgreSQL pgvector retrieval systems, and structured Pydantic GenAI workflows. "
    )
    long_text = "\n\n".join(f"Section {i}: " + (paragraph * 5) for i in range(6))

    chunks = recursive_chunk_text(long_text, chunk_tokens=200, overlap_tokens=40)
    assert len(chunks) >= 3
    for chunk in chunks:
        assert len(chunk) <= 200 * 4 + 20
    # Verify overlap carries trailing context into the next chunk.
    tail_words = chunks[0].split()[-5:]
    assert any(word in chunks[1] for word in tail_words)


def test_gemini_embedder_sets_task_type_and_validates_768_dims():
    calls: list[dict] = []

    class FakeModels:
        def embed_content(self, *, model, contents, config):
            calls.append({"model": model, "contents": contents, "config": config})
            return SimpleNamespace(
                embeddings=[SimpleNamespace(values=[0.01] * 768) for _ in contents]
            )

    embedder = GeminiEmbedder(client=SimpleNamespace(models=FakeModels()))  # type: ignore[arg-type]
    doc_vecs = embedder.embed_documents(["chunk one", "chunk two"])
    query_vec = embedder.embed_query("what skills are required?")

    assert len(doc_vecs) == 2
    assert len(doc_vecs[0]) == 768
    assert len(query_vec) == 768
    assert calls[0]["model"] == "gemini-embedding-001"
    assert calls[0]["config"].task_type == "RETRIEVAL_DOCUMENT"
    assert calls[0]["config"].output_dimensionality == 768
    assert calls[1]["config"].task_type == "RETRIEVAL_QUERY"


def test_upload_jd_writes_768_dim_vectors_and_replaces_prior_jd_chunks(rag_client_and_session):
    client, session_factory, embedder, northstar_id, _ = rag_client_and_session

    # Seed an email chunk to make sure JD re-upload never deletes email chunks.
    with session_factory() as db:
        db.add(
            DocumentChunk(
                application_id=northstar_id,
                source_type="email",
                filename="2026-12-15",
                chunk_index=1,
                content="Interview confirmation email scheduled for Friday.",
                embedding=embedder.embed_documents(["Interview confirmation email scheduled for Friday."])[0],
            )
        )
        db.commit()

    pdf_v1 = _build_minimal_pdf(
        [
            "Northstar AI Job Description v1.\nRequires Kubernetes, Rust, and distributed storage.",
        ]
    )
    resp1 = client.post(
        f"/api/applications/{northstar_id}/upload-jd",
        files={"file": ("../unsafe/northstar_v1.pdf", pdf_v1, "application/pdf")},
    )
    assert resp1.status_code == 201
    data1 = resp1.json()
    assert data1["application_id"] == northstar_id
    assert data1["filename"] == "northstar_v1.pdf"
    assert data1["page_count"] == 1
    assert data1["chunk_count"] >= 1
    assert data1["embedding_dimensions"] == 768

    # Re-upload v2: should replace v1 jd_pdf chunks while keeping the email chunk intact.
    pdf_v2 = _build_minimal_pdf(
        [
            "Northstar AI Job Description v2.\nLocation: Seattle, WA (Hybrid)\nRequires Python, FastAPI, pgvector, and Gemini API.",
            "Benefits include hybrid schedule, 401k match, and annual AI research budget.",
        ]
    )
    resp2 = client.post(
        f"/api/applications/{northstar_id}/upload-jd",
        files={"file": ("northstar_jd_v2.pdf", pdf_v2, "application/pdf")},
    )
    assert resp2.status_code == 201
    data2 = resp2.json()
    assert data2["filename"] == "northstar_jd_v2.pdf"
    assert data2["page_count"] == 2
    assert data2["extracted_location"] == "Seattle, WA (Hybrid)"

    with session_factory() as db:
        app_row = db.get(Application, northstar_id)
        assert app_row is not None
        assert app_row.jd_filename == "northstar_jd_v2.pdf"
        assert app_row.location == "Seattle, WA (Hybrid)"

        jd_chunks = db.scalars(
            select(DocumentChunk).where(
                DocumentChunk.application_id == northstar_id,
                DocumentChunk.source_type == "jd_pdf",
            )
        ).all()
        email_chunks = db.scalars(
            select(DocumentChunk).where(
                DocumentChunk.application_id == northstar_id,
                DocumentChunk.source_type == "email",
            )
        ).all()

        assert len(jd_chunks) == data2["chunk_count"]
        assert len(email_chunks) == 1
        assert all(len(c.embedding) == 768 for c in jd_chunks)
        assert all("Rust" not in c.content for c in jd_chunks)
        assert any("pgvector" in c.content for c in jd_chunks)


def test_upload_jd_validation_errors(rag_client_and_session):
    client, _, _, northstar_id, _ = rag_client_and_session

    # Non-PDF rejected
    bad_type = client.post(
        f"/api/applications/{northstar_id}/upload-jd",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
    )
    assert bad_type.status_code == 400

    # Corrupt PDF rejected
    corrupt_pdf = client.post(
        f"/api/applications/{northstar_id}/upload-jd",
        files={"file": ("broken.pdf", b"not-a-pdf", "application/pdf")},
    )
    assert corrupt_pdf.status_code == 400

    # Nonexistent application -> 404
    valid_pdf = _build_minimal_pdf(["Some valid JD text."])
    missing_app = client.post(
        "/api/applications/99999/upload-jd",
        files={"file": ("jd.pdf", valid_pdf, "application/pdf")},
    )
    assert missing_app.status_code == 404


def test_search_job_docs_vector_filters_and_cites(rag_client_and_session):
    client, session_factory, embedder, northstar_id, stripe_id = rag_client_and_session

    northstar_pdf = _build_minimal_pdf(
        [
            "Northstar AI requires Python, FastAPI, PostgreSQL pgvector, and LLM evaluation harnesses.",
        ]
    )
    stripe_pdf = _build_minimal_pdf(
        [
            "Stripe requires Ruby, Go, fraud detection models, and payment ledger reliability.",
        ]
    )
    assert client.post(
        f"/api/applications/{northstar_id}/upload-jd",
        files={"file": ("northstar.pdf", northstar_pdf, "application/pdf")},
    ).status_code == 201
    assert client.post(
        f"/api/applications/{stripe_id}/upload-jd",
        files={"file": ("stripe.pdf", stripe_pdf, "application/pdf")},
    ).status_code == 201

    with session_factory() as db:
        # Unfiltered semantic search should rank Northstar first for pgvector/FastAPI query.
        hits = search_job_docs_vector(
            db,
            "Does this role require FastAPI and pgvector?",
            embedder=embedder,
            min_similarity=0.1,
        )
        assert len(hits) >= 1
        assert hits[0].company == "Northstar AI"
        assert hits[0].citation == "[JD Chunk #1]"
        assert "pgvector" in hits[0].content

        # Company filter scopes strictly to Stripe.
        stripe_hits = search_job_docs_vector(
            db,
            "fraud detection payment ledger",
            company="Stripe",
            embedder=embedder,
            min_similarity=0.1,
        )
        assert len(stripe_hits) == 1
        assert stripe_hits[0].company == "Stripe"
        assert stripe_hits[0].application_id == stripe_id

        # Completely unrelated query returns empty list above threshold.
        no_hits = search_job_docs_vector(
            db,
            "quantum astrophysics telescope calibration",
            embedder=embedder,
            min_similarity=0.25,
        )
        assert no_hits == []


def test_stitch_overlapping_chunks_deduplicates_boundary():
    from backend.services.rag import stitch_overlapping_chunks

    c1 = "Intro paragraph about the ML Engineer role. Required skills include Python, FastAPI, and pgvector."
    c2 = "Required skills include Python, FastAPI, and pgvector. Responsibilities include building RAG pipelines."
    stitched = stitch_overlapping_chunks([c1, c2])
    assert stitched.count("Required skills include Python, FastAPI, and pgvector.") == 1
    assert "Intro paragraph about the ML Engineer role." in stitched
    assert "Responsibilities include building RAG pipelines." in stitched


def test_list_jd_documents_returns_linked_and_unassigned_with_search(rag_client_and_session):
    client, session_factory, embedder, northstar_id, _ = rag_client_and_session

    ns_pdf = _build_minimal_pdf(
        [
            "Northstar AI — AI/ML Engineer\nLocation: Seattle, WA (Hybrid)\n"
            "Pay Range: $135,000 - $160,000\nRequirements: FastAPI, pgvector, PyTorch.",
        ]
    )
    assert (
        client.post(
            f"/api/applications/{northstar_id}/upload-jd",
            files={"file": ("northstar_ai.pdf", ns_pdf, "application/pdf")},
        ).status_code
        == 201
    )

    # Seed an unassigned JD chunk directly to confirm both linked and unassigned appear.
    with session_factory() as db:
        db.add(
            DocumentChunk(
                application_id=None,
                source_type="jd_pdf",
                filename="orphan_jd.pdf",
                chunk_index=1,
                content="Robotics Perception Intern working with ROS2 and CUDA kernels.",
                embedding=embedder.embed_documents(["Robotics Perception Intern ROS2 CUDA"])[0],
            )
        )
        db.commit()

    resp = client.get("/api/documents")
    assert resp.status_code == 200
    docs = resp.json()
    assert len(docs) == 2
    assert docs[0]["application_id"] == northstar_id
    assert docs[0]["company"] == "Northstar AI"
    assert docs[0]["location"] == "Seattle, WA (Hybrid)"
    assert docs[0]["salary_min"] == 135000
    assert "PyTorch" in docs[0]["full_text"]
    assert len(docs[0]["chunks"]) == docs[0]["chunk_count"]

    assert docs[1]["application_id"] is None
    assert docs[1]["filename"] == "orphan_jd.pdf"
    assert "ROS2" in docs[1]["full_text"]

    # Search matches inside JD full text (skills/keywords) as well as company/role.
    cuda_hits = client.get("/api/documents", params={"search": "CUDA"}).json()
    assert [d["filename"] for d in cuda_hits] == ["orphan_jd.pdf"]

    ns_hits = client.get("/api/documents", params={"search": "PyTorch"}).json()
    assert [d["filename"] for d in ns_hits] == ["northstar_ai.pdf"]


def test_delete_application_jd_and_unassigned_document(rag_client_and_session):
    client, session_factory, embedder, northstar_id, _ = rag_client_and_session

    # Upload JD + seed an email chunk on Northstar to confirm email chunks are preserved.
    ns_pdf = _build_minimal_pdf(["Northstar AI JD — Python, FastAPI, pgvector."])
    assert (
        client.post(
            f"/api/applications/{northstar_id}/upload-jd",
            files={"file": ("ns_delete_me.pdf", ns_pdf, "application/pdf")},
        ).status_code
        == 201
    )
    with session_factory() as db:
        db.add(
            DocumentChunk(
                application_id=northstar_id,
                source_type="email",
                filename="2026-12-15",
                chunk_index=1,
                content="Keep this email chunk.",
                embedding=embedder.embed_documents(["Keep this email chunk."])[0],
            )
        )
        db.add(
            DocumentChunk(
                application_id=None,
                source_type="jd_pdf",
                filename="unwanted_orphan.pdf",
                chunk_index=1,
                content="Accidental unassigned upload.",
                embedding=embedder.embed_documents(["Accidental unassigned upload."])[0],
            )
        )
        db.commit()

    # Delete linked JD -> 204, clears jd_filename & jd_pdf chunks while keeping email chunk.
    assert client.delete(f"/api/applications/{northstar_id}/jd").status_code == 204
    assert client.delete(f"/api/applications/{northstar_id}/jd").status_code == 404
    assert client.delete("/api/applications/99999/jd").status_code == 404

    with session_factory() as db:
        app_row = db.get(Application, northstar_id)
        assert app_row is not None and app_row.jd_filename is None
        remaining_chunks = db.scalars(
            select(DocumentChunk).where(DocumentChunk.application_id == northstar_id)
        ).all()
        assert len(remaining_chunks) == 1
        assert remaining_chunks[0].source_type == "email"

    # Delete unassigned JD -> 204, removes from /api/documents/unassigned and /api/documents.
    assert client.delete("/api/documents/unassigned/unwanted_orphan.pdf").status_code == 204
    assert client.delete("/api/documents/unassigned/unwanted_orphan.pdf").status_code == 404
    assert client.get("/api/documents/unassigned").json() == []
    assert client.get("/api/documents").json() == []
