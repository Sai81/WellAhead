import hashlib
import json
import secrets
from datetime import date, timedelta
from uuid import uuid4

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, select, text

from .auth import COOKIE, current_session, digest, new_session, require_user
from .clock import parse_instant
from .content import approval_for_mode, content_metadata
from .demo import demo_user, past_plan
from .models import Assessment, Connection, OAuthPending, Plan, User
from .oauth import OAuthService, TokenVault
from .provider import ProviderError
from .schemas import (
    Answer,
    Checkin,
    DeleteData,
    DemoSession,
    Draft,
    Revision,
    SyncRequest,
    UserSettings,
)
from .services import (
    active_plan,
    assessment_response,
    comparison_for,
    ensure_revision,
    fail,
    make_assessment,
    owned,
    plan_response,
    records_for,
    supporting_state_current,
)
from .sync import sync_user
from .workflow import (
    POLICY_VERSION,
    decision_scope,
    render_decision,
    unavailable_result,
    valid_answer,
    validate_model_decision,
)

router = APIRouter(prefix="/api/v1")


def model_opted_in(settings, user):
    return (
        user.settings.get("model_consent") is True
        and user.settings.get("_model_consent_scope") == settings.model_consent_scope
    )


def public_settings(app, user):
    return {
        **{k: v for k, v in user.settings.items() if k in UserSettings.model_fields},
        "model_consent": model_opted_in(app.state.settings, user),
    }


def session_response(app, user=None, session=None):
    return {
        "authenticated": user is not None,
        "mode": app.state.settings.app_mode,
        "csrf_token": session.csrf if session else None,
        "user": {
            "id": user.id,
            "settings": public_settings(app, user),
        }
        if user
        else None,
        "capabilities": {
            "google_configured": bool(
                app.state.settings.google_client_id
                and app.state.settings.google_client_secret
                and app.state.settings.token_encryption_key
            ),
            "model_configured": bool(app.state.decision_adapter)
            or app.state.settings.model_configured,
            "model_backend": "fake_model"
            if app.state.decision_adapter
            else app.state.settings.llm_backend,
            "model_name": "Scripted test model"
            if app.state.decision_adapter
            else app.state.settings.llm_model,
            "model_location": "test"
            if app.state.decision_adapter
            else app.state.settings.model_location,
            "test_model": bool(app.state.decision_adapter),
            **content_metadata(app.state.settings.app_mode),
        },
    }


@router.get("/session")
def get_session(request: Request):
    with request.app.state.db() as db:
        session = current_session(request, db, required=False)
        user = db.get(User, session.user_id) if session else None
        return session_response(request.app, user, session)


@router.post("/demo/session")
def create_demo(body: DemoSession, request: Request, response: Response):
    app = request.app
    if app.state.settings.app_mode != "demo":
        fail(404, "NOT_FOUND")
    if (
        request.headers.get("origin") is not None
        and request.headers["origin"] not in app.state.settings.browser_origins
    ):
        fail(403, "CSRF_REJECTED")
    with app.state.db() as db:
        old = current_session(request, db, required=False)
        if old:
            db.delete(old)
        user = demo_user(db, body.profile, app.state.now())
        session = new_session(db, user.id, response, app.state.settings, app.state.now())
        db.commit()
        return session_response(app, user, session)


@router.patch("/settings")
async def update_settings(body: dict, request: Request):
    with request.app.state.db() as db:
        user, session = require_user(request, db, mutation=True)
        # Validate even partial changes against the complete strict settings schema.
        base = public_settings(request.app, user)
        from pydantic import ValidationError

        try:
            value = UserSettings.model_validate({**base, **body}).model_dump(mode="json")
        except ValidationError:
            fail(422, "INVALID_SETTINGS", "Check timezone, intervals, safety and duration.")
        if "demo_profile" in user.settings:
            value["demo_profile"] = user.settings["demo_profile"]
        if value["model_consent"]:
            value["_model_consent_scope"] = request.app.state.settings.model_consent_scope
        user.settings = value
        user.settings_revision += 1
        db.commit()
        return session_response(request.app, user, session)


