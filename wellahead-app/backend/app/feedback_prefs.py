"""Timing preferences per activity: "Prefer mornings for walks", "Prefer not Tuesday evenings for walks".

A preference is an activity + a part of the day + every day or one weekday, and it is soft:
plans try preferred times first and prefer-not times last, and say on the item when one
couldn't be kept. Where they come from:

- prefer not: a reason about timing (while fixing a plan, or at check-in) plus the student's
  answer to "Does that come up a lot?" (Just this time / Most Tuesdays / Most days)
- prefer: learned on its own after two check-ins where the student did that activity at that
  part of the day ("Did it")

A change to a saved preference moves the old one to previous_activity_preferences.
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
Stance = Literal["prefer", "prefer_not"]
Days = Literal["every", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MIN_PIECE_MINUTES = 10
LEARN_AFTER = 2  # "Did it"s on different plans before a "prefer" is learned
SLOT_STEP_MINUTES = 15

# Activities, read from the item title. First match wins, so wind-down comes before sleep.
ACTIVITIES = [
    ("wind_down", "wind-down", r"wind[- ]?down|unwind|screen[- ]?free"),
    ("meditation", "meditation", r"meditat\w*|breath\w*|mindful\w*"),
    ("stretch", "stretching", r"stretch\w*|yoga|mobility"),
    ("walk", "walks", r"walk\w*|stroll"),
    ("run", "runs", r"run|runs|running|jog\w*"),
    ("workout", "workouts", r"workout|exercise|gym|strength|cardio|bike|cycl\w*|swim\w*"),
    ("sleep", "bedtime", r"bed|bedtime|sleep|lights out|nap"),
]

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
    """Save a preference for the activity in an item's title."""
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    window: Window
    days: Days = "every"
    stance: Stance = "prefer_not"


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
    return [{"window": w, "stance": s} for w, s in found.items()]


WEEKDAY_WORDS = re.compile(r"\b(mon|tues|wednes|thurs|fri|satur|sun)days?\b")


def weekday_in(text: str) -> str | None:
    """The weekday a typed reason names ("I have lab on Tuesdays"), if exactly one."""
    found = {f"{m}day" for m in WEEKDAY_WORDS.findall(text.lower())}
    return found.pop() if len(found) == 1 else None


# ---------------------------------------------------------------- activities and labels


def activity_of(title: str) -> tuple[str, str]:
    """(key, label) for an item title: "15-minute walk" -> ("walk", "walks")."""
    lowered = title.lower()
    for key, label, words in ACTIVITIES:
        if re.search(rf"\b(?:{words})\b", lowered):
            return key, label
    # Anything else is its own activity, named by its title without the duration.
    words = re.sub(r"\b\d+[- ]?(?:minutes?|mins?)\b", "", lowered)
    words = re.sub(r"[^a-z ]", " ", words).split()
    words = [w for w in words if w not in {"a", "an", "the", "your", "my", "short", "quick"}]
    label = " ".join(words[:4]) or "this activity"
    return "_".join(words[:4])[:40] or "activity", label


def window_of(moment: dt.datetime) -> str | None:
    return next((name for name, (lo, hi) in TIME_WINDOWS.items() if lo <= moment.hour < hi), None)


EVERY_DAY = {"morning": "mornings", "midday": "midday", "afternoon": "afternoons",
             "evening": "evenings"}


def when_label(window: str, days: str) -> str:
    """"mornings", "Tuesday evenings", "Tuesdays at midday"."""
    if days == "every":
        return EVERY_DAY[window]
    day = days.capitalize()
    return f"{day}s at midday" if window == "midday" else f"{day} {window}s"


def lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def label(stance: str, window: str, days: str, activity_label: str) -> str:
    verb = "Prefer" if stance == "prefer" else "Prefer not"
    return f"{verb} {when_label(window, days)} for {activity_label}"


# ---------------------------------------------------------------- storage


def _row(r) -> dict:
    return {"activity": r["activity"], "activity_label": r["activity_label"],
            "window": r["time_window"], "days": r["days"], "stance": r["stance"],
            "source": r["source"], "created_at": r["created_at"],
            "label": label(r["stance"], r["time_window"], r["days"], r["activity_label"])}


def list_preferences(user: str) -> list[dict]:
    with transaction(database()) as db:
        rows = db.execute(
            "SELECT * FROM activity_preferences WHERE user_id = ? "
            "ORDER BY activity_label, created_at", (user,)).fetchall()
    return [_row(r) for r in rows]


