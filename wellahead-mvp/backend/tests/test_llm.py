"""The LLM selects a strategy; server validation constrains authority, not the answer."""

import json
from types import SimpleNamespace

import pytest

from app.llm import PROMPT_VERSION, LLMAdapter
from app.workflow import decision_scope


def make_scope(*, answers=None, safety="none", content_approved=True):
    comparison = {
        "id": "private-evidence-id",
        "today": "2026-11-02",
        "status": "decrease",
        "reference": {"count": 14, "median": 8000, "start": "2026-10-12", "end": "2026-10-25"},
        "recent": {"count": 7, "median": 4000, "start": "2026-10-26", "end": "2026-11-01"},
        "percentage_change": -50,
        "below_threshold_count": 7,
        "limitations": ["Wear is not established by recorded steps."],
    }
    context = {
        "adult_confirmed": True,
        "safety": safety,
        "willing": True,
        "duration_minutes": 5,
        "timezone": "UTC",
        "today": "2026-11-02",
        "availability": [
            {"date": f"2026-11-0{day}", "start": "12:00", "end": "12:30"} for day in (3, 4, 5)
        ],
    }
    return decision_scope(comparison, context, answers or {}, content_approved=content_approved)


def model_decision(scope, *, status="question", question="wear_context", alias=False, reason=None):
    reasons = {
        "question": "WEAR_UNRESOLVED"
        if question == "wear_context"
        else "PRACTICAL_CONTEXT_UNRESOLVED",
        "offer_plan": "ELIGIBLE_SMALL_PLAN",
        "summary_only": "RECORDED_STEP_SUMMARY",
        "defer": "MODEL_CAUTION",
    }
    candidate = scope["candidates"][0] if status == "offer_plan" else None
    return {
        "status": status,
        "question_id": question if status == "question" else None,
        "candidate_id": ("candidate_0" if alias else candidate["id"]) if candidate else None,
        "reason_code": reason or reasons[status],
        "evidence_ids": ["evidence_0" if alias else scope["comparison"]["id"]],
        "guidance_ids": (
            [f"guidance_{i}" for i, _ in enumerate(candidate["guidance_ids"])]
            if alias
            else candidate["guidance_ids"]
        )
        if candidate
        else [],
    }


class Call:
    type = "function_call"

    def __init__(self, name="get_activity_comparison", arguments='{"assessment_id":"current"}'):
        self.call_id, self.name, self.arguments = f"call-{name}", name, arguments

    def model_dump(self, **kwargs):
        return {
            "type": self.type,
            "call_id": self.call_id,
            "name": self.name,
            "arguments": self.arguments,
        }


def response(*, calls=None, text=""):
    return SimpleNamespace(
        output=calls or [],
        output_text=text,
        usage=SimpleNamespace(input_tokens=12, output_tokens=8),
    )


def required_reads():
    return response(calls=[Call(), Call("get_confirmed_context")])


class FakeClient:
    def __init__(self, responses):
        self.script, self.calls = list(responses), []
        self.responses = self

    async def create(self, **kwargs):
        self.calls.append({**kwargs, "input": list(kwargs["input"])})
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


async def test_same_facts_accept_and_preserve_two_different_valid_model_choices():
    scope = make_scope()
    results = []
    for question in ("wear_context", "practical_barrier"):
        selected = model_decision(scope, question=question, alias=True)
        client = FakeClient([required_reads(), response(text=json.dumps(selected))])
        result = await LLMAdapter("openai", "configured", client=client).choose_decision(
            scope, consent=True
        )
        assert result["processing_mode"] == "openai"
        assert result["decision"] == model_decision(scope, question=question)
        assert result["metrics"]["tool_calls"] == 2
        assert set(result["metrics"]["tool_names"]) == {
            "get_activity_comparison",
            "get_confirmed_context",
        }
        assert result["metrics"]["policy_version"] == PROMPT_VERSION
        instructions = client.calls[0]["instructions"]
        assert (
            "Server-permitted decision" not in instructions
            and "expected" not in instructions.lower()
        )
        assert '"question_id": "wear_context"' not in instructions
        assert all(question["id"] in instructions for question in scope["questions"])
        results.append(result["decision"])
    assert results[0] != results[1]


async def test_model_can_choose_offer_or_optional_question_from_same_eligible_facts():
    scope = make_scope(answers={"wear_context": "usual_wear"})
    assert scope["candidates"] and any(q["id"] == "practical_barrier" for q in scope["questions"])
    for status in ("offer_plan", "question"):
        selected = model_decision(scope, status=status, question="practical_barrier", alias=True)
        client = FakeClient([required_reads(), response(text=json.dumps(selected))])
        result = await LLMAdapter("openai", "configured", client=client).choose_decision(
            scope, consent=True
        )
        assert result["decision"] == model_decision(
            scope, status=status, question="practical_barrier"
        )


async def test_both_comparison_and_context_reads_are_required_before_deciding():
    scope = make_scope()
    client = FakeClient(
        [
            response(calls=[Call()]),
            response(calls=[Call("get_confirmed_context")]),
            response(text=json.dumps(model_decision(scope, alias=True))),
        ]
    )
    result = await LLMAdapter("openai", "configured", client=client).choose_decision(
        scope, consent=True
    )
    assert result["processing_mode"] == "openai" and result["metrics"]["request_count"] == 3
    assert client.calls[1]["tool_choice"] == {"type": "function", "name": "get_confirmed_context"}
    no_context = FakeClient(
        [
            response(calls=[Call()]),
            response(text=json.dumps(model_decision(scope, alias=True))),
            response(text=json.dumps(model_decision(scope, alias=True))),
        ]
    )
    unavailable = await LLMAdapter("openai", "configured", client=no_context).choose_decision(
        scope, consent=True
    )
    assert unavailable["decision"] is None and unavailable["processing_mode"] == "model_unavailable"