@router.post("/logout")
def logout(request: Request, response: Response):
    with request.app.state.db() as db:
        _, session = require_user(request, db, mutation=True)
        db.delete(session)
        db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"logged_out": True}


@router.get("/auth/start")
def auth_start(request: Request, adult_confirmed: bool = False):
    app, settings = request.app, request.app.state.settings
    if settings.app_mode != "live":
        fail(409, "LIVE_MODE_REQUIRED", "Google connection is disabled in demo/test mode.")
    if (
        not settings.google_client_id
        or not settings.google_client_secret
        or not settings.token_encryption_key
    ):
        fail(
            503,
            "GOOGLE_NOT_CONFIGURED",
            "Configure local Google OAuth credentials and the token encryption key.",
        )
    with app.state.db() as db:
        session = current_session(request, db, required=False)
        user = db.get(User, session.user_id) if session else None
        if not adult_confirmed and not (user and user.settings.get("adult_confirmed")):
            fail(422, "ADULT_CONFIRMATION_REQUIRED")
        try:
            TokenVault(settings.token_encryption_key)
            oauth = OAuthService(
                settings.google_client_id,
                settings.google_client_secret,
                settings.google_redirect_uri,
            )
            url, payload = oauth.authorization_url()
        except (ProviderError, ValueError) as error:
            fail(
                503,
                error.code if isinstance(error, ProviderError) else "INVALID_ENCRYPTION_KEY",
                "Check the local OAuth configuration and encryption key.",
            )
        if user:
            connection = db.get(Connection, user.id)
            payload["connection_generation"] = connection.generation if connection else None
        raw = secrets.token_urlsafe(32)
        # Bind OAuth state to an HttpOnly browser cookie, never to user-supplied identity.
        db.add(
            OAuthPending(
                token_hash=digest(raw),
                user_id=user.id if user else None,
                payload=payload,
                expires_at=app.state.now() + timedelta(minutes=10),
            )
        )
        db.commit()
    response = RedirectResponse(url, status_code=302)
    response.set_cookie(
        "wellahead_oauth",
        raw,
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookie,
        path="/api/v1/auth",
    )
    return response


@router.get("/auth/callback")
async def auth_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    app, settings = request.app, request.app.state.settings
    if settings.app_mode != "live":
        fail(404, "NOT_FOUND")
    with app.state.db() as db:
        pending = db.get(OAuthPending, digest(request.cookies.get("wellahead_oauth", "")))
        if not pending:
            fail(409, "INVALID_OAUTH_STATE")
        payload, user_id, expiry = pending.payload, pending.user_id, pending.expires_at
        user = db.get(User, user_id) if user_id else None
        expected_subject = user.subject if user else None
        db.delete(pending)
        db.commit()  # Consume before any exchange; errors and replays cannot reuse it.
        if parse_instant(expiry.isoformat()) <= app.state.now() or error or not code:
            fail(409, "INVALID_OAUTH_STATE")
        if user_id and not user:
            fail(409, "INVALID_OAUTH_STATE")
    oauth = OAuthService(
        settings.google_client_id, settings.google_client_secret, settings.google_redirect_uri
    )
    provider = None
    try:
        result = await oauth.exchange(code, state, payload, expected_subject=expected_subject)
        from .google_health import GoogleHealthProvider

        provider = GoogleHealthProvider(result["token"])
        identity = await provider.verify_identity()
        vault = TokenVault(settings.token_encryption_key)
        encrypted = vault.encrypt(result["token"])
    except ProviderError as exc:
        fail(503 if exc.code == "PROVIDER_UNAVAILABLE" else 409, exc.code, exc.message)
    finally:
        if provider and getattr(provider, "aclose", None):
            await provider.aclose()
    response = RedirectResponse(settings.app_origin, status_code=303)
    response.delete_cookie("wellahead_oauth", path="/api/v1/auth")
    with app.state.db() as db:
        db.execute(text("BEGIN IMMEDIATE"))
        if user_id:
            original = db.get(User, user_id)
            connection = db.get(Connection, user_id)
            actual_generation = connection.generation if connection else None
            if not original or actual_generation != payload.get("connection_generation"):
                fail(
                    409,
                    "INVALID_OAUTH_STATE",
                    "The account connection changed during authorization. Start again.",
                )
        user = db.scalar(select(User).where(User.subject == result["subject"]))
        if not user:
            user = User(
                id=str(uuid4()),
                subject=result["subject"],
                settings=UserSettings(adult_confirmed=True).model_dump(mode="json"),
            )
            db.add(user)
            db.flush()
        connection = db.get(Connection, user.id)
        if not connection:
            connection = Connection(user_id=user.id, generation=0)
            db.add(connection)
        connection.generation += 1
        connection.status = identity["status"]
        connection.scopes = result["token"].get("scope", "").split()
        connection.encrypted_token = encrypted
        # Invalidate freshness across connections without discarding existing records.
        connection.streams = {}
        new_session(db, user.id, response, settings, app.state.now())
        db.commit()
        synced_user_id = user.id
    if identity["status"] in {"connected", "partial_permissions"}:
        await sync_user(app, synced_user_id, full=True)
    return response


