"""The schedule feedback loop: Doesn't fit -> COM-B questions -> alternatives -> repeat."""

import json
from datetime import date, datetime, timedelta

import pytest
from conftest import csrf_headers

from app import create_app, llm, schedule_feedback

REACTIVE = "/api/v1/reactive"
ROUTE = "/api/v1/feedback/schedule"


class FakeModel:
    """Stands in for llm.ClaudeModel. Each reply is a value, an error, or a function of the data."""

    provider, name = "Test", "fake-model"

    def __init__(self, questions=None, alternatives=None):
        self.replies = {"questions": questions, "alternatives": alternatives}
        self.prompts: list[str] = []

    def complete(self, prompt, schema, *, system=None):
        assert system and "information only" in system
        self.prompts.append(prompt)
        key = "questions" if "questions" in schema["properties"] else "alternatives"
        reply = self.replies[key]
        if reply is None:
            raise llm.ModelError("unreachable")
        if isinstance(reply, Exception):
            raise reply
        return reply(data_in(prompt)) if callable(reply) else reply


def data_in(prompt: str) -> dict:
    return json.loads(prompt[prompt.index("Data (JSON):") + 12:prompt.rindex("Reply with JSON")])


@pytest.fixture
def browser_with(tmp_path, clock):
    def build(model=None):
        client = create_app({"MODE": "test", "DATA_DIR": tmp_path, "CLOCK": lambda: clock[0],
                             "TESTING": True, "LLM": model}).test_client()
        return client, csrf_headers(client)
    return build


def planned(client, headers):
    reply = client.post(f"{REACTIVE}/diagnose", headers=headers,
                        json={"n_days": 7, "clarify": False}).json
    return reply["session_id"], reply["plan"]["items"]


def ask(client, headers, session_id, item_ids):
    return client.post(f"{ROUTE}/questions", headers=headers,
                       json={"session_id": session_id, "item_ids": item_ids})


def answer(client, headers, round_id, answers):
    return client.post(f"{ROUTE}/{round_id}/alternatives", headers=headers,
                       json={"answers": answers})


def pick(questions, why="tired", when="morning", free_text=None):
    out = []
    for q in questions:
        option = why if q["kind"] == "why" else when
        out.append({"question_id": q["id"], "option_id": option,
                    **({"free_text": free_text} if free_text and q["kind"] == "why" else {})})
    return out


def busy_overlap(client, headers, item):
    """"fits" when no busy period in the demo calendar overlaps the item."""
    start, end = datetime.fromisoformat(item["start"]), datetime.fromisoformat(item["end"])
    clash = any(start < datetime.fromisoformat(b["end"]) and datetime.fromisoformat(b["start"]) < end
                for b in busy_on(client, item["start"][:10]))
    return "conflict" if clash else "fits"

def busy_on(client, day: str) -> list[dict]:
    """The demo calendar's busy periods for one day (fails loudly if it can't be read)."""
    after = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    reply = client.get(f"/api/v1/calendar/busy?start_date={day}&end_date={after}&timezone=UTC").json
    assert reply["status"] == "ready", reply
    return reply["busy"]


# ---------------------------------------------------------------- rules (no model)


def test_rule_questions_cover_every_com_b_component(browser_with):
    client, headers = browser_with()
    session_id, items = planned(client, headers)
    reply = ask(client, headers, session_id, [items[0]["id"]]).json
    assert reply["status"] == "questions" and reply["source"] == "rules" and reply["round"] == 1
    why, when = reply["questions"]
    assert why["kind"] == "why" and "tricky for the 15-minute walk" in why["text"]
    assert {o["com_b"] for o in why["options"]} == {"capability", "opportunity", "motivation",
                                                    "other"}
    assert why["options"][-1]["id"] == "other"
    assert when["kind"] == "when"


