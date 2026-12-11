"""Routes for saved timing preferences (feedback_prefs.py)."""

from flask import Blueprint, g, request

from . import feedback_prefs
from .reactive_routes import _clock

blueprint = Blueprint("timing_preferences", __name__, url_prefix="/api/v1/feedback/preferences")


@blueprint.before_request
def require_user():
    if not g.get("user_id"):
        return {"error": {"code": "not_connected",
                          "message": "Connect Google to save preferences."}}, 401
    return None


@blueprint.get("")
def preferences():
    return {"preferences": feedback_prefs.list_preferences(g.user_id),
            "previous": feedback_prefs.previous_preferences(g.user_id)}


@blueprint.post("/detect")
def detect():
    body = feedback_prefs.DetectInput.model_validate(request.get_json())
    return {"matches": feedback_prefs.detect(body.text)}


@blueprint.post("")
def save():
    body = feedback_prefs.PreferenceInput.model_validate(request.get_json())
    return feedback_prefs.save_preference(g.user_id, body, _clock().now)


@blueprint.post("/conflict")
def conflict():
    """The saved preference this one would change, so the screen can warn before saving."""
    body = feedback_prefs.PreferenceInput.model_validate(request.get_json())
    return {"replaces": feedback_prefs.conflict(g.user_id, body.title, body.window, body.days,
                                                body.stance)}


@blueprint.delete("/<activity>/<window>/<days>")
def remove(activity: str, window: str, days: str):
    if not feedback_prefs.delete_preference(g.user_id, activity, window, days, _clock().now):
        return {"error": {"code": "not_found", "message": "That preference is not saved."}}, 404
    return {"deleted": {"activity": activity, "window": window, "days": days}}
