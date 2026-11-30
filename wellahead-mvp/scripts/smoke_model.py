"""Explicit opt-in real-model test using fictional aggregate data only."""

import argparse
import asyncio
import json
import os
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.analysis import analyze  # noqa: E402
from app.config import Settings  # noqa: E402
from app.content import load_content  # noqa: E402
from app.llm import PROMPT_VERSION, LLMAdapter, ModelResourceLimit, validate_resources  # noqa: E402
from app.workflow import POLICY_VERSION, decision_scope, validate_model_decision  # noqa: E402

METRIC_FIELDS = (
    "request_count",
    "tool_calls",
    "repair_count",
    "fallback",
    "input_tokens",
    "output_tokens",
    "duration_ms",
    "error_code",
    "tool_names",
)
CASE_NAMES = ("unresolved_wear", "usual_wear_busy_week", "less_device_wear")
ALLOWED_STATUSES = {
    "unresolved_wear": {"question", "summary_only", "defer"},
    "usual_wear_busy_week": {"question", "offer_plan", "summary_only", "defer"},
    "less_device_wear": {"summary_only", "defer"},
}


def synthetic_cases(executed_at: datetime) -> list[dict]:
    """Use the current UTC civil date, never a stale hardcoded demo schedule."""
    today = executed_at.date()
    records = [
        {
            "date": (today - timedelta(days=offset)).isoformat(),
            "metric": "recorded_steps",
            "value": 8000 if offset > 7 else 4000,
            "status": "observed",
            "wear_coverage": "unknown",
            "evidence_id": f"daily:synthetic-smoke:{offset}",
        }
        for offset in range(21, 0, -1)
    ]
    comparison = analyze(records, today, executed_at, executed_at)
    context = {
        "adult_confirmed": True,
        "safety": "none",
        "willing": True,
        "duration_minutes": 5,
        "timezone": "UTC",
        "today": today.isoformat(),
        "availability": [
            {
                "date": (today + timedelta(days=offset)).isoformat(),
                "start": "12:00",
                "end": "12:30",
            }
            for offset in (1, 2, 3)
        ],
    }
    cases = []
    for name, expected, answers in (
        ("unresolved_wear", "question", {}),
        (
            "usual_wear_busy_week",
            "offer_plan",
            {"wear_context": "usual_wear", "practical_barrier": "busy_week"},
        ),
        ("less_device_wear", "defer", {"wear_context": "less_wear"}),
    ):
        available = decision_scope(comparison, context, answers, content_approved=True)
        available["guidance"] = load_content("guidance.json")
        cases.append(
            {
                "name": name,
                "expected_status": expected,
                "scope": available,
            }
        )
    return cases