def previous_preferences(user: str) -> list[dict]:
    """Earlier preferences, newest first, with what replaced them (None = removed)."""
    with transaction(database()) as db:
        rows = db.execute(
            "SELECT * FROM previous_activity_preferences WHERE user_id = ? "
            "ORDER BY replaced_at DESC, id DESC", (user,)).fetchall()
    return [{**_row(r), "replaced_at": r["replaced_at"],
             "replaced_by": label(r["replaced_by"], r["time_window"], r["days"],
                                  r["activity_label"]) if r["replaced_by"] else None}
            for r in rows]


def _current(db, user: str, activity: str, window: str, days: str):
    return db.execute(
        "SELECT * FROM activity_preferences WHERE user_id = ? AND activity = ? "
        "AND time_window = ? AND days = ?", (user, activity, window, days)).fetchone()


def _archive(db, row, replaced_by: str | None, now: str) -> None:
    db.execute(
        "INSERT INTO previous_activity_preferences (user_id, activity, activity_label, "
        "time_window, days, stance, source, created_at, replaced_at, replaced_by) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (row["user_id"], row["activity"], row["activity_label"], row["time_window"], row["days"],
         row["stance"], row["source"], row["created_at"], now, replaced_by))


def save(user: str, title: str, window: str, days: str, stance: str, source: str,
         now: dt.datetime) -> dict:
    """Save the current preference. A different earlier one for the same activity, time and
    days is kept as previous (newest wins). Returns the saved one with what it replaced."""
    activity, activity_label = activity_of(title)
    with transaction(database(), write=True) as db:
        old = _current(db, user, activity, window, days)
        if old and old["stance"] != stance:
            _archive(db, old, stance, now.isoformat())
        db.execute(
            "INSERT INTO activity_preferences (user_id, activity, activity_label, time_window, "
            "days, stance, source, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (user_id, activity, time_window, days) DO UPDATE SET "
            "stance = excluded.stance, source = excluded.source, created_at = excluded.created_at, "
            "activity_label = excluded.activity_label",
            (user, activity, activity_label, window, days, stance, source, now.isoformat()))
    return {"activity": activity, "activity_label": activity_label, "window": window,
            "days": days, "stance": stance, "source": source,
            "label": label(stance, window, days, activity_label),
            "replaces": label(old["stance"], window, days, activity_label)
            if old and old["stance"] != stance else None}


def save_preference(user: str, body: PreferenceInput, now: dt.datetime) -> dict:
    return save(user, body.title, body.window, body.days, body.stance, "asked", now)


def delete_preference(user: str, activity: str, window: str, days: str, now: dt.datetime) -> bool:
    with transaction(database(), write=True) as db:
        old = _current(db, user, activity, window, days)
        if not old:
            return False
        _archive(db, old, None, now.isoformat())
        db.execute("DELETE FROM activity_preferences WHERE user_id = ? AND activity = ? "
                   "AND time_window = ? AND days = ?", (user, activity, window, days))
    return True


def conflict(user: str, title: str, window: str, days: str, stance: str) -> str | None:
    """The saved preference a new one would change, for the warning shown before saving."""
    activity, _ = activity_of(title)
    for p in list_preferences(user):
        if (p["activity"], p["window"], p["days"]) == (activity, window, days) and \
                p["stance"] != stance:
            return p["label"]
    return None


# ---------------------------------------------------------------- learning "prefer"


