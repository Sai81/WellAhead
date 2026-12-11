"""Routes for the after-plan check-in (checkin.py) and its follow-up (checkin_coach.py)."""

from flask import Blueprint, g, request

from . import checkin, checkin_coach
from .reactive_routes import _clock

blueprint = Blueprint("checkin", __name__, url_prefix="/api/v1/feedback")


def _error(code: str, message: str, status: int):
    return {"error": {"code": code, "message": message}}, status


@blueprint.before_request
def require_user():
    if not g.get("user_id"):
        return _error("not_connected", "Connect Google to check in on a plan.", 401)
    return None


@blueprint.errorhandler(checkin.CheckInError)
def checkin_error(error: checkin.CheckInError):
    return _error(error.code, error.message, error.status)


@blueprint.get("/checkins")
def checkins():
    """Started plans waiting for "How did the previous plan go?" (?journey= for one screen)."""
    journey = request.args.get("journey")
    return checkin.pending_checkins(g.user_id, _clock(),
                                    journey if journey in checkin.TABLES else None)


@blueprint.post("/outcomes")
def outcomes():
    body = checkin.OutcomesInput.model_validate(request.get_json())
    clock = _clock()
    return checkin.record_outcomes(g.user_id, body, clock.now, clock.timezone)


@blueprint.get("/questions")
def questions():
    """The follow-up questions: barrier (COM-B), then one technique-based question."""
    return checkin_coach.catalog()


@blueprint.post("/reflect")
def reflect():
    body = checkin_coach.ReflectInput.model_validate(request.get_json())
    if g.mode != "demo" or body.calendar_scenario not in {"busy", "empty", "denied"}:
        body = body.model_copy(update={"calendar_scenario": "busy"})
    return checkin_coach.reflect(g.user_id, body, _clock())


@blueprint.post("/suggestions/<reflection_id>/decision")
def suggestion_decision(reflection_id: str):
    body = checkin_coach.SuggestionDecision.model_validate(request.get_json())
    return checkin_coach.decide_suggestion(g.user_id, reflection_id, body, _clock().now)
