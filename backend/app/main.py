from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, clients, documents, firms, health, search_chat
from app.config import get_settings
from app.database import SessionLocal, ensure_pgvector_extension
from app.workers.job_runner import JobRunner

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.validate_production_secrets()
    Path(settings.STORAGE_ROOT).mkdir(parents=True, exist_ok=True)
    ensure_pgvector_extension()

    session_factory = getattr(app.state, "session_factory", SessionLocal)
    runner = JobRunner(session_factory=session_factory)
    app.state.job_runner = runner
    await runner.start()
    try:
        yield
    finally:
        await runner.stop()


def create_app(session_factory=None) -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Practice Desk API",
        version="0.1.0",
        lifespan=lifespan,
    )
    if session_factory is not None:
        app.state.session_factory = session_factory

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Cache", "Content-Disposition"],
    )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(firms.router)
    app.include_router(clients.router)
    app.include_router(documents.router)
    app.include_router(search_chat.router)

    return app


app = create_app()