@router.get("/connection")
def connection_status(request: Request):
    with request.app.state.db() as db:
        user, _ = require_user(request, db)
        connection = db.get(Connection, user.id)
        return {
            "status": connection.status if connection else "disconnected",
            "streams": connection.streams if connection else {},
            "mode": request.app.state.settings.app_mode,
        }


@router.post("/sync")
async def refresh(body: SyncRequest, request: Request):
    with request.app.state.db() as db:
        user, _ = require_user(request, db, mutation=True)
        user_id = user.id
    return await sync_user(request.app, user_id, full=body.full)


async def revoke_token(token):
    if not token:
        return False
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            result = await client.post(
                "https://oauth2.googleapis.com/revoke", data={"token": token}
            )
            return result.is_success
    except httpx.HTTPError:
        return False


@router.delete("/connection")
async def disconnect(request: Request):
    app = request.app
    token = None
    with app.state.db() as db:
        user, _ = require_user(request, db, mutation=True)
        connection = db.get(Connection, user.id)
        if connection:
            if connection.encrypted_token and app.state.settings.token_encryption_key:
                try:
                    data = TokenVault(app.state.settings.token_encryption_key).decrypt(
                        connection.encrypted_token
                    )
                    token = data.get("refresh_token") or data.get("access_token")
                except ProviderError:
                    pass
            connection.generation += 1
            connection.status, connection.encrypted_token = "disconnected", None
            db.commit()
    revoked = await revoke_token(token) if app.state.settings.app_mode == "live" else False
    return {
        "status": "disconnected",
        "remote_revoked": revoked,
        "notice": "You can also remove WellAhead permissions in your Google Account's third-party connections.",
    }


@router.delete("/data")
async def delete_data(body: DeleteData, request: Request, response: Response):
    app = request.app
    # Deletion cascades and SQLite secure_delete; DELETE journal mode avoids residual WAL.
    # In-flight sync checks absence/generation before publishing and cannot recreate this user.
    with app.state.db() as db:
        user, _ = require_user(request, db, mutation=True)
        db.execute(delete(OAuthPending).where(OAuthPending.user_id == user.id))
        db.delete(user)
        db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {
        "deleted": True,
        "notice": "Local application data removed. This is not a forensic secure-erasure guarantee. Remove Google permissions in your account if connected.",
    }


