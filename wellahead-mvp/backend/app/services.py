import hashlib
import json
from datetime import timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select

from .analysis import analyze
from .clock import parse_instant
from .content import load_content
from .models import Assessment, Connection, DailyRecord, Plan
from .planning import summarize_checkins
from .workflow import POLICY_VERSION, unavailable_result


def fail(status, code, message=""):
    raise HTTPException(status, detail={"code": code, "message": message})


def owned(db, model, ident, user_id):
    value = db.get(model, ident)
    if value is None or value.user_id != user_id:
        fail(404, "NOT_FOUND")
    return value


def records_for(db, user_id):
    return db.scalars(
        select(DailyRecord).where(DailyRecord.user_id == user_id).order_by(DailyRecord.civil_date)
    ).all()


def data_signature(db, user_id):
    records = records_for(db, user_id)
    connection = db.get(Connection, user_id)
    values = [[row.metric, row.civil_date, row.revision, row.payload] for row in records]
    return hashlib.sha256(
        json.dumps([values, connection.streams if connection else {}], sort_keys=True).encode()
    ).hexdigest()


def content_signature():
    return hashlib.sha256(
        json.dumps(
            [load_content(name) for name in ("actions.json", "guidance.json", "questions.json")],
            sort_keys=True,
        ).encode()
    ).hexdigest()


def comparison_for(db, user, now):
    today = now.astimezone(ZoneInfo(user.settings.get("timezone", "UTC"))).date()
    connection = db.get(Connection, user.id)
    success = connection.streams.get("steps", {}).get("last_success") if connection else None
    records = [row.payload for row in records_for(db, user.id) if row.metric == "recorded_steps"]
    return analyze(records, today, parse_instant(success) if success else None, now)


def make_assessment(db, user, mode, now, *, model_metadata=None):
    context = {
        **{key: value for key, value in user.settings.items() if not key.startswith("_")},
        **(model_metadata or {}),
        "today": now.astimezone(ZoneInfo(user.settings["timezone"])).date().isoformat(),
        "now": now.isoformat(),
    }
    comparison = comparison_for(db, user, now)
    result = unavailable_result(comparison, context, {}, reason_code="MODEL_PENDING")
    assessment = Assessment(
        id=str(uuid4()),
        user_id=user.id,
        mode=mode,
        state=result["status"],
        payload={
            "context": context,
            "comparison": comparison,
            "answers": {},
            "result": result,
            "settings_revision": user.settings_revision,
            "data_signature": data_signature(db, user.id),
            "content_signature": content_signature(),
            "guidance_snapshot": load_content("guidance.json"),
            "processing_mode": "model_pending",
            "decision_source": "unavailable",
            "policy_version": POLICY_VERSION,
            "created_at": now.isoformat(),
        },
    )
    db.add(assessment)
    return assessment


def assessment_response(value):
    result = value.payload["result"]
    policy_version = value.payload.get("policy_version")
    if policy_version != POLICY_VERSION:
        result = unavailable_result(
            value.payload["comparison"],
            value.payload.get("context"),
            value.payload.get("answers", {}),
            reason_code="MODEL_POLICY_CHANGED",
        )
    return {
        "id": value.id,
        "revision": value.revision,
        "comparison": value.payload["comparison"],
        **result,
        "decision_source": value.payload.get("decision_source", "unavailable")
        if policy_version == POLICY_VERSION
        else "unavailable",
        "policy_version": policy_version or "legacy",
        "decision_reused": bool(value.payload.get("decision_reused", False)),
        "processing_mode": value.payload.get("processing_mode", "model_unavailable"),
        "model_metrics": value.payload.get("model_metrics", {}),
    }


def ensure_revision(value, expected):
    if value.revision != expected:
        fail(409, "STALE_REVISION", "Reload the current state before trying again.")


def supporting_state_current(db, assessment, user, now):
    if assessment.payload.get("policy_version") != POLICY_VERSION:
        fail(409, "STALE_REVISION", "Review activity again under the current assistant policy.")
    if user.settings_revision != assessment.payload["settings_revision"]:
        fail(409, "STALE_REVISION", "Settings changed; review your activity again.")
    if data_signature(db, user.id) != assessment.payload["data_signature"]:
        fail(409, "STALE_REVISION", "Supporting records changed; review your activity again.")
    if content_signature() != assessment.payload["content_signature"]:
        fail(409, "STALE_REVISION", "Guidance changed; review your activity again.")
    if now - parse_instant(assessment.payload["created_at"]) >= timedelta(hours=24):
        fail(409, "STALE_REVISION", "The assessment expired; review your activity again.")


def plan_response(value):
    return {
        **value.payload,
        "id": value.id,
        "state": value.state,
        "revision": value.revision,
        "summary": summarize_checkins(value.payload.get("items", [])),
    }


def active_plan(db, user_id):
    return db.scalar(select(Plan).where(Plan.user_id == user_id, Plan.state == "active"))
