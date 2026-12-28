"""Structured email extraction service backed by Gemini (google-genai SDK)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path

from google import genai
from google.genai import types

from backend.config import Settings, get_settings
from backend.models.schemas import EmailExtraction, RawEmail
from backend.services.pii import extract_sender_domain, sanitize_email_text, sanitize_sender

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ExtractionOutput:
    """Extraction result bundled with observability metrics for logging and evals."""

    extraction: EmailExtraction
    sanitized_body: str
    sanitized_sender: str | None
    model_name: str
    prompt_version: str
    latency_ms: float
    input_tokens: int = 0
    output_tokens: int = 0


def load_prompt(prompt_name: str, prompts_dir: Path | None = None) -> str:
    """Load a versioned prompt file from backend/prompts/."""
    base_dir = prompts_dir or get_settings().prompts_dir
    filename = prompt_name if prompt_name.endswith(".txt") else f"{prompt_name}.txt"
    prompt_path = base_dir / filename
    if not prompt_path.is_file():
        raise FileNotFoundError(f"Prompt file not found: {prompt_path}")
    return prompt_path.read_text(encoding="utf-8").strip()


class EmailExtractor:
    """Extracts structured EmailExtraction records from sanitized emails via Gemini."""

    def __init__(
        self,
        settings: Settings | None = None,
        model_name: str | None = None,
        prompt_version: str | None = None,
        client: genai.Client | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.model_name = model_name or self.settings.gemini_primary_model
        self.prompt_version = prompt_version or self.settings.extraction_prompt_version
        self.system_prompt = load_prompt(self.prompt_version, self.settings.prompts_dir)
        self._client = client

    def _get_client(self) -> genai.Client:
        if self._client is None:
            if not self.settings.gemini_api_key:
                raise RuntimeError(
                    "GEMINI_API_KEY is not set. Add it to your .env file before running live extraction."
                )
            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    def build_user_message(
        self,
        raw_email: RawEmail,
        sanitized_body: str,
        sanitized_sender: str | None,
    ) -> str:
        sender_domain = extract_sender_domain(raw_email.sender) or "unknown"
        return (
            f"Received At (UTC): {raw_email.received_at.isoformat()}\n"
            f"Sender: {sanitized_sender or 'Unknown'}\n"
            f"Sender Domain: {sender_domain}\n"
            f"Subject: {sanitize_email_text(raw_email.subject, max_chars=500)}\n"
            f"Body:\n{sanitized_body}"
        )

    def extract(self, raw_email: RawEmail) -> ExtractionOutput:
        sanitized_body = sanitize_email_text(raw_email.body)
        sanitized_sender = sanitize_sender(raw_email.sender)
        user_message = self.build_user_message(raw_email, sanitized_body, sanitized_sender)

        client = self._get_client()
        start = time.perf_counter()
        response = client.models.generate_content(
            model=self.model_name,
            contents=user_message,
            config=types.GenerateContentConfig(
                system_instruction=self.system_prompt,
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=EmailExtraction,
            ),
        )
        latency_ms = (time.perf_counter() - start) * 1000.0

        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, EmailExtraction):
            extraction = parsed
        else:
            raw_json = getattr(response, "text", None)
            if not raw_json:
                raise ValueError("Gemini returned an empty response for EmailExtraction.")
            extraction = EmailExtraction.model_validate_json(raw_json)

        usage = getattr(response, "usage_metadata", None)
        input_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
        output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)

        logger.info(
            "Extracted email gmail_id=%s model=%s prompt=%s category=%s confidence=%.2f latency_ms=%.1f",
            raw_email.gmail_id,
            self.model_name,
            self.prompt_version,
            extraction.category,
            extraction.confidence_score,
            latency_ms,
        )

        return ExtractionOutput(
            extraction=extraction,
            sanitized_body=sanitized_body,
            sanitized_sender=sanitized_sender,
            model_name=self.model_name,
            prompt_version=self.prompt_version,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