@router.get("/records")
def records(request: Request, start: date | None = None, end: date | None = None):
    with request.app.state.db() as db:
        user, _ = require_user(request, db)
        from zoneinfo import ZoneInfo

        today = request.app.state.now().astimezone(ZoneInfo(user.settings["timezone"])).date()
        start = start or today - timedelta(days=21)
        end = end or today
        if start > end or (end - start).days > 366:
            fail(422, "INVALID_DATE_RANGE")
        by_day = {}
        for row in records_for(db, user.id):
            by_day.setdefault(row.civil_date, {})[row.metric] = row.payload
        result = []
        for index in range((end - start).days + 1):
            day = (start + timedelta(days=index)).isoformat()
            values = by_day.get(day, {})
            steps = values.get("recorded_steps", {})
            result.append(
                {
                    "date": day,
                    "value": steps.get("value"),
                    "status": steps.get("status", "missing"),
                    "provisional": steps.get("provisional", False),
                    "wear_coverage": steps.get("wear_coverage", "unknown"),
                    "sleep_minutes": values.get("main_sleep_minutes", {}).get("value"),
                    "sleep_status": values.get("main_sleep_minutes", {}).get("status", "missing"),
                    "source": steps.get(
                        "source",
                        "google_health"
                        if request.app.state.settings.app_mode == "live"
                        else "synthetic",
                    ),
                    "evidence_id": steps.get("evidence_id"),
                }
            )
        connection = db.get(Connection, user.id)
        return {"records": result, "streams": connection.streams if connection else {}}


async def model_assist(app, assessment, user):
    from .llm import PROMPT_VERSION, choose_decision

    settings = app.state.settings
    scope = decision_scope(
        assessment.payload["comparison"],
        assessment.payload["context"],
        assessment.payload["answers"],
        content_approved=approval_for_mode(settings.app_mode),
        revision=assessment.revision,
    )
    scope["guidance"] = assessment.payload["guidance_snapshot"]
    provider = "fake_model" if app.state.decision_adapter else settings.llm_backend
    model_name = "scripted-test-model" if app.state.decision_adapter else settings.llm_model
    stable_context = {
        key: scope["context"].get(key)
        for key in (
            "adult_confirmed",
            "safety",
            "willing",
            "duration_minutes",
            "timezone",
            "available_days",
            "available_times",
            "wear_context",
            "practical_barrier",
        )
    }
    fingerprint_data = {
        "policy": POLICY_VERSION,
        "prompt": PROMPT_VERSION,
        "provider": provider,
        "model": model_name,
        "comparison": scope["comparison"],
        "context": stable_context,
        "answers": scope["answers"],
        "question_ids": [q["id"] for q in scope["questions"]],
        "candidate_ids": [item["id"] for item in scope["candidates"]],
        "guidance": assessment.payload["guidance_snapshot"],
        "content_approved": scope["constraints"]["content_approved"],
    }
    fingerprint = hashlib.sha256(json.dumps(fingerprint_data, sort_keys=True).encode()).hexdigest()
    cache_allowed = app.state.decision_adapter is not None or (
        settings.llm_backend != "disabled" and model_opted_in(settings, user)
    )
    cached = None
    with app.state.db() as cache_db:
        if cache_allowed:
            rows = cache_db.scalars(
                select(Assessment)
                .where(Assessment.user_id == user.id, Assessment.id != assessment.id)
                .order_by(Assessment.created_at.desc())
                .limit(50)
            ).all()
            for row in rows:
                if (
                    row.payload.get("decision_fingerprint") == fingerprint
                    and row.payload.get("decision_source") == "model"
                    and row.payload.get("policy_version") == POLICY_VERSION
                ):
                    try:
                        if app.state.now() - parse_instant(row.payload["created_at"]) >= timedelta(
                            hours=24
                        ):
                            continue
                        cached_decision = validate_model_decision(
                            row.payload["result"]["decision"], scope
                        )
                        cached = render_decision(cached_decision, scope)
                        break
                    except (KeyError, TypeError, ValueError):
                        continue
    if cached is not None:
        result = {
            "decision": cached["decision"],
            "processing_mode": "model_reused",
            "metrics": {
                "request_count": 0,
                "tool_calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_hit": True,
            },
        }
        rendered, decision_source = cached, "model"
    else:
        if app.state.decision_adapter:
            if not model_opted_in(settings, user):
                result = {
                    "decision": None,
                    "processing_mode": "model_consent_required",
                    "metrics": {
                        "error_code": "MODEL_CONSENT_REQUIRED",
                        "request_count": 0,
                        "tool_calls": 0,
                        "fallback": False,
                    },
                }
            else:
                result = await app.state.decision_adapter(scope)
        elif settings.llm_backend == "disabled":
            result = {
                "decision": None,
                "processing_mode": "model_unavailable",
                "metrics": {
                    "error_code": "MODEL_DISABLED",
                    "request_count": 0,
                    "tool_calls": 0,
                    "fallback": False,
                },
            }
        elif not model_opted_in(settings, user):
            result = {
                "decision": None,
                "processing_mode": "model_consent_required",
                "metrics": {
                    "error_code": "MODEL_CONSENT_REQUIRED",
                    "request_count": 0,
                    "tool_calls": 0,
                    "fallback": False,
                },
            }
        else:
            result = await choose_decision(
                scope,
                {"guidance": assessment.payload["guidance_snapshot"]},
                consent=True,
                backend=settings.llm_backend,
                model=settings.llm_model,
                api_key=settings.model_api_key,
                ollama_base_url=settings.ollama_base_url,
                timeout=settings.llm_timeout_seconds,
            )
        decision = result.get("decision")
        try:
            rendered = (
                render_decision(validate_model_decision(decision, scope), scope)
                if decision
                else None
            )
        except (TypeError, ValueError):
            rendered = None
            result.setdefault("metrics", {})["error_code"] = "MODEL_INVALID_DECISION"
        if rendered is None:
            reason = (result.get("metrics") or {}).get("error_code", "MODEL_UNAVAILABLE")
            if reason not in {
                "MODEL_DISABLED",
                "MODEL_CONSENT_REQUIRED",
                "CONSENT_DECLINED",
                "MODEL_UNCONFIGURED",
                "MODEL_RESOURCE_LIMIT",
                "MODEL_BUSY",
                "MODEL_TIMEOUT",
                "MODEL_INVALID_DECISION",
            }:
                reason = "MODEL_UNAVAILABLE"
            rendered = unavailable_result(
                assessment.payload["comparison"],
                assessment.payload["context"],
                assessment.payload["answers"],
                reason_code=reason,
            )
            decision_source = "unavailable"
        else:
            decision_source = "model"
    with app.state.db() as fresh:
        fresh.execute(text("BEGIN IMMEDIATE"))
        current = fresh.get(Assessment, assessment.id)
        owner = fresh.get(User, user.id)
        if (
            current
            and owner
            and current.revision == assessment.revision
            and (
                app.state.decision_adapter is not None
                or model_opted_in(settings, owner)
                or (result.get("metrics") or {}).get("error_code")
                in {"MODEL_DISABLED", "MODEL_CONSENT_REQUIRED", "CONSENT_DECLINED"}
            )
            and current.payload.get("policy_version") == POLICY_VERSION
        ):
            current.payload = {
                **current.payload,
                "result": rendered,
                "decision_source": decision_source,
                "processing_mode": result["processing_mode"],
                "model_metrics": result["metrics"],
                "policy_version": POLICY_VERSION,
                "decision_fingerprint": fingerprint if decision_source == "model" else None,
                "decision_reused": bool((result.get("metrics") or {}).get("cache_hit")),
            }
            current.state = rendered["status"]
            fresh.commit()


