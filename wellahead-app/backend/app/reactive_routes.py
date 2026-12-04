from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, g, request

from . import reactive
from .reactive_agent import RuleBasedAgent

blueprint = Blueprint("reactive", __name__, url_prefix="/api/v1/reactive")


def _clock() -> reactive.Clock:
    timezone = current_app.config["TIMEZONE"]
    now = current_app.config["CLOCK"]()
    return reactive.Clock(
        mode=g.mode, today=now.astimezone(ZoneInfo(timezone)).date(), now=now, timezone=timezone
    )


def _agent() -> reactive.ReactiveAgent:
    return current_app.config.get("REACTIVE_AGENT") or RuleBasedAgent()


def _error(code: str, message: str, status: int):
    return {"error": {"code": code, "message": message}}, status


@blueprint.before_request
def require_user():
    if not g.get("user_id"):
        return _error("not_connected", "Connect Google to start a check-in.", 401)
    return None


@blueprint.errorhandler(reactive.ReactiveError)
def journey_error(error: reactive.ReactiveError):
    return _error(error.code, error.message, error.status)


@blueprint.post("/diagnose")
def diagnose():
    body = reactive.DiagnoseInput.model_validate(request.get_json())
    if g.mode != "demo":  # synthetic scenarios exist only in demo mode
        body = body.model_copy(update={"health_scenario": "routine", "calendar_scenario": "busy"})
    return reactive.diagnose(g.user_id, body, _clock(), _agent())


@blueprint.post("/answer")
def answer():
    body = reactive.AnswerInput.model_validate(request.get_json())
    return reactive.answer(g.user_id, body, _clock(), _agent())


@blueprint.post("/revise")
def revise():
    body = reactive.ReviseInput.model_validate(request.get_json())
    return reactive.revise(g.user_id, body, _agent())


@blueprint.post("/start")
def start():
    body = reactive.StartInput.model_validate(request.get_json())
    return reactive.start(g.user_id, body, _clock())
