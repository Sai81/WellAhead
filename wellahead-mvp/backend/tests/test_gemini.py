"""Manual Gemini SDK orchestration with synthetic responses and no live API calls."""

import json
from types import SimpleNamespace

import pytest
from google import genai
from google.genai import types
from test_llm import make_scope, model_decision

from app.llm import Decision, LLMAdapter

MODEL = "configured-gemini-model"
SCOPE = make_scope()
DECISION = model_decision(SCOPE)
ALIASED = model_decision(SCOPE, alias=True)


def call(name="get_activity_comparison", args=None, identifier="synthetic-call-1"):
    return types.FunctionCall(
        name=name, args={"assessment_id": "current"} if args is None else args, id=identifier
    )


def reply(text=None, calls=None):
    parts = [
        types.Part(function_call=function, thought_signature=b"synthetic-signature")
        for function in calls or []
    ]
    if text is not None:
        parts.append(types.Part.from_text(text=text))
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=parts))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=11, candidates_token_count=7
        ),
    )


def required_calls():
    return [call(), call("get_confirmed_context")]


class FakeGemini:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self.generate_content))

    async def generate_content(self, **kwargs):
        # Freeze the list, preserving the original signed Content objects.
        self.calls.append({**kwargs, "contents": list(kwargs["contents"])})
        result = self.script.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def rendered_calls(client):
    return json.dumps(
        [
            {
                "model": item["model"],
                "config": item["config"].model_dump(mode="json", exclude_none=True),
                "contents": [
                    content.model_dump(mode="json", exclude_none=True)
                    for content in item["contents"]
                ],
            }
            for item in client.calls
        ]
    )


async def test_manual_function_protocol_preserves_signatures_ids_and_usage():
    first_reply = reply(calls=required_calls())
    client = FakeGemini([first_reply, reply(json.dumps(ALIASED))])
    snapshot = {
        "comparison": {
            "status": "decrease",
            "reference": {"count": 14, "median": 8000, "start": "private-date"},
            "recent": {"count": 7, "median": 4000},
            "records": ["private-history"],
        },
        "context": {"safety": "none", "account_id": "private-account", "name": "private-person"},
    }
    result = await LLMAdapter("gemini", MODEL, client=client).choose_decision(
        SCOPE, snapshot, consent=True
    )
    assert result["processing_mode"] == "gemini" and result["decision"] == DECISION
    assert result["metrics"]["request_count"] == 2 and result["metrics"]["tool_calls"] == 2
    assert result["metrics"]["input_tokens"] == 22 and result["metrics"]["output_tokens"] == 14
    first, second = client.calls
    assert first["model"] == MODEL
    assert first["config"].automatic_function_calling.disable is True
    assert first["config"].tool_config.function_calling_config.mode == "ANY"
    assert set(first["config"].tool_config.function_calling_config.allowed_function_names) == {
        "get_activity_comparison",
        "get_confirmed_context",
    }
    assert first["config"].response_json_schema is None
    assert (
        first["config"]
        .tools[0]
        .function_declarations[0]
        .parameters_json_schema["additionalProperties"]
        is False
    )
    assert second["config"].automatic_function_calling.disable is True
    assert second["config"].response_mime_type == "application/json"
    assert second["config"].response_json_schema == Decision.model_json_schema()
    assert not second["config"].tools
    assert second["contents"][1] is first_reply.candidates[0].content
    assert second["contents"][1].parts[0].thought_signature == b"synthetic-signature"
    function_result = second["contents"][2].parts[0].function_response
    assert (
        function_result.id == "synthetic-call-1"
        and function_result.name == "get_activity_comparison"
    )
    assert function_result.response["result"]["reference"] == {"count": 14, "median": 8000}
    payloads = rendered_calls(client)
    assert all(
        marker not in payloads
        for marker in (
            "private-date",
            "private-history",
            "private-account",
            "private-person",
            "private-evidence-id",
        )
    )


async def test_consent_declined_and_unconfigured_cloud_never_create_sdk_client(monkeypatch):
    constructors = []

    def forbidden_constructor(**kwargs):
        constructors.append(kwargs)
        raise AssertionError("No SDK client should be created")

    monkeypatch.setattr(genai, "Client", forbidden_constructor)
    declined = await LLMAdapter("gemini", MODEL, "fictional-api-key").choose_decision(
        SCOPE, {}, consent=False
    )
    missing_key = await LLMAdapter("gemini", MODEL).choose_decision(SCOPE, {}, consent=True)
    missing_model = await LLMAdapter("gemini", "", "fictional-api-key").choose_decision(
        SCOPE, {}, consent=True
    )
    assert declined["metrics"]["error_code"] == "CONSENT_DECLINED"
    assert (
        missing_key["metrics"]["error_code"]
        == missing_model["metrics"]["error_code"]
        == "MODEL_UNCONFIGURED"
    )
    assert not constructors


