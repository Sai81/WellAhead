from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, g, request

from . import proactive, reactive
from .proactive_agent import RuleBasedProactiveAgent

blueprint = Blueprint("proactive", __name__, url_prefix="/api/v1/proactive")


def _clock() -> reactive.Clock:
    timezone = current_app.config["TIMEZONE"]
    now = current_app.config["CLOCK"]()
    return reactive.Clock(
        mode=g.mode, today=now.astimezone(ZoneInfo(timezone)).date(), now=now, timezone=timezone
    )


def _agent() -> proactive.ProactiveAgent:
    return current_app.config.get("PROACTIVE_AGENT") or RuleBasedProactiveAgent()


def _error(code: str, message: str, status: int):
    return {"error": {"code": code, "message": message}}, status


@blueprint.before_request
def require_user():
    if not g.get("user_id"):
        return _error("not_connected", "Connect Google to look ahead.", 401)
    return None


@blueprint.errorhandler(reactive.ReactiveError)
def journey_error(error: reactive.ReactiveError):
    return _error(error.code, error.message, error.status)


@blueprint.post("/look-ahead")
def look_ahead():
    body = proactive.LookAheadInput.model_validate(request.get_json())
    if g.mode != "demo":  # synthetic scenarios exist only in demo mode
        body = body.model_copy(
            update={"health_scenario": "routine", "calendar_scenario": "week_ahead"}
        )
    return proactive.look_ahead(g.user_id, body, _clock(), _agent())


@blueprint.post("/feedback")
def feedback():
    body = proactive.FeedbackInput.model_validate(request.get_json())
    return proactive.feedback(g.user_id, body, _agent())


@blueprint.post("/revise")
def revise():
    body = proactive.ReviseInput.model_validate(request.get_json())
    return proactive.revise(g.user_id, body, _agent())


@blueprint.post("/start")
def start():
    body = proactive.StartInput.model_validate(request.get_json())
    return proactive.start(g.user_id, body, _clock())