async def test_declined_or_disabled_returns_no_python_selected_decision():
    client = FakeClient([])
    for backend, consent in (("openai", False), ("disabled", True)):
        result = await LLMAdapter(backend, "configured", client=client).choose_decision(
            make_scope(), consent=consent
        )
        assert result["decision"] is None and result["processing_mode"] == "model_unavailable"
    assert not client.calls


async def test_sensitive_snapshot_values_and_ids_are_not_sent_to_model():
    scope = make_scope()
    scope["comparison"]["records"] = ["private-history"]
    scope["context"].update(
        name="private-person", credentials="secret-key", account_id="private-account"
    )
    client = FakeClient(
        [required_reads(), response(text=json.dumps(model_decision(scope, alias=True)))]
    )
    result = await LLMAdapter("openai", "configured", client=client).choose_decision(
        scope, consent=True
    )
    assert result["decision"]["evidence_ids"] == ["private-evidence-id"]
    rendered = json.dumps(client.calls)
    assert all(
        value not in rendered
        for value in (
            "private-history",
            "private-person",
            "secret-key",
            "private-account",
            "private-evidence-id",
            "2026-10-12",
            "2026-11-03",
        )
    )


@pytest.mark.parametrize(
    "change",
    [
        {"question_id": "invented"},
        {"candidate_id": "invented"},
        {"evidence_ids": ["invented"]},
        {"reason_code": "UNSUPPORTED"},
        {"medical_explanation": "unsupported"},
    ],
)
async def test_invalid_model_ids_fields_and_reasons_produce_no_decision(change):
    scope = make_scope()
    bad = {**model_decision(scope, alias=True), **change}
    client = FakeClient(
        [required_reads(), response(text=json.dumps(bad)), response(text=json.dumps(bad))]
    )
    result = await LLMAdapter("openai", "configured", client=client).choose_decision(
        scope, consent=True
    )
    assert result["decision"] is None and result["metrics"]["repair_count"] == 1


async def test_safety_block_rejects_offer_instead_of_substituting_a_deferral():
    scope = make_scope(safety="present")
    proposed = {
        **model_decision(scope, status="defer", alias=True),
        "status": "offer_plan",
        "candidate_id": "candidate_0",
        "reason_code": "ELIGIBLE_SMALL_PLAN",
    }
    client = FakeClient(
        [required_reads(), response(text=json.dumps(proposed)), response(text=json.dumps(proposed))]
    )
    result = await LLMAdapter("openai", "configured", client=client).choose_decision(
        scope, consent=True
    )
    assert result["decision"] is None


async def test_one_repair_can_return_the_models_revised_valid_choice():
    scope = make_scope()
    client = FakeClient(
        [
            required_reads(),
            response(text="invalid JSON"),
            response(text=json.dumps(model_decision(scope, status="defer", alias=True))),
        ]
    )
    result = await LLMAdapter("openai", "configured", client=client).choose_decision(
        scope, consent=True
    )
    assert result["decision"]["reason_code"] == "MODEL_CAUTION"
    assert result["metrics"]["repair_count"] == 1 and result["metrics"]["request_count"] == 3


@pytest.mark.parametrize(
    "tool", [Call("write_plan"), Call(arguments='{"assessment_id":"other-user"}')]
)
async def test_model_has_no_write_or_cross_owner_tool(tool):
    result = await LLMAdapter(
        "openai", "configured", client=FakeClient([response(calls=[tool])])
    ).choose_decision(make_scope(), consent=True)
    assert result["decision"] is None


async def test_guidance_tool_uses_only_reviewed_frozen_collection():
    scope = make_scope(answers={"wear_context": "usual_wear"})
    guidance_id = scope["candidates"][0]["guidance_ids"][0]
    scope["guidance"] = [
        {
            "id": guidance_id,
            "review_status": "approved",
            "reviewer": "private-reviewer",
            "reviewed_at": "private-date",
            "supported_principle": "Frozen approved principle.",
        }
    ]
    script = [
        required_reads(),
        response(calls=[Call("get_guidance", '{"action_id":"easy_walk_5m"}')]),
        response(text=json.dumps(model_decision(scope, status="offer_plan", alias=True))),
    ]
    client = FakeClient(script)
    result = await LLMAdapter("openai", "configured", client=client).choose_decision(
        scope, consent=True
    )
    assert result["decision"]["status"] == "offer_plan"
    assert "Frozen approved principle" in json.dumps(client.calls)
    assert "private-reviewer" not in json.dumps(client.calls)
    scope["guidance"][0]["review_status"] = "pending_team_review"
    denied = await LLMAdapter(
        "openai", "configured", client=FakeClient(script[:2])
    ).choose_decision(scope, consent=True)
    assert denied["decision"] is None


async def test_four_tool_budget_returns_unavailable_without_a_baseline_answer():
    client = FakeClient([response(calls=[Call() for _ in range(5)])])
    result = await LLMAdapter("openai", "configured", client=client).choose_decision(
        make_scope(), consent=True
    )
    assert result["decision"] is None and result["metrics"]["tool_calls"] == 4
