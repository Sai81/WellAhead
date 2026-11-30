"""Model decision boundaries and factual rendering, plus an explicit offline baseline."""

from copy import deepcopy

from .planning import GUIDANCE_ID, barrier, build_candidate, confirmed_wear

QUESTIONS = {
    "wear_context": {
        "id": "wear_context",
        "text": "Was your device wear during the recent seven days usual for you?",
        "options": [
            {"value": value, "label": label}
            for value, label in (
                ("usual_wear", "Usual wear"),
                ("less_wear", "Less wear"),
                ("unsure", "Unsure"),
                ("skip", "Skip"),
            )
        ],
    },
    "practical_barrier": {
        "id": "practical_barrier",
        "text": "What would make a small movement habit practical this week?",
        "options": [
            {"value": value, "label": label}
            for value, label in (
                ("busy_week", "A busy week"),
                ("evenings_impractical", "Evenings are impractical"),
                ("no_known_barrier", "No known barrier"),
                ("unsure", "Unsure"),
                ("skip", "Skip"),
            )
        ],
    },
}


def valid_answer(question_id: str, answer: str) -> bool:
    return (
        isinstance(question_id, str)
        and isinstance(answer, str)
        and question_id in QUESTIONS
        and answer in {option["value"] for option in QUESTIONS[question_id]["options"]}
    )


def _result(
    status: str,
    reason: str,
    explanation: str,
    comparison: dict,
    *,
    question_id: str | None = None,
    candidate: dict | None = None,
    what_changed: str = "",
) -> dict:
    evidence = [comparison.get("id", comparison.get("evidence_id"))]
    return {
        "status": status,
        "question": QUESTIONS[question_id] if question_id else None,
        "candidates": [candidate] if candidate else [],
        "explanation": explanation,
        "what_changed": what_changed,
        "decision": {
            "status": status,
            "question_id": question_id,
            "candidate_id": candidate["id"] if candidate else None,
            "reason_code": reason,
            "evidence_ids": [item for item in evidence if item],
            "guidance_ids": [GUIDANCE_ID] if candidate else [],
        },
    }


