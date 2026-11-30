"""Native local Ollama protocol, entirely mocked; no server or model is started."""

import asyncio
import copy
import json
import sys
from types import SimpleNamespace

import pytest
from test_llm import make_scope, model_decision

from app.llm import (
    MIN_OLLAMA_MEMORY_BYTES,
    OLLAMA_OPTIONS,
    Decision,
    LLMAdapter,
    ModelResourceLimit,
    choose_decision,
    validate_resources,
)

MODEL = "qwen2.5:7b-instruct"
SCOPE = make_scope()
DECISION = model_decision(SCOPE)
ALIASED = model_decision(SCOPE, alias=True)


def reply(content="", calls=None):
    return {
        "message": {"role": "assistant", "content": content, "tool_calls": calls or []},
        "done": True,
        "prompt_eval_count": 11,
        "eval_count": 7,
    }


def tool(name="get_activity_comparison", arguments=None):
    return {
        "function": {
            "name": name,
            "arguments": {"assessment_id": "current"} if arguments is None else arguments,
        }
    }


def required_calls():
    return [tool(), tool("get_confirmed_context")]


class FakeOllama:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    async def chat(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        result = self.script.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


async def test_native_tool_protocol_structured_decision_and_token_metrics_without_api_key():
    client = FakeOllama([reply(calls=required_calls()), reply(json.dumps(ALIASED))])
    snapshot = {
        "comparison": {
            "status": "decrease",
            "reference": {"median": 8000, "count": 14, "start": "private-date"},
            "recent": {"median": 4000, "count": 7},
            "records": ["private-history"],
        },
        "context": {"safety": "none", "name": "private-person", "account_id": "private-account"},
    }
    result = await LLMAdapter("ollama", MODEL, client=client).choose_decision(
        SCOPE, snapshot, consent=True
    )
    assert result["processing_mode"] == "ollama" and result["decision"] == DECISION
    assert result["metrics"]["request_count"] == 2
    assert result["metrics"]["tool_calls"] == 2
    assert result["metrics"]["input_tokens"] == 22
    assert result["metrics"]["output_tokens"] == 14
    assert result["metrics"]["fallback"] is False
    first, second = client.calls
    assert first["model"] == MODEL and first["stream"] is False
    assert all(call["keep_alive"] == 0 for call in client.calls)
    assert all(
        call["options"]
        == {
            "temperature": 0,
            "num_ctx": 2048,
            "num_predict": 256,
            "num_batch": 64,
            "num_thread": 2,
        }
        for call in client.calls
    )
    assert "format" not in first
    assert first["tools"][0]["type"] == "function"
    assert set(first["tools"][0]["function"]) == {"name", "description", "parameters"}
    assert second["format"] == Decision.model_json_schema()
    assistant = second["messages"][-3]
    assert assistant["role"] == "assistant"
    assert {call["function"]["name"] for call in assistant["tool_calls"]} == {
        "get_activity_comparison",
        "get_confirmed_context",
    }
    tool_result = second["messages"][-2]
    assert tool_result["role"] == "tool" and tool_result["tool_name"] == "get_activity_comparison"
    assert json.loads(tool_result["content"])["reference"] == {"median": 8000, "count": 14}
    rendered = json.dumps(client.calls)
    assert all(
        value not in rendered
        for value in (
            "private-date",
            "private-history",
            "private-person",
            "private-account",
            "private-evidence-id",
        )
    )


async def test_declined_consent_and_disabled_backend_do_not_call_ollama():
    client = FakeOllama([])
    result = await LLMAdapter("ollama", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=False
    )
    assert result["processing_mode"] == "model_unavailable"
    assert result["metrics"]["error_code"] == "CONSENT_DECLINED"
    result = await LLMAdapter("disabled", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["metrics"]["error_code"] == "MODEL_DISABLED"
    assert not client.calls


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://example.com:11434",
        "http://localhost.evil:11434",
        "http://0.0.0.0:11434",
        "http://127.0.0.1:11434/api/chat",
        "http://user:secret@127.0.0.1:11434",
        "http://127.0.0.1:11434?redirect=elsewhere",
        "http://127.0.0.1",
        "file:///tmp/ollama",
    ],
)
async def test_direct_adapter_rejects_nonloopback_or_ambiguous_endpoints(endpoint):
    client = FakeOllama([])
    result = await LLMAdapter(
        "ollama", MODEL, client=client, ollama_base_url=endpoint
    ).choose_decision(SCOPE, {}, consent=True)
    assert result["processing_mode"] == "model_unavailable"
    assert result["metrics"]["request_count"] == 0 and not client.calls


