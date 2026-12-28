"""Automated LLM & RAG evaluation harness comparing Gemini models on quality, latency, and cost.

Usage:
    python evals/run_evals.py
    python evals/run_evals.py --models gemini-3.5-flash-lite gemini-3.5-flash --output-md evals/results.md
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Ensure project root is importable when invoked as `python evals/run_evals.py`.
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.config import Settings, get_settings
from backend.db.database import Base
from backend.models.db_models import Application, DocumentChunk, Email
from backend.models.schemas import EmailExtraction, RawEmail
from backend.services.chat import HybridChatAgent
from backend.services.extraction import EmailExtractor
from backend.services.rag import EmbeddingProvider, GeminiEmbedder

# Reference per-1M-token USD pricing for transparent relative cost estimation.
MODEL_PRICING_PER_1M_TOKENS: dict[str, tuple[float, float]] = {
    "gemini-3.1-flash-lite": (0.10, 0.40),
    "gemini-3.5-flash-lite": (0.10, 0.40),
    "gemini-3.5-flash": (0.30, 2.50),
    "gemini-3.6-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
}
DEFAULT_PRICING_PER_1M_TOKENS = (0.30, 2.50)

_REFUSAL_MARKERS = (
    "no job description",
    "not uploaded",
    "hasn't been uploaded",
    "has not been uploaded",
    "no jd",
    "cannot confirm",
    "can't confirm",
    "don't have",
    "do not have",
    "no matching",
    "wasn't found",
    "not found",
)


@dataclass(slots=True)
class ModelBenchmarkSummary:
    model_name: str
    extraction_cases: int = 0
    extraction_category_hits: int = 0
    extraction_field_hits: int = 0
    extraction_guardrail_hits: int = 0
    chat_cases: int = 0
    chat_routing_hits: int = 0
    chat_grounding_hits: int = 0
    latencies_ms: list[float] = field(default_factory=list)
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def extraction_category_acc(self) -> float:
        return (self.extraction_category_hits / self.extraction_cases * 100.0) if self.extraction_cases else 0.0

    @property
    def extraction_field_acc(self) -> float:
        return (self.extraction_field_hits / self.extraction_cases * 100.0) if self.extraction_cases else 0.0

    @property
    def guardrail_acc(self) -> float:
        return (self.extraction_guardrail_hits / self.extraction_cases * 100.0) if self.extraction_cases else 0.0

    @property
    def routing_acc(self) -> float:
        return (self.chat_routing_hits / self.chat_cases * 100.0) if self.chat_cases else 0.0

    @property
    def grounding_acc(self) -> float:
        return (self.chat_grounding_hits / self.chat_cases * 100.0) if self.chat_cases else 0.0

    @property
    def avg_latency_ms(self) -> float:
        return (sum(self.latencies_ms) / len(self.latencies_ms)) if self.latencies_ms else 0.0

    @property
    def p95_latency_ms(self) -> float:
        if not self.latencies_ms:
            return 0.0
        ordered = sorted(self.latencies_ms)
        idx = min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)
        return ordered[idx]

    @property
    def estimated_cost_usd(self) -> float:
        return estimate_cost_usd(
            self.model_name,
            self.total_input_tokens,
            self.total_output_tokens,
        )

    @property
    def estimated_cost_per_1k_calls_usd(self) -> float:
        total_calls = self.extraction_cases + self.chat_cases
        if total_calls == 0:
            return 0.0
        return (self.estimated_cost_usd / total_calls) * 1000.0


def estimate_cost_usd(model_name: str, input_tokens: int, output_tokens: int) -> float:
    base_model = model_name.split(" (", 1)[0]
    in_rate, out_rate = MODEL_PRICING_PER_1M_TOKENS.get(
        base_model, DEFAULT_PRICING_PER_1M_TOKENS
    )
    return (input_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate


def load_golden_dataset(path: Path | None = None) -> dict[str, Any]:
    dataset_path = path or (Path(__file__).resolve().parent / "golden_dataset.json")
    return json.loads(dataset_path.read_text(encoding="utf-8"))


def score_extraction_case(
    extraction: EmailExtraction,
    expected: dict[str, Any],
    confidence_threshold: float = 0.75,
) -> dict[str, bool]:
    """Score structured extraction across category, fields (company/salary/job_id), and review guardrail."""
    category_ok = extraction.category == expected["category"]

    company_expected = expected.get("company_contains")
    company_ok = (
        True
        if company_expected is None
        else company_expected.lower() in extraction.company.lower()
    )

    role_expected = expected.get("role_contains")
    role_ok = (
        True
        if role_expected is None
        else role_expected.lower() in extraction.role.lower()
    )

    salary_ok = (
        extraction.salary_min == expected.get("salary_min")
        and extraction.salary_max == expected.get("salary_max")
        and extraction.salary_source == expected.get("salary_source")
    )

    job_id_expected = expected.get("job_id")
    job_id_ok = (
        (extraction.job_id is None)
        if job_id_expected is None
        else ((extraction.job_id or "").strip().lower() == job_id_expected.lower())
    )

    deadline_ok = (
        True
        if not expected.get("has_deadline")
        else (extraction.assessment_deadline is not None)
    )

    actual_needs_review = extraction.confidence_score < confidence_threshold
    guardrail_ok = actual_needs_review == bool(expected.get("needs_review", False))

    return {
        "category_ok": category_ok,
        "fields_ok": all([company_ok, role_ok, salary_ok, job_id_ok, deadline_ok]),
        "guardrail_ok": guardrail_ok,
    }


def score_chat_case(
    answer: str,
    tools_used: list[str],
    case: dict[str, Any],
) -> dict[str, bool]:
    """Score hybrid tool routing and grounded citation / anti-hallucination behavior."""
    expected_tools = set(case.get("expected_tools", []))
    used_set = set(tools_used)
    routing_ok = expected_tools.issubset(used_set)

    lowered = answer.lower()
    substrings_ok = all(sub.lower() in lowered for sub in case.get("expected_substrings", []))
    any_groups_ok = all(
        any(opt.lower() in lowered for opt in group)
        for group in case.get("expected_any_groups", [])
    )
    facts_ok = substrings_ok and any_groups_ok

    citation_prefixes = case.get("expected_citation_prefixes", [])
    citations_ok = all(prefix in answer for prefix in citation_prefixes)

    if case.get("expect_missing_jd_refusal"):
        refusal_ok = any(marker in lowered for marker in _REFUSAL_MARKERS)
        grounding_ok = facts_ok and refusal_ok
    else:
        grounding_ok = facts_ok and citations_ok

    return {
        "routing_ok": routing_ok,
        "grounding_ok": grounding_ok,
    }


def _call_with_retry(fn, *, max_retries: int = 3, base_sleep: float = 15.0):
    """Retry politely on transient Gemini 429/503 errors during benchmark runs."""
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            msg = str(exc)
            is_429 = "429" in msg or "RESOURCE_EXHAUSTED" in msg
            is_503 = "503" in msg or "UNAVAILABLE" in msg
            if not (is_429 or is_503) or attempt >= max_retries:
                raise
            sleep_s = (base_sleep if is_429 else 5.0) * (attempt + 1)
            label = "429 rate limit" if is_429 else "503 transient demand"
            print(
                f"    [{label}] sleeping {sleep_s:.0f}s before retry {attempt + 1}/{max_retries}...",
                flush=True,
            )
            time.sleep(sleep_s)


def _seed_eval_database(embedder: EmbeddingProvider):
    """Create an isolated in-memory SQLite DB seeded with deterministic applications, emails, and JD chunks."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)

    jd_text = (
        "Northstar AI — AI/ML Engineer (REQ-88421)\n"
        "Required Technical Skills: Python 3.11+, FastAPI, PostgreSQL with pgvector, "
        "Pydantic v2 structured outputs, and Gemini tool calling.\n"
        "Responsibilities: Design repeatable LLM evaluation suites comparing accuracy, "
        "grounding, latency, and cost across models."
    )
    jd_vec = embedder.embed_documents([jd_text])[0]

    with SessionLocal() as db:
        northstar = Application(
            company="Northstar AI",
            role="AI/ML Engineer",
            job_id="REQ-88421",
            status="Assessment",
            salary_min=130000,
            salary_max=155000,
            salary_source="Company",
            applied_date=datetime(2026, 12, 15, 14, 30, 0),
            assessment_deadline=datetime(2026, 12, 26, 23, 59, 0),
            jd_filename="northstar_jd.pdf",
            portal_url="https://northstar.wd5.myworkdayjobs.example.com/careers/status",
        )
        stripe = Application(
            company="Stripe",
            role="Senior ML Engineer",
            status="Interview",
            salary_min=185000,
            salary_max=185000,
            salary_source="User Expected",
            applied_date=datetime(2026, 12, 19, 16, 45, 0),
            jd_filename=None,  # Intentionally missing JD for anti-hallucination eval
        )
        db.add_all([northstar, stripe])
        db.flush()

        db.add_all(
            [
                Email(
                    application_id=northstar.id,
                    gmail_id="eval_db_01",
                    subject="Thank you for applying - AI/ML Engineer (REQ-88421)",
                    sender="Northstar Careers <[REDACTED]@northstar-ai.example.com>",
                    received_at=datetime(2026, 12, 15, 14, 30, 0),
                    category="Applied",
                    raw_body="Thank you for applying to Northstar AI. Salary range is $130,000 - $155,000.",
                    confidence_score=0.96,
                    needs_review=False,
                ),
                Email(
                    application_id=northstar.id,
                    gmail_id="eval_db_02",
                    subject="Technical Assessment Invite - AI/ML Engineer",
                    sender="Northstar Recruiting <[REDACTED]@northstar-ai.example.com>",
                    received_at=datetime(2026, 12, 18, 10, 0, 0),
                    category="Assessment",
                    raw_body="Please complete your assessment by 2026-12-26T23:59:00.",
                    confidence_score=0.95,
                    needs_review=False,
                ),
            ]
        )
        db.add(
            DocumentChunk(
                application_id=northstar.id,
                source_type="jd_pdf",
                filename="northstar_jd.pdf",
                chunk_index=1,
                content=jd_text,
                embedding=jd_vec,
            )
        )
        db.commit()

    return engine, SessionLocal