@router.post("/assessments")
async def create_assessment(request: Request):
    app = request.app
    with app.state.db() as db:
        user, _ = require_user(request, db, mutation=True)
        assessment = make_assessment(
            db,
            user,
            app.state.settings.app_mode,
            app.state.now(),
            model_metadata={
                "model_backend": app.state.settings.llm_backend,
                "model_location": app.state.settings.model_location,
                "model_name": app.state.settings.llm_model,
                "model_consent": model_opted_in(app.state.settings, user),
            },
        )
        # Persist before awaiting a model; immutable evidence remains the source of truth.
        db.commit()
        await model_assist(app, assessment, user)
        db.expire_all()
        return assessment_response(owned(db, Assessment, assessment.id, user.id))


@router.get("/assessments/{assessment_id}")
def get_assessment(assessment_id: str, request: Request):
    with request.app.state.db() as db:
        user, _ = require_user(request, db)
        return assessment_response(owned(db, Assessment, assessment_id, user.id))


@router.post("/assessments/{assessment_id}/answers")
async def answer_assessment(assessment_id: str, body: Answer, request: Request):
    app = request.app
    with app.state.db() as db:
        user, _ = require_user(request, db, mutation=True)
        assessment = owned(db, Assessment, assessment_id, user.id)
        previous = assessment.payload["answers"]
        if body.question_id in previous:
            if previous[body.question_id] == body.answer:
                return assessment_response(assessment)
            fail(409, "INVALID_TRANSITION", "This question has already been answered.")
        ensure_revision(assessment, body.expected_revision)
        supporting_state_current(db, assessment, user, app.state.now())
        if assessment.payload.get("decision_source") != "model":
            fail(
                409,
                "MODEL_DECISION_REQUIRED",
                "The assistant must select a question before it can be answered.",
            )
        question = assessment.payload["result"]["question"]
        if not question or body.question_id != question["id"]:
            fail(409, "INVALID_TRANSITION")
        if not valid_answer(body.question_id, body.answer):
            fail(422, "INVALID_ANSWER")
        answers = {**previous, body.question_id: body.answer}
        assessment.revision += 1
        pending = unavailable_result(
            assessment.payload["comparison"],
            assessment.payload["context"],
            answers,
            reason_code="MODEL_PENDING",
        )
        assessment.state = "defer"
        assessment.payload = {
            **assessment.payload,
            "answers": answers,
            "result": pending,
            "decision_source": "unavailable",
            "processing_mode": "model_pending",
            "model_metrics": {},
        }
        db.commit()
        await model_assist(app, assessment, user)
        db.expire_all()
        return assessment_response(owned(db, Assessment, assessment_id, user.id))


