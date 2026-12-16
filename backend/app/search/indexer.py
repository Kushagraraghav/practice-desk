from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.documents import Document, DocumentPage, DocumentStatus
from app.models.rag import SearchChunk
from app.models.tenancy import ClientWorkspace
from app.models.base import utcnow
from app.search.chunker import chunk_document_pages
from app.search.embeddings import compute_embedding


def run_indexing_stage(db: Session, document: Document) -> int:
    """
    Stage 3 (INDEXING): Idempotently build SearchChunks with 384-d embeddings,
    mark document READY, and bump ClientWorkspace.index_version atomically.
    """
    settings = get_settings()
    pages = list(
        db.scalars(
            select(DocumentPage)
            .where(DocumentPage.document_id == document.id)
            .order_by(DocumentPage.page_number.asc())
        ).all()
    )

    drafts = chunk_document_pages(document, pages)

    db.execute(delete(SearchChunk).where(SearchChunk.document_id == document.id))
    db.flush()

    for draft in drafts:
        vec = compute_embedding(draft.content, dim=settings.EMBEDDING_DIM)
        db.add(
            SearchChunk(
                firm_id=document.firm_id,
                client_workspace_id=document.client_workspace_id,
                document_id=document.id,
                chunk_index=draft.chunk_index,
                page_start=draft.page_start,
                page_end=draft.page_end,
                section_title=draft.section_title,
                chunk_type=draft.chunk_type,
                content=draft.content,
                anchor=draft.anchor,
                provenance_json=draft.provenance_json,
                embedding=vec,
                embedding_version=settings.EMBEDDING_VERSION,
            )
        )

    document.status = DocumentStatus.READY
    document.ready_at = utcnow()

    workspace = db.get(ClientWorkspace, document.client_workspace_id)
    if workspace:
        workspace.index_version += 1

    db.flush()
    return len(drafts)
