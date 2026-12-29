"""PII and email header sanitization prior to LLM calls and storage."""

from __future__ import annotations

import html
import re
from urllib.parse import parse_qsl, urlencode, urlparse

_HEADER_PREFIXES = (
    "delivered-to:",
    "received:",
    "dkim-signature:",
    "arc-seal:",
    "arc-message-signature:",
    "arc-authentication-results:",
    "return-path:",
    "authentication-results:",
    "received-spf:",
    "message-id:",
    "mime-version:",
    "content-type:",
    "content-transfer-encoding:",
    "x-",
)

_HTML_SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# Matches common US/international phone formats without matching salaries or dates.
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?1[\s.-]?)?(?:\(\d{3}\)|\b\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\w)"
)
# Conservative street address pattern (e.g., "1234 Main St", "500 Oak Avenue Apt 4B").
_ADDRESS_RE = re.compile(
    r"\b\d{1,6}\s+[A-Z][a-zA-Z0-9.\- ]{1,40}\s+"
    r"(?:Street|St\.?|Avenue|Ave\.?|Boulevard|Blvd\.?|Road|Rd\.?|Drive|Dr\.?|Lane|Ln\.?|"
    r"Way|Court|Ct\.?|Parkway|Pkwy\.?|Row|Place|Pl\.?|Plaza|Circle|Cir\.?|"
    r"Terrace|Ter\.?|Trail|Trl\.?|Loop|Highway|Hwy\.?)"
    r"(?:\s*,?\s*(?:Apt|Suite|Ste|Unit|#)\s*[A-Za-z0-9-]+)?\b"
)
_URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)
_MAX_URL_PATH_CHARS = 240
# Strict allowlist of non-sensitive ATS routing query parameters to preserve for clickable portal URLs.
_SAFE_URL_QUERY_PARAMS = frozenset(
    {
        "dcr_ci",
        "gh_jid",
        "jobid",
        "job_id",
        "reqid",
        "req_id",
        "requisitionid",
        "career_job_req_id",
        "posting",
        "postingid",
        "site",
        "lang",
        "locale",
        "company",
        "org",
    }
)
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")


def _strip_url_query(match: re.Match[str]) -> str:
    raw_url = match.group(0)
    stripped_url = raw_url.rstrip(".,;:!?")
    trailing = raw_url[len(stripped_url) :]
    try:
        parsed = urlparse(stripped_url)
        if not parsed.netloc:
            return "[LINK]" + trailing
        path = (
            parsed.path
            if len(parsed.path) <= _MAX_URL_PATH_CHARS
            else parsed.path[:_MAX_URL_PATH_CHARS] + "..."
        )
        safe_params = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if k.lower() in _SAFE_URL_QUERY_PARAMS and len(v) <= 64 and "@" not in v
        ]
        query_str = f"?{urlencode(safe_params)}" if safe_params else ""
        return f"{parsed.scheme}://{parsed.netloc}{path}{query_str}{trailing}"
    except ValueError:
        return "[LINK]" + trailing


def strip_html(text: str) -> str:
    """Convert HTML email bodies to readable plain text."""
    if "<" in text and ">" in text:
        text = _HTML_SCRIPT_STYLE_RE.sub(" ", text)
        text = re.sub(r"</?(?:p|div|br|li|tr|h[1-6])[^>]*>", "\n", text, flags=re.IGNORECASE)
        text = _HTML_TAG_RE.sub(" ", text)
    return html.unescape(text)


def strip_routing_headers(text: str) -> str:
    """Remove raw SMTP/MIME headers if pasted or included in body text."""
    cleaned_lines: list[str] = []
    skipping_folded = False
    for line in text.splitlines():
        lowered = line.lower().lstrip()
        if any(lowered.startswith(prefix) for prefix in _HEADER_PREFIXES):
            skipping_folded = True
            continue
        if skipping_folded and (line.startswith(" ") or line.startswith("\t")):
            continue
        skipping_folded = False
        cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


def extract_sender_domain(sender: str | None) -> str | None:
    """Return only the non-PII domain portion of a sender header (e.g., 'stripe.com')."""
    if not sender:
        return None
    match = _EMAIL_RE.search(sender)
    if not match:
        return None
    return match.group(0).split("@", 1)[1].lower()


def sanitize_sender(sender: str | None) -> str | None:
    """Redact personal email local-parts while preserving display name and domain."""
    if not sender:
        return None
    def _mask_email(m: re.Match[str]) -> str:
        _, domain = m.group(0).split("@", 1)
        return f"[REDACTED]@{domain.lower()}"

    return _EMAIL_RE.sub(_mask_email, sender).strip()[:255]


def sanitize_email_text(text: str, max_chars: int = 8000) -> str:
    """Sanitize email body text by removing headers, HTML noise, tracking params, and PII."""
    if not text:
        return ""
    cleaned = strip_routing_headers(strip_html(text))
    cleaned = _URL_RE.sub(_strip_url_query, cleaned)
    cleaned = _SSN_RE.sub("[REDACTED_SSN]", cleaned)
    cleaned = _PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
    cleaned = _ADDRESS_RE.sub("[REDACTED_ADDRESS]", cleaned)
    cleaned = _EMAIL_RE.sub("[REDACTED_EMAIL]", cleaned)
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned)
    cleaned = _MULTI_NEWLINE_RE.sub("\n\n", cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars] + "\n...[TRUNCATED]"
    return cleaned
