"""Routes for the schedule feedback loop (schedule_feedback.py)."""

from flask import Blueprint, g, request

from . import schedule_feedback
from .reactive_routes import _clock

blueprint = Blueprint("schedule_feedback", __name__, url_prefix="/api/v1/feedback/schedule")


def _error(code: str, message: str, status: int):
    return {"error": {"code": code, "message": message}}, status


@blueprint.before_request
def require_user():
    if not g.get("user_id"):
        return _error("not_connected", "Connect Google to review a plan.", 401)
    return None


@blueprint.errorhandler(schedule_feedback.LoopError)
def loop_error(error: schedule_feedback.LoopError):
    return _error(error.code, error.message, error.status)


@blueprint.post("/questions")
def questions():
    """a) + b): items marked "Doesn't fit" -> COM-B questions about why."""
    body = schedule_feedback.RoundInput.model_validate(request.get_json())
    return schedule_feedback.start_round(g.user_id, body, _clock())


@blueprint.post("/<round_id>/alternatives")
def alternatives(round_id: str):
    """c) + d): the student's answers -> one alternative time per item."""
    body = schedule_feedback.AnswersInput.model_validate(request.get_json())
    return schedule_feedback.finish_round(g.user_id, round_id, body, _clock())
