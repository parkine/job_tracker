"""MCP client for read-only Gmail email ingestion."""

from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from backend.config import Settings, get_settings
from backend.models.schemas import RawEmail

logger = logging.getLogger(__name__)


SAMPLE_MOCK_EMAILS: list[dict[str, Any]] = [
    {
        "gmail_id": "mock_gmail_001",
        "subject": "Thank you for applying to Northstar AI - AI/ML Engineer, Applied AI (REQ-88421)",
        "sender": "Northstar AI Careers <careers@northstar-ai.example.com>",
        "received_at": "2026-12-15T14:30:00",
        "body": (
            "Hi Candidate,\n\n"
            "Thank you for applying for the AI/ML Engineer, Applied AI role "
            "(Requisition ID: REQ-88421) at Northstar AI. "
            "The posted base salary range for this position is $130,000 - $155,000 annually.\n"
            "Our recruiting team will review your background and reach out with next steps.\n\n"
            "Best regards,\nNorthstar AI Talent Acquisition"
        ),
    },
    {
        "gmail_id": "mock_gmail_002",
        "subject": "Action Required: Technical Assessment for AI/ML Engineer, Applied AI",
        "sender": "Northstar AI Recruiting <recruiting@northstar-ai.example.com>",
        "received_at": "2026-12-18T10:00:00",
        "body": (
            "Hello,\n\n"
            "We would like to invite you to complete a 60-minute Python and GenAI rapid prototyping assessment "
            "for the AI/ML Engineer, Applied AI position (REQ-88421) at Northstar AI.\n"
            "Please complete the assessment by 2026-12-26T23:59:00.\n"
            "Link: https://assessment.example.com/start?token=secret12345\n"
        ),
    },
    {
        "gmail_id": "mock_gmail_003",
        "subject": "Interview Invitation: Senior ML Engineer at Stripe",
        "sender": "Stripe Recruiting <recruiting@stripe.com>",
        "received_at": "2026-12-19T16:45:00",
        "body": (
            "Hi there,\n\n"
            "We enjoyed reviewing your application for Senior ML Engineer at Stripe and would love "
            "to schedule a 45-minute technical phone screen next week. "
            "In your application you noted an expected salary of $185,000.\n"
            "Please pick a slot before 2026-12-24T17:00:00."
        ),
    },
    {
        "gmail_id": "mock_gmail_004",
        "subject": "Update on your application - Machine Learning Engineer",
        "sender": "Acme Robotics <no-reply@acmerobotics.com>",
        "received_at": "2026-12-20T09:15:00",
        "body": (
            "Thank you for your interest in the Machine Learning Engineer role at Acme Robotics. "
            "After careful review, we have decided not to move forward with your candidacy at this time."
        ),
    },
    {
        "gmail_id": "mock_gmail_005",
        "subject": "Quick follow-up on opportunities",
        "sender": "Talent Network <updates@talent-digest.example.com>",
        "received_at": "2026-12-21T11:00:00",
        "body": (
            "Hi! Just checking in about potential engineering opportunities in your area. "
            "Let us know if you'd like to hear about upcoming roles."
        ),
    },
]


def _parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, str) and value.strip():
        normalized = value.strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(normalized)
            return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt
        except ValueError:
            pass
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _extract_text_from_mcp_result(result: Any) -> str:
    content = getattr(result, "content", None) or []
    parts: list[str] = []
    for block in content:
        text = getattr(block, "text", None)
        if text:
            parts.append(text)
    return "\n".join(parts).strip()


def parse_mcp_emails_payload(raw_text: str) -> list[RawEmail]:
    """Parse JSON list returned by the Gmail MCP server into RawEmail objects."""
    if not raw_text:
        return []
    data = json.loads(raw_text)
    if isinstance(data, dict) and "emails" in data:
        data = data["emails"]
    if not isinstance(data, list):
        raise ValueError("Expected JSON list of emails from Gmail MCP server.")

    parsed: list[RawEmail] = []
    for idx, item in enumerate(data):
        if not isinstance(item, dict):
            continue
        gmail_id = str(item.get("gmail_id") or item.get("id") or f"mcp_msg_{idx}")
        parsed.append(
            RawEmail(
                gmail_id=gmail_id,
                subject=str(item.get("subject") or "(No Subject)"),
                sender=item.get("sender") or item.get("from"),
                received_at=_parse_datetime(item.get("received_at") or item.get("date")),
                body=str(item.get("body") or item.get("snippet") or ""),
            )
        )
    return parsed


