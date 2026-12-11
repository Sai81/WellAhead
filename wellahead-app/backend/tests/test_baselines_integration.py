from conftest import csrf_headers

GOAL = "/api/v1/goals/steps"


def test_sparse_history_and_goal_mutations_are_separate_and_account_scoped(demo):
    headers = csrf_headers(demo)
    route = "/api/v1/baselines"
    initial = demo.get(route).json
    sparse = demo.get(route, query_string={"scenario": "sparse"}).json
    assert all(item["usual"] is None and item["usable_days"] == 1 for item in sparse["metrics"])
    assert initial["metrics"][0]["usual"] > 0
    assert demo.put(GOAL, headers=headers, json={"value": -1}).status_code == 400
    assert demo.put(GOAL, headers=headers, json={"value": 0}).status_code == 400
    assert demo.put(GOAL, headers=headers, json={"value": 8200}).json["goal"] == 8200
    current = demo.get(route).json
    assert current["metrics"][0] == {**initial["metrics"][0], "goal": 8200}
    another_browser = demo.application.test_client()
    assert another_browser.get(route).json == initial
    assert demo.delete(GOAL, headers=headers).json["goal"] is None
    assert demo.get(route).json == initial


def steps_comparison(client, headers):
    result = client.post(
        "/api/v1/reactive/diagnose", headers=headers, json={"n_days": 7}
    ).json
    return result, next(c for c in result["comparisons"] if c["metric"] == "steps")


def test_the_check_in_compares_with_a_saved_goal_and_falls_back_to_usual(demo):
    headers = csrf_headers(demo)
    result, steps = steps_comparison(demo, headers)
    assert steps["basis"] == "usual" and steps["baseline"] == steps["usual"]
    assert steps["flagged"] and steps["direction"] == "lower"
    assert "below your usual" in result["questions"][0]["text"]

    # A goal equal to what the student has been doing: nothing has changed against it.
    demo.put(GOAL, headers=headers, json={"value": steps["recent"]})
    result, compared = steps_comparison(demo, headers)
    assert compared["basis"] == "goal" and compared["baseline"] == steps["recent"]
    assert compared["usual"] == steps["usual"]  # the average itself is untouched
    assert compared["change"] == 0 and not compared["flagged"]
    # Steps are settled, so the check-in stops asking about them. It doesn't fall silent: the
    # other routines are compared on their own merits, and in these fixtures Active Zone
    # Minutes are derived from the step count, so they are still down against their own usual.
    assert "q_steps" not in {question["id"] for question in result["questions"]}

    # A higher goal: the question names the goal, not the average.
    demo.put(GOAL, headers=headers, json={"value": 9000})
    result, compared = steps_comparison(demo, headers)
    assert compared["flagged"] and compared["baseline"] == 9000
    assert "below your goal 9,000" in result["questions"][0]["text"]

    demo.delete(GOAL, headers=headers)
    _, reset = steps_comparison(demo, headers)
    assert reset == steps


def test_look_ahead_measures_against_a_saved_goal(demo):
    headers = csrf_headers(demo)

    def steps_row():
        result = demo.post(
            "/api/v1/proactive/look-ahead", headers=headers, json={"n_days": 7}
        ).json
        return next(row for row in result["baselines"] if row["metric"] == "steps")

    before = steps_row()
    assert before["basis"] == "usual" and before["baseline"] == before["usual"]
    demo.put(GOAL, headers=headers, json={"value": 8200})
    after = steps_row()
    assert after["basis"] == "goal" and after["baseline"] == 8200
    assert after["usual"] == before["usual"]