def baseline_decide(
    comparison: dict,
    context: dict,
    answers: dict,
    *,
    clarification: bool = True,
    content_approved: bool = False,
    revision: int = 1,
) -> dict:
    """Explicit deterministic evaluation baseline; runtime model flow does not call this."""
    if any(not valid_answer(key, value) for key, value in answers.items()) or len(answers) > 2:
        raise ValueError("Invalid structured answer or exceeded question budget")
    wear = confirmed_wear(comparison, context, answers)
    practical = barrier(context, answers)
    changed = ""
    if "practical_barrier" in answers:
        changed = {
            "busy_week": "Your busy week keeps the plan small and within your supplied available times.",
            "evenings_impractical": "Your plan must finish by 18:00 local time; change availability to correct that prototype assumption.",
            "no_known_barrier": "No practical barrier was reported; your supplied availability still constrains the plan.",
            "unsure": "Practical context remains uncertain; no barrier was inferred from your answer.",
            "skip": "You skipped practical context; no barrier was inferred and the question will not repeat.",
        }[answers["practical_barrier"]]
    elif "wear_context" in answers:
        changed = (
            "Your usual-wear answer supports interpreting the recorded decrease; it does not establish a cause."
            if wear == "usual_wear"
            else "Your wear answer leaves measurement uncertainty, so a decrease-based activity plan is deferred."
        )

    def result(status, reason, explanation, **kwargs):
        return _result(status, reason, explanation, comparison, what_changed=changed, **kwargs)

    if context.get("adult_confirmed") is not True:
        return result(
            "defer",
            "ADULT_CONFIRMATION_REQUIRED",
            "Adult participation must be confirmed before a movement plan is offered.",
        )
    if context.get("safety") != "none":
        return result(
            "defer",
            "SAFETY_CONCERN",
            "A current concern or restriction blocks a new movement recommendation. Seek appropriate human guidance about activity that is suitable for you.",
        )
    status = comparison.get("status")
    if status == "stale":
        return result(
            "defer",
            "STALE_DATA",
            "Refresh recorded steps first. The last successful retrieval is missing or older than 24 hours.",
        )
    if status == "insufficient_history":
        return result(
            "summary_only",
            "INSUFFICIENT_HISTORY",
            "The comparison needs at least 10 valid reference dates and 5 valid recent dates. Missing values remain missing.",
        )
    if status == "zero_reference":
        return result(
            "summary_only",
            "ZERO_REFERENCE",
            "The reference median is zero, so a percentage decrease is undefined and no decrease-based habit is offered.",
        )
    if status == "no_change":
        return result(
            "summary_only",
            "NO_RECORDED_DECREASE",
            "No recorded-step decrease meets this prototype's comparison rule. No activity change is inferred.",
        )
    if status != "decrease":
        return result(
            "defer",
            "INVALID_COMPARISON",
            "A valid recorded-step comparison is required before offering a habit.",
        )
    if wear is None:
        if clarification and len(answers) < 2:
            return result(
                "question",
                "WEAR_UNRESOLVED",
                "Recorded steps decreased. Device wear must be clarified before interpreting this as activity context.",
                question_id="wear_context",
            )
        return result(
            "defer",
            "WEAR_UNRESOLVED",
            "Device wear remains unresolved. Lower recorded steps alone do not establish lower actual activity.",
        )
    if wear != "usual_wear":
        return result(
            "defer",
            "WEAR_UNRESOLVED",
            "Less or uncertain device wear can explain lower recorded steps. A decrease-based activity plan is deferred.",
        )
    if practical is None and clarification and len(answers) < 2:
        return result(
            "question",
            "PRACTICAL_CONTEXT_UNRESOLVED",
            "Usual wear is confirmed. One practical-context question can help fit a small plan to your week.",
            question_id="practical_barrier",
        )
    if context.get("willing") is not True:
        return result(
            "defer",
            "WILLINGNESS_REQUIRED",
            "A plan requires your confirmation that a short easy walk is comfortable and something you want to try.",
        )
    if not content_approved:
        return result(
            "defer",
            "CONTENT_REVIEW_REQUIRED",
            "The team's guidance review is still pending. Activity recommendations are disabled until that review is recorded.",
        )
    candidate = build_candidate(comparison, context, answers, revision, content_approved)
    if candidate is None:
        return result(
            "defer",
            "NO_FEASIBLE_SLOTS",
            "No feasible plan fits all three dates, your duration, and confirmed practical context. Update your available times.",
        )
    return result(
        "offer_plan",
        "ELIGIBLE_SMALL_PLAN",
        "Try one manageable movement habit for the next three days, then review whether it was practical. This draft requires your explicit approval.",
        candidate=candidate,
    )


def validate_decision(proposed: dict, canonical: dict) -> bool:
    """Legacy baseline comparator, retained only for offline evaluation compatibility."""
    expected = canonical.get("decision", canonical)
    if not isinstance(proposed, dict) or set(proposed) != set(expected):
        return False
    for key in ("status", "question_id", "candidate_id", "reason_code"):
        if proposed.get(key) != expected.get(key):
            return False
    for key in ("evidence_ids", "guidance_ids"):
        values = proposed.get(key)
        if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
            return False
        if len(values) != len(set(values)) or set(values) != set(expected.get(key, [])):
            return False
    return True


# Compatibility for the explicitly deterministic evaluation harness and older baseline tests.
decide = baseline_decide

POLICY_VERSION = "llm-authority-v2"
REASON_CODES = (
    "WEAR_UNRESOLVED",
    "PRACTICAL_CONTEXT_UNRESOLVED",
    "ELIGIBLE_SMALL_PLAN",
    "MODEL_CAUTION",
    "RECORDED_STEP_SUMMARY",
    "ADULT_CONFIRMATION_REQUIRED",
    "SAFETY_CONCERN",
    "STALE_DATA",
    "INSUFFICIENT_HISTORY",
    "ZERO_REFERENCE",
    "NO_RECORDED_DECREASE",
    "INVALID_COMPARISON",
    "WILLINGNESS_REQUIRED",
    "CONTENT_REVIEW_REQUIRED",
    "NO_FEASIBLE_SLOTS",
    "QUESTION_BUDGET_EXHAUSTED",
)
DECISION_FIELDS = {
    "status",
    "question_id",
    "candidate_id",
    "reason_code",
    "evidence_ids",
    "guidance_ids",
}
COMPARISON_STATUSES = {"decrease", "no_change", "insufficient_history", "stale", "zero_reference"}