async def test_owned_sdk_client_disables_proxies_redirects_and_closes_transport(monkeypatch):
    client = FakeOllama([reply(calls=required_calls()), reply(json.dumps(ALIASED))])
    constructor, closed = [], []

    async def close():
        closed.append(True)

    client._client = SimpleNamespace(aclose=close)

    def make_client(**kwargs):
        constructor.append(kwargs)
        return client

    monkeypatch.setitem(sys.modules, "ollama", SimpleNamespace(AsyncClient=make_client))
    monkeypatch.setattr("app.llm.local_memory_bytes", lambda: 32 * 1024**3)
    result = await choose_decision(
        SCOPE,
        {},
        consent=True,
        backend="ollama",
        model=MODEL,
        ollama_base_url="http://[::1]:11434/",
        timeout=120,
    )
    assert result["processing_mode"] == "ollama"
    assert constructor == [
        {
            "host": "http://[::1]:11434",
            "timeout": 120,
            "trust_env": False,
            "follow_redirects": False,
        }
    ]
    assert closed == [True]


@pytest.mark.parametrize("memory", [None, 8 * 1024**3, 0, True, "unknown"])
async def test_unknown_or_insufficient_ram_blocks_owned_sdk_creation(monkeypatch, memory):
    constructors = []

    def forbidden_constructor(**kwargs):
        constructors.append(kwargs)
        raise AssertionError("SDK creation must be blocked before any model activity")

    monkeypatch.setattr("app.llm.local_memory_bytes", lambda: memory)
    monkeypatch.setitem(sys.modules, "ollama", SimpleNamespace(AsyncClient=forbidden_constructor))
    result = await LLMAdapter("ollama", MODEL).choose_decision(SCOPE, {}, consent=True)
    assert result["decision"] is None
    assert result["processing_mode"] == "model_unavailable"
    assert result["metrics"]["error_code"] == "MODEL_RESOURCE_LIMIT"
    assert result["metrics"]["request_count"] == 0
    assert not constructors


def test_resource_preflight_is_injectable_and_threshold_is_explicit():
    assert validate_resources(lambda: MIN_OLLAMA_MEMORY_BYTES) == MIN_OLLAMA_MEMORY_BYTES
    with pytest.raises(ModelResourceLimit):
        validate_resources(lambda: MIN_OLLAMA_MEMORY_BYTES - 1)
    with pytest.raises(ModelResourceLimit):
        validate_resources(lambda: None)