def test_full_loop_until_everything_is_feasible(browser_with):
    client, headers = browser_with()
    session_id, items = planned(client, headers)
    first = items[0]

    # a) b) round 1
    round1 = ask(client, headers, session_id, [first["id"]]).json
    # c) d) "too tired" + "morning" -> shorter, in a free morning slot
    reply = answer(client, headers, round1["round_id"], pick(round1["questions"])).json
    assert reply["status"] == "alternatives" and reply["source"] == "rules"
    alt = reply["alternatives"][0]
    assert alt["replaces"] == first["id"] and alt["id"] == f"{first['id']}_r1"
    assert alt["com_b"] == "capability" and alt["title"] == "10-minute walk"  # read as "tired"
    assert busy_overlap(client, headers, alt) == "fits"

    # k) still not feasible -> back to a) with the alternative
    round2 = ask(client, headers, session_id, [alt["id"]]).json
    assert round2["round"] == 2
    alt2 = answer(client, headers, round2["round_id"],
                  pick(round2["questions"], why="booked", when="morning")).json["alternatives"][0]
    assert alt2["id"] == f"{first['id']}_r2" and alt2["start"] != alt["start"]
    assert alt2["start"] != first["start"]  # never back to a time already rejected

    # j) all feasible -> the plan starts with the new times
    started = client.post(f"{REACTIVE}/start", headers=headers, json={"session_id": session_id})
    assert started.status_code == 200
    stored = client.post(f"{REACTIVE}/start", headers=headers, json={"session_id": session_id})
    assert stored.status_code == 409  # already started, with the new times


def test_round_limit_hands_the_time_back_to_the_student(browser_with):
    client, headers = browser_with()
    session_id, items = planned(client, headers)
    item_id = items[0]["id"]
    for _ in range(schedule_feedback.MAX_ROUNDS):
        rnd = ask(client, headers, session_id, [item_id]).json
        item_id = answer(client, headers, rnd["round_id"],
                         pick(rnd["questions"], why="mood", when="other")).json[
            "alternatives"][0]["id"]
    final = ask(client, headers, session_id, [item_id]).json
    assert final["status"] == "round_limit"
    assert final["items"][0]["start"] is None
    assert final["items"][0]["title"].endswith("at a time you choose")


def test_loop_input_is_checked(browser_with):
    client, headers = browser_with()
    session_id, items = planned(client, headers)
    assert ask(client, headers, session_id, ["made_up"]).status_code == 404
    rnd = ask(client, headers, session_id, [items[0]["id"]]).json
    assert ask(client, headers, session_id, [items[1]["id"]]).status_code == 409  # answer first
    questions = rnd["questions"]
    assert answer(client, headers, rnd["round_id"],
                  pick(questions)[:1]).status_code == 400  # every question
    assert answer(client, headers, rnd["round_id"],
                  pick(questions, why="nope")).status_code == 400
    assert answer(client, headers, rnd["round_id"], pick(questions)).status_code == 200
    assert answer(client, headers, rnd["round_id"], pick(questions)).status_code == 409
    other = client.application.test_client()
    assert answer(other, csrf_headers(other), rnd["round_id"],
                  pick(questions)).status_code == 404  # another student's round


def test_unwell_free_text_stops_the_loop(browser_with):
    client, headers = browser_with()
    session_id, items = planned(client, headers)
    rnd = ask(client, headers, session_id, [items[0]["id"]]).json
    reply = answer(client, headers, rnd["round_id"],
                   pick(rnd["questions"], why="other", free_text="I've been feeling sick")).json
    assert reply["status"] == "safety"


def test_typed_reason_offers_timing_preferences(browser_with):
    client, headers = browser_with()
    session_id, items = planned(client, headers)
    rnd = ask(client, headers, session_id, [items[0]["id"]]).json
    reply = answer(client, headers, rnd["round_id"], pick(
        rnd["questions"], why="other", free_text="I don't like walking in the afternoon")).json
    assert [p["label"] for p in reply["detected_preferences"]] == ["Avoid afternoons", "Prefer mornings"]
    alt = reply["alternatives"][0]
    assert not 14 <= int(alt["start"][11:13]) < 17
    assert alt["com_b"] == "opportunity" and alt["title"] == "15-minute walk"  # a timing issue


