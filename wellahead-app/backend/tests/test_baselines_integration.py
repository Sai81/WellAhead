from conftest import csrf_headers


def test_sparse_history_and_goal_mutations_are_separate_and_account_scoped(demo):
    headers = csrf_headers(demo)
    route = "/api/v1/baselines"
    initial = demo.get(route).json
    sparse = demo.get(route, query_string={"scenario": "sparse"}).json
    assert all(item["usual"] is None and item["usable_days"] == 1 for item in sparse["metrics"])
    assert initial["metrics"][0]["usual"] > 0
    goal = "/api/v1/goals/steps"
    assert demo.put(goal, headers=headers, json={"value": -1}).status_code == 400
    assert demo.put(goal, headers=headers, json={"value": 8200}).json["goal"] == 8200
    current = demo.get(route).json
    assert current["metrics"][0] == {**initial["metrics"][0], "goal": 8200}
    another_browser = demo.application.test_client()
    assert another_browser.get(route).json == initial
    assert demo.delete(goal, headers=headers).json["goal"] is None
    assert demo.get(route).json == initial