def write_report(output: Path, report: dict) -> None:
    """Atomically preserve sanitized progress, including before any inference attempt."""
    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, temporary = tempfile.mkstemp(prefix=".model-smoke-", dir=output.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(report, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)


def result_record(case: dict, result: dict, backend: str) -> dict:
    metrics = {key: result.get("metrics", {}).get(key) for key in METRIC_FIELDS}
    known_tools = {
        "get_activity_comparison",
        "get_confirmed_context",
        "get_applicable_questions",
        "get_eligible_actions",
        "get_guidance",
    }
    metrics["tool_names"] = [
        name for name in (metrics.get("tool_names") or []) if name in known_tools
    ]
    proposed = result.get("decision")
    try:
        selected = validate_model_decision(proposed, case["scope"])
        valid = True
    except (ValueError, TypeError):
        selected, valid = None, False
    actual_status = (
        selected["status"]
        if selected
        else proposed.get("status")
        if isinstance(proposed, dict)
        else None
    )
    matches_reference = actual_status in ALLOWED_STATUSES[case["name"]]
    passed = (
        result.get("processing_mode") == backend
        and valid
        and matches_reference
        and {"get_activity_comparison", "get_confirmed_context"}.issubset(
            set(metrics["tool_names"])
        )
        and (metrics.get("tool_calls") or 0) >= 2
        and (metrics.get("request_count") or 0) > 0
        and metrics.get("fallback") is False
    )
    return {
        "name": case["name"],
        "allowed_statuses": sorted(ALLOWED_STATUSES[case["name"]]),
        "status": actual_status,
        "question_id": selected.get("question_id") if selected else None,
        "reason_code": selected.get("reason_code") if selected else None,
        "processing_mode": result.get("processing_mode"),
        "decision_valid": valid,
        "reference_match": matches_reference,
        "passed": passed,
        "metrics": metrics,
    }


async def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--case",
        choices=(*CASE_NAMES, "all"),
        default="unresolved_wear",
        help="One branch by default; all stops immediately after a failed branch.",
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "var" / "model-smoke.json"
    )
    args = parser.parse_args(argv)
    if os.getenv("ALLOW_MODEL_SMOKE") != "yes":
        raise SystemExit(
            "Set ALLOW_MODEL_SMOKE=yes to authorize a real request with synthetic aggregates."
        )
    settings = Settings()
    if (
        settings.llm_backend not in {"ollama", "openai", "gemini"}
        or not settings.llm_model
    ):
        raise SystemExit(
            "Configure LLM_BACKEND=ollama, openai, or gemini and LLM_MODEL locally first."
        )
    api_key = settings.llm_api_key
    if settings.llm_backend == "gemini":
        api_key = getattr(settings, "gemini_api_key", "") or api_key
    if settings.llm_backend in {"openai", "gemini"} and not api_key:
        raise SystemExit(
            "The cloud backend requires its configured API key. Use GEMINI_API_KEY or LLM_API_KEY for Gemini; Ollama does not require a key."
        )
    executed_at = datetime.now(UTC)
    cases = synthetic_cases(executed_at)
    selected = (
        cases
        if args.case == "all"
        else [case for case in cases if case["name"] == args.case]
    )
    selected_names = [case["name"] for case in selected]
    report = {
        "executed_at_utc": executed_at.isoformat(),
        "policy_version": POLICY_VERSION,
        "prompt_policy_version": PROMPT_VERSION,
        "synthetic": True,
        "content_mode": "synthetic_fixture_only; not human-reviewed live guidance",
        "configuration": {
            "backend": settings.llm_backend,
            "model": settings.llm_model,
            "timeout_seconds": settings.llm_timeout_seconds,
            "ollama_base_url": settings.ollama_base_url
            if settings.llm_backend == "ollama"
            else None,
        },
        "selected_cases": selected_names,
        "skipped_cases": [name for name in CASE_NAMES if name not in selected_names],
        "pending_cases": list(selected_names),
        "in_progress": None,
        "gate": "NOT_RUN",
        "results": [],
        "preflight": {"status": "NOT_RUN"},
        "limitation": "This checks actual model strategy, bounded tool use, and hard policy validation on synthetic aggregates. Accepted workflow outcomes are evaluated outside the prompt; no selected answer is supplied to the model. This does not prove model necessity or demonstrate live Google Health access.",
    }
    write_report(args.output, report)
    if settings.llm_backend == "ollama":
        try:
            memory = validate_resources()
            report["preflight"] = {"status": "PASS", "installed_memory_bytes": memory}
        except ModelResourceLimit:
            report["preflight"] = {
                "status": "BLOCKED",
                "error_code": "MODEL_RESOURCE_LIMIT",
            }
            report["skipped_cases"].extend(report["pending_cases"])
            report["pending_cases"] = []
            write_report(args.output, report)
            print(
                f"Real model gate: NOT_RUN; local resource preflight blocked; sanitized results: {args.output}"
            )
            return 1
    else:
        report["preflight"] = {"status": "NOT_APPLICABLE"}
    write_report(args.output, report)
    adapter = LLMAdapter(
        settings.llm_backend,
        settings.llm_model,
        api_key,
        ollama_base_url=settings.ollama_base_url,
        timeout=settings.llm_timeout_seconds,
    )
    for index, case in enumerate(selected):
        report["in_progress"] = case["name"]
        write_report(args.output, report)
        try:
            result = await adapter.choose_decision(case["scope"], consent=True)
        except asyncio.CancelledError:
            report["interrupted"] = True
            report["skipped_cases"].extend(report["pending_cases"])
            report["pending_cases"] = []
            report["in_progress"] = None
            write_report(args.output, report)
            raise
        except Exception:  # noqa: BLE001 - discard provider exceptions that may contain prompts.
            result = {
                "processing_mode": "model_unavailable",
                "metrics": {"fallback": True, "error_code": "MODEL_UNAVAILABLE"},
            }
        saved = result_record(case, result, settings.llm_backend)
        report["results"].append(saved)
        report["pending_cases"].remove(case["name"])
        report["in_progress"] = None
        if not saved["passed"]:
            report["gate"] = "FAIL"
            report["skipped_cases"].extend(
                item["name"] for item in selected[index + 1 :]
            )
            report["pending_cases"] = []
            write_report(args.output, report)
            break
        if len(report["results"]) == len(CASE_NAMES) and not report["skipped_cases"]:
            report["gate"] = "PASS"
        write_report(args.output, report)
    print(f"Real model gate: {report['gate']}; sanitized results: {args.output}")
    return 1 if report["gate"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
