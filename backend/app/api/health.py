from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    db_ok = False
    pgvector_ok = None
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            ext = db.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).scalar()
            pgvector_ok = bool(ext)
    except Exception:
        db_ok = False

    return {
        "status": "ok" if db_ok else "degraded",
        "database": "connected" if db_ok else "disconnected",
        "pgvector": pgvector_ok,
        "environment": settings.ENVIRONMENT,
        "llm_configured": bool(settings.GEMINI_API_KEY),
        "llm_model": settings.GEMINI_MODEL,
    }


@router.get("/ready")
def readiness_check(db: Session = Depends(get_db)) -> dict:
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ready", "database": "connected"}
    except Exception:
        return {"status": "not_ready", "database": "disconnected"}