@router.get("/assessments/{assessment_id}/evidence/{evidence_id:path}")
def evidence(assessment_id: str, evidence_id: str, request: Request):
    with request.app.state.db() as db:
        user, _ = require_user(request, db)
        assessment = owned(db, Assessment, assessment_id, user.id)
        comparison = assessment.payload["comparison"]
        if evidence_id == comparison.get("id") or evidence_id in comparison.get("evidence_ids", []):
            return {
                "comparison": comparison,
                "context": assessment.payload["context"],
                "answers": assessment.payload["answers"],
                "guidance": assessment.payload["guidance_snapshot"],
                "notice": "Frozen evidence at assessment time; prototype thresholds are not clinical criteria.",
            }
        fail(404, "NOT_FOUND")


@router.post("/assessments/{assessment_id}/draft")
def draft_plan(assessment_id: str, body: Draft, request: Request):
    app = request.app
    with app.state.db() as db:
        user, _ = require_user(request, db, mutation=True)
        assessment = owned(db, Assessment, assessment_id, user.id)
        ensure_revision(assessment, body.expected_revision)
        supporting_state_current(db, assessment, user, app.state.now())
        candidate = next(
            (c for c in assessment.payload["result"]["candidates"] if c["id"] == body.candidate_id),
            None,
        )
        if assessment.payload.get("decision_source") != "model" or not candidate:
            fail(409, "NO_ELIGIBLE_PLAN")
        plan = Plan(
            id=str(uuid4()),
            user_id=user.id,
            assessment_id=assessment.id,
            state="draft",
            payload={
                **candidate,
                "candidate_id": candidate["id"],
                "assessment_revision": assessment.revision,
                "created_at": app.state.now().isoformat(),
                "synthetic": app.state.settings.app_mode != "live",
            },
        )
        db.add(plan)
        db.commit()
        return plan_response(plan)


@router.get("/plans/current")
def current_plan(request: Request):
    with request.app.state.db() as db:
        user, _ = require_user(request, db)
        plan = active_plan(db, user.id) or db.scalar(
            select(Plan).where(Plan.user_id == user.id).order_by(Plan.created_at.desc())
        )
        return {"plan": plan_response(plan) if plan else None}


