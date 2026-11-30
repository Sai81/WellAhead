"""Deterministic recorded-step comparison; thresholds are prototype defaults."""

import hashlib
import json
import math
from datetime import UTC, date, datetime, timedelta
from statistics import median

CALCULATION_VERSION = "recorded-steps-v1"


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def analyze(records: list[dict], today: date, last_success: datetime | None, now: datetime) -> dict:
    """Compare 14 reference and seven recent civil dates, never imputing gaps."""
    if isinstance(today, str):
        today = date.fromisoformat(today)
    reference_start, reference_end = today - timedelta(days=21), today - timedelta(days=8)
    recent_start, recent_end = today - timedelta(days=7), today - timedelta(days=1)
    buckets: dict[date, list[dict]] = {}
    limitations = []
    for row in records:
        if row.get("metric", "recorded_steps") not in {"steps", "recorded_steps"}:
            continue
        try:
            civil_date = (
                row["date"] if isinstance(row["date"], date) else date.fromisoformat(row["date"])
            )
        except (KeyError, TypeError, ValueError):
            continue
        if reference_start <= civil_date <= recent_end:
            buckets.setdefault(civil_date, []).append(row)
    valid = {}
    excluded = []
    for civil_date, rows in sorted(buckets.items()):
        if len(rows) != 1:
            excluded.append({"date": civil_date.isoformat(), "reason": "duplicate_date"})
            continue
        row = rows[0]
        value = row.get("value")
        reason = None
        if row.get("status", "observed") != "observed":
            reason = row.get("status", "invalid")
        elif row.get("provisional", False):
            reason = "provisional"
        elif (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 0
        ):
            reason = "missing_or_invalid_value"
        elif row.get("wear_coverage") == "user_reported_incomplete":
            reason = "incomplete_wear"
        if reason:
            excluded.append({"date": civil_date.isoformat(), "reason": reason})
        else:
            valid[civil_date] = row
    reference = [row for day, row in valid.items() if day <= reference_end]
    recent = [row for day, row in valid.items() if day >= recent_start]
    ref_median = median(row["value"] for row in reference) if reference else None
    rec_median = median(row["value"] for row in recent) if recent else None
    below = sum(row["value"] < 0.75 * ref_median for row in recent) if ref_median is not None else 0
    wear_confirmed = bool(recent) and all(
        row.get("wear_coverage") == "user_reported_complete" for row in recent
    )
    if not wear_confirmed:
        limitations.append(
            "Device wear is unresolved; lower recorded steps do not establish lower actual activity."
        )
    if len(reference) < 14 or len(recent) < 7:
        limitations.append("Missing or excluded civil dates are omitted, never treated as zero.")
    if excluded:
        limitations.append(
            "Invalid, provisional, duplicate, or incomplete-wear dates were excluded."
        )
    stale = (
        last_success is None
        or _utc(now) - _utc(last_success) > timedelta(hours=24)
        or _utc(last_success) > _utc(now)
    )
    percentage = None
    if ref_median is not None and ref_median != 0 and rec_median is not None:
        percentage = 100 * (rec_median - ref_median) / ref_median
    if stale:
        status = "stale"
        limitations.append("Refresh recorded steps before generating a new recommendation.")
    elif len(reference) < 10 or len(recent) < 5:
        status = "insufficient_history"
    elif ref_median == 0:
        status = "zero_reference"
        limitations.append("Percentage change is undefined because the reference median is zero.")
    elif rec_median <= 0.75 * ref_median and below >= 3:
        status = "decrease"
    else:
        status = "no_change"
    snapshots = [{**row, "date": day.isoformat()} for day, row in valid.items()]
    digest = hashlib.sha256(
        json.dumps(
            {
                "today": str(today),
                "records": snapshots,
                "last_success": _utc(last_success).isoformat() if last_success else None,
            },
            sort_keys=True,
            default=str,
        ).encode()
    ).hexdigest()[:20]
    comparison_id = f"comparison:{digest}"
    return {
        "id": comparison_id,
        "evidence_id": comparison_id,
        "status": status,
        "calculation_version": CALCULATION_VERSION,
        "today": today.isoformat(),
        "reference": {
            "start": reference_start.isoformat(),
            "end": reference_end.isoformat(),
            "count": len(reference),
            "median": ref_median,
        },
        "recent": {
            "start": recent_start.isoformat(),
            "end": recent_end.isoformat(),
            "count": len(recent),
            "median": rec_median,
        },
        "percentage_change": percentage,
        "below_threshold_count": below,
        "recent_wear_confirmed": wear_confirmed,
        "limitations": limitations,
        "evidence_ids": [comparison_id]
        + [row.get("evidence_id") or f"daily:{day.isoformat()}" for day, row in valid.items()],
        "excluded": excluded,
        "records": snapshots,
        "last_success": _utc(last_success).isoformat() if last_success else None,
    }
