import json
import secrets

from flask.sessions import SecureCookieSession, SessionInterface
from itsdangerous import BadData, URLSafeSerializer

from .db import transaction


class BrowserSession(SecureCookieSession):
    def __init__(self, data=None, *, identifier=None):
        super().__init__(data)
        self.identifier = identifier
        self.rotate = False


class BrowserSessionStore(SessionInterface):
    def signer(self, app):
        return URLSafeSerializer(app.secret_key, salt="wellahead-browser-session")

    def open_session(self, app, request):
        value = request.cookies.get(self.get_cookie_name(app))
        try:
            identifier = self.signer(app).loads(value) if value else None
        except BadData:
            return BrowserSession()
        if identifier and len(identifier) == 43:
            with transaction(app.config["DATABASE"]) as db:
                row = db.execute(
                    "SELECT data FROM browser_sessions WHERE id = ? AND expires_at > ?",
                    (identifier, app.config["CLOCK"]().timestamp()),
                ).fetchone()
            if row:
                return BrowserSession(json.loads(row["data"]), identifier=identifier)
        return BrowserSession()

    def save_session(self, app, session, response):
        if session.accessed or session.modified:
            response.vary.add("Cookie")
        if not session.modified:
            return

        name = self.get_cookie_name(app)
        options = {
            "path": self.get_cookie_path(app),
            "domain": self.get_cookie_domain(app),
            "httponly": self.get_cookie_httponly(app),
            "secure": self.get_cookie_secure(app),
            "samesite": self.get_cookie_samesite(app),
        }
        now = app.config["CLOCK"]().timestamp()
        identifier = session.identifier
        with transaction(app.config["DATABASE"], write=True) as db:
            db.execute("DELETE FROM browser_sessions WHERE expires_at <= ?", (now,))
            if identifier and (session.rotate or not session):
                db.execute("DELETE FROM browser_sessions WHERE id = ?", (identifier,))
                identifier = None
            if session:
                data = json.dumps(dict(session))
                expires = now + app.permanent_session_lifetime.total_seconds()
                if identifier:
                    db.execute(
                        "UPDATE browser_sessions SET data = ?, expires_at = ? WHERE id = ?",
                        (data, expires, identifier),
                    )
                else:
                    identifier = secrets.token_urlsafe(32)
                    db.execute(
                        "INSERT INTO browser_sessions VALUES (?, ?, ?)", (identifier, data, expires)
                    )
        if identifier and identifier != session.identifier:
            response.set_cookie(name, self.signer(app).dumps(identifier), **options)
        elif not identifier:
            response.delete_cookie(name, **options)