@router.post("/plans/{plan_id}/approve")
def approve_plan(plan_id: str, body: Revision, request: Request):
    app = request.app
    with app.state.db() as db:
        user, _ = require_user(request, db, mutation=True)
        plan = owned(db, Plan, plan_id, user.id)
        if plan.state == "active":
            return plan_response(plan)  # Identical approval retries cannot duplicate activation.
        ensure_revision(plan, body.expected_revision)
        if plan.state != "draft":
            fail(409, "INVALID_TRANSITION")
        assessment = owned(db, Assessment, plan.assessment_id, user.id)
        supporting_state_current(db, assessment, user, app.state.now())
        if plan.payload["assessment_revision"] != assessment.revision:
            fail(409, "STALE_REVISION")
        current_comparison = comparison_for(db, user, app.state.now())
        current_scope = decision_scope(
            current_comparison,
            assessment.payload["context"],
            assessment.payload["answers"],
            content_approved=approval_for_mode(app.state.settings.app_mode),
            revision=assessment.revision,
        )
        try:
            selected = validate_model_decision(
                assessment.payload["result"]["decision"], current_scope
            )
        except (TypeError, ValueError):
            selected = None
        if (
            assessment.payload.get("decision_source") != "model"
            or not selected
            or selected["status"] != "offer_plan"
        ):
            fail(409, "NO_ELIGIBLE_PLAN")
        if selected["candidate_id"] != plan.payload["candidate_id"]:
            fail(409, "STALE_REVISION", "Plan eligibility changed; create a fresh draft.")
        if any(
            parse_instant(item["starts_at"]) <= app.state.now() for item in plan.payload["items"]
        ):
            fail(409, "STALE_REVISION", "A scheduled time has passed; create a fresh plan.")
        if active_plan(db, user.id):
            fail(409, "ACTIVE_PLAN_EXISTS")
        plan.state = "active"
        plan.revision += 1
        plan.payload = {**plan.payload, "approved_at": app.state.now().isoformat()}
        db.commit()
        return plan_response(plan)


@router.post("/plans/{plan_id}/cancel")
def cancel_plan(plan_id: str, body: Revision, request: Request):
    with request.app.state.db() as db:
        user, _ = require_user(request, db, mutation=True)
        plan = owned(db, Plan, plan_id, user.id)
        if plan.state == "cancelled":
            return plan_response(plan)
        ensure_revision(plan, body.expected_revision)
        if plan.state not in {"draft", "active"}:
            fail(409, "INVALID_TRANSITION")
        plan.state, plan.revision = "cancelled", plan.revision + 1
        db.commit()
        return plan_response(plan)


@router.put("/plans/{plan_id}/items/{item_id}/checkin")
def checkin(plan_id: str, item_id: str, body: Checkin, request: Request):
    with request.app.state.db() as db:
        user, _ = require_user(request, db, mutation=True)
        plan = owned(db, Plan, plan_id, user.id)
        if plan.state not in {"active", "completed"}:
            fail(409, "INVALID_TRANSITION")
        items = [dict(item) for item in plan.payload["items"]]
        item = next((i for i in items if i["id"] == item_id), None)
        if item is None:
            fail(404, "NOT_FOUND")
        if parse_instant(item["starts_at"]) > request.app.state.now():
            fail(409, "FUTURE_CHECKIN", "Check in after the scheduled start time.")
        value = body.model_dump()
        if all(item.get(key) == val for key, val in value.items()):
            return plan_response(plan)
        item.update(value)
        plan.payload = {**plan.payload, "items": items}
        plan.revision += 1
        if all(i["completion"] != "unknown" for i in items):
            plan.state = "completed"
        db.commit()
        return plan_response(plan)


@router.post("/demo/past-plan")
def seed_past_plan(request: Request):
    if request.app.state.settings.app_mode != "demo":
        fail(404, "NOT_FOUND")
    with request.app.state.db() as db:
        user, _ = require_user(request, db, mutation=True)
        if active_plan(db, user.id):
            fail(
                409,
                "ACTIVE_PLAN_EXISTS",
                "Cancel the active plan before loading fictional history.",
            )
        plan = past_plan(db, user.id, request.app.state.now())
        db.commit()
        return plan_response(plan)
