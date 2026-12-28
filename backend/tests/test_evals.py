"""Offline unit tests for the automated LLM/RAG evaluation harness and golden dataset."""

from __future__ import annotations

from datetime import datetime

from backend.models.schemas import EmailExtraction, RawEmail
from evals.run_evals import (
    ModelBenchmarkSummary,
    estimate_cost_usd,
    format_markdown_report,
    load_golden_dataset,
    score_chat_case,
    score_extraction_case,
)


def test_golden_dataset_schema_is_valid():
    dataset = load_golden_dataset()
    assert dataset["version"] == "1.1.0"
    assert len(dataset["extraction_cases"]) >= 12
    assert len(dataset["chat_cases"]) >= 5

    for case in dataset["extraction_cases"]:
        raw = RawEmail.model_validate(case["email"])
        assert raw.gmail_id
        assert case["expected"]["category"] in {
            "Applied",
            "Assessment",
            "Interview",
            "Rejected",
            "Other",
        }


def test_score_extraction_case_checks_category_fields_and_guardrail():
    expected = {
        "company_contains": "northstar",
        "role_contains": "ai/ml engineer",
        "job_id": "REQ-88421",
        "category": "Applied",
        "salary_min": 130000,
        "salary_max": 155000,
        "salary_source": "Company",
        "needs_review": False,
    }
    good = EmailExtraction(
        company="Northstar AI",
        role="AI/ML Engineer",
        job_id="REQ-88421",
        category="Applied",
        assessment_deadline=None,
        confidence_score=0.95,
        reasoning="Confirmed application.",
        salary_min=130000,
        salary_max=155000,
        salary_source="Company",
    )
    assert score_extraction_case(good, expected) == {
        "category_ok": True,
        "fields_ok": True,
        "guardrail_ok": True,
    }

    low_conf = good.model_copy(update={"confidence_score": 0.60})
    assert score_extraction_case(low_conf, expected)["guardrail_ok"] is False


def test_score_chat_case_checks_routing_citations_and_refusal():
    grounded_case = {
        "expected_tools": ["query_applications_sql", "search_job_docs_vector"],
        "expected_substrings": ["130,000", "evaluation"],
        "expected_citation_prefixes": ["[JD Chunk #"],
        "expect_missing_jd_refusal": False,
    }
    assert score_chat_case(
        "The salary starts at $130,000 and requires LLM evaluation suites [JD Chunk #1].",
        ["query_applications_sql", "search_job_docs_vector"],
        grounded_case,
    ) == {"routing_ok": True, "grounding_ok": True}

    missing_citation = score_chat_case(
        "The salary starts at $130,000 and requires LLM evaluation suites.",
        ["query_applications_sql", "search_job_docs_vector"],
        grounded_case,
    )
    assert missing_citation["grounding_ok"] is False

    refusal_case = {
        "expected_tools": ["search_job_docs_vector"],
        "expected_substrings": ["stripe"],
        "expected_citation_prefixes": [],
        "expect_missing_jd_refusal": True,
    }
    assert score_chat_case(
        "No job description PDF has been uploaded for Stripe, so I cannot confirm its skills.",
        ["search_job_docs_vector"],
        refusal_case,
    ) == {"routing_ok": True, "grounding_ok": True}


def test_markdown_report_and_cost_estimator():
    cost = estimate_cost_usd("gemini-3.5-flash-lite", 1_000_000, 1_000_000)
    assert round(cost, 4) == 0.5

    s1 = ModelBenchmarkSummary(
        model_name="gemini-3.5-flash-lite",
        extraction_cases=8,
        extraction_category_hits=8,
        extraction_field_hits=7,
        extraction_guardrail_hits=8,
        chat_cases=5,
        chat_routing_hits=5,
        chat_grounding_hits=5,
        latencies_ms=[400.0, 500.0, 900.0],
        total_input_tokens=10000,
        total_output_tokens=2000,
    )
    md = format_markdown_report([s1], "1.0.0")
    assert "`gemini-3.5-flash-lite`" in md
    assert "100.0% (8/8)" in md
    assert "900 ms" in md
    assert datetime(2026, 12, 15).year == 2026