def test_saved_avoid_shapes_new_times_in_the_loop(browser_with):
    client, headers = browser_with()
    for window in ("midday", "afternoon", "evening"):
        client.post("/api/v1/feedback/preferences", headers=headers,
                    json={"window": window, "stance": "avoid"})
    session_id, items = planned(client, headers)
    rnd = ask(client, headers, session_id, [items[0]["id"]]).json
    alt = answer(client, headers, rnd["round_id"],
                 pick(rnd["questions"], why="booked", when="other")).json["alternatives"][0]
    assert alt["start"] is None or 8 <= int(alt["start"][11:13]) < 11


# ---------------------------------------------------------------- with a model


def model_questions(data):
    return {"questions": [{
        "id": f"why_{item['id']}", "item_id": item["id"], "kind": "why",
        "text": f"You have a lecture right before {item['title']}. What makes it hard?",
        "options": [
            {"id": "rushed", "label": "I'd be rushing between things", "com_b": "opportunity"},
            {"id": "drained", "label": "I'm drained after class", "com_b": "capability"},
            {"id": "meh", "label": "It's not something I'd look forward to",
             "com_b": "motivation"},
            {"id": "other", "label": "Something else", "com_b": "other"},
        ],
        "allow_free_text": True,
    } for item in data["infeasible"]]}


def model_alternatives(data):
    gap = data["free_gaps"][-1]
    start = datetime.fromisoformat(gap["start"])
    return {"alternatives": [{
        "replaces": item["id"], "date": start.date().isoformat(), "start": start.isoformat(),
        "end": (start + timedelta(minutes=10)).isoformat(), "title": "10-minute walk",
        "because": "After class you said you're drained, so this is shorter and later.",
        "com_b": "capability",
    } for item in data["infeasible"]]}


def test_model_writes_com_b_questions_from_the_first_prompt(browser_with):
    model = FakeModel(questions=model_questions, alternatives=model_alternatives)
    client, headers = browser_with(model)
    session_id, items = planned(client, headers)
    reply = ask(client, headers, session_id, [items[0]["id"]]).json
    assert reply["source"] == "model"
    assert reply["questions"][0]["options"][1]["label"] == "I'm drained after class"
    data = data_in(model.prompts[-1])
    assert data["infeasible"][0]["id"] == items[0]["id"]
    assert "upcoming_calendar" in data and data["rejected_times"] == [items[0]["start"]]
    assert "COM-B" in model.prompts[-1]


def test_model_alternatives_from_the_second_prompt(browser_with):
    model = FakeModel(questions=model_questions, alternatives=model_alternatives)
    client, headers = browser_with(model)
    session_id, items = planned(client, headers)
    rnd = ask(client, headers, session_id, [items[0]["id"]]).json
    reply = answer(client, headers, rnd["round_id"], [
        {"question_id": rnd["questions"][0]["id"], "option_id": "drained"}]).json
    assert reply["source"] == "model"
    alt = reply["alternatives"][0]
    assert alt["rationale"].startswith("After class you said")
    assert busy_overlap(client, headers, alt) == "fits"
    data = data_in(model.prompts[-1])
    assert data["feedback"][0] == {
        "item_id": items[0]["id"], "kind": "why", "question": rnd["questions"][0]["text"],
        "answer": "I'm drained after class", "option_id": "drained", "com_b": "capability",
        "free_text": None,
    }
    assert data["free_gaps"] and data["other_plan_items"]


@pytest.mark.parametrize("bad", [
    lambda d: {"questions": [{**q, "options": q["options"][:1] + q["options"][-1:]}
                             for q in model_questions(d)["questions"]]},  # misses COM-B parts
    lambda d: {"questions": [{**q, "text": "Have you tried melatonin?"}
                             for q in model_questions(d)["questions"]]},  # unsafe wording
    llm.ModelError("timeout"),
    {"wrong": "shape"},
])
def test_unusable_model_questions_fall_back_to_rules(browser_with, bad):
    client, headers = browser_with(FakeModel(questions=bad, alternatives=model_alternatives))
    session_id, items = planned(client, headers)
    reply = ask(client, headers, session_id, [items[0]["id"]]).json
    assert reply["source"] == "rules"
    assert reply["questions"][0]["id"] == f"why_{items[0]['id']}"


