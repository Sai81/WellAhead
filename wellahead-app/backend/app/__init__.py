import os
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from flask import Flask, current_app, g, request, session
from pydantic import ValidationError

from . import fixtures
from .contracts import CalendarRange, DateRange
from .db import migrate, transaction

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
    ZoneInfo(app.config["TIMEZONE"])
    if not app.secret_key:
        if mode == "live":
            raise ValueError("Set FLASK_SECRET_KEY before starting live mode.")
        app.secret_key = secrets.token_hex(32)
    app.config["DATABASE"] = Path(app.config["DATA_DIR"]) / f"{mode}.db"
    migrate(app.config["DATABASE"])

    @app.after_request
    def protect_api(response):
        if request.path.startswith("/api/"):
            response.cache_control.no_store = True
        return response

    @app.before_request
    def resolve_session():
        if not request.path.startswith("/api/"):
            return None
        g.mode = "demo" if mode == "test" else mode
        g.user_id = session.get("user_id")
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

    @app.get("/api/v1/session")
    def session_info():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return {"mode": g.mode, "connected": bool(g.user_id), "csrf_token": session["csrf_token"],
                "today": today().isoformat(), "timezone": app.config["TIMEZONE"]}

    @app.get("/api/v1/health/days")
    def health_days():
        window = DateRange.model_validate(request.args.to_dict())
        if window.end_date > today():
            return api_error("invalid_range", "Use completed local dates.", 400)
        if g.mode == "demo":
            return fixtures.health_days(window, today())
        return api_error("not_connected", "Connect Google to retrieve your health records.", 401)

    @app.get("/api/v1/calendar/busy")
    def calendar_busy():
        query = request.args.to_dict()
        scenario = query.pop("scenario", "busy")
        window = CalendarRange.model_validate(query)
        if g.mode == "demo" and scenario in {"busy", "empty", "denied"}:
            return fixtures.calendar_busy(window, today(), scenario=scenario)
        return api_error("calendar_unavailable", "Calendar availability is unavailable.", 503)

    @app.get("/api/v1/healthz")
    def healthcheck():
        return {"status": "ok"}

    return app


def recent_dates(days: int = 21):
    anchor = today()
    return DateRange(start_date=anchor - timedelta(days=days), end_date=anchor)
