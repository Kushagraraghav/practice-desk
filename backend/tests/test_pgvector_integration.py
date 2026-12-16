import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.database import build_engine, ensure_pgvector_extension
from app.models import Base
from app.models.documents import Document, DocumentStatus
from app.models.rag import SearchChunk
from app.models.tenancy import ClientWorkspace, Firm
from app.search.embeddings import compute_embedding
from app.search.retriever import retrieve_workspace_evidence

PG_URL = os.getenv("TEST_DATABASE_URL") or (
    os.getenv("DATABASE_URL") if (os.getenv("DATABASE_URL", "").startswith("postgres")) else ""
)


@pytest.mark.skipif(not PG_URL, reason="PostgreSQL TEST_DATABASE_URL not configured in environment")
def test_real_postgresql_pgvector_cosine_distance_query():
    engine = build_engine(PG_URL)
    assert engine.dialect.name == "postgresql"
    assert ensure_pgvector_extension(engine) is True

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = SessionLocal()
    try:
        # 1. Verify vector extension is active
        ext_ok = db.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).scalar()
        assert ext_ok == 1

        # 2. Insert real tenant + READY document + 384-d SearchChunk
        firm = Firm(name=f"PGTest Firm {uuid.uuid4().hex[:6]}", slug=f"pgtest-{uuid.uuid4().hex[:8]}")
        db.add(firm)
        db.flush()
        ws = ClientWorkspace(firm_id=firm.id, name="PG Vector Client")
        db.add(ws)
        db.flush()

        doc = Document(
            firm_id=firm.id,
            client_workspace_id=ws.id,
            original_filename="pg_invoice.pdf",
            mime_type="application/pdf",
            extension=".pdf",
            size_bytes=500,
            sha256=uuid.uuid4().hex * 2,
            storage_key=f"{firm.id}/{ws.id}/pg.pdf",
            status=DocumentStatus.READY,
        )
        db.add(doc)
        db.flush()

        target_text = "Northforge Steelworks cold-chain claim deadline 14 days GSTIN 05DEMOX0441J1ZX"
        chunk = SearchChunk(
            firm_id=firm.id,
            client_workspace_id=ws.id,
            document_id=doc.id,
            chunk_index=0,
            page_start=1,
            page_end=1,
            section_title="Clause 14",
            chunk_type="clause",
            content=target_text,
            anchor=f"doc:{doc.id}:p1:c0",
            embedding=compute_embedding(target_text),
            embedding_version="fhash-v1",
        )
        db.add(chunk)
        db.commit()

        # 3. Execute exact production similarity query (.cosine_distance())
        results = retrieve_workspace_evidence(
            db,
            firm_id=firm.id,
            client_workspace_id=ws.id,
            query="cold-chain claim deadline 14 days",
            top_k=5,
        )
        assert len(results) == 1
        assert results[0].document_id == doc.id
        assert "14 days" in results[0].passage
    finally:
        db.close()
        engine.dispose()