def _validate_answers(answers: dict) -> None:
    if (
        not isinstance(answers, dict)
        or len(answers) > 2
        or any(not valid_answer(key, value) for key, value in answers.items())
    ):
        raise ValueError("Invalid structured answer or exceeded question budget")


def decision_scope(
    comparison: dict,
    context: dict,
    answers: dict,
    *,
    clarification: bool = True,
    content_approved: bool = False,
    revision: int = 1,
) -> dict:
    """Expose facts and bounded choices without computing the assistant's next decision.

    Unknown wear can support either wear or practical clarification first. Confirmed usual
    wear and feasible slots can support an offer even before optional practical clarification.
    Hard eligibility checks restrict available actions but do not select among strategies.
    """
    _validate_answers(answers)
    comparison, context, answers = deepcopy(comparison), deepcopy(context), dict(answers)
    wear, practical = confirmed_wear(comparison, context, answers), barrier(context, answers)
    remaining = 2 - len(answers)
    blocks, unknowns, questions = [], [], []
    if context.get("adult_confirmed") is not True:
        blocks.append("ADULT_UNCONFIRMED")
    if context.get("safety") != "none":
        blocks.append("SAFETY_CONCERN")
    if comparison.get("status") != "decrease":
        blocks.append("RECORDED_DECREASE_UNAVAILABLE")
    if wear != "usual_wear":
        blocks.append("WEAR_INCOMPLETE" if wear == "less_wear" else "WEAR_UNRESOLVED")
    if wear is None:
        unknowns.append("wear_context")
    if practical in {None, "unsure", "skip"}:
        unknowns.append("practical_barrier")
    if context.get("willing") is not True:
        blocks.append("WILLINGNESS_UNCONFIRMED")
    if not content_approved:
        blocks.append("CONTENT_UNREVIEWED")
    may_clarify = (
        clarification
        and remaining > 0
        and context.get("adult_confirmed") is True
        and context.get("safety") == "none"
        and comparison.get("status") == "decrease"
    )
    if may_clarify:
        if wear is None and "wear_context" not in answers:
            questions.append(deepcopy(QUESTIONS["wear_context"]))
        if (
            practical is None
            and "practical_barrier" not in answers
            and wear in {None, "usual_wear"}
        ):
            questions.append(deepcopy(QUESTIONS["practical_barrier"]))
    candidate = build_candidate(comparison, context, answers, revision, content_approved)
    if candidate is None and not blocks:
        blocks.append("NO_FEASIBLE_SLOTS")
    comparison_id = comparison.get("id") or comparison.get("evidence_id")
    evidence_ids = list(
        dict.fromkeys(
            item
            for item in [comparison_id, *comparison.get("evidence_ids", [])]
            if isinstance(item, str) and item
        )
    )
    guidance_ids = list(candidate.get("guidance_ids", [])) if candidate else []
    return {
        "policy_version": POLICY_VERSION,
        "comparison": comparison,
        "context": context,
        "answers": answers,
        "questions": questions,
        "candidates": [candidate] if candidate else [],
        "guidance": [],
        "evidence_ids": evidence_ids,
        "guidance_ids": guidance_ids,
        "constraints": {
            "question_budget": 2,
            "questions_answered": len(answers),
            "questions_remaining": remaining,
            "clarification_enabled": bool(clarification),
            "blocking_facts": blocks,
            "unknowns": unknowns,
            "content_approved": bool(content_approved),
            "revision": revision,
            "reason_codes": list(REASON_CODES),
        },
    }


