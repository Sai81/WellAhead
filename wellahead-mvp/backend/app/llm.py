"""Read-only model decisions, checked against hard constraints without answer substitution.

SDK contract: https://developers.openai.com/api/docs/guides/function-calling
No model is assumed. The caller supplies an owner-scoped immutable snapshot.
"""

import asyncio
import ipaddress
import json
import os
import subprocess
import sys
import threading
import time
from typing import Literal
from urllib.parse import urlparse

import httpx
from openai import AsyncOpenAI
from pydantic import BaseModel, ConfigDict, ValidationError

MIN_OLLAMA_MEMORY_BYTES = 16 * 1024**3
_OLLAMA_INTERACTION_LOCK = threading.Lock()
OLLAMA_OPTIONS = {
    "temperature": 0,
    "num_ctx": 2048,
    "num_predict": 256,
    "num_batch": 64,
    "num_thread": 2,
}


class ModelResourceLimit(Exception):
    code = "MODEL_RESOURCE_LIMIT"

    def __init__(self):
        super().__init__("Local model resources do not meet the application guard.")


class ModelBusy(Exception):
    code = "MODEL_BUSY"


def local_memory_bytes() -> int | None:
    """Read installed RAM without contacting Ollama or loading a model."""
    try:
        if sys.platform == "darwin":
            result = subprocess.run(
                ["/usr/sbin/sysctl", "-n", "hw.memsize"],
                check=True,
                capture_output=True,
                text=True,
                timeout=2,
            )
            amount = int(result.stdout.strip())
        elif sys.platform.startswith("linux"):
            amount = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        else:
            return None
        return amount if amount > 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def validate_resources(memory_probe=None) -> int:
    """Conservative 7B-model app guard; sufficient RAM is not a safety guarantee.

    Pass an offline callable returning bytes (or None) for deterministic tests.
    Unknown hardware fails closed. This helper never contacts a model service.
    """
    try:
        amount = (memory_probe or local_memory_bytes)()
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ModelResourceLimit() from None
    if isinstance(amount, bool) or not isinstance(amount, int) or amount < MIN_OLLAMA_MEMORY_BYTES:
        raise ModelResourceLimit()
    return amount


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    status: Literal["question", "offer_plan", "summary_only", "defer"]
    question_id: str | None
    candidate_id: str | None
    reason_code: str
    evidence_ids: list[str]
    guidance_ids: list[str]


def _tool(name: str, description: str, argument: str = "assessment_id") -> dict:
    return {
        "type": "function",
        "name": name,
        "description": description,
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {argument: {"type": "string"}},
            "required": [argument],
            "additionalProperties": False,
        },
    }


TOOLS = [
    _tool(
        "get_activity_comparison",
        "Read the aggregate activity comparison for assessment_id current.",
    ),
    _tool("get_confirmed_context", "Read confirmed structured context for assessment_id current."),
    _tool(
        "get_applicable_questions",
        "Read applicable unanswered questions for assessment_id current.",
    ),
    _tool(
        "get_eligible_actions", "Read server-approved action candidates for assessment_id current."
    ),
    _tool("get_guidance", "Read approved principle for an eligible action.", "action_id"),
]


PROMPT_VERSION = "wellahead-model-policy-v2"
MODEL_POLICY_VERSION = PROMPT_VERSION
REQUIRED_READS = frozenset({"get_activity_comparison", "get_confirmed_context"})


