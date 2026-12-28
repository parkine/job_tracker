"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for the Job Tracker backend.

    Secrets (such as GEMINI_API_KEY) are never logged or serialized in responses.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Gemini API
    gemini_api_key: str = Field(default="", repr=False)
    gemini_primary_model: str = "gemini-3.5-flash-lite"
    gemini_benchmark_model: str = "gemini-3.5-flash"
    gemini_embedding_model: str = "gemini-embedding-001"

    # Database
    database_url: str = "postgresql+psycopg://jobtracker:jobtracker@localhost:5432/jobtracker"

    # Gmail MCP (Read-Only)
    mcp_transport: Literal["stdio", "sse", "mock"] = "stdio"
    mcp_server_url: str = ""
    mcp_gmail_tool_name: str = "search_emails"
    gmail_label_query: str = "label:job"
    gmail_max_results: int = 25
    gmail_credentials_path: str = "secrets/credential.json"
    gmail_token_path: str = "secrets/token.json"

    # Thresholds (per SPEC.md)
    email_confidence_threshold: float = 0.75
    jd_match_confidence_threshold: float = 0.85

    # RAG chunking & embedding (per SPEC.md: 500 tokens, 100 overlap, 768 dims)
    rag_chunk_tokens: int = 500
    rag_chunk_overlap_tokens: int = 100
    rag_embedding_dims: int = 768
    rag_max_pdf_bytes: int = 10 * 1024 * 1024  # 10 MB safety limit
    rag_similarity_threshold: float = 0.25

    # Prompt versioning
    extraction_prompt_version: str = "extraction_v2"
    chat_prompt_version: str = "chat_agent_v1"
    jd_match_prompt_version: str = "jd_match_v1"
    jd_location_prompt_version: str = "jd_location_v1"
    chat_max_tool_rounds: int = 4

    # Logging
    log_level: str = "INFO"

    @property
    def prompts_dir(self) -> Path:
        return Path(__file__).resolve().parent / "prompts"


@lru_cache
def get_settings() -> Settings:
    return Settings()
