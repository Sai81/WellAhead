"""Independent boundary and workflow tests using a frozen, fictional clock."""

import copy
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from app.analysis import analyze
from app.content import approval_for_mode, content_metadata
from app.planning import build_candidate, summarize_checkins
from app.workflow import decide, valid_answer, validate_decision

TODAY = date(2026, 11, 1)
NOW = datetime(2026, 11, 1, 12, tzinfo=UTC)


def records(reference=None, recent=None):
    values = ([8000] * 14 if reference is None else reference) + (
        [4000] * 7 if recent is None else recent
    )
    return [
        {
            "date": str(TODAY - timedelta(days=21 - index)),
            "value": value,
            "status": "observed",
            "wear_coverage": "unknown",
            "evidence_id": f"evidence-{index}",
        }
        for index, value in enumerate(values)
    ]


def comparison(rows=None):
    return analyze(records() if rows is None else rows, TODAY, NOW, NOW)


def context():
    return {
        "adult_confirmed": True,
        "safety": "none",
        "willing": True,
        "duration_minutes": 5,
        "timezone": "Europe/Amsterdam",
        "today": str(TODAY),
        "availability": [
            {"date": str(TODAY + timedelta(days=offset)), "start": "12:00", "end": "12:30"}
            for offset in (1, 2, 3)
        ],
    }


ANSWERS = {"wear_context": "usual_wear", "practical_barrier": "busy_week"}


def test_median_and_strict_threshold_count_are_independently_calculated():
    result = comparison(
        records(
            [2000, 4000, 6000, 8000, 10000, 12000, 14000] * 2,
            [1000, 3000, 5000, 6000, 6000, 7000, 10000],
        )
    )
    assert result["reference"]["median"] == 8000
    assert result["recent"]["median"] == 6000
    assert result["percentage_change"] == -25
    assert result["below_threshold_count"] == 3
    assert result["status"] == "decrease"


def test_exact_75_percent_median_without_three_strictly_lower_dates_is_no_change():
    result = comparison(records(recent=[6000] * 7))
    assert result["percentage_change"] == -25
    assert result["below_threshold_count"] == 0
    assert result["status"] == "no_change"


def test_explicit_zero_remains_observed_missing_is_excluded():
    rows = records(recent=[0, 0, 0, 0, 0, None, None])
    result = comparison(rows)
    assert result["recent"]["count"] == 5
    assert result["recent"]["median"] == 0
    assert result["status"] == "decrease"


@pytest.mark.parametrize("count,status", [(4, "insufficient_history"), (5, "decrease")])
def test_recent_sample_minimum(count, status):
    rows = records()
    for row in rows[14 + count :]:
        row["status"] = "missing"
    assert comparison(rows)["status"] == status


@pytest.mark.parametrize("count,status", [(9, "insufficient_history"), (10, "decrease")])
def test_reference_sample_minimum(count, status):
    rows = records()
    for row in rows[count:14]:
        row["status"] = "missing"
    assert comparison(rows)["status"] == status


def test_today_and_incomplete_wear_never_enter_comparison():
    rows = records()
    rows[14]["wear_coverage"] = "user_reported_incomplete"
    rows.append({"date": str(TODAY), "value": 1_000_000, "provisional": True})
    result = comparison(rows)
    assert result["recent"]["count"] == 6
    assert result["recent"]["median"] == 4000
    assert result["recent"]["end"] == "2026-10-31"


def test_duplicate_dates_are_excluded_instead_of_double_weighted():
    rows = records()
    rows.append(dict(rows[-1]))
    result = comparison(rows)
    assert result["recent"]["count"] == 6
    assert {"date": "2026-10-31", "reason": "duplicate_date"} in result["excluded"]


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1, True, "4000"])
def test_invalid_numeric_values_are_not_observations(value):
    rows = records()
    rows[-1]["value"] = value
    assert comparison(rows)["recent"]["count"] == 6


def test_zero_reference_does_not_divide():
    result = comparison(records(reference=[0] * 14))
    assert result["status"] == "zero_reference"
    assert result["percentage_change"] is None


def test_freshness_boundary_is_24_hours():
    assert analyze(records(), TODAY, NOW - timedelta(hours=24), NOW)["status"] == "decrease"
    assert analyze(records(), TODAY, NOW - timedelta(hours=24, seconds=1), NOW)["status"] == "stale"
    assert analyze(records(), TODAY, None, NOW)["status"] == "stale"


def test_same_steps_different_confirmed_wear_changes_outcome():
    initial = decide(comparison(), context(), {})
    assert initial["question"]["id"] == "wear_context"
    usual = decide(comparison(), context(), {"wear_context": "usual_wear"})
    assert usual["question"]["id"] == "practical_barrier"
    less = decide(comparison(), context(), {"wear_context": "less_wear"}, content_approved=True)
    assert less["status"] == "defer"
    assert less["question"] is None
    offered = decide(comparison(), context(), ANSWERS, content_approved=True)
    assert offered["status"] == "offer_plan"
    assert "explicit approval" in offered["explanation"]
    assert "active" not in offered