def format_markdown_report(
    summaries: list[ModelBenchmarkSummary],
    dataset_version: str,
) -> str:
    """Render a GitHub-Flavored Markdown comparison table ready for README.md."""
    lines = [
        f"### Automated LLM & RAG Benchmark (`golden_dataset.json` v{dataset_version})",
        "",
        "| Model | Extraction Category Acc | Structured Field Acc | HITL / Guardrail Acc | Tool Routing Acc | RAG Grounding & Citations | Avg Latency | P95 Latency | Est. Cost / 1k Calls |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in summaries:
        lines.append(
            f"| `{s.model_name}` "
            f"| {s.extraction_category_acc:.1f}% ({s.extraction_category_hits}/{s.extraction_cases}) "
            f"| {s.extraction_field_acc:.1f}% ({s.extraction_field_hits}/{s.extraction_cases}) "
            f"| {s.guardrail_acc:.1f}% ({s.extraction_guardrail_hits}/{s.extraction_cases}) "
            f"| {s.routing_acc:.1f}% ({s.chat_routing_hits}/{s.chat_cases}) "
            f"| {s.grounding_acc:.1f}% ({s.chat_grounding_hits}/{s.chat_cases}) "
            f"| {s.avg_latency_ms:.0f} ms "
            f"| {s.p95_latency_ms:.0f} ms "
            f"| ${s.estimated_cost_per_1k_calls_usd:.4f} |"
        )
    return "\n".join(lines)


def evaluate_model(
    model_name: str,
    dataset: dict[str, Any],
    settings: Settings,
    embedder: EmbeddingProvider | None,
    delay_seconds: float = 0.0,
    prompt_version: str | None = None,
    extraction_only: bool = False,
) -> tuple[ModelBenchmarkSummary, list[dict[str, Any]]]:
    label = f"{model_name} ({prompt_version})" if prompt_version else model_name
    summary = ModelBenchmarkSummary(model_name=label)
    details: list[dict[str, Any]] = []

    extractor = EmailExtractor(
        settings=settings,
        model_name=model_name,
        prompt_version=prompt_version,
    )
    for case in dataset.get("extraction_cases", []):
        summary.extraction_cases += 1
        raw_email = RawEmail.model_validate(case["email"])
        try:
            output = _call_with_retry(lambda e=raw_email: extractor.extract(e))
            scores = score_extraction_case(
                output.extraction,
                case["expected"],
                confidence_threshold=settings.email_confidence_threshold,
            )
            summary.extraction_category_hits += int(scores["category_ok"])
            summary.extraction_field_hits += int(scores["fields_ok"])
            summary.extraction_guardrail_hits += int(scores["guardrail_ok"])
            summary.latencies_ms.append(output.latency_ms)
            summary.total_input_tokens += output.input_tokens
            summary.total_output_tokens += output.output_tokens
            details.append(
                {
                    "suite": "extraction",
                    "case_id": case["id"],
                    "model": model_name,
                    "scores": scores,
                    "latency_ms": round(output.latency_ms, 1),
                    "predicted": output.extraction.model_dump(mode="json"),
                }
            )
            print(
                f"  [ext {summary.extraction_cases}] {case['id']}: "
                f"cat={scores['category_ok']} fields={scores['fields_ok']} "
                f"guard={scores['guardrail_ok']} ({output.latency_ms:.0f}ms)",
                flush=True,
            )
        except Exception as exc:
            summary.errors.append(f"{case['id']}: {type(exc).__name__}: {exc}")
            details.append({"suite": "extraction", "case_id": case["id"], "error": str(exc)})
            print(f"  [ext {summary.extraction_cases}] {case['id']}: ERROR {type(exc).__name__}", flush=True)
        if delay_seconds > 0:
            time.sleep(delay_seconds)

    if extraction_only:
        return summary, details

    assert embedder is not None
    engine, SessionLocal = _seed_eval_database(embedder)
    chat_agent = HybridChatAgent(
        settings=settings,
        model_name=model_name,
        embedder=embedder,
    )
    try:
        with SessionLocal() as db:
            for case in dataset.get("chat_cases", []):
                summary.chat_cases += 1
                try:
                    result = _call_with_retry(
                        lambda q=case["question"]: chat_agent.run_with_metrics(db=db, message=q)
                    )
                    resp = result.response
                    scores = score_chat_case(resp.answer, resp.tools_used, case)
                    summary.chat_routing_hits += int(scores["routing_ok"])
                    summary.chat_grounding_hits += int(scores["grounding_ok"])
                    summary.latencies_ms.append(resp.latency_ms)
                    summary.total_input_tokens += result.input_tokens
                    summary.total_output_tokens += result.output_tokens
                    details.append(
                        {
                            "suite": "chat",
                            "case_id": case["id"],
                            "model": model_name,
                            "scores": scores,
                            "tools_used": resp.tools_used,
                            "latency_ms": resp.latency_ms,
                            "answer": resp.answer,
                        }
                    )
                    print(
                        f"  [chat {summary.chat_cases}] {case['id']}: "
                        f"route={scores['routing_ok']} ground={scores['grounding_ok']} "
                        f"tools={resp.tools_used} ({resp.latency_ms:.0f}ms)",
                        flush=True,
                    )
                except Exception as exc:
                    summary.errors.append(f"{case['id']}: {type(exc).__name__}: {exc}")
                    details.append({"suite": "chat", "case_id": case["id"], "error": str(exc)})
                    print(f"  [chat {summary.chat_cases}] {case['id']}: ERROR {type(exc).__name__}", flush=True)
                if delay_seconds > 0:
                    time.sleep(delay_seconds)
    finally:
        Base.metadata.drop_all(bind=engine)

    return summary, details


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Run Job Tracker LLM & RAG benchmark evals.")
    parser.add_argument(
        "--models",
        nargs="+",
        default=[settings.gemini_primary_model, settings.gemini_benchmark_model],
        help="Gemini models to benchmark side-by-side.",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path(__file__).resolve().parent / "golden_dataset.json",
    )
    parser.add_argument(
        "--prompt-version",
        type=str,
        default=None,
        help="Optional extraction prompt version override (e.g., extraction_v1, extraction_v2).",
    )
    parser.add_argument(
        "--extraction-only",
        action="store_true",
        help="Run only extraction cases (useful for fast prompt A/B comparisons).",
    )
    parser.add_argument(
        "--delay-seconds",
        type=float,
        default=0.0,
        help="Optional pause between cases to stay under Free Tier RPM limits.",
    )
    parser.add_argument("--output-md", type=Path, default=None)
    parser.add_argument("--output-json", type=Path, default=None)
    args = parser.parse_args()

    if not settings.gemini_api_key:
        raise SystemExit("GEMINI_API_KEY is required in .env to run live evals.")

    dataset = load_golden_dataset(args.dataset)
    embedder = None if args.extraction_only else GeminiEmbedder(settings=settings)

    summaries: list[ModelBenchmarkSummary] = []
    all_details: dict[str, list[dict[str, Any]]] = {}

    for model_name in args.models:
        print(f"==> Evaluating {model_name} (prompt={args.prompt_version or settings.extraction_prompt_version}) ...", flush=True)
        summary, details = evaluate_model(
            model_name=model_name,
            dataset=dataset,
            settings=settings,
            embedder=embedder,
            delay_seconds=args.delay_seconds,
            prompt_version=args.prompt_version,
            extraction_only=args.extraction_only,
        )
        summaries.append(summary)
        all_details[summary.model_name] = details
        if summary.errors:
            print(f"    Warnings/Errors ({len(summary.errors)}): {summary.errors}", flush=True)

    report_md = format_markdown_report(summaries, dataset.get("version", "1.0.0"))
    print("\n" + report_md + "\n", flush=True)

    if args.output_md:
        args.output_md.write_text(report_md + "\n", encoding="utf-8")
        print(f"Saved Markdown report to {args.output_md}", flush=True)

    if args.output_json:
        payload = {
            "dataset_version": dataset.get("version", "1.0.0"),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "summaries": [asdict(s) for s in summaries],
            "details": all_details,
        }
        args.output_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"Saved detailed JSON results to {args.output_json}", flush=True)


if __name__ == "__main__":
    main()
