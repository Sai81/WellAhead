import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import httpx2
import pytest
from conftest import csrf_headers

from app import create_app, llm, reactive
from app.db import transaction
from app.reactive_agent import QUESTIONS_FORMAT, LLMAgent, RuleBasedAgent

ROUTE = "/api/v1/reactive"

QUESTION = {
    "id": "q_steps", "text": "You walked less than usual this week. What got in the way?",
    "options": [{"id": "deadline", "label": "A deadline"}, {"id": "other", "label": "Other"}],
    "allow_free_text": True, "evidence_refs": ["cmp_steps"], "why": "The reason shapes the plan.",
}
UNTIMED = {
    "id": "tip", "date": "2026-11-30", "start": None, "end": None, "repeat": "daily",
    "title": "Take the stairs", "rationale": "Adds steps to a full day.", "evidence_refs": [],
}


def data_in(prompt: str) -> dict:
    """The JSON block of student data inside a reactive prompt."""
    return json.loads(prompt[prompt.index("{"):prompt.rindex("Reply with JSON only")])


def stretch(data: dict, **changes) -> dict:
    start = datetime.fromisoformat(data["free_gaps"][0]["start"])
    return UNTIMED | {
        "id": "stretch", "date": start.date().isoformat(), "start": start.isoformat(),
        "end": (start + timedelta(minutes=10)).isoformat(), "repeat": "once",
        "title": "10-minute stretch break",
    } | changes


class FakeModel:
    """Stands in for llm.ClaudeModel. Each reply is a value, an error to raise, or a function."""

    provider, name = "Test", "fake-model"

    def __init__(self, questions, plan):
        self.replies = {"questions": questions, "plan": plan}
        self.prompts: list[str] = []

    def complete(self, prompt, schema, *, system=None):
        assert system
        self.prompts.append(prompt)
        reply = self.replies["questions" if "questions" in schema["properties"] else "plan"]
        if isinstance(reply, Exception):
            raise reply
        return reply(data_in(prompt)) if callable(reply) else reply


@pytest.fixture
def browser_with(tmp_path, clock):
    def build(model):
        client = create_app({"MODE": "test", "DATA_DIR": tmp_path, "CLOCK": lambda: clock[0],
                             "TESTING": True, "LLM": model}).test_client()
        return client, csrf_headers(client)

    return build


def check_in(client, headers, option="desk"):
    asked = client.post(f"{ROUTE}/diagnose", headers=headers, json={"n_days": 7}).json
    # Each routine offers its own options, so `option` applies where it is offered and the
    # question's own first option stands in everywhere else.
    answers = [
        {"question_id": q["id"],
         "option_id": option if option in {o["id"] for o in q["options"]}
         else q["options"][0]["id"]}
        for q in asked["questions"]
    ]
    planned = client.post(f"{ROUTE}/answer", headers=headers,
                          json={"session_id": asked["session_id"], "answers": answers}).json
    return asked, planned["plan"]


def written_by(client, session_id):
    with transaction(client.application.config["DATABASE"]) as db:
        row = db.execute("SELECT context FROM reactive_sessions WHERE id = ?", (session_id,))
        return json.loads(row.fetchone()["context"])["written_by"]


def test_model_writes_the_check_in_and_its_output_is_still_checked(browser_with):
    def plan(data):
        busy = data["upcoming_calendar"]["days"][1]["busy"][0]["start"]
        clash = stretch(data, id="clash", date=busy[:10], start=busy,
                        end=(datetime.fromisoformat(busy) + timedelta(minutes=10)).isoformat())
        return {"items": [stretch(data), clash]}

    client, headers = browser_with(FakeModel({"questions": [QUESTION]}, plan))
    assert client.get("/api/v1/session").json["assistant"] == {
        "mode": "model", "provider": "Test", "model": "fake-model"}

    asked, planned = check_in(client, headers, "deadline")
    assert asked["questions_source"] == "model"
    assert asked["questions"][0]["text"] == QUESTION["text"]
    assert planned["source"] == "model"
    assert [item["id"] for item in planned["items"]] == ["stretch"]
    assert planned["dropped"] == 1  # the item inside a busy block
    model = {"source": "model", "model": "fake-model"}
    assert written_by(client, asked["session_id"]) == {"questions": model, "plan": model}