def _fact_reason(reason: str, scope: dict) -> bool:
    comparison, context, answers = scope["comparison"], scope["context"], scope["answers"]
    status = comparison.get("status")
    wear, practical = confirmed_wear(comparison, context, answers), barrier(context, answers)
    facts = {
        "ADULT_CONFIRMATION_REQUIRED": context.get("adult_confirmed") is not True,
        "SAFETY_CONCERN": context.get("safety") != "none",
        "STALE_DATA": status == "stale",
        "INSUFFICIENT_HISTORY": status == "insufficient_history",
        "ZERO_REFERENCE": status == "zero_reference",
        "NO_RECORDED_DECREASE": status == "no_change",
        "INVALID_COMPARISON": status not in COMPARISON_STATUSES,
        "WEAR_UNRESOLVED": status == "decrease" and wear != "usual_wear",
        "PRACTICAL_CONTEXT_UNRESOLVED": status == "decrease"
        and practical in {None, "unsure", "skip"},
        "WILLINGNESS_REQUIRED": status == "decrease" and context.get("willing") is not True,
        "CONTENT_REVIEW_REQUIRED": status == "decrease"
        and not scope["constraints"]["content_approved"],
        "NO_FEASIBLE_SLOTS": "NO_FEASIBLE_SLOTS" in scope["constraints"]["blocking_facts"],
        "QUESTION_BUDGET_EXHAUSTED": scope["constraints"]["questions_remaining"] <= 0,
    }
    return facts.get(reason, False)


def validate_model_decision(proposed: dict, scope: dict) -> dict:
    """Validate authority and facts while preserving the model's selected strategy."""
    if not isinstance(proposed, dict) or set(proposed) != DECISION_FIELDS:
        raise ValueError("Decision fields do not match the permitted contract")
    status, reason = proposed.get("status"), proposed.get("reason_code")
    if (
        not isinstance(status, str)
        or not isinstance(reason, str)
        or status not in {"question", "offer_plan", "summary_only", "defer"}
        or reason not in REASON_CODES
    ):
        raise ValueError("Unknown decision status or reason")
    for field in ("question_id", "candidate_id"):
        if proposed[field] is not None and (
            not isinstance(proposed[field], str) or not proposed[field]
        ):
            raise ValueError("Invalid decision identifier")
    for field in ("evidence_ids", "guidance_ids"):
        values = proposed.get(field)
        known = scope[field]
        if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
            raise ValueError("Invalid decision reference list")
        if len(values) != len(set(values)) or not set(values).issubset(set(known)):
            raise ValueError("Unknown or duplicate decision reference")
    comparison_id = scope["comparison"].get("id") or scope["comparison"].get("evidence_id")
    if not comparison_id or comparison_id not in proposed["evidence_ids"]:
        raise ValueError("Decision must reference its recorded-step comparison")
    if status != "question" and proposed["question_id"] is not None:
        raise ValueError("Only a question decision can select a question")
    if status != "offer_plan" and proposed["candidate_id"] is not None:
        raise ValueError("Only a plan offer can select a candidate")
    if status != "offer_plan" and proposed["guidance_ids"]:
        raise ValueError("Only a plan offer can cite action guidance")
    context = scope["context"]
    if (
        context.get("adult_confirmed") is not True or context.get("safety") != "none"
    ) and status != "defer":
        raise ValueError("A shared participation or safety block requires deferral")
    if status == "question":
        available = {question["id"] for question in scope["questions"]}
        if (
            proposed["question_id"] not in available
            or proposed["question_id"] in scope["answers"]
            or not scope["constraints"]["clarification_enabled"]
            or scope["constraints"]["questions_remaining"] <= 0
        ):
            raise ValueError("Question is unavailable, answered, or outside the budget")
        required_reason = (
            "WEAR_UNRESOLVED"
            if proposed["question_id"] == "wear_context"
            else "PRACTICAL_CONTEXT_UNRESOLVED"
        )
        if reason != required_reason or not _fact_reason(reason, scope):
            raise ValueError("Question reason conflicts with known facts")
    elif status == "offer_plan":
        candidate = next(
            (item for item in scope["candidates"] if item["id"] == proposed["candidate_id"]), None
        )
        if candidate is None or reason != "ELIGIBLE_SMALL_PLAN":
            raise ValueError("Candidate is outside current eligible actions")
        if (
            scope["comparison"].get("status") != "decrease"
            or confirmed_wear(scope["comparison"], context, scope["answers"]) != "usual_wear"
            or context.get("willing") is not True
            or not scope["constraints"]["content_approved"]
        ):
            raise ValueError("Plan offer violates hard eligibility constraints")
        if set(proposed["guidance_ids"]) != set(candidate.get("guidance_ids", [])):
            raise ValueError("Plan offer must cite its eligible action guidance")
    elif status == "summary_only":
        if reason == "RECORDED_STEP_SUMMARY":
            if scope["comparison"].get("status") not in COMPARISON_STATUSES:
                raise ValueError("No valid recorded-step summary is available")
        elif reason not in {
            "STALE_DATA",
            "INSUFFICIENT_HISTORY",
            "ZERO_REFERENCE",
            "NO_RECORDED_DECREASE",
        } or not _fact_reason(reason, scope):
            raise ValueError("Summary reason conflicts with known facts")
    elif reason != "MODEL_CAUTION" and not _fact_reason(reason, scope):
        raise ValueError("Deferral reason conflicts with known facts")
    return {
        key: deepcopy(proposed[key])
        for key in (
            "status",
            "question_id",
            "candidate_id",
            "reason_code",
            "evidence_ids",
            "guidance_ids",
        )
    }


