"""Timing preferences: parts of the day a student wants activities kept out of, or put in.

A student who says an item doesn't fit can type their own reason ("I don't like walking in the
afternoon"). ``detect`` spots the part of the day and whether it is a dislike or a preference,
the student confirms, and the saved preference shapes every later plan:

- new plans (both journeys): avoided parts of the day are removed from the free gaps, and on
  days with free time in a preferred part of the day, only that time is offered
- the AI model sees the saved preferences in its planning prompt
- revising an item: the same, plus any one-time avoid the student chose
- check-in suggestions: avoided parts of the day are skipped when picking the next time
"""

import datetime as dt
import re
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from .db import transaction
from .google_connection import database
from .time_windows import TIME_WINDOWS

Window = Literal["morning", "midday", "afternoon", "evening"]
Stance = Literal["avoid", "prefer"]
MIN_PIECE_MINUTES = 10

LABELS = {
    ("avoid", "morning"): "Avoid mornings", ("avoid", "midday"): "Avoid midday",
    ("avoid", "afternoon"): "Avoid afternoons", ("avoid", "evening"): "Avoid evenings",
    ("prefer", "morning"): "Prefer mornings", ("prefer", "midday"): "Prefer midday",
    ("prefer", "afternoon"): "Prefer afternoons", ("prefer", "evening"): "Prefer evenings",
}

WINDOW_WORDS = {
    "morning": r"mornings?|breakfast",
    "midday": r"midday|noon|lunch(?:time)?",
    "afternoon": r"afternoons?",
    "evening": r"evenings?|nights?|after dinner|dinner",
}
NEGATIVE = re.compile(
    r"\b(don'?t|doesn'?t|do not|not|never|hate|dislike|avoid|can'?t|cannot|no|too(?!\s*$)|busy|"
    r"tired|hard|bad|isn'?t|aren'?t|won'?t|wouldn'?t|couldn'?t|haven'?t|unavailable|impossible)\b"
)
POSITIVE = re.compile(
    r"\b(like|love|prefer|rather|better|best|works?|enjoy|good|instead|free|open|available|"
    r"easier|easiest|suits?|more (?:energy|time)|have time)\b"
)
# "I'm not busy" and "no classes" mean free time, though each starts with a negative word.
FREE_PHRASES = re.compile(
    r"\b(?:(?:not|never|less)(?: (?:too|very|that|as|so))? (?:busy|tired)|"
    r"no (?:class(?:es)?|lectures?|meetings?|work|plans))\b"
)
CLAUSES = re.compile(r"[.,;!?]|\bbut\b|\band\b|\bso\b|\bwhereas\b")


class PreferenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    window: Window
    stance: Stance
    note: str | None = Field(default=None, max_length=280)


class DetectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=280)


def detect(text: str) -> list[dict]:
    """Timing preferences in a typed reason, clause by clause.

    In a "doesn't fit" reason a bare mention ("afternoons are packed") counts as avoid, a
    mention with liking or availability words ("mornings work better", "I'm free in the
    evening") counts as prefer, and negation wins ("I don't like walking in the afternoon" =
    avoid afternoon).
    """
    found: dict[str, str] = {}
    lowered = FREE_PHRASES.sub("free", text.lower().replace("’", "'"))
    for clause in CLAUSES.split(lowered):
        for window, words in WINDOW_WORDS.items():
            if not re.search(rf"\b(?:{words})\b", clause):
                continue
            stance = "avoid" if NEGATIVE.search(clause) or not POSITIVE.search(clause) else "prefer"
            found.setdefault(window, stance)
    return [{"window": w, "stance": s, "label": LABELS[(s, w)]} for w, s in found.items()]


def list_preferences(user: str) -> list[dict]:
    with transaction(database()) as db:
        rows = db.execute(
            "SELECT time_window, stance, note, created_at FROM timing_preferences "
            "WHERE user_id = ? ORDER BY created_at",
            (user,),
        ).fetchall()
    return [{"window": r["time_window"], "stance": r["stance"], "note": r["note"],
             "label": LABELS[(r["stance"], r["time_window"])], "created_at": r["created_at"]}
            for r in rows]


def _archive(db, user: str, window: str, replaced_by: str | None, now: str) -> bool:
    """Move the current preference for `window` to previous_timing_preferences."""
    row = db.execute("SELECT stance, note, created_at FROM timing_preferences "
                     "WHERE user_id = ? AND time_window = ?", (user, window)).fetchone()
    if not row or row["stance"] == replaced_by:
        return False
    db.execute("INSERT INTO previous_timing_preferences (user_id, time_window, stance, note, "
               "created_at, replaced_at, replaced_by) VALUES (?, ?, ?, ?, ?, ?, ?)",
               (user, window, row["stance"], row["note"], row["created_at"], now, replaced_by))
    return True