@pytest.mark.parametrize("answer", ["skip", "unsure", "less_wear"])
def test_skipped_or_uncertain_wear_never_repeats_or_confirms(answer):
    state = {"wear_context": answer}
    first = decide(comparison(), context(), state, content_approved=True)
    reloaded = decide(comparison(), context(), json.loads(json.dumps(state)), content_approved=True)
    assert first == reloaded
    assert first["status"] == "defer"
    assert first["question"] is None


def test_confirmed_context_suppresses_redundant_questions_and_baseline_has_no_hidden_answers():
    known = {**context(), **ANSWERS}
    assert decide(comparison(), known, {}, content_approved=True)["status"] == "offer_plan"
    baseline = decide(comparison(), context(), {}, clarification=False, content_approved=True)
    assert baseline["status"] == "defer"
    assert baseline["question"] is None


@pytest.mark.parametrize("safety", ["present", "unsure", None])
def test_safety_overrides_all_candidate_inputs(safety):
    settings = context()
    settings["safety"] = safety
    outcome = decide(comparison(), settings, ANSWERS, content_approved=True)
    assert outcome["status"] == "defer"
    assert outcome["decision"]["reason_code"] == "SAFETY_CONCERN"
    assert not outcome["candidates"]


def test_content_review_blocks_live_and_demo_metadata_does_not_fake_review():
    outcome = decide(comparison(), context(), ANSWERS)
    assert outcome["decision"]["reason_code"] == "CONTENT_REVIEW_REQUIRED"
    assert approval_for_mode("live") is False
    assert content_metadata("demo")["review_status"] == "synthetic_fixture_only"


def test_candidate_binds_revision_duration_and_slot():
    settings = context()
    original = build_candidate(comparison(), settings, ANSWERS, 1, True)
    revised = build_candidate(comparison(), settings, ANSWERS, 2, True)
    settings["duration_minutes"] = 10
    longer = build_candidate(comparison(), settings, ANSWERS, 1, True)
    assert len({original["id"], revised["id"], longer["id"]}) == 3
    assert original["items"][0]["starts_at"] == "2026-11-02T11:00:00+00:00"
    assert original["items"][0]["end"] == "12:05"


def test_evening_boundary_and_missing_day_block_scheduling():
    settings = context()
    settings["availability"][0].update(start="17:58", end="18:30")
    answers = {**ANSWERS, "practical_barrier": "evenings_impractical"}
    assert build_candidate(comparison(), settings, answers, 1, True) is None
    settings["availability"][0].update(start="17:55")
    assert build_candidate(comparison(), settings, answers, 1, True) is not None
    settings["availability"].pop()
    assert build_candidate(comparison(), settings, ANSWERS, 1, True) is None


@pytest.mark.parametrize("anchor", ["2026-03-28", "2026-10-24"])
def test_nonexistent_and_repeated_dst_times_are_rejected(anchor):
    settings = context()
    day = date.fromisoformat(anchor)
    settings["today"] = anchor
    settings["availability"] = [
        {"date": str(day + timedelta(days=offset)), "start": "02:15", "end": "02:45"}
        for offset in (1, 2, 3)
    ]
    assert build_candidate(comparison(), settings, ANSWERS, 1, True) is None


def test_invalid_and_extra_model_fields_fail_closed():
    canonical = decide(comparison(), context(), {})
    decision = copy.deepcopy(canonical["decision"])
    assert validate_decision(decision, canonical)
    decision["evidence_ids"] = ["invented"]
    assert not validate_decision(decision, canonical)
    decision = {**canonical["decision"], "activate": True}
    assert not validate_decision(decision, canonical)
    decision = {**canonical["decision"], "candidate_id": "invented"}
    assert not validate_decision(decision, canonical)


def test_invalid_structured_answers_fail():
    assert not valid_answer("wear_context", "yes")
    with pytest.raises(ValueError):
        decide(comparison(), context(), {"wear_context": "invented"})


def test_completion_and_feasibility_are_separate_and_unknown_is_not_success():
    summary = summarize_checkins(
        [{"completion": "done", "feasibility": 2}, {"completion": "skipped", "feasibility": 4}, {}]
    )
    assert summary["completion"] == {"done": 1, "partial": 0, "skipped": 1, "unknown": 1}
    assert summary["feasibility_responses"] == 2
    assert summary["mean_feasibility"] == 3


def test_scenario_numeric_fixtures_keep_hidden_answers_separate():
    root = Path(__file__).resolve().parents[2]
    cases = json.loads((root / "fixtures/scenarios/cases.json").read_text())
    assert len(cases) == 14
    assert cases[0]["records"] == cases[2]["records"]
    assert "wear_context" not in cases[0]["context"]
    assert cases[0]["hidden_answers"]["wear_context"] == "usual_wear"
    assert cases[2]["hidden_answers"]["wear_context"] == "less_wear"
