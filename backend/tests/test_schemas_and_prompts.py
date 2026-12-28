"""Tests for Pydantic schemas, prompt loading, MCP scope, and Gemini extractor wrapper."""

from datetime import datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from backend.mcp_servers.gmail_mcp import READONLY_SCOPES
from backend.models.schemas import EmailExtraction, RawEmail
from backend.services.extraction import EmailExtractor, load_prompt
from backend.services.mcp_client import parse_mcp_emails_payload


def test_email_extraction_salary_normalization():
    ext = EmailExtraction(
        company="Stripe",
        role="Senior ML Engineer",
        job_id=None,
        category="Interview",
        assessment_deadline=None,
        confidence_score=0.92,
        reasoning="Interview invitation from Stripe.",
        salary_min=185000,
        salary_max=None,
        salary_source="User Expected",
    )
    assert ext.salary_min == 185000
    assert ext.salary_max == 185000
    assert ext.salary_source == "User Expected"


def test_email_extraction_rejects_out_of_bounds_confidence():
    with pytest.raises(ValidationError):
        EmailExtraction(
            company="Stripe",
            role="ML Engineer",
            category="Applied",
            confidence_score=1.5,
            reasoning="Invalid confidence.",
        )


def test_prompt_loads_from_versioned_file():
    prompt_v1 = load_prompt("extraction_v1")
    assert "EmailExtraction" in prompt_v1
    assert "0.75" in prompt_v1

    prompt_v2 = load_prompt("extraction_v2")
    assert "EmailExtraction" in prompt_v2
    assert "PRECEDENCE RULE" in prompt_v2
    assert "CONTRASTIVE DISAMBIGUATION EXAMPLES" in prompt_v2


def test_gmail_mcp_is_strictly_readonly():
    assert READONLY_SCOPES == ["https://www.googleapis.com/auth/gmail.readonly"]


@pytest.mark.asyncio
async def test_gmail_mcp_stdio_handshake_exposes_only_readonly_search_tool():
    import sys
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "backend.mcp_servers.gmail_mcp"],
    )
    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools_result = await session.list_tools()
            tool_names = [t.name for t in tools_result.tools]
            assert tool_names == ["search_emails"]


def test_parse_mcp_emails_payload():
    payload = (
        '[{"gmail_id": "abc123", "subject": "Application Received", '
        '"sender": "jobs@stripe.com", "received_at": "2026-12-15T12:00:00Z", "body": "Thanks!"}]'
    )
    emails = parse_mcp_emails_payload(payload)
    assert len(emails) == 1
    assert emails[0].gmail_id == "abc123"
    assert emails[0].received_at == datetime(2026, 12, 15, 12, 0, 0)


def test_email_extractor_redacts_pii_before_llm_call():
    captured_contents: list[str] = []

    class FakeModels:
        def generate_content(self, *, model, contents, config):
            captured_contents.append(contents)
            return SimpleNamespace(
                parsed=EmailExtraction(
                    company="Northstar AI",
                    role="AI/ML Engineer",
                    job_id="REQ-88421",
                    category="Applied",
                    assessment_deadline=None,
                    confidence_score=0.95,
                    reasoning="Confirmation email for REQ-88421.",
                    salary_min=130000,
                    salary_max=155000,
                    salary_source="Company",
                ),
                usage_metadata=SimpleNamespace(prompt_token_count=120, candidates_token_count=45),
            )

    fake_client = SimpleNamespace(models=FakeModels())
    extractor = EmailExtractor(client=fake_client)  # type: ignore[arg-type]

    raw = RawEmail(
        gmail_id="msg_pii_1",
        subject="Application confirmation for REQ-88421",
        sender="Alice Smith <alice@northstar-ai.example.com>",
        received_at=datetime(2026, 12, 15, 14, 30, 0),
        body="Call me at 555-555-1234 or SSN 123-45-6789. Salary $130,000-$155,000.",
    )
    output = extractor.extract(raw)

    assert len(captured_contents) == 1
    assert "555-555-1234" not in captured_contents[0]
    assert "123-45-6789" not in captured_contents[0]
    assert "alice@northstar-ai.example.com" not in captured_contents[0]
    assert "northstar-ai.example.com" in captured_contents[0]
    assert output.extraction.company == "Northstar AI"
    assert output.input_tokens == 120
    assert output.output_tokens == 45
