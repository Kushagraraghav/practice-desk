from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.database import get_db
from app.main import create_app
from app.models import Base


@pytest.fixture()
def temp_storage(tmp_path: Path):
    settings = get_settings()
    prev = settings.STORAGE_ROOT
    settings.STORAGE_ROOT = str(tmp_path / "storage")
    Path(settings.STORAGE_ROOT).mkdir(parents=True, exist_ok=True)
    yield Path(settings.STORAGE_ROOT)
    settings.STORAGE_ROOT = prev


@pytest.fixture()
def db_engine(tmp_path: Path):
    db_file = tmp_path / "test_practice_desk.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    try:
        yield engine, TestingSessionLocal
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def db_session(db_engine):
    _, TestingSessionLocal = db_engine
    db = TestingSessionLocal()
    try:
        yield db, TestingSessionLocal
    finally:
        db.close()


@pytest.fixture()
def client(db_engine, temp_storage):
    _, TestingSessionLocal = db_engine
    app = create_app(session_factory=TestingSessionLocal)

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