@dataclass(slots=True)
class MCPFetchResult:
    """Paginated batch result returned by GmailMCPClient."""

    emails: list[RawEmail]
    total_matched: int
    skipped_existing: int = 0
    remaining_unsynced: int = 0


def parse_mcp_fetch_result(raw_text: str) -> MCPFetchResult:
    """Parse either a bare JSON list or a paginated envelope from Gmail MCP."""
    if not raw_text:
        return MCPFetchResult(emails=[], total_matched=0)
    data = json.loads(raw_text)
    if isinstance(data, dict) and "emails" in data:
        emails = parse_mcp_emails_payload(raw_text)
        return MCPFetchResult(
            emails=emails,
            total_matched=int(data.get("total_matched", len(emails))),
            skipped_existing=int(data.get("skipped_existing", 0)),
            remaining_unsynced=int(data.get("remaining_unsynced", 0)),
        )
    emails = parse_mcp_emails_payload(raw_text)
    return MCPFetchResult(emails=emails, total_matched=len(emails))


class GmailMCPClient:
    """Async client that fetches job-labeled emails from a read-only Gmail MCP server."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def fetch_job_emails(
        self,
        query: str | None = None,
        max_results: int | None = None,
        skip_ids: set[str] | None = None,
    ) -> list[RawEmail]:
        batch = await self.fetch_job_emails_batch(
            query=query,
            max_results=max_results,
            skip_ids=skip_ids,
        )
        return batch.emails

    async def fetch_job_emails_batch(
        self,
        query: str | None = None,
        max_results: int | None = None,
        skip_ids: set[str] | None = None,
    ) -> MCPFetchResult:
        search_query = query or self.settings.gmail_label_query
        limit = max_results or self.settings.gmail_max_results
        transport = self.settings.mcp_transport
        skip_set = skip_ids or set()

        logger.info(
            "Fetching emails via MCP transport=%s query=%r max_results=%d skip_ids=%d",
            transport,
            search_query,
            limit,
            len(skip_set),
        )

        if transport == "mock":
            all_mock = [RawEmail.model_validate(item) for item in SAMPLE_MOCK_EMAILS]
            unsynced = [e for e in all_mock if e.gmail_id not in skip_set]
            batch = unsynced[:limit]
            return MCPFetchResult(
                emails=batch,
                total_matched=len(all_mock),
                skipped_existing=len(all_mock) - len(unsynced),
                remaining_unsynced=max(0, len(unsynced) - len(batch)),
            )

        if transport == "sse":
            return await self._fetch_via_sse(search_query, limit)

        return await self._fetch_via_stdio(search_query, limit, skip_set)

    async def _fetch_via_stdio(
        self,
        query: str,
        max_results: int,
        skip_ids: set[str],
    ) -> MCPFetchResult:
        env = os.environ.copy()
        env["GMAIL_CREDENTIALS_PATH"] = self.settings.gmail_credentials_path
        env["GMAIL_TOKEN_PATH"] = self.settings.gmail_token_path

        server_params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "backend.mcp_servers.gmail_mcp"],
            env=env,
        )
        arguments: dict[str, Any] = {"query": query, "max_results": max_results}
        if skip_ids:
            arguments["skip_ids"] = sorted(skip_ids)

        async with stdio_client(server_params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(
                    self.settings.mcp_gmail_tool_name,
                    arguments=arguments,
                )
                raw_text = _extract_text_from_mcp_result(result)
                return parse_mcp_fetch_result(raw_text)

    async def _fetch_via_sse(self, query: str, max_results: int) -> MCPFetchResult:
        if not self.settings.mcp_server_url:
            raise RuntimeError("MCP_SERVER_URL must be set when MCP_TRANSPORT='sse'.")

        from mcp.client.sse import sse_client

        async with sse_client(self.settings.mcp_server_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(
                    self.settings.mcp_gmail_tool_name,
                    arguments={"query": query, "max_results": max_results},
                )
                raw_text = _extract_text_from_mcp_result(result)
                return parse_mcp_fetch_result(raw_text)