async def test_mock_clients_bypass_hardware_probe(monkeypatch):
    def forbidden_probe():
        raise AssertionError("Injected clients must not probe the host")

    monkeypatch.setattr("app.llm.local_memory_bytes", forbidden_probe)
    client = FakeOllama([reply(calls=required_calls()), reply(json.dumps(ALIASED))])
    result = await LLMAdapter("ollama", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["processing_mode"] == "ollama"


async def test_only_one_ollama_interaction_can_run_across_adapter_instances():
    entered, release = asyncio.Event(), asyncio.Event()

    class PausedClient(FakeOllama):
        async def chat(self, **kwargs):
            if not self.calls:
                entered.set()
                await release.wait()
            return await super().chat(**kwargs)

    first_client = PausedClient([reply(calls=required_calls()), reply(json.dumps(ALIASED))])
    first = asyncio.create_task(
        LLMAdapter("ollama", MODEL, client=first_client).choose_decision(SCOPE, {}, consent=True)
    )
    await asyncio.wait_for(entered.wait(), 1)
    second_client = FakeOllama([])
    try:
        busy = await LLMAdapter("ollama", MODEL, client=second_client).choose_decision(
            SCOPE, {}, consent=True
        )
        assert busy["metrics"]["error_code"] == "MODEL_BUSY"
        assert busy["metrics"]["request_count"] == 0 and not second_client.calls
        assert busy["decision"] is None
    finally:
        release.set()
        completed = await asyncio.wait_for(first, 1)
    assert completed["processing_mode"] == "ollama"
    third_client = FakeOllama([reply(calls=required_calls()), reply(json.dumps(ALIASED))])
    third = await LLMAdapter("ollama", MODEL, client=third_client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert third["processing_mode"] == "ollama"


async def test_failed_interaction_releases_lock_without_model_retry():
    failing = FakeOllama([RuntimeError("synthetic failure")])
    result = await LLMAdapter("ollama", MODEL, client=failing).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["processing_mode"] == "model_unavailable"
    assert len(failing.calls) == 1
    next_client = FakeOllama([reply(calls=required_calls()), reply(json.dumps(ALIASED))])
    next_result = await LLMAdapter("ollama", MODEL, client=next_client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert next_result["processing_mode"] == "ollama"
    assert all(call["options"] == OLLAMA_OPTIONS for call in next_client.calls)


@pytest.mark.parametrize(
    "call",
    [
        tool("write_plan"),
        tool(arguments={"assessment_id": "another-user"}),
        tool(arguments={"assessment_id": "current", "extra": True}),
        tool("get_guidance", {"action_id": "easy_walk_5m"}),
    ],
)
async def test_unknown_tools_foreign_ids_extra_arguments_and_ineligible_guidance_fail_closed(call):
    client = FakeOllama([reply(calls=[call])])
    result = await LLMAdapter("ollama", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["decision"] is None and result["metrics"]["fallback"] is True
    assert len(client.calls) == 1


async def test_plain_final_response_cannot_skip_required_tool_inspection():
    client = FakeOllama([reply(json.dumps(ALIASED)), reply(json.dumps(ALIASED))])
    result = await LLMAdapter("ollama", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["processing_mode"] == "model_unavailable"
    assert result["metrics"]["tool_calls"] == 0 and result["metrics"]["repair_count"] == 1
    assert all("format" not in call for call in client.calls)


async def test_invalid_json_can_be_repaired_once_within_three_steps():
    client = FakeOllama(
        [reply(calls=required_calls()), reply("not JSON"), reply(json.dumps(ALIASED))]
    )
    result = await LLMAdapter("ollama", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["processing_mode"] == "ollama"
    assert result["metrics"]["request_count"] == 3 and result["metrics"]["repair_count"] == 1
    assert client.calls[2]["format"] == Decision.model_json_schema()


@pytest.mark.parametrize(
    "field,value",
    [
        ("question_id", "invented"),
        ("candidate_id", "invented"),
        ("evidence_ids", ["invented"]),
        ("status", "offer_plan"),
    ],
)
async def test_structured_output_cannot_override_server_ids_or_safety(field, value):
    proposed = {**ALIASED, field: value}
    client = FakeOllama(
        [reply(calls=required_calls()), reply(json.dumps(proposed)), reply(json.dumps(proposed))]
    )
    result = await LLMAdapter("ollama", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["processing_mode"] == "model_unavailable"
    assert result["decision"] is None and result["metrics"]["repair_count"] == 1


async def test_tool_and_response_budgets_are_shared_across_native_chat_turns():
    client = FakeOllama(
        [
            reply(calls=[tool(), tool()]),
            reply(calls=[tool(), tool()]),
            reply(calls=required_calls()),
        ]
    )
    result = await LLMAdapter("ollama", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["processing_mode"] == "model_unavailable"
    assert result["metrics"]["tool_calls"] == 4
    assert result["metrics"]["request_count"] == len(client.calls) == 3


@pytest.mark.parametrize(
    "failure", [TimeoutError("private timeout details"), RuntimeError("private exception details")]
)
async def test_local_model_failure_returns_sanitized_deterministic_fallback(failure):
    client = FakeOllama([failure])
    result = await LLMAdapter("ollama", MODEL, client=client).choose_decision(
        SCOPE, {}, consent=True
    )
    assert result["processing_mode"] == "model_unavailable"
    assert result["decision"] is None
    assert "private timeout details" not in json.dumps(result)
    assert "private exception details" not in json.dumps(result)


async def test_missing_model_is_unconfigured_without_attempting_chat():
    client = FakeOllama([])
    result = await LLMAdapter("ollama", "", client=client).choose_decision(SCOPE, {}, consent=True)
    assert result["metrics"]["error_code"] == "MODEL_UNCONFIGURED"
    assert not client.calls
