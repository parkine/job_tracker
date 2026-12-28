"""SQLAlchemy database engine, session factory, and initialization."""

from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.config import get_settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def create_db_engine(database_url: str | None = None):
    url = database_url or get_settings().database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, pool_pre_ping=True, connect_args=connect_args)


engine = create_db_engine()
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


def init_db(target_engine=None) -> None:
    """Ensure pgvector extension (on PostgreSQL) and tables exist."""
    active_engine = target_engine or engine
    # Import models so metadata is populated before create_all.
    from backend.models import db_models  # noqa: F401

    if active_engine.dialect.name == "postgresql":
        with active_engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))

    Base.metadata.create_all(bind=active_engine)

    # Idempotent schema upgrade for existing PostgreSQL volumes (e.g., adding 'Declined' status).
    if active_engine.dialect.name == "postgresql":
        with active_engine.begin() as conn:
            conn.execute(
                text(
                    "ALTER TABLE applications DROP CONSTRAINT IF EXISTS applications_status_check"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE applications DROP CONSTRAINT IF EXISTS ck_applications_status"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE applications ADD CONSTRAINT applications_status_check "
                    "CHECK (status IN ('Applied', 'Assessment', 'Interview', 'Rejected', 'Declined', 'Offer', 'Needs Review'))"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE applications ADD COLUMN IF NOT EXISTS location VARCHAR(255)"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE applications ADD COLUMN IF NOT EXISTS memo TEXT"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE applications DROP CONSTRAINT IF EXISTS applications_company_role_key"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE applications DROP CONSTRAINT IF EXISTS uq_applications_company_role"
                )
            )
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_applications_company_role_no_job_id "
                    "ON applications (company, role) WHERE job_id IS NULL"
                )
            )
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_applications_company_role_with_job_id "
                    "ON applications (company, role, job_id) WHERE job_id IS NOT NULL"
                )
            )


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a transactional database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
