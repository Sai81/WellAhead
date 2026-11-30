"""Versioned approved-content access. Synthetic eligibility never approves live content."""

import json
from pathlib import Path

CONTENT_ROOT = Path(__file__).resolve().parents[2] / "content"


def load_content(filename: str) -> list[dict]:
    if filename not in {"actions.json", "guidance.json", "questions.json"}:
        raise ValueError("Unknown content collection")
    return json.loads((CONTENT_ROOT / filename).read_text())


def approval_for_mode(mode: str) -> bool:
    """Demo/test fixtures exercise mechanics with unreviewed guidance, visibly labeled."""
    if mode in {"demo", "test"}:
        return True
    guidance = load_content("guidance.json")
    return bool(guidance) and all(
        record.get("review_status") == "approved"
        and record.get("reviewer")
        and record.get("reviewed_at")
        for record in guidance
    )


def content_metadata(mode: str) -> dict:
    return {
        "recommendations_enabled": approval_for_mode(mode),
        "review_status": "synthetic_fixture_only"
        if mode in {"demo", "test"}
        else ("approved" if approval_for_mode(mode) else "pending_team_review"),
        "notice": "Synthetic demo plan mechanics only; this does not record or imply human review of live guidance."
        if mode in {"demo", "test"}
        else "Live recommendations require documented team review of the seed guidance.",
    }
