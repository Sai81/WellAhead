import hashlib
import secrets
from datetime import timedelta

from fastapi import HTTPException, Request, Response
from sqlalchemy import text

from .clock import parse_instant
from .models import Session, User

COOKIE = "wellahead_session"


def digest(value: str):
    return hashlib.sha256(value.encode()).hexdigest()


def new_session(db, user_id, response: Response, settings, now):
    raw = secrets.token_urlsafe(32)
    session = Session(
        token_hash=digest(raw),
        user_id=user_id,
        csrf=secrets.token_urlsafe(32),
        expires_at=now + timedelta(days=7),
    )
    db.add(session)
    response.set_cookie(
        COOKIE,
        raw,
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookie,
        max_age=7 * 86400,
        path="/",
    )
    return session


def current_session(request: Request, db, *, required=True):
    raw = request.cookies.get(COOKIE, "")
    session = db.get(Session, digest(raw)) if raw else None
    if session and parse_instant(session.expires_at.isoformat()) <= request.app.state.now():
        db.delete(session)
        db.commit()
        session = None
    if not session and required:
        raise HTTPException(401, detail={"code": "NOT_AUTHENTICATED"})
    return session


def require_user(request: Request, db, *, mutation=False):
    if mutation:
        # Serialize short read/validate/write transactions across threads. Provider/model
        # network work happens only after commit and uses separate generation fences.
        db.execute(text("BEGIN IMMEDIATE"))
    session = current_session(request, db)
    if mutation:
        origin = request.headers.get("origin")
        allowed = request.app.state.settings.browser_origins
        if (origin and origin not in allowed) or not secrets.compare_digest(
            request.headers.get("x-csrf-token", ""), session.csrf
        ):
            raise HTTPException(403, detail={"code": "CSRF_REJECTED"})
    user = db.get(User, session.user_id)
    if not user:
        raise HTTPException(401, detail={"code": "NOT_AUTHENTICATED"})
    return user, session