def save_preference(user: str, body: PreferenceInput, now: dt.datetime) -> dict:
    """Save the current preference for a part of the day. A different earlier one is kept as previous."""
    note = (body.note or "").strip() or None
    with transaction(database(), write=True) as db:
        _archive(db, user, body.window, body.stance, now.isoformat())
        db.execute(
            "INSERT INTO timing_preferences (user_id, time_window, stance, note, created_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (user_id, time_window) DO UPDATE SET "
            "stance = excluded.stance, note = excluded.note, created_at = excluded.created_at",
            (user, body.window, body.stance, note, now.isoformat()),
        )
    return {"window": body.window, "stance": body.stance, "label": LABELS[(body.stance, body.window)]}


def delete_preference(user: str, window: str, now: dt.datetime) -> bool:
    with transaction(database(), write=True) as db:
        _archive(db, user, window, None, now.isoformat())
        return db.execute(
            "DELETE FROM timing_preferences WHERE user_id = ? AND time_window = ?", (user, window)
        ).rowcount > 0


def previous_preferences(user: str) -> list[dict]:
    """Earlier preferences, newest first, with what replaced them."""
    with transaction(database()) as db:
        rows = db.execute(
            "SELECT time_window, stance, note, created_at, replaced_at, replaced_by "
            "FROM previous_timing_preferences WHERE user_id = ? ORDER BY replaced_at DESC, id DESC",
            (user,),
        ).fetchall()
    return [{"window": r["time_window"], "stance": r["stance"], "note": r["note"],
             "label": LABELS[(r["stance"], r["time_window"])], "created_at": r["created_at"],
             "replaced_at": r["replaced_at"],
             "replaced_by": LABELS[(r["replaced_by"], r["time_window"])] if r["replaced_by"] else None}
            for r in rows]


def offer(user: str, found: dict[str, str]) -> list[dict]:
    """Preferences to offer as "Remember … for future plans?", from {window: stance}.

    Ones already saved the same way are left out. One that would change a saved
    preference says which (`replaces`), so the student sees it is a change.
    """
    current = {p["window"]: p for p in list_preferences(user)}
    out = []
    for window, stance in found.items():
        old = current.get(window)
        if old and old["stance"] == stance:
            continue
        out.append({"window": window, "stance": stance, "label": LABELS[(stance, window)],
                    "replaces": old["label"] if old else None})
    return out


def avoided(user: str) -> set[str]:
    return {p["window"] for p in list_preferences(user) if p["stance"] == "avoid"}


def preferred(user: str) -> set[str]:
    return {p["window"] for p in list_preferences(user) if p["stance"] == "prefer"}


def prefer_windows(gaps: list[dict], windows: set[str], tz: str) -> list[dict]:
    """On each day that has free time in a preferred part of the day, keep only that time.

    Days with no free time in a preferred part of the day keep all their gaps, so a preference
    never removes a day from the plan.
    """
    if not windows:
        return gaps
    others = set(TIME_WINDOWS) - windows
    inside = drop_windows(gaps, others, tz)  # the preferred parts of each gap
    zone = ZoneInfo(tz)

    def day(gap: dict) -> dt.date:
        return dt.datetime.fromisoformat(gap["start"]).astimezone(zone).date()

    with_preferred = {day(g) for g in inside}
    return sorted([g for g in inside] + [g for g in gaps if day(g) not in with_preferred],
                  key=lambda g: g["start"])


def apply(user: str, gaps: list[dict], tz: str) -> list[dict]:
    """Free gaps shaped by saved preferences: avoided times out, preferred times first."""
    return prefer_windows(drop_windows(gaps, avoided(user), tz), preferred(user), tz)


def drop_windows(gaps: list[dict], windows: set[str], tz: str) -> list[dict]:
    """Cut avoided parts of the day out of free gaps. Pieces shorter than 10 minutes go."""
    if not windows:
        return gaps
    zone = ZoneInfo(tz)
    out = []
    for gap in gaps:
        pieces = [(dt.datetime.fromisoformat(gap["start"]).astimezone(zone),
                   dt.datetime.fromisoformat(gap["end"]).astimezone(zone))]
        for name in windows:
            lo, hi = TIME_WINDOWS[name]
            cut = []
            for start, end in pieces:
                block_start = dt.datetime.combine(start.date(), dt.time(lo), zone)
                block_end = dt.datetime.combine(start.date(), dt.time(hi), zone)
                if end <= block_start or start >= block_end:
                    cut.append((start, end))
                    continue
                if start < block_start:
                    cut.append((start, block_start))
                if end > block_end:
                    cut.append((block_end, end))
            pieces = cut
        out += [{"start": s.isoformat(), "end": e.isoformat()} for s, e in pieces
                if e - s >= dt.timedelta(minutes=MIN_PIECE_MINUTES)]
    return out
