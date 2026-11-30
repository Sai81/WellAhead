"""Explicit, offline model substitute for API and browser tests only."""

from app.workflow import baseline_decide, decision_scope


async def scripted_decision(scope):
    baseline = baseline_decide(
        scope["comparison"],
        scope["context"],
        scope["answers"],
        content_approved=scope["constraints"]["content_approved"],
        revision=scope["constraints"]["revision"],
    )
    candidate = baseline["decision"]
    # The test adapter chooses from the same bounded choices exposed to a real model.
    valid = decision_scope(
        scope["comparison"],
        scope["context"],
        scope["answers"],
        content_approved=scope["constraints"]["content_approved"],
        revision=scope["constraints"]["revision"],
    )
    if candidate["status"] == "question" and candidate["question_id"] not in {
        q["id"] for q in valid["questions"]
    }:
        candidate = {
            **candidate,
            "status": "defer",
            "question_id": None,
            "reason_code": "MODEL_CAUTION",
            "candidate_id": None,
            "guidance_ids": [],
        }
    return {
        "decision": candidate,
        "processing_mode": "fake_model",
        "metrics": {
            "request_count": 0,
            "tool_calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "fallback": False,
            "error_code": None,
            "scripted": True,
        },
    }
