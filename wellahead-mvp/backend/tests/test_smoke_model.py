"""Offline smoke-runner tests: every model and resource probe is injected."""

import asyncio
import importlib.util
import json
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def smoke(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[2] / "scripts" / "smoke_model.py"
    spec = importlib.util.spec_from_file_location("wellahead_smoke_model_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setenv("ALLOW_MODEL_SMOKE", "yes")
    monkeypatch.setattr(
        module,
        "Settings",
        lambda: SimpleNamespace(
            llm_backend="ollama",
            llm_model="qwen2.5:7b-instruct",
            llm_api_key="",
            ollama_base_url="http://127.0.0.1:11434",
            llm_timeout_seconds=20,
        ),
    )
    monkeypatch.setattr(module, "validate_resources", lambda: 16 * 1024**3)
    return module, tmp_path / "model-smoke.json"


def mocked_adapter(module, monkeypatch, output, modes):
    calls = []

    class Adapter:
        def __init__(self, *args, **kwargs):
            assert kwargs["timeout"] == 20
            assert kwargs["ollama_base_url"] == "http://127.0.0.1:11434"

        async def choose_decision(self, scope, *, consent):
            assert consent is True
            assert not {"decision", "canonical", "expected_status", "reference"} & set(scope)
            # Before every call, a valid atomic progress report already exists.
            progress = json.loads(output.read_text())
            assert progress["in_progress"] is not None
            assert len(progress["results"]) == len(calls)
            mode = modes[len(calls)]
            selected = select_for_test(scope, practical_first=mode == "practical_first")
            calls.append(selected["status"])
            if mode == "interrupt":
                raise asyncio.CancelledError
            if mode == "exception":
                raise RuntimeError("DO_NOT_SAVE_CREDENTIAL_OR_PROMPT")
            return {
                "decision": selected,
                "processing_mode": "model_unavailable" if mode == "fallback" else "ollama",
                "metrics": {
                    "request_count": 2,
                    "tool_calls": 0 if mode == "no_tools" else 2,
                    "tool_names": []
                    if mode == "no_tools"
                    else ["get_activity_comparison", "get_confirmed_context"],
                    "fallback": mode == "fallback",
                    "repair_count": 0,
                    "prompt": "DO_NOT_SAVE_CREDENTIAL_OR_PROMPT",
                },
                "raw_response": "DO_NOT_SAVE_CREDENTIAL_OR_PROMPT",
            }

    monkeypatch.setattr(module, "LLMAdapter", Adapter)
    return calls


def select_for_test(scope, *, practical_first=False):
    """Injected fake strategy, separate from production scope construction and rendering."""
    question = None
    candidate = None
    if scope["questions"]:
        question = next(
            (
                item
                for item in scope["questions"]
                if practical_first and item["id"] == "practical_barrier"
            ),
            scope["questions"][0],
        )
        status = "question"
        reason = (
            "WEAR_UNRESOLVED"
            if question["id"] == "wear_context"
            else "PRACTICAL_CONTEXT_UNRESOLVED"
        )
    elif scope["candidates"]:
        candidate = scope["candidates"][0]
        status, reason = "offer_plan", "ELIGIBLE_SMALL_PLAN"
    else:
        status, reason = "defer", "WEAR_UNRESOLVED"
    return {
        "status": status,
        "question_id": question["id"] if question else None,
        "candidate_id": candidate["id"] if candidate else None,
        "reason_code": reason,
        "evidence_ids": [scope["comparison"]["id"]],
        "guidance_ids": candidate["guidance_ids"] if candidate else [],
    }


async def test_default_runs_only_unresolved_branch_and_cannot_pass_full_gate(smoke, monkeypatch):
    module, output = smoke
    calls = mocked_adapter(module, monkeypatch, output, ["pass"])
    assert await module.main(["--output", str(output)]) == 0
    report = json.loads(output.read_text())
    assert calls == ["question"]
    assert report["gate"] == "NOT_RUN"
    assert report["selected_cases"] == ["unresolved_wear"]
    assert report["skipped_cases"] == ["usual_wear_busy_week", "less_device_wear"]
    assert report["pending_cases"] == []
    assert stat.S_IMODE(output.stat().st_mode) == 0o600


async def test_all_aborts_immediately_after_first_fallback(smoke, monkeypatch):
    module, output = smoke
    calls = mocked_adapter(module, monkeypatch, output, ["fallback"])
    assert await module.main(["--case", "all", "--output", str(output)]) == 1
    report = json.loads(output.read_text())
    assert calls == ["question"]
    assert report["gate"] == "FAIL"
    assert report["results"][0]["metrics"]["fallback"] is True
    assert report["skipped_cases"] == ["usual_wear_busy_week", "less_device_wear"]
    assert report["pending_cases"] == []


async def test_all_preserves_earlier_success_when_second_branch_fails(smoke, monkeypatch):
    module, output = smoke
    calls = mocked_adapter(module, monkeypatch, output, ["pass", "fallback"])
    assert await module.main(["--case", "all", "--output", str(output)]) == 1
    report = json.loads(output.read_text())
    assert calls == ["question", "offer_plan"]
    assert [result["passed"] for result in report["results"]] == [True, False]
    assert report["gate"] == "FAIL"
    assert report["skipped_cases"] == ["less_device_wear"]


async def test_all_three_validated_cases_are_required_for_pass(smoke, monkeypatch):
    module, output = smoke
    calls = mocked_adapter(module, monkeypatch, output, ["pass", "pass", "pass"])
    assert await module.main(["--case", "all", "--output", str(output)]) == 0
    report = json.loads(output.read_text())
    assert calls == ["question", "offer_plan", "defer"]
    assert report["gate"] == "PASS"
    assert report["skipped_cases"] == []


async def test_matching_decision_without_tools_cannot_pass(smoke, monkeypatch):
    module, output = smoke
    mocked_adapter(module, monkeypatch, output, ["no_tools"])
    assert await module.main(["--output", str(output)]) == 1
    report = json.loads(output.read_text())
    assert report["results"][0]["decision_valid"] is True
    assert report["results"][0]["passed"] is False
    assert report["gate"] == "FAIL"


async def test_no_opt_in_prevents_settings_probe_or_adapter_creation(smoke, monkeypatch):
    module, output = smoke
    monkeypatch.delenv("ALLOW_MODEL_SMOKE", raising=False)

    def forbidden(*args, **kwargs):
        raise AssertionError("Opt-in must precede any configuration or resource/model work")

    monkeypatch.setattr(module, "Settings", forbidden)
    monkeypatch.setattr(module, "validate_resources", forbidden)
    monkeypatch.setattr(module, "LLMAdapter", forbidden)
    with pytest.raises(SystemExit, match="ALLOW_MODEL_SMOKE"):
        await module.main(["--output", str(output)])
    assert not output.exists()


async def test_resource_preflight_blocks_before_adapter_and_reports_not_run(smoke, monkeypatch):
    module, output = smoke

    def blocked():
        raise module.ModelResourceLimit()

    def forbidden(*args, **kwargs):
        raise AssertionError("Low-memory preflight must prevent adapter creation")

    monkeypatch.setattr(module, "validate_resources", blocked)
    monkeypatch.setattr(module, "LLMAdapter", forbidden)
    assert await module.main(["--case", "all", "--output", str(output)]) == 1
    report = json.loads(output.read_text())
    assert report["gate"] == "NOT_RUN"
    assert report["preflight"] == {"status": "BLOCKED", "error_code": "MODEL_RESOURCE_LIMIT"}
    assert report["results"] == []
    assert set(report["skipped_cases"]) == set(module.CASE_NAMES)


async def test_interruption_preserves_incremental_report_without_false_gate_pass(
    smoke, monkeypatch
):
    module, output = smoke
    calls = mocked_adapter(module, monkeypatch, output, ["pass", "interrupt"])
    with pytest.raises(asyncio.CancelledError):
        await module.main(["--case", "all", "--output", str(output)])
    report = json.loads(output.read_text())
    assert calls == ["question", "offer_plan"]
    assert report["gate"] == "NOT_RUN"
    assert report["interrupted"] is True
    assert len(report["results"]) == 1
    assert report["results"][0]["passed"] is True
    assert report["skipped_cases"] == ["usual_wear_busy_week", "less_device_wear"]
    assert report["in_progress"] is None


async def test_report_strips_raw_response_prompt_and_internal_ids(smoke, monkeypatch):
    module, output = smoke
    mocked_adapter(module, monkeypatch, output, ["exception"])
    assert await module.main(["--case", "all", "--output", str(output)]) == 1
    saved = output.read_text()
    assert "DO_NOT_SAVE" not in saved
    assert "comparison:" not in saved
    assert "candidate:" not in saved
    assert "daily:synthetic" not in saved
    assert json.loads(saved)["results"][0]["metrics"]["error_code"] == "MODEL_UNAVAILABLE"


@pytest.mark.parametrize("specific_key", ["fictional-gemini-key", ""])
async def test_gemini_key_selection_and_cloud_path_skip_local_memory_probe(
    smoke, monkeypatch, specific_key
):
    module, output = smoke
    settings = module.Settings()
    settings.llm_backend = "gemini"
    settings.llm_model = "gemini-3.8-flash"
    settings.gemini_api_key = specific_key
    settings.llm_api_key = "fictional-shared-key"
    monkeypatch.setattr(module, "Settings", lambda: settings)
    calls = []

    def forbidden():
        raise AssertionError("Cloud model smoke must not probe local inference resources")

    class Adapter:
        def __init__(self, backend, model, api_key, **kwargs):
            assert backend == "gemini"
            assert model == "gemini-3.8-flash"
            assert api_key == (specific_key or "fictional-shared-key")

        async def choose_decision(self, scope, *, consent):
            selected = select_for_test(scope)
            calls.append(selected["status"])
            return {
                "decision": selected,
                "processing_mode": "gemini",
                "metrics": {
                    "request_count": 2,
                    "tool_calls": 2,
                    "tool_names": ["get_activity_comparison", "get_confirmed_context"],
                    "fallback": False,
                },
            }

    monkeypatch.setattr(module, "validate_resources", forbidden)
    monkeypatch.setattr(module, "LLMAdapter", Adapter)
    assert await module.main(["--output", str(output)]) == 0
    report = json.loads(output.read_text())
    assert calls == ["question"]
    assert report["preflight"] == {"status": "NOT_APPLICABLE"}
    assert report["gate"] == "NOT_RUN"
    assert report["results"][0]["passed"] is True
    assert "fictional-gemini-key" not in output.read_text()
    assert "fictional-shared-key" not in output.read_text()


async def test_gemini_without_key_exits_before_adapter_creation(smoke, monkeypatch):
    module, output = smoke
    settings = module.Settings()
    settings.llm_backend = "gemini"
    settings.llm_model = "gemini-3.8-flash"
    settings.gemini_api_key = ""
    settings.llm_api_key = ""
    monkeypatch.setattr(module, "Settings", lambda: settings)

    def forbidden(*args, **kwargs):
        raise AssertionError("Missing cloud credentials must prevent adapter creation")

    monkeypatch.setattr(module, "LLMAdapter", forbidden)
    with pytest.raises(SystemExit, match="GEMINI_API_KEY"):
        await module.main(["--output", str(output)])
    assert not output.exists()


async def test_smoke_accepts_practical_first_model_strategy_without_an_expected_answer(
    smoke, monkeypatch
):
    module, output = smoke
    mocked_adapter(module, monkeypatch, output, ["practical_first"])
    assert await module.main(["--output", str(output)]) == 0
    report = json.loads(output.read_text())
    assert report["results"][0]["question_id"] == "practical_barrier"
    assert report["results"][0]["decision_valid"] is True
    assert report["results"][0]["reference_match"] is True
    assert report["gate"] == "NOT_RUN"
    assert report["policy_version"] == module.POLICY_VERSION
    assert report["prompt_policy_version"] == module.PROMPT_VERSION
