"""Read-only Gmail MCP server using the official MCP Python SDK (MCPServer).

Security guarantees:
- Strictly enforces gmail.readonly OAuth scope (never sends, deletes, or modifies emails).
- Reads OAuth credentials/token from configured file paths without logging secrets.
"""

from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

READONLY_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

mcp = MCPServer("job-tracker-gmail-readonly")


def _resolve_existing_path(primary: str, fallbacks: list[str]) -> Path | None:
    for candidate in [primary, *fallbacks]:
        if candidate:
            p = Path(candidate)
            if p.is_file():
                return p
    return None


def _load_gmail_service():
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    token_path = _resolve_existing_path(
        os.getenv("GMAIL_TOKEN_PATH", "secrets/token.json"),
        ["secrets/token.json", "token.json", "/app/secrets/token.json"],
    )
    if token_path is None:
        raise RuntimeError(
            "Gmail OAuth token not found. Run `python -m backend.mcp_servers.gmail_auth` "
            "once locally to authorize read-only Gmail access using secrets/credential.json."
        )

    creds = Credentials.from_authorized_user_file(str(token_path), READONLY_SCOPES)
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError as exc:
            raise RuntimeError(
                "Gmail refresh token has expired or been revoked. "
                "Re-run `python -m backend.mcp_servers.gmail_auth` to re-authorize."
            ) from exc
        try:
            token_path.write_text(creds.to_json(), encoding="utf-8")
        except OSError:
            # Token file may be mounted read-only inside Docker; refreshed token works in memory.
            pass

    if not creds.valid:
        raise RuntimeError(
            "Gmail OAuth token is invalid or expired without refresh_token. "
            "Re-run `python -m backend.mcp_servers.gmail_auth`."
        )

    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _decode_b64(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8", errors="replace")


def _extract_body(payload: dict[str, Any]) -> str:
    mime_type = payload.get("mimeType", "")
    body_data = payload.get("body", {}).get("data")
    if mime_type == "text/plain" and body_data:
        return _decode_b64(body_data)

    plain_parts: list[str] = []
    html_parts: list[str] = []
    for part in payload.get("parts", []) or []:
        part_mime = part.get("mimeType", "")
        if part_mime == "text/plain" and part.get("body", {}).get("data"):
            plain_parts.append(_decode_b64(part["body"]["data"]))
        elif part_mime == "text/html" and part.get("body", {}).get("data"):
            html_parts.append(_decode_b64(part["body"]["data"]))
        elif part.get("parts"):
            nested = _extract_body(part)
            if nested:
                plain_parts.append(nested)

    if plain_parts:
        return "\n".join(plain_parts)
    if html_parts:
        return "\n".join(html_parts)
    if body_data:
        return _decode_b64(body_data)
    return ""


def _parse_received_at(headers: dict[str, str], internal_date_ms: str | None) -> str:
    if internal_date_ms and internal_date_ms.isdigit():
        dt = datetime.fromtimestamp(int(internal_date_ms) / 1000.0, tz=timezone.utc)
        return dt.replace(tzinfo=None).isoformat()
    date_header = headers.get("date")
    if date_header:
        try:
            dt = parsedate_to_datetime(date_header)
            if dt.tzinfo is not None:
                dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
            return dt.isoformat()
        except (TypeError, ValueError):
            pass
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat()


_MAX_LIST_IDS = 2000
_EXCLUDED_MESSAGE_LABELS = frozenset({"SENT", "DRAFT", "TRASH", "SPAM"})
_BATCH_CHUNK_SIZE = 50


def _collect_thread_ids(service: Any, query: str) -> list[str]:
    """Paginate through Gmail threads.list via nextPageToken up to _MAX_LIST_IDS."""
    thread_ids: list[str] = []
    page_token: str | None = None

    while len(thread_ids) < _MAX_LIST_IDS:
        page_limit = min(100, _MAX_LIST_IDS - len(thread_ids))
        params: dict[str, Any] = {
            "userId": "me",
            "q": query,
            "maxResults": page_limit,
        }
        if page_token:
            params["pageToken"] = page_token

        response = service.users().threads().list(**params).execute()
        refs = response.get("threads", []) or []
        for ref in refs:
            tid = ref.get("id")
            if tid:
                thread_ids.append(str(tid))

        page_token = response.get("nextPageToken")
        if not page_token or not refs:
            break

    return thread_ids


def _collect_message_ids(service: Any, query: str) -> list[str]:
    """Expand all Gmail threads matching query into individual incoming message IDs.

    Gmail attaches user labels per-message rather than always propagating them to
    subsequent messages stacked in the same conversation thread. Expanding via
    threads.list -> threads.get ensures every incoming message inside a labeled
    thread is discovered while skipping SENT/DRAFT/TRASH/SPAM messages.
    """
    users = service.users()
    if not hasattr(users, "threads"):
        # Fallback for minimal test doubles exposing only messages().list().
        all_ids: list[str] = []
        page_token: str | None = None
        while len(all_ids) < _MAX_LIST_IDS:
            page_limit = min(100, _MAX_LIST_IDS - len(all_ids))
            params: dict[str, Any] = {"userId": "me", "q": query, "maxResults": page_limit}
            if page_token:
                params["pageToken"] = page_token
            response = users.messages().list(**params).execute()
            refs = response.get("messages", []) or []
            for ref in refs:
                if ref.get("id"):
                    all_ids.append(str(ref["id"]))
            page_token = response.get("nextPageToken")
            if not page_token or not refs:
                break
        return all_ids

    thread_ids = _collect_thread_ids(service, query)
    if not thread_ids:
        return []

    thread_messages: dict[str, list[dict[str, Any]]] = {}

    if hasattr(service, "new_batch_http_request"):
        for start in range(0, len(thread_ids), _BATCH_CHUNK_SIZE):
            chunk = thread_ids[start : start + _BATCH_CHUNK_SIZE]

            def _make_cb(tid: str):
                def _cb(_req_id: str, resp: dict[str, Any] | None, err: Exception | None) -> None:
                    if err is None and resp:
                        thread_messages[tid] = resp.get("messages", []) or []

                return _cb

            batch = service.new_batch_http_request()
            for tid in chunk:
                batch.add(
                    users.threads().get(
                        userId="me",
                        id=tid,
                        format="minimal",
                        fields="messages(id,labelIds)",
                    ),
                    callback=_make_cb(tid),
                )
            batch.execute()
    else:
        for tid in thread_ids:
            resp = (
                users.threads()
                .get(
                    userId="me",
                    id=tid,
                    format="minimal",
                    fields="messages(id,labelIds)",
                )
                .execute()
            )
            thread_messages[tid] = resp.get("messages", []) or []

    all_ids: list[str] = []
    seen: set[str] = set()
    for tid in thread_ids:
        for msg in thread_messages.get(tid, []):
            msg_id = str(msg.get("id") or "")
            if not msg_id or msg_id in seen:
                continue
            labels = set(msg.get("labelIds") or [])
            if labels & _EXCLUDED_MESSAGE_LABELS:
                continue
            seen.add(msg_id)
            all_ids.append(msg_id)
            if len(all_ids) >= _MAX_LIST_IDS:
                return all_ids

    return all_ids


@mcp.tool()
def search_emails(
    query: str = "label:job",
    max_results: int = 25,
    skip_ids: list[str] | None = None,
) -> str:
    """Search Gmail messages (read-only), paginate via nextPageToken, and skip already-synced IDs."""
    clamped_max = max(1, min(int(max_results), 250))
    skip_set = {str(mid) for mid in (skip_ids or []) if mid}
    service = _load_gmail_service()

    all_ids = _collect_message_ids(service, query)
    new_ids = [mid for mid in all_ids if mid not in skip_set]
    skipped_existing = len(all_ids) - len(new_ids)
    batch_ids = new_ids[:clamped_max]
    remaining_unsynced = max(0, len(new_ids) - len(batch_ids))

    results: list[dict[str, Any]] = []
    for msg_id in batch_ids:
        msg = (
            service.users()
            .messages()
            .get(userId="me", id=msg_id, format="full")
            .execute()
        )
        payload = msg.get("payload", {})
        headers = {
            h["name"].lower(): h["value"]
            for h in payload.get("headers", [])
            if "name" in h and "value" in h
        }
        body = _extract_body(payload) or msg.get("snippet", "")
        results.append(
            {
                "gmail_id": msg_id,
                "subject": headers.get("subject", "(No Subject)"),
                "sender": headers.get("from", ""),
                "received_at": _parse_received_at(headers, msg.get("internalDate")),
                "body": body,
            }
        )

    return json.dumps(
        {
            "emails": results,
            "total_matched": len(all_ids),
            "skipped_existing": skipped_existing,
            "remaining_unsynced": remaining_unsynced,
        }
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")