def test_an_alternative_that_breaks_the_rules_is_replaced_by_the_rules(browser_with):
    def on_a_busy_rejected_time(data):
        item = data["infeasible"][0]
        return {"alternatives": [{
            "replaces": item["id"], "date": item["date"], "start": item["start"],
            "end": item["end"], "title": "15-minute walk", "because": "Same time again.",
            "com_b": "opportunity",
        }]}

    client, headers = browser_with(FakeModel(questions=model_questions,
                                             alternatives=on_a_busy_rejected_time))
    session_id, items = planned(client, headers)
    rnd = ask(client, headers, session_id, [items[0]["id"]]).json
    reply = answer(client, headers, rnd["round_id"], [
        {"question_id": rnd["questions"][0]["id"], "option_id": "rushed"}]).json
    assert reply["source"] == "rules"
    assert reply["alternatives"][0]["start"] != items[0]["start"]


@pytest.mark.parametrize("text, reason", [
    ("I'm always exhausted after lab", "tired"),
    ("I keep forgetting", "forget"),
    ("that's when I'm on the bus", "travel"),
    ("it's usually raining then", "place"),
    ("honestly I just don't feel like it", "mood"),
    ("I have a lecture", "booked"),
    ("no idea", None),
])
def test_typed_reasons_are_read_by_the_rules(text, reason):
    assert schedule_feedback.classify(text) == reason


def test_typed_reason_alone_shapes_the_new_time(browser_with):
    client, headers = browser_with()
    session_id, items = planned(client, headers)
    rnd = ask(client, headers, session_id, [items[0]["id"]]).json
    answers = [{"question_id": q["id"], "option_id": "other",
                **({"free_text": "Too drained after class"}
                   if q["kind"] == "why" else {})} for q in rnd["questions"]]
    alt = answer(client, headers, rnd["round_id"], answers).json["alternatives"][0]
    assert alt["com_b"] == "capability" and alt["title"] == "10-minute walk"  # read as "tired"


# ---------------------------------------------------------------- the proactive journey


def test_the_same_loop_runs_on_a_proactive_plan(browser_with):
    client, headers = browser_with()
    plan = client.post("/api/v1/proactive/look-ahead", headers=headers,
                       json={"n_days": 7, "collect_feedback": False}).json
    assert plan["status"] == "plan"
    session_id, items = plan["session_id"], plan["plan"]["items"]
    timed = next(i for i in items if i["start"])

    rnd = client.post(f"{ROUTE}/questions", headers=headers, json={
        "journey": "proactive", "session_id": session_id, "item_ids": [timed["id"]]}).json
    assert rnd["status"] == "questions"
    reply = answer(client, headers, rnd["round_id"], pick(rnd["questions"], when="other")).json
    alt = reply["alternatives"][0]
    assert alt["replaces"] == timed["id"] and alt["start"] != timed["start"]

    # The new time is stored on the proactive plan, so starting it uses the new time.
    assert client.post("/api/v1/proactive/start", headers=headers,
                       json={"session_id": session_id}).status_code == 200
    # A reactive id cannot reach a proactive session, and the other way round.
    assert client.post(f"{ROUTE}/questions", headers=headers, json={
        "journey": "reactive", "session_id": session_id,
        "item_ids": [alt["id"]]}).status_code == 404


def test_button_answers_offer_timing_preferences(browser_with):
    client, headers = browser_with()
    session_id, items = planned(client, headers)
    rnd = ask(client, headers, session_id, [items[0]["id"]]).json
    reply = answer(client, headers, rnd["round_id"],
                   pick(rnd["questions"], why="tired", when="morning")).json
    labels = [p["label"] for p in reply["detected_preferences"]]
    assert "Prefer mornings" in labels  # from "Which time would suit you better?"
    assert any(label.startswith("Avoid") for label in labels)  # too tired at the old time


def test_one_off_clash_and_saved_preferences_are_not_offered(browser_with):
    client, headers = browser_with()
    client.post("/api/v1/feedback/preferences", headers=headers,
                json={"window": "morning", "stance": "prefer"})
    session_id, items = planned(client, headers)
    rnd = ask(client, headers, session_id, [items[0]["id"]]).json
    reply = answer(client, headers, rnd["round_id"],
                   pick(rnd["questions"], why="booked", when="morning")).json
    assert reply["detected_preferences"] == []