def _prepare_snapshot(decision_scope, snapshot=None):
    """Expose measured facts and the complete allowed catalog, never a selected answer."""
    snapshot = snapshot or {}
    comparison = decision_scope["comparison"]
    context = decision_scope["context"]
    answers = decision_scope.get("answers", {})
    evidence_aliases = {
        value: f"evidence_{i}" for i, value in enumerate(decision_scope.get("evidence_ids", []))
    }
    candidate_aliases = {
        candidate["id"]: f"candidate_{i}"
        for i, candidate in enumerate(decision_scope.get("candidates", []))
    }
    guidance_ids = list(
        dict.fromkeys(
            [
                *decision_scope.get("guidance_ids", []),
                *[
                    value
                    for candidate in decision_scope.get("candidates", [])
                    for value in candidate.get("guidance_ids", [])
                ],
            ]
        )
    )
    guidance_aliases = {value: f"guidance_{i}" for i, value in enumerate(guidance_ids)}
    allowed_comparison = {
        key: comparison[key]
        for key in (
            "status",
            "percentage_change",
            "below_threshold_count",
            "calculation_version",
            "recent_wear_confirmed",
            "stale",
            "limitations",
        )
        if key in comparison
    }
    for name in ("reference", "recent"):
        if isinstance(comparison.get(name), dict):
            allowed_comparison[name] = {
                key: comparison[name][key]
                for key in ("median", "count", "sample_size")
                if key in comparison[name]
            }
    allowed_comparison["id"] = evidence_aliases.get(comparison.get("id"))
    allowed_comparison["evidence_ids"] = list(evidence_aliases.values())
    allowed_context = {
        key: context[key]
        for key in (
            "adult_confirmed",
            "safety",
            "willing",
            "duration_minutes",
            "wear_context",
            "practical_barrier",
        )
        if key in context
    }
    for name in ("wear_context", "practical_barrier"):
        if name in answers:
            allowed_context[name] = answers[name]
    constraints = {
        key: decision_scope.get("constraints", {}).get(key)
        for key in (
            "question_budget",
            "questions_answered",
            "questions_remaining",
            "clarification_enabled",
            "blocking_facts",
            "unknowns",
            "content_approved",
            "reason_codes",
        )
        if key in decision_scope.get("constraints", {})
    }
    questions = [
        {key: question[key] for key in ("id", "text", "options") if key in question}
        for question in decision_scope.get("questions", [])
    ]
    candidates = [
        {
            "candidate_id": candidate_aliases[candidate["id"]],
            "action_id": candidate["action_id"],
            "duration_minutes": candidate["duration_minutes"],
            "guidance_ids": [
                guidance_aliases[value] for value in candidate.get("guidance_ids", [])
            ],
        }
        for candidate in decision_scope.get("candidates", [])
    ]
    guidance = decision_scope.get("guidance", snapshot.get("guidance", []))
    approved = {
        record["id"]: record["supported_principle"]
        for record in guidance
        if (
            isinstance(record, dict)
            and record.get("id") in guidance_aliases
            and record.get("review_status") == "approved"
            and record.get("reviewer")
            and record.get("reviewed_at")
            and isinstance(record.get("supported_principle"), str)
            and record["supported_principle"].strip()
        )
    }
    guidance_by_action = {}
    for candidate in decision_scope.get("candidates", []):
        ids = candidate.get("guidance_ids", [])
        if ids and all(value in approved for value in ids):
            guidance_by_action[candidate["action_id"]] = {
                "guidance_ids": [guidance_aliases[value] for value in ids],
                "principles": [
                    {"guidance_id": guidance_aliases[value], "supported_principle": approved[value]}
                    for value in ids
                ],
            }
    tool_values = {
        "get_activity_comparison": allowed_comparison,
        "get_confirmed_context": {**allowed_context, "constraints": constraints},
        "get_applicable_questions": questions,
        "get_eligible_actions": candidates,
        "get_guidance": None,
    }
    catalog = {
        "applicable_questions": questions,
        "eligible_candidates": candidates,
        "confirmed_context": allowed_context,
        "constraints": constraints,
        "evidence_ids": list(evidence_aliases.values()),
    }
    instructions = (
        f"Policy {MODEL_POLICY_VERSION}. You are the WellAhead workflow decision maker. "
        "Choose the next step from evidence and confirmed structured context. The catalog is a set of choices, not a recommendation. "
        "Read BOTH get_activity_comparison AND get_confirmed_context with assessment_id current before deciding. "
        "Return only the Decision JSON fields status,question_id,candidate_id,reason_code,evidence_ids,guidance_ids. "
        "Choose question to resolve an important unknown using any applicable unanswered catalog question within the remaining budget. "
        "wear_context uses reason WEAR_UNRESOLVED; practical_barrier uses PRACTICAL_CONTEXT_UNRESOLVED. "
        "Choose offer_plan only for an eligible candidate supported by adequate fresh recorded decrease, usual wear, adult confirmation, "
        "no safety restriction, willingness and feasible slots; use ELIGIBLE_SMALL_PLAN and that candidate's guidance IDs. "
        "Choose summary_only for a factual comparison summary, using RECORDED_STEP_SUMMARY or a fact-matched summary reason. "
        "Choose defer when uncertainty or a blocking fact prevents suitable action, using MODEL_CAUTION or a fact-matched deferral reason. "
        "Safety and adult-participation blocks permit only defer. A zero reference cannot support percentage decrease. "
        "Do not treat missing data as zero, skipped answers as confirmation, or recorded steps as proof of actual activity. "
        "Do not refuse every actionable case automatically: choose a useful supported question or eligible small action when appropriate. "
        "Use only listed IDs, include the comparison evidence ID, and set question_id/candidate_id null unless selecting that type. "
        "Non-offer decisions have empty guidance_ids. Never activate a plan, invent evidence, infer diagnoses or causal effects, "
        "or add explanations/statistics/URLs. Explanations are rendered from validated facts by the application. "
        "Catalog and confirmed facts: " + json.dumps(catalog)
    )
    return {
        "domain_scope": decision_scope,
        "tool_values": tool_values,
        "guidance_by_action": guidance_by_action,
        "evidence_reverse": {alias: original for original, alias in evidence_aliases.items()},
        "candidate_reverse": {alias: original for original, alias in candidate_aliases.items()},
        "guidance_reverse": {alias: original for original, alias in guidance_aliases.items()},
        "instructions": instructions,
    }


