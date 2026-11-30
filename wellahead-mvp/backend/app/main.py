import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import select

from .clock import utcnow
from .config import APP_ROOT, Settings
from .db import make_database
from .models import SyncAttempt
from .routes import router
from .sync import periodic_sync


def create_app(settings=None, *, now=utcnow, provider_factory=None, decision_adapter=None):
    settings = settings or Settings()
    engine, factory = make_database(settings.database_url)

    @asynccontextmanager
    async def lifespan(app):
        # Migrations are explicit: make migrate. An interrupted attempt never becomes success.
        with factory() as db:
            for attempt in db.scalars(select(SyncAttempt).where(SyncAttempt.state == "running")):
                attempt.state = "interrupted"
            db.commit()
        task = asyncio.create_task(periodic_sync(app)) if settings.app_mode == "live" else None
        yield
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        engine.dispose()

    app = FastAPI(title="WellAhead local MVP", lifespan=lifespan)
    app.state.settings, app.state.db, app.state.engine = settings, factory, engine
    app.state.now, app.state.provider_factory, app.state.sync_locks = now, provider_factory, {}
    app.state.decision_adapter, app.state.decision_locks = decision_adapter, {}
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.browser_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["content-type", "x-csrf-token"],
    )
    app.include_router(router)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": settings.app_mode}

    dist = APP_ROOT / "frontend" / "dist"

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        from fastapi import HTTPException

        if path.startswith("api/"):
            raise HTTPException(404)
        target = (dist / path).resolve()
        if target.is_relative_to(dist.resolve()) and target.is_file():
            return FileResponse(target)
        if (dist / "index.html").exists():
            return FileResponse(dist / "index.html")
        raise HTTPException(404, "Run make build or open the Vite development server.")

    return app
