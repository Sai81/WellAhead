import os
import secrets
from datetime import UTC, date, datetime, time
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from flask import Flask, current_app, g, redirect, request, session
from pydantic import ValidationError

from . import (
    baselines,
    checkin_routes,
    demo_calendar,
    demo_data,
    fixtures,
    google_connection,
    health,
    preference_routes,
    proactive_routes,
    reactive_routes,
    scenarios,
    schedule_routes,
)
from .browser_session import BrowserSessionStore
from .calendar import get_calendar_busy
from .contracts import CalendarRange, DateRange, GoalInput
from .db import migrate, transaction
from .llm import DEFAULT_MODEL, ClaudeModel, assistant_info
from .oauth import TokenVault
from .proactive_agent import LLMProactiveAgent
from .provider import ProviderError
from .reactive_agent import LLMAgent

ROOT = Path(__file__).resolve().parents[2]


def now() -> datetime:
    return current_app.config["CLOCK"]()


def today():
    return now().astimezone(ZoneInfo(current_app.config["TIMEZONE"])).date()


def api_error(code: str, message: str, status: int):
    return {"error": {"code": code, "message": message}}, status


def create_app(overrides: dict | None = None) -> Flask:
    load_dotenv(ROOT / ".env")
    app = Flask(__name__)
    app.config.from_mapping(
        MODE=os.getenv("WELLAHEAD_MODE", "demo"),
        DATA_DIR=ROOT / "var",
        TIMEZONE=os.getenv("WELLAHEAD_TIMEZONE", "UTC"),
        SECRET_KEY=os.getenv("FLASK_SECRET_KEY"),
        GOOGLE_CLIENT_ID=os.getenv("GOOGLE_CLIENT_ID"),
        GOOGLE_CLIENT_SECRET=os.getenv("GOOGLE_CLIENT_SECRET"),
        GOOGLE_REDIRECT_URI=os.getenv(
            "GOOGLE_REDIRECT_URI", "http://localhost:5173/api/v1/google/callback"
        ),
        FRONTEND_ORIGIN=os.getenv("WELLAHEAD_FRONTEND_ORIGIN", "http://localhost:5173"),
        TOKEN_KEY=os.getenv("TOKEN_ENCRYPTION_KEY"),
        ASSISTANT=os.getenv("WELLAHEAD_ASSISTANT", "rules"),
        ASSISTANT_MODEL=os.getenv("WELLAHEAD_MODEL", DEFAULT_MODEL),
        LLM=None,
        # Demo mode only: a generated dataset to serve instead of the fixtures (see demo_data.py).
        DEMO_DATA=os.getenv("WELLAHEAD_DEMO_DATA"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=16 * 1024,
        CLOCK=lambda: datetime.now(UTC),
    )
    if overrides:
        app.config.update(overrides)
    mode = app.config["MODE"]
    if mode not in {"live", "demo", "test"}:
        raise ValueError("WELLAHEAD_MODE must be demo, live or test.")
    if app.config["ASSISTANT"] not in {"rules", "model"}:
        raise ValueError("WELLAHEAD_ASSISTANT must be rules or model.")
    ZoneInfo(app.config["TIMEZONE"])
    anchor = os.getenv("WELLAHEAD_TODAY")
    if anchor and "CLOCK" not in (overrides or {}):  # a caller's own clock always wins
        # Demo and test data are written around a particular day, so a demo can be run on the
        # day the data describes. The clock keeps ticking from there rather than freezing, which
        # leaves the five-hour session window behaving normally.
        if mode == "live":
            raise ValueError("WELLAHEAD_TODAY is for demo and test data, not live mode.")
        start = datetime.combine(
            date.fromisoformat(anchor), time(9), ZoneInfo(app.config["TIMEZONE"])
        )
        offset = start.astimezone(UTC) - datetime.now(UTC)
        app.config["CLOCK"] = lambda: datetime.now(UTC) + offset
    app.config["SESSION_COOKIE_NAME"] = f"wellahead_{mode}"
    app.config["SESSION_COOKIE_SECURE"] = urlsplit(app.config["FRONTEND_ORIGIN"]).scheme == "https"
    if not app.secret_key:
        if mode == "live":
            raise ValueError("Set FLASK_SECRET_KEY before starting live mode.")
        app.secret_key = secrets.token_hex(32)
    if mode == "live" and app.config["TOKEN_KEY"]:
        TokenVault(app.config["TOKEN_KEY"])
    app.config["DATABASE"] = Path(app.config["DATA_DIR"]) / f"{mode}.db"
    migrate(app.config["DATABASE"])
    # Tests pass a fake LLM. They never build a real one from a developer's .env.
    if app.config["LLM"] is None and mode != "test" and app.config["ASSISTANT"] == "model":
        app.config["LLM"] = ClaudeModel(app.config["ASSISTANT_MODEL"])
    if app.config["LLM"] and not app.config.get("REACTIVE_AGENT"):
        app.config["REACTIVE_AGENT"] = LLMAgent(app.config["LLM"])
    if app.config["LLM"] and not app.config.get("PROACTIVE_AGENT"):
        app.config["PROACTIVE_AGENT"] = LLMProactiveAgent(app.config["LLM"])
    app.session_interface = BrowserSessionStore()

    @app.after_request
    def protect_api(response):
        if request.path.startswith("/api/"):
            response.cache_control.no_store = True
        return response

    @app.before_request
    def resolve_session():
        if not request.path.startswith("/api/") or request.path == "/api/v1/healthz":
            return None
        g.mode = "demo" if mode == "test" else mode
        g.user_id = session.get("user_id")
        # The disruption scenario this browser picked (demo only); fixtures.py reads it.
        g.demo_scenario = session.get("demo_scenario") if g.mode == "demo" else None
        if g.user_id:
            with transaction(app.config["DATABASE"]) as db:
                if not db.execute("SELECT id FROM users WHERE id = ?", (g.user_id,)).fetchone():
                    session.clear()
                    g.user_id = None
        if g.mode == "demo" and not g.user_id:
            g.user_id = secrets.token_hex(16)
            with transaction(app.config["DATABASE"], write=True) as db:
                db.execute("INSERT INTO users (id) VALUES (?)", (g.user_id,))
            session["user_id"] = g.user_id
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            csrf = session.get("csrf_token")
            sent = request.headers.get("X-CSRF-Token")
            if not csrf or not sent or not secrets.compare_digest(csrf.encode(), sent.encode()):
                return api_error("csrf", "Reload the page and try again.", 403)
        return None

    @app.errorhandler(ValidationError)
    def invalid_input(_error):
        return api_error("invalid_input", "Check the requested dates or values.", 400)

    @app.errorhandler(ProviderError)
    def provider_failure(error):
        codes = {"GOOGLE_NOT_CONFIGURED": 503, "MISSING_SCOPE": 403, "RECONNECT_REQUIRED": 401}
        return api_error(error.code.lower(), error.message, codes.get(error.code, 502))

    @app.get("/api/v1/session")
    def session_info():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        scopes, can_refresh = (
            google_connection.capabilities(g.user_id)
            if g.mode == "live"
            else (
                {"steps": True, "sleep": True, "heart_rate": True, "calendar": True},
                False,
            )
        )
        return {
            "mode": g.mode,
            "connected": bool(g.user_id),
            "csrf_token": session["csrf_token"],
            "today": today().isoformat(),
            "timezone": app.config["TIMEZONE"],
            "capabilities": scopes,
            "can_refresh": can_refresh,
            "google_configured": g.mode == "live" and google_connection.oauth_ready(),
            "assistant": assistant_info(app.config["LLM"]),
            "demo_scenario": g.demo_scenario,
        }

    @app.get("/api/v1/demo/scenarios")
    def demo_scenarios():
        if g.mode != "demo":
            return api_error("live_mode", "Scenarios are for demo data only.", 409)
        return {
            "chosen": g.demo_scenario,
            "dataset": bool(demo_data.bundle()),
            "scenarios": [
                {"id": key, "name": item.name, "summary": item.summary, "expect": item.expect}
                for key, item in scenarios.SCENARIOS.items()
            ],
        }

    @app.put("/api/v1/demo/scenario")
    def choose_demo_scenario():
        if g.mode != "demo":
            return api_error("live_mode", "Scenarios are for demo data only.", 409)
        chosen = (request.get_json(silent=True) or {}).get("scenario")
        if chosen is not None and chosen not in scenarios.SCENARIOS:
            return api_error("invalid_scenario", "Choose one of the listed scenarios.", 400)
        session["demo_scenario"] = chosen
        return {"chosen": chosen}

    @app.post("/api/v1/google/connect")
    def google_connect():
        if g.mode != "live":
            return api_error("demo_mode", "This demo uses synthetic data.", 409)
        return {"authorization_url": google_connection.begin(g.user_id)}

    @app.get("/api/v1/google/callback")
    def google_callback():
        if g.mode != "live":
            return api_error("demo_mode", "This demo uses synthetic data.", 409)
        destination = app.config["FRONTEND_ORIGIN"].rstrip("/") + "/"
        try:
            google_connection.complete(
                request.args.get("code", ""),
                request.args.get("state", ""),
                denied="error" in request.args,
            )
        except ProviderError as error:
            app.logger.info("Google consent did not complete (%s)", error.code)
            destination += "?connection=failed"
        response = redirect(destination, code=303)
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/api/v1/health/days")
    def health_days():
        query = request.args.to_dict()
        scenario = query.pop("scenario", "routine") if g.mode == "demo" else "routine"
        window = DateRange.model_validate(query)
        if window.end_date > today():
            return api_error("invalid_range", "Use completed local dates.", 400)
        if g.mode == "demo":
            if scenario not in {"routine", "sparse"}:
                return api_error("invalid_scenario", "Choose a known demo health scenario.", 400)
            return fixtures.health_days(window, today(), scenario=scenario)
        if not g.user_id:
            return api_error(
                "not_connected", "Connect Google to retrieve your health records.", 401
            )
        return health.get_health_days(g.user_id, window.start_date, window.end_date)

    @app.post("/api/v1/health/refresh")
    def health_refresh():
        window = DateRange.model_validate(request.get_json())
        if window.end_date > today():
            return api_error("invalid_range", "Use completed local dates.", 400)
        if g.mode == "demo":
            return fixtures.health_days(window, today())
        if not g.user_id:
            return api_error(
                "not_connected", "Connect Google to retrieve your health records.", 401
            )
        return health.refresh_health(g.user_id, window)

    @app.get("/api/v1/calendar/busy")
    def calendar_busy():
        query = request.args.to_dict()
        scenario = query.pop("scenario", "busy") if g.mode == "demo" else None
        window = CalendarRange.model_validate(query)
        if g.mode == "demo":
            if scenario not in {"busy", "empty", "denied"}:
                return api_error("invalid_scenario", "Choose a known demo calendar scenario.", 400)
            return demo_calendar.get_busy(g.user_id, window, today(), scenario=scenario)
        if not g.user_id:
            return api_error(
                "not_connected", "Connect Google to retrieve calendar availability.", 401
            )
        return get_calendar_busy(g.user_id, window.start_date, window.end_date, window.timezone)

    @app.get("/api/v1/healthz")
    def healthcheck():
        return {"status": "ok"}

    @app.get("/api/v1/baselines")
    def baseline_settings():
        if not g.user_id:
            return api_error("not_connected", "Connect Google to view baseline settings.", 401)
        scenario = request.args.get("scenario", "routine")
        if scenario not in ({"routine", "sparse"} if g.mode == "demo" else {"routine"}):
            return api_error("invalid_scenario", "Choose a known demo health scenario.", 400)
        try:
            days = int(request.args.get("days", baselines.REFERENCE_DAYS))
        except ValueError:
            days = 0
        if days not in baselines.REFERENCE_CHOICES:
            return api_error(
                "invalid_window",
                "Choose one of the reference windows the dashboard offers.",
                400,
            )
        return baselines.baseline_settings(
            g.user_id, today(), mode=g.mode, scenario=scenario, reference_days=days
        )

    # Every routine takes a goal now, so the converter lists all eight. Flask matches the
    # name exactly, which keeps an unknown metric a 404 rather than a database error.
    @app.route("/api/v1/goals/<any(steps,sleep,bedtime,wake_time,active_zone_minutes,resting_hr,workout_minutes,calories_out):metric>", methods=["PUT", "DELETE"])
    def goal(metric):
        if not g.user_id:
            return api_error("not_connected", "Connect Google to save a goal.", 401)
        value = None
        if request.method == "PUT":
            value = GoalInput.model_validate(request.get_json()).value
            if metric == "sleep" and not 1 <= value <= 1440:
                return api_error("invalid_input", "Use a value from 1 to 1440 minutes.", 400)
        baselines.set_goal(g.user_id, metric, value)
        return {"metric": metric, "goal": value}

    app.register_blueprint(reactive_routes.blueprint)
    app.register_blueprint(proactive_routes.blueprint)
    app.register_blueprint(schedule_routes.blueprint)
    app.register_blueprint(checkin_routes.blueprint)
    app.register_blueprint(preference_routes.blueprint)
    return app