def record_success(user: str, session_id: str, item: dict, tz: str, now: dt.datetime) -> list[dict]:
    """Count a "Did it". After LEARN_AFTER plans with the same activity at the same part of
    the day, save "prefer" (for that weekday if every one was on it). Never overrides a
    saved "prefer not". Returns what was learned, for "Noted: ..."."""
    if not item.get("start"):
        return []
    start = dt.datetime.fromisoformat(item["start"]).astimezone(ZoneInfo(tz))
    window = window_of(start)
    if not window:
        return []
    activity, _ = activity_of(item["title"])
    weekday = WEEKDAYS[start.weekday()]
    with transaction(database(), write=True) as db:
        db.execute(
            "INSERT OR IGNORE INTO activity_successes (user_id, session_id, activity, time_window, "
            "weekday, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (user, session_id, activity, window, weekday, now.isoformat()))
        rows = db.execute(
            "SELECT DISTINCT session_id, weekday FROM activity_successes WHERE user_id = ? "
            "AND activity = ? AND time_window = ?", (user, activity, window)).fetchall()
    if len({r["session_id"] for r in rows}) < LEARN_AFTER:
        return []
    days_seen = {r["weekday"] for r in rows}
    days = days_seen.pop() if len(days_seen) == 1 else "every"
    current = {(p["activity"], p["window"], p["days"]): p for p in list_preferences(user)}
    if (activity, window, days) in current:  # already prefer, or the student said prefer not
        return []
    return [save(user, item["title"], window, days, "prefer", "learned", now)]


# ---------------------------------------------------------------- using them in plans


def rank(prefs: list[dict], activity: str, day: dt.date, window: str) -> tuple[int, dict | None]:
    """0 = preferred, 1 = neutral, 2 = prefer not, with the preference that decided it.
    A weekday preference beats an every-day one for the same part of the day."""
    weekday = WEEKDAYS[day.weekday()]
    mine = [p for p in prefs if p["activity"] == activity and p["window"] == window]
    chosen = next((p for p in mine if p["days"] == weekday), None) or \
        next((p for p in mine if p["days"] == "every"), None)
    if not chosen:
        return 1, None
    return (0 if chosen["stance"] == "prefer" else 2), chosen


def _free(gaps: list[dict], taken: list[dict], start: dt.datetime, end: dt.datetime) -> bool:
    if not any(dt.datetime.fromisoformat(g["start"]) <= start
               and end <= dt.datetime.fromisoformat(g["end"]) for g in gaps):
        return False
    return not any(t.get("start") and start < dt.datetime.fromisoformat(t["end"])
                   and dt.datetime.fromisoformat(t["start"]) < end for t in taken)


def arrange(items: list[dict], prefs: list[dict], gaps: list[dict], tz: str) -> list[dict]:
    """Move each timed item to the best free time on its own day: preferred parts of the day
    first, then neutral, then prefer-not, closest to the original time. If a preference can't
    be kept, the item keeps a time and says why (``preference_note``)."""
    if not prefs:
        return items
    zone = ZoneInfo(tz)
    out: list[dict] = []
    for index, item in enumerate(items):
        if not item.get("start") or not item.get("end"):
            out.append(item)
            continue
        start = dt.datetime.fromisoformat(item["start"]).astimezone(zone)
        span = dt.datetime.fromisoformat(item["end"]) - dt.datetime.fromisoformat(item["start"])
        day = start.date()
        activity, _ = activity_of(item["title"])
        if not any(p["activity"] == activity for p in prefs):
            out.append(item)
            continue
        taken = out + items[index + 1:]
        here, here_pref = rank(prefs, activity, day, window_of(start) or "")
        best = None
        for window, (lo, hi) in TIME_WINDOWS.items():
            score, _ = rank(prefs, activity, day, window)
            if score >= here:
                continue
            cursor = dt.datetime.combine(day, dt.time(lo), zone)
            while cursor + span <= dt.datetime.combine(day, dt.time(hi), zone):
                if _free(gaps, taken, cursor, cursor + span):
                    key = (score, abs((cursor - start).total_seconds()))
                    if best is None or key < best[0]:
                        best = (key, cursor)
                cursor += dt.timedelta(minutes=SLOT_STEP_MINUTES)
        moved = dict(item)
        if best:
            new_start = best[1]
            moved.update(start=new_start.isoformat(), end=(new_start + span).isoformat())
            here, here_pref = rank(prefs, activity, day, window_of(new_start) or "")
        note = None
        if here == 2 and here_pref:
            note = f"Couldn\u2019t keep “{lower_first(here_pref['label'])}”: no other free time that day."
        elif here == 1:
            wanted = next((p for w in TIME_WINDOWS
                           for s, p in [rank(prefs, activity, day, w)] if s == 0), None)
            if wanted:
                note = (f"Couldn\u2019t keep “{lower_first(wanted['label'])}”: "
                        "no free time then that day.")
        if note:
            moved["preference_note"] = note
        out.append(moved)
    return out


def tiers(prefs: list[dict], activity: str, day: dt.date, windows: set[str]) -> list[set[str]]:
    """Allowed parts of a day grouped best first: preferred, neutral, prefer not."""
    groups: list[set[str]] = [set(), set(), set()]
    for window in windows:
        groups[rank(prefs, activity, day, window)[0]].add(window)
    return [g for g in groups if g]


def drop_windows(gaps: list[dict], windows: set[str], tz: str) -> list[dict]:
    """Cut parts of the day out of free gaps. Pieces shorter than 10 minutes go."""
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


def for_prompt(prefs: list[dict]) -> list[dict]:
    """What the model sees: the label plus the fields it needs to apply it."""
    return [{"activity": p["activity_label"], "time_of_day": p["window"], "days": p["days"],
             "stance": p["stance"], "label": p["label"]} for p in prefs]