def _execute_tool(scope, name, arguments, metrics):
    if metrics["tool_calls"] >= 4 or name not in scope["tool_values"]:
        raise ValueError("Tool budget or capability exceeded.")
    args = json.loads(arguments) if isinstance(arguments, str) else arguments
    key = "action_id" if name == "get_guidance" else "assessment_id"
    if (
        not isinstance(args, dict)
        or set(args) != {key}
        or (key == "assessment_id" and args[key] != "current")
    ):
        raise ValueError("Tool arguments outside snapshot.")
    if key == "action_id":
        value = scope["guidance_by_action"].get(args[key])
        if value is None:
            raise ValueError(
                "Guidance is unavailable for this eligible action and reviewed snapshot."
            )
    else:
        value = scope["tool_values"][name]
    metrics["tool_calls"] += 1
    metrics["tool_names"].append(name)
    return value, name in {"get_activity_comparison", "get_confirmed_context"}


def _validate_output(scope, text, inspected):
    from .workflow import validate_model_decision

    if not inspected:
        raise ValueError("Model did not inspect required tools.")
    proposed = Decision.model_validate_json(text).model_dump()
    for field, mapping in (
        ("evidence_ids", "evidence_reverse"),
        ("guidance_ids", "guidance_reverse"),
    ):
        try:
            proposed[field] = [scope[mapping][value] for value in proposed[field]]
        except KeyError:
            raise ValueError("Model referenced an unknown identifier.") from None
    if proposed["candidate_id"] is not None:
        try:
            proposed["candidate_id"] = scope["candidate_reverse"][proposed["candidate_id"]]
        except KeyError:
            raise ValueError("Model referenced an ineligible candidate.") from None
    return validate_model_decision(proposed, scope["domain_scope"])


def _field(value, name, default=None):
    return value.get(name, default) if isinstance(value, dict) else getattr(value, name, default)


