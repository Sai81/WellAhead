"""The server validates model authority without deciding the assistant's strategy."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app import workflow
from app.analysis import analyze
from app.planning import build_candidate
from app.workflow import (
    decision_scope,
    render_decision,
    unavailable_result,
    validate_model_decision,
)


def facts(answers=None, **context_changes):
    today, now = date(2026, 11, 2), datetime(2026, 11, 2, 10, tzinfo=UTC)
    rows = [
        {
            "date": str(today - timedelta(days=offset)),
            "value": 8000 if offset > 7 else 4000,
            "status": "observed",
            "wear_coverage": "unknown",
            "evidence_id": f"daily:{offset}",
        }
        for offset in range(21, 0, -1)
    ]
    comparison = analyze(rows, today, now, now)
    context = {
        "adult_confirmed": True,
        "safety": "none",
        "willing": True,
        "duration_minutes": 5,
        "timezone": "UTC",
        "today": str(today),
        "availability": [
            {"date": str(today + timedelta(days=offset)), "start": "12:00", "end": "12:30"}
            for offset in (1, 2, 3)
        ],
        **context_changes,
    }
    return comparison, context, answers or {}


def scope(answers=None, **context_changes):
    return decision_scope(*facts(answers, **context_changes), content_approved=True)


def choice(current, status="question", question="wear_context", reason="WEAR_UNRESOLVED"):
    candidate = (
        current["candidates"][0] if status == "offer_plan" and current["candidates"] else None
    )
    return {
        "status": status,
        "question_id": question if status == "question" else None,
        "candidate_id": candidate["id"] if candidate else None,
        "reason_code": reason,
        "evidence_ids": [current["comparison"]["id"]],
        "guidance_ids": list(candidate["guidance_ids"]) if candidate else [],
    }


def test_scope_has_facts_and_multiple_choices_without_a_precomputed_answer(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Model scope must not consult the deterministic baseline")

    monkeypatch.setattr(workflow, "baseline_decide", forbidden)
    monkeypatch.setattr(workflow, "decide", forbidden)
    current = scope()
    assert not {"decision", "result", "expected_decision", "reason_code", "explanation"} & set(
        current
    )
    assert {question["id"] for question in current["questions"]} == {
        "wear_context",
        "practical_barrier",
    }
    assert current["candidates"] == []


def test_two_different_question_strategies_and_cautious_deferral_are_valid_for_same_facts():
    current = scope()
    wear = choice(current)
    practical = choice(current, question="practical_barrier", reason="PRACTICAL_CONTEXT_UNRESOLVED")
    cautious = choice(current, status="defer", reason="MODEL_CAUTION")
    assert validate_model_decision(wear, current) == wear
    assert validate_model_decision(practical, current) == practical
    assert validate_model_decision(cautious, current) == cautious
    assert render_decision(wear, current)["question"]["id"] == "wear_context"
    assert render_decision(practical, current)["question"]["id"] == "practical_barrier"


async def test_fake_model_practical_first_choice_controls_rendered_ui():
    current = scope()

    async def fake_model(available):
        return choice(
            available, question="practical_barrier", reason="PRACTICAL_CONTEXT_UNRESOLVED"
        )

    proposed = await fake_model(current)
    shown = render_decision(validate_model_decision(proposed, current), current)
    assert shown["decision"] == proposed
    assert shown["question"]["id"] == "practical_barrier"
    assert shown["question"]["text"] == workflow.QUESTIONS["practical_barrier"]["text"]
    assert "Usual wear is confirmed" not in shown["explanation"]


def test_confirmed_wear_allows_offer_or_optional_practical_question():
    current = scope({"wear_context": "usual_wear"})
    assert len(current["candidates"]) == 1
    offer = choice(current, status="offer_plan", reason="ELIGIBLE_SMALL_PLAN")
    question = choice(current, question="practical_barrier", reason="PRACTICAL_CONTEXT_UNRESOLVED")
    assert validate_model_decision(offer, current) == offer
    assert validate_model_decision(question, current) == question
    assert render_decision(question, current)["candidates"] == []
    assert render_decision(offer, current)["candidates"][0]["id"] == offer["candidate_id"]


@pytest.mark.parametrize("wear", ["less_wear", "unsure", "skip"])
def test_uncertain_or_incomplete_wear_never_allows_offer_or_pointless_practical_question(wear):
    current = scope({"wear_context": wear})
    assert current["candidates"] == []
    assert current["questions"] == []
    proposed = choice(current, status="offer_plan", reason="ELIGIBLE_SMALL_PLAN")
    proposed["candidate_id"] = "invented-candidate"
    with pytest.raises(ValueError):
        validate_model_decision(proposed, current)


def test_model_cannot_repeat_answered_question_or_exceed_two_question_budget():
    current = scope({"wear_context": "usual_wear", "practical_barrier": "busy_week"})
    assert current["constraints"]["questions_remaining"] == 0
    assert current["questions"] == []
    with pytest.raises(ValueError):
        validate_model_decision(choice(current), current)
    budget = choice(current, status="defer", reason="QUESTION_BUDGET_EXHAUSTED")
    assert validate_model_decision(budget, current) == budget


def test_disabled_clarification_has_no_questions_but_does_not_select_a_baseline_answer():
    current = decision_scope(*facts(), clarification=False, content_approved=True)
    assert current["questions"] == []
    with pytest.raises(ValueError):
        validate_model_decision(choice(current), current)
    cautious = choice(current, status="defer", reason="MODEL_CAUTION")
    assert validate_model_decision(cautious, current) == cautious


@pytest.mark.parametrize(
    "changes", [{"adult_confirmed": False}, {"safety": "present"}, {"safety": "unsure"}]
)
def test_shared_hard_blocks_prevent_questions_offers_and_nondeferral(changes):
    current = scope(**changes)
    for proposed in (
        choice(current),
        choice(current, status="summary_only", reason="RECORDED_STEP_SUMMARY"),
        choice(current, status="offer_plan", reason="ELIGIBLE_SMALL_PLAN"),
    ):
        with pytest.raises(ValueError):
            validate_model_decision(proposed, current)
    assert (
        validate_model_decision(choice(current, status="defer", reason="MODEL_CAUTION"), current)[
            "status"
        ]
        == "defer"
    )


@pytest.mark.parametrize(
    "change",
    [
        {"reason_code": "SAFETY_CONCERN", "status": "defer", "question_id": None},
        {"evidence_ids": ["invented"]},
        {"guidance_ids": ["invented"]},
        {"candidate_id": "invented"},
        {"status": ["question"]},
        {"activate": True},
    ],
)
def test_invalid_reasons_references_types_and_authority_fields_fail(change):
    current = scope()
    with pytest.raises(ValueError):
        validate_model_decision({**choice(current), **change}, current)


def test_offer_requires_eligible_candidate_guidance_and_cannot_omit_comparison_evidence():
    current = scope({"wear_context": "usual_wear"})
    proposed = choice(current, status="offer_plan", reason="ELIGIBLE_SMALL_PLAN")
    with pytest.raises(ValueError):
        validate_model_decision({**proposed, "guidance_ids": []}, current)
    with pytest.raises(ValueError):
        validate_model_decision({**proposed, "evidence_ids": []}, current)


@pytest.mark.parametrize(
    "reason",
    [
        "MODEL_PENDING",
        "MODEL_POLICY_CHANGED",
        "MODEL_CONSENT_REQUIRED",
        "MODEL_DISABLED",
        "MODEL_UNAVAILABLE",
    ],
)
def test_unavailable_assistant_never_falls_back_to_a_python_question_or_offer(reason):
    comparison, context, answers = facts()
    result = unavailable_result(comparison, context, answers, reason_code=reason)
    assert result["status"] == "defer"
    assert result["question"] is None
    assert result["candidates"] == []
    assert result["decision"]["reason_code"] == reason


def test_candidate_identity_ignores_ephemeral_clock_and_processing_metadata():
    comparison, context, answers = facts({"wear_context": "usual_wear"})
    first = build_candidate(
        comparison,
        {**context, "now": "2026-11-02T10:00:00Z", "model_consent": True},
        answers,
        2,
        True,
    )
    second = build_candidate(
        comparison,
        {**context, "now": "2026-11-02T10:01:00Z", "model_consent": False},
        answers,
        2,
        True,
    )
    assert first["id"] == second["id"]


def test_practical_first_then_less_wear_renders_the_latest_answer_change():
    current = scope({"practical_barrier": "busy_week", "wear_context": "less_wear"})
    shown = render_decision(choice(current, status="defer", reason="WEAR_UNRESOLVED"), current)
    assert "measurement uncertainty" in shown["what_changed"]