def test_only_the_stated_data_reaches_the_model(browser_with):
    model = FakeModel({"questions": [QUESTION]}, lambda data: {"items": [stretch(data)]})
    client, headers = browser_with(model)
    check_in(client, headers, "deadline")
    with client.session_transaction() as session:
        user_id = session["user_id"]

    first, second = (data_in(prompt) for prompt in model.prompts)
    # The privacy notice in the app lists exactly this. Change them together.
    assert set(first) == {"today", "timezone", "n_days", "window", "comparisons", "flagged",
                          "past_calendar", "busiest_days", "evening_busy_days",
                          "context_measures"}
    assert set(second) == {"today", "timezone", "comparisons", "flagged", "answers",
                           "plan_window", "upcoming_calendar", "free_gaps",
                           "context_measures", "preferences"}
    # Context measures go as averages, never day by day.
    assert all("history" not in m and "daily" not in m for m in first["context_measures"])
    assert not any(user_id in prompt for prompt in model.prompts)


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (llm.ModelError("timeout"), "timeout"),
        (RuntimeError("bug in the model client"), "unexpected_error"),
        ("not an object", "wrong_shape"),
        ({"questions": "nope", "items": None}, "wrong_shape"),
        ({"questions": [], "items": []}, "nothing_usable"),
        ({"questions": [{"id": "Bad Id"}, 7], "items": ["x", {"title": "No fields"}]},
         "nothing_usable"),
        ({"questions": [QUESTION | {"text": "Could this be insomnia?"}],
          "items": [UNTIMED | {"title": "Take melatonin before bed"}]}, "nothing_usable"),
    ],
)
def test_unusable_model_replies_fall_back_to_the_rules(browser_with, demo, reply, reason):
    expected_asked, expected_plan = check_in(demo, csrf_headers(demo))
    client, headers = browser_with(FakeModel(reply, reply))

    asked, planned = check_in(client, headers)
    assert asked["questions"] == expected_asked["questions"]
    assert asked["questions_source"] == planned["source"] == "rules"
    assert planned["items"] == expected_plan["items"]
    fallback = {"source": "rules", "fallback_reason": reason}
    assert written_by(client, asked["session_id"]) == {"questions": fallback, "plan": fallback}


def test_unsafe_wording_from_the_model_is_dropped(browser_with):
    def plan(data):
        return {"items": [
            stretch(data),
            UNTIMED | {"id": "pill", "title": "Take melatonin before bed"},
            UNTIMED | {"id": "promise", "rationale": "This is guaranteed to bring it back."},
            UNTIMED | {"id": "link", "rationale": "Read more at https://example.com/sleep"},
            UNTIMED | {"id": "crisis", "rationale": "Better than wanting to hurt myself."},
        ]}

    questions = [QUESTION | {"id": "q_mood", "text": "Is depression keeping you in?"}, QUESTION]
    client, headers = browser_with(FakeModel({"questions": questions}, plan))
    asked, planned = check_in(client, headers, "deadline")
    assert [q["id"] for q in asked["questions"]] == ["q_steps"]
    assert [item["id"] for item in planned["items"]] == ["stretch"]
    assert planned["dropped"] == 4 and planned["source"] == "model"


@pytest.mark.parametrize("direction", ["lower", "higher"])
def test_built_in_wording_passes_the_safety_screen(direction):
    changed = {"flagged": True, "direction": direction, "total_days": 7, "usable_days": 6}
    context = {
        "comparisons": [
            # Steps are measured against the goal and sleep against usual, so both wordings
            # go through the safety screen.
            {"metric": "steps", "recent": 4000, "usual": 6900, "goal": 8000,
             "baseline": 8000, "basis": "goal"} | changed,
            {"metric": "sleep", "recent": 380, "usual": 450, "goal": None,
             "baseline": 450, "basis": "usual"} | changed,
        ],
        "busiest_days": [{"date": "2026-11-24"}], "evening_busy_days": ["2026-11-25"],
        "free_gaps": [], "plan_window": {"start_date": "2026-11-30", "end_date": "2026-12-03"},
    }
    agent = RuleBasedAgent()
    questions = agent.follow_up_questions(context)
    assert len(reactive.validate_questions(questions)) == len(questions) == 2
    for question in questions:
        for option in question["options"]:
            context["answers"] = [{"question_id": q["id"], "option_id": option["id"]}
                                  for q in questions]
            items, dropped = reactive.validate_plan(
                agent.recovery_plan(context), {"days": []}, date(2026, 11, 30), date(2026, 12, 3))
            assert items and dropped == 0


