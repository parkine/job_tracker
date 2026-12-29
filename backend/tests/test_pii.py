"""Tests for PII and email header sanitization."""

from backend.services.pii import (
    extract_sender_domain,
    sanitize_email_text,
    sanitize_sender,
)


def test_sanitize_email_text_redacts_pii_and_preserves_job_facts():
    raw = (
        "Delivered-To: candidate@gmail.com\n"
        "Received: by mx.google.com with SMTP id abc123\n"
        "DKIM-Signature: v=1; a=rsa-sha256;\n"
        "  d=northstar-ai.example.com\n"
        "\n"
        "<html><body><p>Hi Candidate,</p>"
        "<p>Thanks for applying to AI/ML Engineer, Applied AI (REQ-88421) at Northstar AI. "
        "Salary range: $130,000 - $155,000.</p>"
        "<p>Do not share SSN 123-45-6789, phone (555) 555-0199, address 1000 Market Blvd Apt 4B, "
        "or email jane.doe@gmail.com.</p>"
        "<p>Portal: https://ats.example.com/apply?token=supersecret123&uid=99</p>"
        "</body></html>"
    )

    cleaned = sanitize_email_text(raw)

    assert "Delivered-To:" not in cleaned
    assert "DKIM-Signature:" not in cleaned
    assert "123-45-6789" not in cleaned
    assert "[REDACTED_SSN]" in cleaned
    assert "(555) 555-0199" not in cleaned
    assert "[REDACTED_PHONE]" in cleaned
    assert "1000 Market Blvd" not in cleaned
    assert "[REDACTED_ADDRESS]" in cleaned
    assert "jane.doe@gmail.com" not in cleaned
    assert "[REDACTED_EMAIL]" in cleaned
    assert "supersecret123" not in cleaned
    assert "https://ats.example.com/apply" in cleaned

    # Job details must remain intact.
    assert "AI/ML Engineer, Applied AI" in cleaned
    assert "REQ-88421" in cleaned
    assert "$130,000 - $155,000" in cleaned
    assert "Northstar AI" in cleaned


def test_sender_sanitization_and_domain_extraction():
    sender = "Jane Recruiter <jane.recruiter@northstar-ai.example.com>"
    assert extract_sender_domain(sender) == "northstar-ai.example.com"
    sanitized = sanitize_sender(sender)
    assert sanitized == "Jane Recruiter <[REDACTED]@northstar-ai.example.com>"


def test_sanitize_email_preserves_full_portal_uuid_path_and_safe_routing_params():
    raw = (
        "Track your application here: "
        "https://jobs.smartrecruiters.com/my-applications/AcmeCorp3/"
        "701568ce-8c2a-466e-9186-7ba04d6ea52b?dcr_ci=AcmeCorp3&token=secret999&utm_source=email."
    )
    cleaned = sanitize_email_text(raw)

    expected_url = (
        "https://jobs.smartrecruiters.com/my-applications/AcmeCorp3/"
        "701568ce-8c2a-466e-9186-7ba04d6ea52b?dcr_ci=AcmeCorp3"
    )
    assert expected_url in cleaned
    assert "secret999" not in cleaned
    assert "utm_source" not in cleaned
    assert "..." not in cleaned

    # Extended street suffixes (e.g., Row, Plaza, Highway) are also redacted.
    addr_cleaned = sanitize_email_text("Office: 3000 Directors Row, Austin, TX 78701")
    assert "3000 Directors Row" not in addr_cleaned
    assert "[REDACTED_ADDRESS]" in addr_cleaned