async def test_owned_gemini_client_uses_explicit_key_bounded_retries_and_closes(monkeypatch):
    client = FakeGemini([reply(calls=required_calls()), reply(json.dumps(ALIASED))])
    constructors, closed = [], []

    async def close_async():
        closed.append("async")

    def close_sync():
        closed.append("sync")

    def make_client(**kwargs):
        constructors.append(kwargs)
        return client

    client.aio.aclose = close_async
    client.close = close_sync
    monkeypatch.setattr(genai, "Client", make_client)
    monkeypatch.setattr(
        "app.llm.validate_resources", lambda: pytest.fail("Gemini must not probe local model RAM")
    )
    result = await LLMAdapter("gemini", MODEL, "fictional-api-key", timeout=12).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["processing_mode"] == "gemini"
    assert (
        constructors[0]["api_key"] == "fictional-api-key" and constructors[0]["vertexai"] is False
    )
    options = constructors[0]["http_options"]
    assert options.base_url == "https://generativelanguage.googleapis.com"
    assert options.timeout == 12000 and options.retry_options.attempts == 1
    assert (
        options.client_args
        == options.async_client_args
        == {"trust_env": False, "follow_redirects": False}
    )
    assert closed == ["async", "sync"]


@pytest.mark.parametrize(
    "function",
    [
        call("activate_plan"),
        call(args={"assessment_id": "another-user"}),
        call(args={"assessment_id": "current", "extra": True}),
        call("get_guidance", {"action_id": "easy_walk_5m"}),
    ],
)
async def test_unknown_tool_foreign_assessment_and_ineligible_guidance_fail_closed(function):
    client = FakeGemini([reply(calls=[function])])
    result = await LLMAdapter("gemini", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["decision"] is None and result["metrics"]["fallback"] is True
    assert len(client.calls) == 1


async def test_model_cannot_skip_comparison_or_context_inspection():
    client = FakeGemini([reply(json.dumps(ALIASED)), reply(json.dumps(ALIASED))])
    result = await LLMAdapter("gemini", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["processing_mode"] == "model_unavailable"
    assert result["metrics"]["tool_calls"] == 0 and result["metrics"]["repair_count"] == 1


async def test_invalid_json_is_repaired_once_within_three_responses():
    client = FakeGemini(
        [reply(calls=required_calls()), reply("not JSON"), reply(json.dumps(ALIASED))]
    )
    result = await LLMAdapter("gemini", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["processing_mode"] == "gemini"
    assert result["metrics"]["request_count"] == 3 and result["metrics"]["repair_count"] == 1
    assert client.calls[2]["config"].response_json_schema == Decision.model_json_schema()


@pytest.mark.parametrize(
    "field,value",
    [
        ("question_id", "invented"),
        ("candidate_id", "invented"),
        ("evidence_ids", ["invented"]),
        ("reason_code", "UNSUPPORTED"),
        ("status", "offer_plan"),
    ],
)
async def test_schema_output_cannot_change_server_eligibility_or_ids(field, value):
    proposed = {**ALIASED, field: value}
    client = FakeGemini(
        [reply(calls=required_calls()), reply(json.dumps(proposed)), reply(json.dumps(proposed))]
    )
    result = await LLMAdapter("gemini", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["decision"] is None and result["processing_mode"] == "model_unavailable"
    assert result["metrics"]["request_count"] == 3 and result["metrics"]["repair_count"] == 1


async def test_manual_tool_budget_does_not_allow_sdk_automatic_extra_calls():
    client = FakeGemini([reply(calls=[call(identifier=f"call-{n}") for n in range(5)])])
    result = await LLMAdapter("gemini", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["processing_mode"] == "model_unavailable"
    assert result["metrics"]["tool_calls"] == 4 and len(client.calls) == 1


@pytest.mark.parametrize(
    "failure", [TimeoutError("sensitive timeout details"), RuntimeError("sensitive SDK details")]
)
async def test_provider_failure_returns_only_sanitized_fallback(failure):
    client = FakeGemini([failure])
    result = await LLMAdapter("gemini", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["decision"] is None and result["processing_mode"] == "model_unavailable"
    assert result["metrics"]["error_code"] == (
        "MODEL_TIMEOUT" if isinstance(failure, TimeoutError) else "MODEL_UNAVAILABLE"
    )
    assert "sensitive timeout details" not in json.dumps(result)
    assert "sensitive SDK details" not in json.dumps(result)


async def test_missing_or_ambiguous_model_candidate_fails_closed():
    client = FakeGemini([types.GenerateContentResponse(candidates=[])])
    result = await LLMAdapter("gemini", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["processing_mode"] == "model_unavailable"
    assert result["metrics"]["request_count"] == 1
