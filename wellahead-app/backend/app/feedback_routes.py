from flask import Blueprint, g, request

from . import feedback, feedback_coach
from .reactive_routes import _clock

blueprint = Blueprint("feedback", __name__, url_prefix="/api/v1/feedback")


def _error(code: str, message: str, status: int):
    return {"error": {"code": code, "message": message}}, status


@blueprint.before_request
def require_user():
    if not g.get("user_id"):
        return _error("not_connected", "Connect Google to review a plan.", 401)
    return None


@blueprint.errorhandler(feedback.FeedbackError)
def feedback_error(error: feedback.FeedbackError):
    return _error(error.code, error.message, error.status)


@blueprint.post("/check")
def check():
    body = feedback.CheckInput.model_validate(request.get_json())
    if g.mode != "demo":  # synthetic calendars exist only in demo mode
        body = body.model_copy(update={"calendar_scenario": "busy"})
    return feedback.check_times(g.user_id, body, _clock())


@blueprint.post("/decision")
def decision():
    body = feedback.DecisionInput.model_validate(request.get_json())
    return feedback.record_decision(g.user_id, body, _clock().now)


@blueprint.get("/checkins")
def checkins():
    return feedback.pending_checkins(g.user_id, _clock())


@blueprint.post("/outcomes")
def outcomes():
    body = feedback.OutcomesInput.model_validate(request.get_json())
    return feedback.record_outcomes(g.user_id, body, _clock().now)


@blueprint.get("/summary")
def summary():
    return {**feedback.summary(g.user_id), **feedback_coach.barrier_summary(g.user_id)}


# ---------------------------------------------------------------- follow-up after a check-in


@blueprint.get("/questions")
def questions():
    return feedback_coach.catalog()


@blueprint.post("/reflect")
def reflect():
    body = feedback_coach.ReflectInput.model_validate(request.get_json())
    if g.mode != "demo" or body.calendar_scenario not in {"busy", "empty", "denied"}:
        body = body.model_copy(update={"calendar_scenario": "busy"})
    return feedback_coach.reflect(g.user_id, body, _clock())


@blueprint.post("/suggestions/<reflection_id>/decision")
def suggestion_decision(reflection_id: str):
    body = feedback_coach.SuggestionDecision.model_validate(request.get_json())
    return feedback_coach.decide_suggestion(g.user_id, reflection_id, body, _clock().now)


@blueprint.get("/kept")
def kept():
    return feedback_coach.kept_suggestions(g.user_id)