# ---------------------------------------------------------------- the Claude client


def message(*content, stop_reason="end_turn"):
    return httpx2.Response(200, json={
        "id": "msg_1", "type": "message", "role": "assistant", "model": llm.DEFAULT_MODEL,
        "content": list(content), "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    })


def text(value):
    return {"type": "text", "text": value}


THINKING = {"type": "thinking", "thinking": "", "signature": "fictional"}


def api_error(status, kind):
    return httpx2.Response(status, json={"type": "error", "error": {"type": kind, "message": "x"}})


@pytest.fixture
def claude(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fictional-test-key")
    return lambda handler: llm.ClaudeModel(transport=httpx2.MockTransport(handler))


def test_claude_is_asked_for_json_and_the_reply_is_parsed(claude):
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content), beta=request.headers["anthropic-beta"])
        return message(THINKING, text('{"questions": []}'))

    reply = claude(handler).complete("the prompt", QUESTIONS_FORMAT, system="the rules")
    assert reply == {"questions": []}
    assert sent["model"] == llm.DEFAULT_MODEL and sent["system"] == "the rules"
    assert sent["messages"] == [{"role": "user", "content": "the prompt"}]
    assert sent["output_config"]["format"] == {"type": "json_schema", "schema": QUESTIONS_FORMAT}
    assert sent["fallbacks"] == "default" and "server-side-fallback" in sent["beta"]


def unreachable(request):
    raise httpx2.ConnectError("no route", request=request)


@pytest.mark.parametrize(
    ("handler", "code"),
    [
        (lambda request: api_error(401, "authentication_error"), "not_authorized"),
        (lambda request: api_error(400, "invalid_request_error"), "bad_request"),
        (lambda request: message(stop_reason="refusal"), "refused"),
        (lambda request: message(text('{"questions": ['), stop_reason="max_tokens"), "truncated"),
        (lambda request: message(THINKING), "empty_reply"),
        (lambda request: message(text("Sure! Here you go.")), "invalid_json"),
        (unreachable, "unreachable"),
    ],
)
def test_claude_failures_become_model_errors(claude, handler, code):
    with pytest.raises(llm.ModelError) as error:
        claude(handler).complete("the prompt", QUESTIONS_FORMAT)
    assert error.value.code == code


def test_a_failing_claude_still_gives_the_student_a_check_in(claude, browser_with, demo):
    expected_asked, expected_plan = check_in(demo, csrf_headers(demo))
    client, headers = browser_with(claude(lambda request: api_error(401, "authentication_error")))
    asked, planned = check_in(client, headers)
    assert asked["questions"] == expected_asked["questions"]
    assert planned["items"] == expected_plan["items"] and planned["source"] == "rules"


# ---------------------------------------------------------------- switching it on


def configured(monkeypatch, tmp_path, mode, assistant):
    monkeypatch.setenv("WELLAHEAD_ASSISTANT", assistant)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fictional-test-key")
    return create_app({"MODE": mode, "DATA_DIR": tmp_path, "TESTING": True}).config


def test_the_model_is_off_unless_switched_on(monkeypatch, tmp_path):
    config = configured(monkeypatch, tmp_path, "demo", "rules")
    assert config["LLM"] is None and config.get("REACTIVE_AGENT") is None

    config = configured(monkeypatch, tmp_path, "demo", "model")
    assert isinstance(config["LLM"], llm.ClaudeModel)
    assert isinstance(config["REACTIVE_AGENT"], LLMAgent)

    # A developer's own settings never make the test suite call a real model.
    assert configured(monkeypatch, tmp_path, "test", "model")["LLM"] is None
    with pytest.raises(ValueError, match="WELLAHEAD_ASSISTANT"):
        configured(monkeypatch, tmp_path, "demo", "sometimes")


def test_switching_the_model_on_without_credentials_stops_startup(monkeypatch):
    nothing = SimpleNamespace(api_key=None, auth_token=None, credentials=None)
    monkeypatch.setattr(llm.anthropic, "Anthropic", lambda **options: nothing)
    with pytest.raises(ValueError, match="ant auth login"):
        llm.ClaudeModel()