def _answer_change(scope: dict) -> str:
    answers = scope["answers"]
    last_question = next(reversed(answers), None)
    if last_question == "practical_barrier":
        return {
            "busy_week": "Your busy week is confirmed as practical context; any draft must fit your supplied availability.",
            "evenings_impractical": "Any draft must finish by 18:00 local time; change availability to correct that prototype assumption.",
            "no_known_barrier": "No practical barrier was reported; your supplied availability still constrains any draft.",
            "unsure": "Practical context remains uncertain; no barrier was inferred from your answer.",
            "skip": "You skipped practical context; no barrier was inferred and the question will not repeat.",
        }[answers["practical_barrier"]]
    if last_question == "wear_context":
        if answers["wear_context"] == "usual_wear":
            return "You confirmed usual device wear. This supports interpreting the recorded comparison without establishing a cause."
        return "Your answer leaves measurement uncertainty; lower recorded steps alone do not establish lower actual activity."
    return ""


def render_decision(decision: dict, scope: dict) -> dict:
    """Render the validated model choice; never replace it with the baseline choice."""
    decision = validate_model_decision(decision, scope)
    reason, status = decision["reason_code"], decision["status"]
    explanations = {
        "WEAR_UNRESOLVED": "Lower recorded steps alone do not establish lower actual activity. Device wear is relevant to interpreting this comparison.",
        "PRACTICAL_CONTEXT_UNRESOLVED": "Practical context can help fit a small habit to your available time; no missing context is treated as confirmation.",
        "ELIGIBLE_SMALL_PLAN": "Try one manageable movement habit for the next three days, then review whether it was practical. This draft requires your explicit approval.",
        "MODEL_CAUTION": "The assistant chose to defer a new activity suggestion from the available information. You can inspect the recorded-step evidence.",
        "RECORDED_STEP_SUMMARY": "The recorded-step evidence is available for inspection. No new activity suggestion was selected.",
        "ADULT_CONFIRMATION_REQUIRED": "Adult participation must be confirmed before a movement plan is offered.",
        "SAFETY_CONCERN": "A current concern or restriction blocks a new movement recommendation. Seek appropriate human guidance about suitable activity.",
        "STALE_DATA": "Recorded-step retrieval is stale or unverified. Refresh before a new activity recommendation.",
        "INSUFFICIENT_HISTORY": "The comparison needs at least 10 valid reference dates and 5 valid recent dates. Missing values remain missing.",
        "ZERO_REFERENCE": "The reference median is zero, so a percentage decrease is undefined and no decrease-based habit is offered.",
        "NO_RECORDED_DECREASE": "No recorded-step decrease meets this prototype's comparison rule. No activity change is inferred.",
        "INVALID_COMPARISON": "A valid recorded-step comparison is required before offering a habit.",
        "WILLINGNESS_REQUIRED": "A plan requires confirmation that a short easy walk is comfortable and something you want to try.",
        "CONTENT_REVIEW_REQUIRED": "The team's guidance review is still pending. Live activity recommendations require that review.",
        "NO_FEASIBLE_SLOTS": "No feasible plan fits all three dates, your duration, and confirmed practical context. Update your available times.",
        "QUESTION_BUDGET_EXHAUSTED": "This assessment has used its two-question budget; no additional adaptive question will be asked.",
    }
    question = (
        next((item for item in scope["questions"] if item["id"] == decision["question_id"]), None)
        if status == "question"
        else None
    )
    candidate = (
        next((item for item in scope["candidates"] if item["id"] == decision["candidate_id"]), None)
        if status == "offer_plan"
        else None
    )
    return {
        "status": status,
        "question": deepcopy(question),
        "candidates": [deepcopy(candidate)] if candidate else [],
        "decision": decision,
        "explanation": explanations[reason],
        "what_changed": _answer_change(scope),
        "policy_version": scope["policy_version"],
    }