def _loopback_endpoint(value):
    parsed = urlparse(value)
    host = parsed.hostname
    try:
        local = host == "localhost" or ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        local = False
    if (
        not local
        or parsed.scheme not in {"http", "https"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
        or not parsed.port
    ):
        raise ValueError("Ollama must use an explicit loopback endpoint and port.")
    return value.rstrip("/")


class LLMAdapter:
    def __init__(
        self,
        backend: str = "disabled",
        model: str = "",
        api_key: str = "",
        *,
        client=None,
        timeout: float = 20,
        ollama_base_url: str = "http://127.0.0.1:11434",
    ):
        self.backend, self.model, self.api_key = backend, model, api_key
        self.client = client
        self.timeout = timeout
        self.ollama_base_url = ollama_base_url

    async def choose_decision(
        self, scope: dict, snapshot: dict | None = None, *, consent: bool = False
    ) -> dict:
        started = time.monotonic()
        metrics = {
            "request_count": 0,
            "tool_calls": 0,
            "tool_names": [],
            "repair_count": 0,
            "fallback": False,
            "input_tokens": 0,
            "output_tokens": 0,
            "duration_ms": 0,
            "error_code": None,
            "policy_version": MODEL_POLICY_VERSION,
        }
        decision = None
        processing = "model_unavailable"
        if not consent or self.backend not in {"openai", "ollama", "gemini"}:
            metrics["error_code"] = "CONSENT_DECLINED" if not consent else "MODEL_DISABLED"
        elif not self.model or (
            self.backend in {"openai", "gemini"} and not self.api_key and self.client is None
        ):
            metrics.update(fallback=True, error_code="MODEL_UNCONFIGURED")
            processing = "model_unavailable"
        else:
            try:
                async with asyncio.timeout(self.timeout):
                    decision = await self._run(scope, snapshot, metrics)
                processing = self.backend
            except (ModelResourceLimit, ModelBusy) as error:
                metrics.update(fallback=True, error_code=error.code)
                processing = "model_unavailable"
            except Exception as error:  # noqa: BLE001 - provider boundary must always return a safe fallback
                # SDK and validation exceptions can include prompt/payload details;
                # retain only this fixed category, never str(exception).
                category = {
                    400: "MODEL_REQUEST_REJECTED",
                    401: "MODEL_AUTHENTICATION_FAILED",
                    403: "MODEL_AUTHENTICATION_FAILED",
                    404: "MODEL_NOT_FOUND",
                    429: "MODEL_RATE_LIMITED",
                    503: "MODEL_PROVIDER_UNAVAILABLE",
                }.get(getattr(error, "code", None), "MODEL_UNAVAILABLE")
                if isinstance(error, (TimeoutError, httpx.TimeoutException)):
                    category = "MODEL_TIMEOUT"
                elif isinstance(error, (ValueError, ValidationError)):
                    category = "MODEL_INVALID_DECISION"
                metrics.update(fallback=True, error_code=category)
                processing = "model_unavailable"
        metrics["duration_ms"] = round((time.monotonic() - started) * 1000)
        return {"decision": decision, "metrics": metrics, "processing_mode": processing}

    async def _run(self, decision_scope, snapshot, metrics):
        scope = _prepare_snapshot(decision_scope, snapshot)
        if self.backend == "ollama":
            return await self._run_ollama(scope, metrics)
        if self.backend == "gemini":
            return await self._run_gemini(scope, metrics)
        return await self._run_openai(scope, metrics)

    async def _run_gemini(self, scope, metrics):
        """Manual SDK function handling; automatic execution is always disabled.

        https://ai.google.dev/gemini-api/docs/generate-content/function-calling
        """
        from google import genai
        from google.genai import types

        client = self.client or genai.Client(
            api_key=self.api_key,
            vertexai=False,
            http_options=types.HttpOptions(
                base_url="https://generativelanguage.googleapis.com",
                timeout=max(1, int(self.timeout * 1000)),
                retry_options=types.HttpRetryOptions(attempts=1),
                client_args={"trust_env": False, "follow_redirects": False},
                async_client_args={"trust_env": False, "follow_redirects": False},
            ),
        )
        declarations = [
            types.FunctionDeclaration(
                name=tool["name"],
                description=tool["description"],
                parameters_json_schema=tool["parameters"],
            )
            for tool in TOOLS
        ]
        contents = [
            types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text="Review the current assessment within server eligibility and evidence limits."
                    )
                ],
            )
        ]
        inspected = False
        read_tools = set()
        try:
            for step in range(3):
                config = {
                    "system_instruction": scope["instructions"],
                    "temperature": 0,
                    "max_output_tokens": 1024,
                    "candidate_count": 1,
                    "automatic_function_calling": types.AutomaticFunctionCallingConfig(
                        disable=True
                    ),
                }
                if self.model.startswith(("gemini-3", "gemini-4")):
                    config["thinking_config"] = types.ThinkingConfig(thinking_level="low")
                elif self.model.startswith("gemini-2.5-flash"):
                    config["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
                if inspected:
                    # Separate the decision phase from tool invocation; no write tool exists.
                    config["response_mime_type"] = "application/json"
                    config["response_json_schema"] = Decision.model_json_schema()
                else:
                    config["tools"] = [types.Tool(function_declarations=declarations)]
                    config["tool_config"] = types.ToolConfig(
                        function_calling_config=types.FunctionCallingConfig(
                            mode="ANY",
                            allowed_function_names=sorted(REQUIRED_READS - read_tools),
                        )
                    )
                metrics["request_count"] += 1
                response = await client.aio.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=types.GenerateContentConfig(**config),
                )
                usage = _field(response, "usage_metadata")
                metrics["input_tokens"] += _field(usage, "prompt_token_count", 0) or 0
                metrics["output_tokens"] += _field(usage, "candidates_token_count", 0) or 0
                candidates = _field(response, "candidates", []) or []
                if len(candidates) != 1:
                    raise ValueError("Model returned no unambiguous candidate.")
                content = _field(candidates[0], "content")
                if content is None:
                    raise ValueError("Model returned no content.")
                parts = _field(content, "parts", []) or []
                calls = [
                    _field(part, "function_call") for part in parts if _field(part, "function_call")
                ]
                # Preserve original parts and thought signatures, never reconstruct this turn.
                contents.append(content)
                if calls:
                    responses = []
                    for call in calls:
                        name = _field(call, "name")
                        value, did_inspect = _execute_tool(
                            scope, name, _field(call, "args"), metrics
                        )
                        if did_inspect:
                            read_tools.add(name)
                        inspected = REQUIRED_READS.issubset(read_tools)
                        responses.append(
                            types.Part(
                                function_response=types.FunctionResponse(
                                    name=name, response={"result": value}, id=_field(call, "id")
                                )
                            )
                        )
                    contents.append(types.Content(role="user", parts=responses))
                    continue
                text = "".join(
                    _field(part, "text", "") or ""
                    for part in parts
                    if not _field(part, "thought", False)
                )
                try:
                    return _validate_output(scope, text, inspected)
                except (ValueError, ValidationError):
                    if metrics["repair_count"] >= 1 or step == 2:
                        raise
                    metrics["repair_count"] += 1
                    correction = (
                        "Read BOTH get_activity_comparison AND get_confirmed_context with assessment_id current before any decision."
                        if not inspected
                        else "Repair the Decision JSON and choose a valid next step from the facts and available choices; no invented IDs or fields."
                    )
                    contents.append(
                        types.Content(role="user", parts=[types.Part.from_text(text=correction)])
                    )
            raise ValueError("Model response budget exhausted.")
        finally:
            if self.client is None:
                await client.aio.aclose()
                client.close()

    async def _run_openai(self, scope, metrics):
        client = self.client or AsyncOpenAI(
            api_key=self.api_key, timeout=self.timeout, max_retries=0
        )
        inputs = [
            {
                "role": "user",
                "content": "Review the current assessment within server eligibility and evidence limits.",
            }
        ]
        inspected = False
        read_tools = set()
        try:
            for step in range(3):
                metrics["request_count"] += 1
                response = await client.responses.create(
                    model=self.model,
                    instructions=scope["instructions"],
                    input=inputs,
                    tools=TOOLS,
                    tool_choice={"type": "function", "name": sorted(REQUIRED_READS - read_tools)[0]}
                    if not inspected
                    else "none",
                    parallel_tool_calls=False,
                    max_output_tokens=600,
                    store=False,
                    text={
                        "format": {
                            "type": "json_schema",
                            "name": "decision",
                            "strict": True,
                            "schema": Decision.model_json_schema(),
                        }
                    },
                )
                usage = getattr(response, "usage", None)
                if usage:
                    metrics["input_tokens"] += getattr(usage, "input_tokens", 0) or 0
                    metrics["output_tokens"] += getattr(usage, "output_tokens", 0) or 0
                outputs = getattr(response, "output", [])
                calls = [item for item in outputs if getattr(item, "type", None) == "function_call"]
                inputs.extend(
                    item.model_dump(exclude_none=True) if hasattr(item, "model_dump") else item
                    for item in outputs
                )
                if calls:
                    for call in calls:
                        name = call.name
                        value, did_inspect = _execute_tool(scope, name, call.arguments, metrics)
                        if did_inspect:
                            read_tools.add(name)
                        inspected = REQUIRED_READS.issubset(read_tools)
                        inputs.append(
                            {
                                "type": "function_call_output",
                                "call_id": call.call_id,
                                "output": json.dumps(value),
                            }
                        )
                    continue
                try:
                    return _validate_output(scope, response.output_text, inspected)
                except (ValueError, ValidationError):
                    if metrics["repair_count"] >= 1 or step == 2:
                        raise
                    metrics["repair_count"] += 1
                    inputs.append(
                        {
                            "role": "user",
                            "content": "Repair the Decision JSON and choose a valid next step from the facts and available choices; no invented IDs or fields.",
                        }
                    )
            raise ValueError("Model response budget exhausted.")
        finally:
            if self.client is None:
                await client.close()

    async def _run_ollama(self, scope, metrics):
        if not _OLLAMA_INTERACTION_LOCK.acquire(blocking=False):
            raise ModelBusy()
        try:
            return await self._ollama_interaction(scope, metrics)
        finally:
            _OLLAMA_INTERACTION_LOCK.release()

    async def _ollama_interaction(self, scope, metrics):
        endpoint = _loopback_endpoint(self.ollama_base_url)
        if self.client is None:
            validate_resources()
            from ollama import AsyncClient

            client = AsyncClient(
                host=endpoint, timeout=self.timeout, trust_env=False, follow_redirects=False
            )
        else:
            client = self.client
        native_tools = [
            {
                "type": "function",
                "function": {key: tool[key] for key in ("name", "description", "parameters")},
            }
            for tool in TOOLS
        ]
        messages = [
            {
                "role": "system",
                "content": scope["instructions"]
                + " Before answering, call BOTH get_activity_comparison AND get_confirmed_context with assessment_id current. Never answer before both reads.",
            },
            {
                "role": "user",
                "content": "Review the current assessment using the available read-only tools.",
            },
        ]
        inspected = False
        read_tools = set()
        try:
            for step in range(3):
                metrics["request_count"] += 1
                request = {
                    "model": self.model,
                    "messages": messages,
                    "tools": native_tools,
                    "stream": False,
                    "keep_alive": 0,
                    "options": dict(OLLAMA_OPTIONS),
                }
                # JSON grammar can suppress native tool calls. Apply it only after inspection.
                if inspected:
                    request["format"] = Decision.model_json_schema()
                response = await client.chat(**request)
                metrics["input_tokens"] += _field(response, "prompt_eval_count", 0) or 0
                metrics["output_tokens"] += _field(response, "eval_count", 0) or 0
                message = _field(response, "message")
                if message is None:
                    raise ValueError("Model returned no assistant message.")
                calls = _field(message, "tool_calls", []) or []
                content = _field(message, "content", "") or ""
                if hasattr(message, "model_dump"):
                    assistant = message.model_dump(exclude_none=True)
                else:
                    assistant = {"role": "assistant", "content": content}
                    if calls:
                        assistant["tool_calls"] = [
                            call.model_dump(exclude_none=True)
                            if hasattr(call, "model_dump")
                            else call
                            for call in calls
                        ]
                messages.append(assistant)
                if calls:
                    for call in calls:
                        function = _field(call, "function")
                        name, arguments = _field(function, "name"), _field(function, "arguments")
                        value, did_inspect = _execute_tool(scope, name, arguments, metrics)
                        if did_inspect:
                            read_tools.add(name)
                        inspected = REQUIRED_READS.issubset(read_tools)
                        messages.append(
                            {"role": "tool", "tool_name": name, "content": json.dumps(value)}
                        )
                    continue
                try:
                    return _validate_output(scope, content, inspected)
                except (ValueError, ValidationError):
                    if metrics["repair_count"] >= 1 or step == 2:
                        raise
                    metrics["repair_count"] += 1
                    correction = (
                        "Read BOTH get_activity_comparison AND get_confirmed_context with assessment_id current before a decision."
                        if not inspected
                        else "Repair the Decision JSON and choose a valid next step from the facts and available choices; no invented IDs or fields."
                    )
                    messages.append({"role": "user", "content": correction})
            raise ValueError("Model response budget exhausted.")
        finally:
            if self.client is None:
                # The SDK owns an HTTPX AsyncClient but exposes no public close method.
                await client._client.aclose()


async def choose_decision(
    scope: dict,
    snapshot: dict | None = None,
    *,
    consent=False,
    backend="disabled",
    model="",
    api_key="",
    client=None,
    ollama_base_url="http://127.0.0.1:11434",
    timeout=20,
) -> dict:
    return await LLMAdapter(
        backend, model, api_key, client=client, ollama_base_url=ollama_base_url, timeout=timeout
    ).choose_decision(scope, snapshot, consent=consent)
