"""API contracts exercised through real SQLite persistence and authenticated cookies."""

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.auth import digest
from app.config import Settings
from app.main import create_app
from app.models import Assessment, Base, Connection, DailyRecord, Plan, Session, SyncAttempt, User
from app.oauth import OAuthService
from app.provider import ProviderError
from app.sync import sync_user
from tests.fakes import scripted_decision

NOW = datetime(2026, 11, 1, 10, tzinfo=UTC)


@pytest.fixture
def running(tmp_path):
    clock = {"now": NOW}
    settings = Settings(
        app_mode="demo",
        database_url=f"sqlite:///{tmp_path / 'demo.db'}",
        llm_backend="disabled",
        _env_file=None,
    )
    app = create_app(settings, now=lambda: clock["now"], decision_adapter=scripted_decision)
    Base.metadata.create_all(app.state.engine)
    with TestClient(app) as client:
        yield app, client, clock


def login(client, profile="usual"):
    response = client.post(
        "/api/v1/demo/session", json={"profile": profile, "adult_confirmed": True}
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["mode"] == "demo"
    headers = {"x-csrf-token": payload["csrf_token"]}
    consent = client.patch("/api/v1/settings", headers=headers, json={"model_consent": True})
    assert consent.status_code == 200, consent.text
    return headers, payload["user"]["id"]


def post(client, path, headers, payload=None):
    response = client.post(path, headers=headers, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def offer(client, headers):
    assessment = post(client, "/api/v1/assessments", headers)
    assert assessment["question"]["id"] == "wear_context"
    assessment = post(
        client,
        f"/api/v1/assessments/{assessment['id']}/answers",
        headers,
        {
            "question_id": "wear_context",
            "answer": "usual_wear",
            "expected_revision": assessment["revision"],
        },
    )
    assert assessment["question"]["id"] == "practical_barrier"
    assessment = post(
        client,
        f"/api/v1/assessments/{assessment['id']}/answers",
        headers,
        {
            "question_id": "practical_barrier",
            "answer": "busy_week",
            "expected_revision": assessment["revision"],
        },
    )
    assert assessment["status"] == "offer_plan"
    return assessment


def draft(client, headers, assessment=None):
    assessment = assessment or offer(client, headers)
    return post(
        client,
        f"/api/v1/assessments/{assessment['id']}/draft",
        headers,
        {
            "candidate_id": assessment["candidates"][0]["id"],
            "expected_revision": assessment["revision"],
        },
    )


def test_authenticated_three_day_journey_requires_separate_approval(running):
    _, client, _ = running
    assert client.get("/api/v1/records").status_code == 401
    headers, _ = login(client)
    rows = client.get("/api/v1/records").json()["records"]
    assert sum(row["value"] is not None for row in rows) == 21
    assessment = offer(client, headers)
    assert client.get("/api/v1/plans/current").json()["plan"] is None
    evidence_id = assessment["decision"]["evidence_ids"][0]
    evidence = client.get(f"/api/v1/assessments/{assessment['id']}/evidence/{evidence_id}")
    assert evidence.status_code == 200
    assert evidence.json()["comparison"]["recent"]["median"] == 4000
    plan = draft(client, headers, assessment)
    assert plan["state"] == "draft"
    assert len(plan["items"]) == 3
    assert "approved_at" not in plan
    activated = post(
        client,
        f"/api/v1/plans/{plan['id']}/approve",
        headers,
        {"expected_revision": plan["revision"]},
    )
    assert activated["state"] == "active"
    assert activated["approved_at"] == NOW.isoformat()
    retried = post(
        client,
        f"/api/v1/plans/{plan['id']}/approve",
        headers,
        {"expected_revision": plan["revision"]},
    )
    assert retried == activated


def test_llm_selected_strategy_is_saved_and_reused_for_identical_facts(running):
    app, client, _ = running
    headers, _ = login(client)
    calls = []

    async def choose_practical_first(scope):
        calls.append(scope)
        return {
            "decision": {
                "status": "question",
                "question_id": "practical_barrier",
                "candidate_id": None,
                "reason_code": "PRACTICAL_CONTEXT_UNRESOLVED",
                "evidence_ids": [scope["comparison"]["id"]],
                "guidance_ids": [],
            },
            "processing_mode": "fake_model",
            "metrics": {"request_count": 0, "tool_calls": 0, "scripted": True},
        }

    app.state.decision_adapter = choose_practical_first
    first = post(client, "/api/v1/assessments", headers)
    assert first["decision_source"] == "model"
    assert first["question"]["id"] == "practical_barrier"
    second = post(client, "/api/v1/assessments", headers)
    assert second["question"]["id"] == "practical_barrier"
    assert second["decision_reused"] is True
    assert second["processing_mode"] == "model_reused"
    assert len(calls) == 1


def test_less_wear_defers_without_second_question_or_plan(running):
    _, client, _ = running
    headers, _ = login(client, "less")
    assessment = post(client, "/api/v1/assessments", headers)
    assessment = post(
        client,
        f"/api/v1/assessments/{assessment['id']}/answers",
        headers,
        {
            "question_id": "wear_context",
            "answer": "less_wear",
            "expected_revision": assessment["revision"],
        },
    )
    assert assessment["status"] == "defer"
    assert assessment["question"] is None
    assert assessment["candidates"] == []
    assert client.get("/api/v1/plans/current").json()["plan"] is None


def test_missing_and_foreign_origin_csrf_are_rejected(running):
    _, client, _ = running
    headers, _ = login(client)
    assert client.post("/api/v1/assessments").status_code == 403
    assert (
        client.post(
            "/api/v1/assessments", headers={**headers, "origin": "https://foreign.example"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/demo/session",
            headers={"origin": "https://foreign.example"},
            json={"profile": "usual", "adult_confirmed": True},
        ).status_code
        == 403
    )


@pytest.mark.parametrize(
    "origin", ["http://localhost:5173", "http://127.0.0.1:5173", "http://[::1]:5173"]
)
def test_local_browser_origins_can_start_demo_and_answer_with_csrf(running, origin):
    _, client, _ = running
    response = client.post(
        "/api/v1/demo/session",
        headers={"origin": origin},
        json={"profile": "usual", "adult_confirmed": True},
    )
    assert response.status_code == 200, response.text
    headers = {"origin": origin, "x-csrf-token": response.json()["csrf_token"]}
    assert (
        client.patch("/api/v1/settings", headers=headers, json={"model_consent": True}).status_code
        == 200
    )
    assessment = post(client, "/api/v1/assessments", headers)
    answered = post(
        client,
        f"/api/v1/assessments/{assessment['id']}/answers",
        headers,
        {
            "question_id": "wear_context",
            "answer": "usual_wear",
            "expected_revision": assessment["revision"],
        },
    )
    assert answered["question"]["id"] == "practical_barrier"
    assert client.post("/api/v1/assessments", headers={"origin": origin}).status_code == 403
    preflight = client.options(
        "/api/v1/assessments",
        headers={
            "origin": origin,
            "access-control-request-method": "POST",
            "access-control-request-headers": "x-csrf-token,content-type",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == origin


@pytest.mark.parametrize(
    "origin",
    [
        "http://127.0.0.1:5174",
        "http://localhost:9000",
        "https://127.0.0.1:5173",
        "http://localhost.evil:5173",
        "http://127.0.0.1.evil:5173",
        "null",
    ],
)
def test_other_local_ports_schemes_and_lookalike_origins_remain_rejected(running, origin):
    _, client, _ = running
    headers, _ = login(client)
    assert (
        client.post(
            "/api/v1/demo/session",
            headers={"origin": origin},
            json={"profile": "usual", "adult_confirmed": True},
        ).status_code
        == 403
    )
    assert (
        client.post("/api/v1/assessments", headers={**headers, "origin": origin}).status_code == 403
    )


def test_session_cookie_is_opaque_httponly_and_only_hash_is_persisted(running):
    app, client, _ = running
    response = client.post(
        "/api/v1/demo/session", json={"profile": "usual", "adult_confirmed": True}
    )
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    raw = client.cookies["wellahead_session"]
    with app.state.db() as db:
        session = db.scalar(select(Session))
        assert session.token_hash != raw
        assert len(session.token_hash) == 64


def test_answer_replay_is_idempotent_but_conflicting_or_unasked_answers_fail(running):
    _, client, _ = running
    headers, _ = login(client)
    assessment = post(client, "/api/v1/assessments", headers)
    path = f"/api/v1/assessments/{assessment['id']}/answers"
    assert (
        client.post(
            path,
            headers=headers,
            json={
                "question_id": "practical_barrier",
                "answer": "busy_week",
                "expected_revision": 1,
            },
        ).status_code
        == 409
    )
    payload = {"question_id": "wear_context", "answer": "usual_wear", "expected_revision": 1}
    answered = post(client, path, headers, payload)
    assert answered["revision"] == 2
    assert post(client, path, headers, payload) == answered
    assert (
        client.post(path, headers=headers, json={**payload, "answer": "less_wear"}).status_code
        == 409
    )
    assert (
        client.post(
            path,
            headers=headers,
            json={
                "question_id": "practical_barrier",
                "answer": "busy_week",
                "expected_revision": 1,
            },
        ).status_code
        == 409
    )


def test_reloaded_assessment_retains_skipped_answer_and_budget(running):
    _, client, _ = running
    headers, _ = login(client)
    assessment = post(client, "/api/v1/assessments", headers)
    outcome = post(
        client,
        f"/api/v1/assessments/{assessment['id']}/answers",
        headers,
        {"question_id": "wear_context", "answer": "skip", "expected_revision": 1},
    )
    assert outcome["status"] == "defer"
    assert client.get(f"/api/v1/assessments/{assessment['id']}").json() == outcome


@pytest.mark.parametrize(
    "setting", [{"duration_minutes": 10}, {"safety": "present"}, {"willing": False}]
)
def test_changed_settings_invalidate_old_draft(running, setting):
    _, client, _ = running
    headers, _ = login(client)
    plan = draft(client, headers)
    assert client.patch("/api/v1/settings", headers=headers, json=setting).status_code == 200
    response = client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        headers=headers,
        json={"expected_revision": plan["revision"]},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "STALE_REVISION"


def test_changed_supporting_records_invalidate_old_draft(running):
    app, client, _ = running
    headers, user_id = login(client)
    plan = draft(client, headers)
    with app.state.db() as db:
        record = db.scalar(select(DailyRecord).where(DailyRecord.user_id == user_id))
        record.revision += 1
        record.payload = {**record.payload, "value": 1}
        db.commit()
    response = client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        headers=headers,
        json={"expected_revision": plan["revision"]},
    )
    assert response.status_code == 409


def test_expired_assessment_and_past_schedule_cannot_be_approved(running):
    _, client, clock = running
    headers, _ = login(client)
    plan = draft(client, headers)
    clock["now"] += timedelta(hours=24)
    response = client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        headers=headers,
        json={"expected_revision": plan["revision"]},
    )
    assert response.status_code == 409


def test_future_completion_is_rejected_in_demo_as_well_as_live(running):
    _, client, _ = running
    headers, _ = login(client)
    plan = draft(client, headers)
    plan = post(
        client,
        f"/api/v1/plans/{plan['id']}/approve",
        headers,
        {"expected_revision": plan["revision"]},
    )
    response = client.put(
        f"/api/v1/plans/{plan['id']}/items/{plan['items'][0]['id']}/checkin",
        headers=headers,
        json={"completion": "done", "feasibility": 3},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "FUTURE_CHECKIN"


def test_seeded_past_checkin_persists_and_retry_does_not_increment_revision(running):
    _, client, _ = running
    headers, _ = login(client)
    plan = post(client, "/api/v1/demo/past-plan", headers)
    path = f"/api/v1/plans/{plan['id']}/items/{plan['items'][0]['id']}/checkin"
    response = client.put(
        path, headers=headers, json={"completion": "partial", "feasibility": 2, "barrier": "busy"}
    )
    assert response.status_code == 200
    saved = response.json()
    assert saved["items"][0]["completion"] == "partial"
    assert saved["summary"]["completion"]["unknown"] == 2
    assert saved["summary"]["mean_feasibility"] == 2
    assert client.get("/api/v1/plans/current").json()["plan"] == saved
    assert (
        client.put(
            path,
            headers=headers,
            json={"completion": "partial", "feasibility": 2, "barrier": "busy"},
        ).json()
        == saved
    )


def test_cross_user_assessment_evidence_plan_and_checkin_access_return_404(running):
    app, first, _ = running
    headers, _ = login(first)
    assessment = offer(first, headers)
    plan = draft(first, headers, assessment)
    second = TestClient(app)
    second_headers, _ = login(second, "less")
    assert second.get(f"/api/v1/assessments/{assessment['id']}").status_code == 404
    evidence_id = assessment["decision"]["evidence_ids"][0]
    assert (
        second.get(f"/api/v1/assessments/{assessment['id']}/evidence/{evidence_id}").status_code
        == 404
    )
    assert (
        second.post(
            f"/api/v1/plans/{plan['id']}/approve",
            headers=second_headers,
            json={"expected_revision": plan["revision"]},
        ).status_code
        == 404
    )
    assert (
        second.put(
            f"/api/v1/plans/{plan['id']}/items/{plan['items'][0]['id']}/checkin",
            headers=second_headers,
            json={"completion": "done"},
        ).status_code
        == 404
    )
    second.close()


def test_only_one_active_plan_can_be_approved(running):
    _, client, _ = running
    headers, _ = login(client)
    assessment = offer(client, headers)
    first, second = draft(client, headers, assessment), draft(client, headers, assessment)
    post(
        client,
        f"/api/v1/plans/{first['id']}/approve",
        headers,
        {"expected_revision": first["revision"]},
    )
    response = client.post(
        f"/api/v1/plans/{second['id']}/approve",
        headers=headers,
        json={"expected_revision": second["revision"]},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "ACTIVE_PLAN_EXISTS"


def test_delete_requires_confirmation_and_cascades_owned_data(running):
    app, client, _ = running
    headers, user_id = login(client)
    draft(client, headers)
    assert (
        client.request(
            "DELETE", "/api/v1/data", headers=headers, json={"confirmation": "no"}
        ).status_code
        == 422
    )
    response = client.request(
        "DELETE", "/api/v1/data", headers=headers, json={"confirmation": "DELETE"}
    )
    assert response.status_code == 200
    assert response.json()["deleted"]
    assert client.get("/api/v1/records").status_code == 401
    with app.state.db() as db:
        assert db.get(User, user_id) is None
        for model in (Connection, DailyRecord, Session, Assessment, Plan, SyncAttempt):
            assert db.scalar(select(func.count()).select_from(model)) == 0


def test_disconnect_retains_records_and_blocks_refresh(running):
    app, client, _ = running
    headers, user_id = login(client)
    with app.state.db() as db:
        before = db.get(Connection, user_id).generation
    assert client.delete("/api/v1/connection", headers=headers).status_code == 200
    assert client.get("/api/v1/records").status_code == 200
    assert client.post("/api/v1/sync", headers=headers, json={}).status_code == 409
    with app.state.db() as db:
        connection = db.get(Connection, user_id)
        assert connection.generation == before + 1
        assert connection.encrypted_token is None


def test_demo_cannot_connect_google_and_test_mode_has_no_demo_session(tmp_path):
    settings = Settings(
        app_mode="test", database_url=f"sqlite:///{tmp_path / 'test.db'}", _env_file=None
    )
    app = create_app(settings, now=lambda: NOW)
    Base.metadata.create_all(app.state.engine)
    with TestClient(app) as client:
        assert client.get("/api/v1/auth/start?adult_confirmed=true").status_code == 409
        assert (
            client.post(
                "/api/v1/demo/session", json={"profile": "usual", "adult_confirmed": True}
            ).status_code
            == 404
        )


def test_partial_provider_failure_keeps_prior_sleep_and_independent_timestamp(running):
    app, client, clock = running
    headers, user_id = login(client)
    old_sleep = client.get("/api/v1/connection").json()["streams"]["sleep"]["last_success"]
    with app.state.db() as db:
        prior_sleep = [
            (row.civil_date, row.payload)
            for row in db.scalars(
                select(DailyRecord).where(
                    DailyRecord.user_id == user_id, DailyRecord.metric == "main_sleep_minutes"
                )
            )
        ]

    class PartialProvider:
        async def get_daily_steps(self, connection, start, end):
            return [
                {
                    "date": (end - timedelta(days=2)).isoformat(),
                    "value": 0,
                    "status": "observed",
                    "wear_coverage": "unknown",
                }
            ]

        async def get_sleep_sessions(self, connection, start, end):
            raise ProviderError("PROVIDER_UNAVAILABLE", "Deliberate synthetic second-page failure")

    app.state.provider_factory = lambda *_: PartialProvider()
    clock["now"] += timedelta(minutes=30)
    result = post(client, "/api/v1/sync", headers, {})
    assert result["streams"]["steps"]["last_success"] == clock["now"].isoformat()
    assert result["streams"]["sleep"]["last_success"] == old_sleep
    assert result["streams"]["sleep"]["status"] == "error"
    with app.state.db() as db:
        retained = [
            (row.civil_date, row.payload)
            for row in db.scalars(
                select(DailyRecord).where(
                    DailyRecord.user_id == user_id, DailyRecord.metric == "main_sleep_minutes"
                )
            )
        ]
        assert retained == prior_sleep


@pytest.mark.parametrize("operation", ["disconnect", "delete"])
async def test_disconnect_or_delete_during_fetch_fences_all_publication(running, operation):
    app, client, _ = running
    _, user_id = login(client)
    started, release = asyncio.Event(), asyncio.Event()

    class PausedProvider:
        async def get_daily_steps(self, connection, start, end):
            started.set()
            await release.wait()
            return [
                {"date": (end - timedelta(days=2)).isoformat(), "value": 123, "status": "observed"}
            ]

        async def get_sleep_sessions(self, connection, start, end):
            raise AssertionError("Disconnected fetch must not proceed to a new stream")

    app.state.provider_factory = lambda *_: PausedProvider()
    work = asyncio.create_task(sync_user(app, user_id))
    await asyncio.wait_for(started.wait(), timeout=3)
    with app.state.db() as db:
        if operation == "delete":
            db.delete(db.get(User, user_id))
        else:
            connection = db.get(Connection, user_id)
            connection.generation += 1
            connection.status = "disconnected"
        db.commit()
    release.set()
    result = await asyncio.wait_for(work, timeout=3)
    assert result["interrupted"] is True
    with app.state.db() as db:
        if operation == "delete":
            assert db.get(User, user_id) is None
            assert db.scalar(select(func.count()).select_from(DailyRecord)) == 0
        else:
            values = [record.payload["value"] for record in db.scalars(select(DailyRecord))]
            assert 123 not in values
            assert db.get(Connection, user_id).status == "disconnected"


async def test_second_sync_returns_busy_while_first_fetch_is_in_flight(running):
    app, client, _ = running
    _, user_id = login(client)
    started, release = asyncio.Event(), asyncio.Event()

    class PausedProvider:
        async def get_daily_steps(self, connection, start, end):
            started.set()
            await release.wait()
            return []

        async def get_sleep_sessions(self, connection, start, end):
            return []

    app.state.provider_factory = lambda *_: PausedProvider()
    first = asyncio.create_task(sync_user(app, user_id))
    await asyncio.wait_for(started.wait(), timeout=3)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as caught:
        await sync_user(app, user_id)
    assert caught.value.status_code == 409
    assert caught.value.detail["code"] == "SYNC_BUSY"
    release.set()
    await asyncio.wait_for(first, timeout=3)


def test_repeated_corrected_sync_replaces_values_and_removes_deleted_dates(running):
    app, client, _ = running
    headers, user_id = login(client)
    values = [
        {"date": "2026-10-31", "value": 5000, "status": "observed"},
        {"date": "2026-10-30", "value": 6000, "status": "observed"},
    ]

    class MutableProvider:
        async def get_daily_steps(self, connection, start, end):
            return list(values)

        async def get_sleep_sessions(self, connection, start, end):
            return []

    app.state.provider_factory = lambda *_: MutableProvider()
    post(client, "/api/v1/sync", headers, {})
    post(client, "/api/v1/sync", headers, {})
    values[:] = [{"date": "2026-10-31", "value": 0, "status": "observed"}]
    post(client, "/api/v1/sync", headers, {})
    with app.state.db() as db:
        recent = list(
            db.scalars(
                select(DailyRecord).where(
                    DailyRecord.user_id == user_id,
                    DailyRecord.metric == "recorded_steps",
                    DailyRecord.civil_date >= "2026-10-25",
                )
            )
        )
        assert len(recent) == 1
        assert recent[0].payload["value"] == 0
        assert recent[0].revision == 3


def test_invalid_complete_window_rolls_back_partial_replacement(running):
    app, client, _ = running
    headers, _ = login(client)
    before = client.get("/api/v1/records").json()["records"]

    class InvalidProvider:
        async def get_daily_steps(self, connection, start, end):
            return [
                {"date": "2026-10-31", "value": 1, "status": "observed"},
                {"date": "2026-10-31", "value": 2, "status": "observed"},
            ]

        async def get_sleep_sessions(self, connection, start, end):
            raise ProviderError("PROVIDER_UNAVAILABLE", "Synthetic failure")

    app.state.provider_factory = lambda *_: InvalidProvider()
    result = post(client, "/api/v1/sync", headers, {})
    assert result["streams"]["steps"]["error"] == "INVALID_PROVIDER_DATA"
    assert client.get("/api/v1/records").json()["records"] == before


@pytest.mark.parametrize("operation", ["disconnect", "delete"])
def test_pending_oauth_callback_cannot_undo_disconnect_or_local_deletion(
    tmp_path, monkeypatch, operation
):
    """A completed network exchange may not revive a connection invalidated meanwhile."""
    from cryptography.fernet import Fernet

    from app import google_health
    from app.schemas import UserSettings

    started, release = threading.Event(), threading.Event()

    async def paused_exchange(self, code, state, pending, expected_subject=None):
        started.set()
        await asyncio.to_thread(release.wait, 5)
        return {
            "subject": "fictional-google-subject",
            "token": {"access_token": "fictional-access-token", "scope": "openid"},
        }

    class FakeGoogle:
        def __init__(self, *args, **kwargs):
            pass

        async def verify_identity(self):
            return {"status": "connected"}

        async def get_daily_steps(self, connection, start, end):
            return []

        async def get_sleep_sessions(self, connection, start, end):
            return []

        async def aclose(self):
            pass

    monkeypatch.setattr(OAuthService, "exchange", paused_exchange)
    monkeypatch.setattr(google_health, "GoogleHealthProvider", FakeGoogle)
    settings = Settings(
        app_mode="live",
        database_url=f"sqlite:///{tmp_path / 'live.db'}",
        google_client_id="fictional-client",
        google_client_secret="fictional-secret",
        token_encryption_key=Fernet.generate_key().decode(),
        llm_backend="disabled",
        _env_file=None,
    )
    app = create_app(settings, now=lambda: NOW, provider_factory=lambda *_: FakeGoogle())
    Base.metadata.create_all(app.state.engine)
    user_id, raw_cookie, csrf = "fictional-user", "fictional-cookie", "fictional-csrf"
    with app.state.db() as db:
        db.add(
            User(
                id=user_id,
                subject="fictional-google-subject",
                settings=UserSettings(adult_confirmed=True).model_dump(mode="json"),
            )
        )
        db.flush()
        db.add(Connection(user_id=user_id, generation=1, status="connected", streams={}))
        db.add(
            Session(
                token_hash=digest(raw_cookie),
                user_id=user_id,
                csrf=csrf,
                expires_at=NOW + timedelta(days=7),
            )
        )
        db.commit()
    with TestClient(app) as client:
        client.cookies.set("wellahead_session", raw_cookie)
        assert client.get("/api/v1/auth/start", follow_redirects=False).status_code == 302
        with ThreadPoolExecutor(max_workers=1) as pool:
            callback = pool.submit(
                client.get,
                "/api/v1/auth/callback?code=fictional-code&state=fictional-state",
                follow_redirects=False,
            )
            assert started.wait(3), "OAuth exchange did not reach the pause point"
            try:
                if operation == "delete":
                    response = client.request(
                        "DELETE",
                        "/api/v1/data",
                        headers={"x-csrf-token": csrf},
                        json={"confirmation": "DELETE"},
                    )
                else:
                    response = client.delete("/api/v1/connection", headers={"x-csrf-token": csrf})
                assert response.status_code == 200, response.text
            finally:
                release.set()
            finished = callback.result(timeout=5)
        assert finished.status_code >= 400
        with app.state.db() as db:
            if operation == "delete":
                assert db.scalar(select(func.count()).select_from(User)) == 0
                assert db.scalar(select(func.count()).select_from(Connection)) == 0
            else:
                connection = db.get(Connection, user_id)
                assert connection.status == "disconnected"
                assert connection.encrypted_token is None


def test_guidance_evidence_is_frozen_and_content_changes_invalidate_drafts(running, monkeypatch):
    from app import services

    _, client, _ = running
    headers, _ = login(client)
    assessment = offer(client, headers)
    plan = draft(client, headers, assessment)
    path = f"/api/v1/assessments/{assessment['id']}/evidence/{assessment['decision']['evidence_ids'][0]}"
    before = client.get(path).json()
    loader = services.load_content

    def revised_content(name):
        values = loader(name)
        return (
            [{**value, "version": "revised-after-assessment"} for value in values]
            if name == "guidance.json"
            else values
        )

    monkeypatch.setattr(services, "load_content", revised_content)
    assert client.get(path).json() == before
    response = client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        headers=headers,
        json={"expected_revision": plan["revision"]},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "STALE_REVISION"


def test_model_consent_and_fallback_use_minimized_context_without_activating_plan(
    running, monkeypatch
):
    from app import llm

    app, client, _ = running
    headers, _ = login(client)
    calls = []

    app.state.decision_adapter = None

    async def fake_adapter(scope, snapshot, **kwargs):
        calls.append((snapshot, kwargs))
        assert kwargs["backend"] == "openai"
        assert kwargs["consent"] is True
        assert "guidance" in snapshot
        assert "user_id" not in scope["context"]
        return {
            "decision": None,
            "processing_mode": "model_unavailable",
            "metrics": {"fallback": True, "error_code": "SYNTHETIC_MODEL_FAILURE"},
        }

    monkeypatch.setattr(llm, "choose_decision", fake_adapter)
    app.state.settings.llm_backend = "openai"
    app.state.settings.llm_model = "configured-fixture-model"
    app.state.settings.llm_api_key = "fictional-key-not-a-real-credential"
    initial = post(client, "/api/v1/assessments", headers)
    assert initial["processing_mode"] == "model_consent_required"
    assert calls == []
    before = client.get("/api/v1/records").json()
    assert (
        client.patch("/api/v1/settings", headers=headers, json={"model_consent": True}).status_code
        == 200
    )
    assisted = post(client, "/api/v1/assessments", headers)
    assert len(calls) == 1
    assert assisted["processing_mode"] == "model_unavailable"
    assert assisted["question"] is None
    assert assisted["decision_source"] == "unavailable"
    assert client.get("/api/v1/records").json() == before
    assert client.get("/api/v1/plans/current").json()["plan"] is None


def test_concurrent_checkins_on_different_items_preserve_both_updates(running):
    _, client, _ = running
    headers, _ = login(client)
    plan = post(client, "/api/v1/demo/past-plan", headers)
    items = plan["items"][:2]

    def submit(item):
        return client.put(
            f"/api/v1/plans/{plan['id']}/items/{item['id']}/checkin",
            headers=headers,
            json={"completion": "done", "feasibility": 4},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, items))
    assert [response.status_code for response in responses] == [200, 200]
    saved = client.get("/api/v1/plans/current").json()["plan"]
    assert saved["summary"]["completion"]["done"] == 2
    assert saved["summary"]["completion"]["unknown"] == 1
    assert saved["revision"] == 3


def test_local_model_resource_limit_is_visible_without_loading_sdk_or_changing_records(
    running, monkeypatch
):
    from app import llm

    app, client, _ = running
    headers, _ = login(client)
    app.state.decision_adapter = None
    app.state.settings.llm_backend = "ollama"
    app.state.settings.llm_model = "qwen2.5:7b-instruct"
    app.state.settings.llm_api_key = ""
    monkeypatch.setattr(llm, "local_memory_bytes", lambda: 8 * 1024**3)
    metadata = client.get("/api/v1/session").json()["capabilities"]
    assert metadata["model_configured"] is True
    assert metadata["model_location"] == "local"
    before = client.get("/api/v1/records").json()
    client.patch("/api/v1/settings", headers=headers, json={"model_consent": True})
    client.patch("/api/v1/settings", headers=headers, json={"model_consent": True})
    result = post(client, "/api/v1/assessments", headers)
    assert result["processing_mode"] == "model_unavailable"
    assert result["model_metrics"]["error_code"] == "MODEL_RESOURCE_LIMIT"
    assert result["model_metrics"]["request_count"] == 0
    assert result["question"] is None
    assert client.get("/api/v1/records").json() == before
    assert client.get("/api/v1/plans/current").json()["plan"] is None


def test_switching_local_model_to_gemini_requires_new_cloud_opt_in(running, monkeypatch):
    from app import llm

    app, client, _ = running
    headers, _ = login(client)
    app.state.decision_adapter = None
    app.state.settings.llm_backend = "ollama"
    app.state.settings.llm_model = "configured-local-model"
    client.patch("/api/v1/settings", headers=headers, json={"model_consent": True})
    app.state.settings.llm_backend = "gemini"
    app.state.settings.llm_model = "configured-gemini-model"
    app.state.settings.gemini_api_key = "fictional-gemini-key"
    app.state.settings.llm_api_key = ""
    calls = []

    async def fake_cloud(scope, snapshot, **kwargs):
        calls.append(kwargs)
        assert kwargs["backend"] == "gemini"
        assert kwargs["api_key"] == "fictional-gemini-key"
        assert "_model_consent_scope" not in scope["context"]
        return {
            "decision": None,
            "processing_mode": "model_unavailable",
            "metrics": {"tool_calls": 0, "error_code": "MODEL_INVALID_DECISION"},
        }

    monkeypatch.setattr(llm, "choose_decision", fake_cloud)
    session = client.get("/api/v1/session").json()
    assert session["capabilities"]["model_configured"] is True
    assert session["capabilities"]["model_location"] == "external"
    assert session["user"]["settings"]["model_consent"] is False
    assert "fictional-gemini-key" not in client.get("/api/v1/session").text
    initial = post(client, "/api/v1/assessments", headers)
    assert initial["processing_mode"] == "model_consent_required"
    assert calls == []
    client.patch("/api/v1/settings", headers=headers, json={"safety": "none"})
    assert client.get("/api/v1/session").json()["user"]["settings"]["model_consent"] is False
    client.patch("/api/v1/settings", headers=headers, json={"model_consent": True})
    assisted = post(client, "/api/v1/assessments", headers)
    assert assisted["processing_mode"] == "model_unavailable"
    assert assisted["question"] is None
    assert len(calls) == 1
    assert client.get("/api/v1/plans/current").json()["plan"] is None
