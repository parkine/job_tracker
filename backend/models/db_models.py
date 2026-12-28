"""SQLAlchemy ORM models matching SPEC.md Section 5.1."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class EmbeddingVector(TypeDecorator):
    """Uses pgvector Vector(dim) on PostgreSQL and JSON on SQLite for unit tests."""

    impl = JSON
    cache_ok = True
    comparator_factory = Vector.comparator_factory

    def __init__(self, dim: int = 768) -> None:
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect: Any):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(self.dim))
        return dialect.type_descriptor(JSON())


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        Index(
            "uq_applications_company_role_no_job_id",
            "company",
            "role",
            unique=True,
            sqlite_where=text("job_id IS NULL"),
            postgresql_where=text("job_id IS NULL"),
        ),
        Index(
            "uq_applications_company_role_with_job_id",
            "company",
            "role",
            "job_id",
            unique=True,
            sqlite_where=text("job_id IS NOT NULL"),
            postgresql_where=text("job_id IS NOT NULL"),
        ),
        CheckConstraint(
            "status IN ('Applied', 'Assessment', 'Interview', 'Rejected', 'Declined', 'Offer', 'Needs Review')",
            name="ck_applications_status",
        ),
        CheckConstraint(
            "salary_source IN ('Company', 'User Expected', 'None')",
            name="ck_applications_salary_source",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(255), nullable=False)
    job_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="Applied")
    salary_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_source: Mapped[str] = mapped_column(String(50), nullable=False, default="None")
    applied_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    assessment_deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    jd_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    portal_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    memo: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_updated: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    emails: Mapped[list[Email]] = relationship(
        "Email",
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="Email.received_at.desc()",
    )
    document_chunks: Mapped[list[DocumentChunk]] = relationship(
        "DocumentChunk",
        back_populates="application",
        cascade="all, delete-orphan",
    )


class Email(Base):
    __tablename__ = "emails"
    __table_args__ = (
        CheckConstraint(
            "category IN ('Applied', 'Assessment', 'Interview', 'Rejected', 'Other')",
            name="ck_emails_category",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("applications.id", ondelete="CASCADE"),
        nullable=True,
    )
    gmail_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    sender: Mapped[str | None] = mapped_column(String(255), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    raw_body: Mapped[str] = mapped_column(Text, nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    application: Mapped[Application | None] = relationship("Application", back_populates="emails")


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('jd_pdf', 'email')",
            name="ck_document_chunks_source_type",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("applications.id", ondelete="CASCADE"),
        nullable=True,
    )
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(EmbeddingVector(768), nullable=True)

    application: Mapped[Application | None] = relationship(
        "Application",
        back_populates="document_chunks",
    )