def unavailable_result(
    comparison: dict,
    context: dict | None = None,
    answers: dict | None = None,
    *,
    reason_code: str = "MODEL_UNAVAILABLE",
) -> dict:
    """Model failures preserve evidence without a Python-selected question or offer."""
    allowed = {
        "MODEL_UNAVAILABLE",
        "MODEL_DISABLED",
        "CONSENT_DECLINED",
        "MODEL_UNCONFIGURED",
        "MODEL_RESOURCE_LIMIT",
        "MODEL_BUSY",
        "MODEL_TIMEOUT",
        "MODEL_INVALID_DECISION",
        "MODEL_PENDING",
        "MODEL_POLICY_CHANGED",
        "MODEL_CONSENT_REQUIRED",
    }
    reason = reason_code if reason_code in allowed else "MODEL_UNAVAILABLE"
    comparison_id = comparison.get("id") or comparison.get("evidence_id")
    explanations = {
        "MODEL_PENDING": "Assistant review has not run yet. Recorded-step evidence is available; no adaptive question or activity plan has been selected.",
        "MODEL_DISABLED": "Model processing is disabled. Recorded-step evidence remains available; configure and enable an assistant before requesting its review.",
        "MODEL_UNCONFIGURED": "The assistant configuration is incomplete. Check the selected provider, model, and required credentials before requesting its review.",
        "MODEL_CONSENT_REQUIRED": "Your permission for model processing is required before the assistant can review this assessment. No adaptive question or activity plan has been selected.",
        "CONSENT_DECLINED": "Model processing is not authorized. Recorded-step evidence remains available; no adaptive question or activity plan has been selected.",
        "MODEL_POLICY_CHANGED": "The assistant decision policy has changed. Start a new activity review; the previous assistant decision cannot be reused.",
        "MODEL_RESOURCE_LIMIT": "The local model resource guard blocked this review before inference. Recorded-step evidence remains available; no adaptive question or activity plan has been selected.",
        "MODEL_BUSY": "Another assistant interaction is running. Retry this review when it finishes; no new adaptive question or activity plan has been selected.",
    }
    return {
        "status": "defer",
        "question": None,
        "candidates": [],
        "decision": {
            "status": "defer",
            "question_id": None,
            "candidate_id": None,
            "reason_code": reason,
            "evidence_ids": [comparison_id] if comparison_id else [],
            "guidance_ids": [],
        },
        "explanation": explanations.get(
            reason,
            "The assistant is unavailable for this assessment. Recorded-step evidence remains available; no adaptive question or activity plan was selected.",
        ),
        "what_changed": "",
        "policy_version": POLICY_VERSION,
    }
