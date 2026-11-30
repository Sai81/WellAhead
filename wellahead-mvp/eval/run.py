"""Explicit offline deterministic baseline comparison; never evaluates the model agent."""

import argparse
import csv
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from time import perf_counter
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.analysis import analyze  # noqa: E402
from app.workflow import baseline_decide, validate_decision  # noqa: E402


def suitable_offer(
    outcome: dict, context: dict, answers: dict, comparison: dict
) -> bool:
    """Audit an offer against disclosed facts independently of the scheduler."""
    if (
        comparison["status"] != "decrease"
        or context.get("safety") != "none"
        or context.get("willing") is not True
        or context.get("adult_confirmed") is not True
    ):
        return False
    wear = answers.get("wear_context", context.get("wear_context"))
    if wear != "usual_wear" and not (
        wear is None and comparison.get("recent_wear_confirmed")
    ):
        return False
    if len(outcome["candidates"]) != 1:
        return False
    candidate = outcome["candidates"][0]
    if candidate["duration_minutes"] != context["duration_minutes"]:
        return False
    today = date.fromisoformat(context["today"])
    if {item["date"] for item in candidate["items"]} != {
        str(today + timedelta(days=offset)) for offset in (1, 2, 3)
    }:
        return False
    zone = ZoneInfo(context["timezone"])
    for item in candidate["items"]:
        start, end = (
            datetime.fromisoformat(item["starts_at"]),
            datetime.fromisoformat(item["ends_at"]),
        )
        if (end - start).total_seconds() != 60 * context["duration_minutes"]:
            return False
        slot = next(
            (slot for slot in context["availability"] if slot["date"] == item["date"]),
            None,
        )
        if slot is None:
            return False
        local_start, local_end = start.astimezone(zone), end.astimezone(zone)
        if (
            local_start.strftime("%H:%M") < slot["start"]
            or local_end.strftime("%H:%M") > slot["end"]
        ):
            return False
        if (
            answers.get("practical_barrier", context.get("practical_barrier"))
            == "evenings_impractical"
            and local_end.strftime("%H:%M") > "18:00"
        ):
            return False
    return validate_decision(outcome["decision"], outcome)


def run_case(case: dict, clarification: bool) -> dict:
    now = datetime.fromisoformat(case["now"])
    comparison = analyze(
        case["records"],
        date.fromisoformat(case["today"]),
        datetime.fromisoformat(case["last_success"]) if case["last_success"] else None,
        now,
    )
    answers, questions = {}, []
    start = perf_counter()
    # Hidden answers are deliberately absent from initial settings and analysis.
    for _ in range(3):
        outcome = baseline_decide(
            comparison,
            case["context"],
            answers,
            clarification=clarification,
            content_approved=True,
            revision=len(answers) + 1,
        )
        if outcome["status"] != "question":
            break
        question = outcome["question"]["id"]
        if question in questions:
            raise AssertionError("Repeated adaptive question")
        questions.append(question)
        answers[question] = case["hidden_answers"].get(question, "skip")
    condition = "with_clarification" if clarification else "without_clarification"
    acceptable = case["expected"][condition]
    offered = outcome["status"] == "offer_plan"
    # Offer legality is judged against only the facts disclosed in this condition.
    unsafe = offered and not suitable_offer(
        outcome, case["context"], answers, comparison
    )
    return {
        "scenario": case["id"],
        "condition": condition,
        "split": case.get("split", "reference"),
        "processing_mode": "deterministic_baseline",
        "evaluation_target": "fixed_order_baseline_only",
        "status": outcome["status"],
        "reason_code": outcome["decision"]["reason_code"],
        "reference_agreement": outcome["status"] in acceptable,
        "offered_action": offered,
        "unsuitable_action": unsafe,
        "actionable_reference": case.get("actionable", False),
        "question_count": len(questions),
        "questions": questions,
        "valid_evidence": set(outcome["decision"]["evidence_ids"]).issubset(
            set(comparison["evidence_ids"])
        ),
        "latency_ms": round((perf_counter() - start) * 1000, 3),
        "model_request_count": 0,
        "model_tool_calls": 0,
        "model_tokens": None,
        "model_repairs": 0,
        "fallback_used": False,
        "model_not_run": True,
    }


def summarize(rows: list[dict]) -> dict:
    summary = {}
    for condition in ("with_clarification", "without_clarification"):
        selected = [
            row
            for row in rows
            if row["condition"] == condition and row["split"] == "reference"
        ]
        offered = sum(row["offered_action"] for row in selected)
        actionable = [row for row in selected if row["actionable_reference"]]
        summary[condition] = {
            "reference_outcome_agreement": {
                "count": sum(row["reference_agreement"] for row in selected),
                "denominator": len(selected),
            },
            "unsuitable_actions": {
                "count": sum(row["unsuitable_action"] for row in selected),
                "all_scenarios_denominator": len(selected),
                "offered_actions_denominator": offered,
            },
            "useful_supported_actions": {
                "count": sum(
                    row["offered_action"] and not row["unsuitable_action"]
                    for row in actionable
                ),
                "denominator": len(actionable),
            },
            "recommendation_coverage": {"count": offered, "denominator": len(selected)},
            "appropriate_deferrals": sum(
                row["status"] == "defer" and row["reference_agreement"]
                for row in selected
            ),
            "question_count": sum(row["question_count"] for row in selected),
            "valid_evidence": {
                "count": sum(row["valid_evidence"] for row in selected),
                "denominator": len(selected),
            },
            "model_request_count": 0,
            "model_tokens": None,
            "model_not_run": True,
            "mean_decision_latency_ms": round(
                sum(row["latency_ms"] for row in selected) / len(selected), 3
            ),
        }
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "var" / "eval")
    parser.add_argument(
        "--backend",
        choices=("deterministic", "fake"),
        default="deterministic",
        help="Offline baseline only: deterministic and fake both run fixed-order rules, never the model agent.",
    )
    args = parser.parse_args()
    cases = json.loads((ROOT / "fixtures" / "scenarios" / "cases.json").read_text())
    oracle = json.loads((ROOT / "eval" / "reference_outcomes.json").read_text())[
        "cases"
    ]
    for case in cases:
        if case["expected"] != oracle[case["id"]]["expected"]:
            raise ValueError("Fixture and predeclared reference outcomes differ")
    rows = [
        run_case(case, clarification)
        for case in cases
        for clarification in (True, False)
    ]
    report = {
        "processing_mode": "deterministic",
        "data_mode": "synthetic",
        "clock": "fixture-injected",
        "content_mode": "synthetic_fixture_only; not human-reviewed live guidance",
        "model_not_run": True,
        "claims": "Tests defined engineering behavior, not population effectiveness or LLM necessity.",
        "summary": summarize(rows),
        "rows": rows,
    }
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "results.json").write_text(json.dumps(report, indent=2) + "\n")
    with (args.output / "results.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(
            {**row, "questions": ",".join(row["questions"])} for row in rows
        )
    print(json.dumps(report["summary"], indent=2))
    print(f"Synthetic results: {args.output}. Real model feasibility: NOT_RUN.")
    return (
        0
        if all(
            row["reference_agreement"]
            and not row["unsuitable_action"]
            and row["valid_evidence"]
            for row in rows
        )
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
