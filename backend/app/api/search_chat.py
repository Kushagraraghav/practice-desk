import logging
import time

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models.documents import Document, DocumentStatus
from app.models.extraction import ExtractionWarning, Invoice
from app.models.rag import ChatMessage, ChatSession, Citation
from app.schemas.search import (
    ChatMessageResponse,
    ChatRequest,
    ChatSessionResponse,
    EvidenceItem,
    SearchRequest,
    SearchResponse,
)
from app.security.rbac import WorkspaceContext, require_workspace_access
from app.search.cache import RetrievalCache, get_retrieval_cache
from app.search.llm import synthesize_grounded_answer
from app.search.retriever import RetrievedEvidence, retrieve_workspace_evidence

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/firms/{firm_id}/clients/{client_workspace_id}", tags=["search-and-chat"])


def _ev_to_item(ev: RetrievedEvidence, citation_id: str | None = None) -> EvidenceItem:
    return EvidenceItem(
        citation_id=citation_id,
        document_id=ev.document_id,
        document_name=ev.document_name,
        page=ev.page_number,
        section=ev.section,
        passage=ev.passage,
        anchor=ev.anchor,
        bbox=ev.bbox,
        score=ev.score,
    )


@router.post("/search", response_model=SearchResponse)
def search_documents(
    payload: SearchRequest,
    response: Response,
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
) -> SearchResponse:
    settings = get_settings()
    cache = get_retrieval_cache()
    filters = {"document_ids": sorted(payload.document_ids)} if payload.document_ids else {}
    cache_key = RetrievalCache.build_key(
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.client_workspace.id,
        query=payload.query,
        filters={**filters, "top_k": payload.top_k},
        index_version=ctx.client_workspace.index_version,
        retrieval_version=settings.RETRIEVAL_VERSION,
        embedding_version=settings.EMBEDDING_VERSION,
        llm_model="search-only",
    )

    t0 = time.perf_counter()
    cached, cache_status = cache.get(cache_key)
    if cached is None:
        ev_list = retrieve_workspace_evidence(
            db,
            firm_id=ctx.firm.id,
            client_workspace_id=ctx.client_workspace.id,
            query=payload.query,
            document_ids=payload.document_ids,
            top_k=payload.top_k,
        )
        items = [_ev_to_item(ev) for ev in ev_list]
        cache.set(cache_key, items)
    else:
        items = cached

    latency_ms = int((time.perf_counter() - t0) * 1000)
    logger.info(
        "Search: firm=%s workspace=%s idx_v=%d cache=%s hits=%d latency_ms=%d",
        ctx.firm.id,
        ctx.client_workspace.id,
        ctx.client_workspace.index_version,
        cache_status,
        len(items),
        latency_ms,
    )
    response.headers["X-Cache"] = cache_status
    return SearchResponse(
        query=payload.query,
        cache_status=cache_status,
        index_version=ctx.client_workspace.index_version,
        evidence=items,
    )


@router.get("/chat/sessions", response_model=list[ChatSessionResponse])
def list_chat_sessions(
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
) -> list[ChatSessionResponse]:
    sessions = db.scalars(
        select(ChatSession)
        .where(
            ChatSession.firm_id == ctx.firm.id,
            ChatSession.client_workspace_id == ctx.client_workspace.id,
            ChatSession.user_id == ctx.user.id,
        )
        .order_by(ChatSession.updated_at.desc())
    ).all()
    return [ChatSessionResponse.model_validate(s) for s in sessions]


@router.get("/chat/sessions/{session_id}/messages", response_model=list[ChatMessageResponse])
def get_session_messages(
    session_id: str,
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
) -> list[ChatMessageResponse]:
    session = db.scalar(
        select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.firm_id == ctx.firm.id,
            ChatSession.client_workspace_id == ctx.client_workspace.id,
            ChatSession.user_id == ctx.user.id,
        )
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found in active workspace")

    msgs = db.scalars(
        select(ChatMessage)
        .where(
            ChatMessage.session_id == session.id,
            ChatMessage.firm_id == ctx.firm.id,
            ChatMessage.client_workspace_id == ctx.client_workspace.id,
        )
        .order_by(ChatMessage.created_at.asc())
    ).all()

    out: list[ChatMessageResponse] = []
    for m in msgs:
        cits = db.scalars(
            select(Citation).where(
                Citation.message_id == m.id,
                Citation.firm_id == ctx.firm.id,
                Citation.client_workspace_id == ctx.client_workspace.id,
            )
        ).all()
        meta = m.retrieval_meta_json or {}
        out.append(
            ChatMessageResponse(
                id=m.id,
                session_id=m.session_id,
                role=m.role,
                content=m.content,
                cache_status=m.cache_status,
                index_version=m.index_version,
                llm_status=meta.get("llm_status"),
                llm_error=meta.get("llm_error"),
                evidence=[
                    EvidenceItem(
                        citation_id=c.id,
                        document_id=c.document_id,
                        document_name=c.document_name,
                        page=c.page_number,
                        section=c.section,
                        passage=c.passage,
                        anchor=c.anchor,
                        bbox=c.bbox_json,
                    )
                    for c in cits
                ],
                created_at=m.created_at,
            )
        )
    return out


@router.post("/chat", response_model=ChatMessageResponse)
def chat_with_workspace(
    payload: ChatRequest,
    response: Response,
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
) -> ChatMessageResponse:
    settings = get_settings()

    if payload.session_id:
        session = db.scalar(
            select(ChatSession).where(
                ChatSession.id == payload.session_id,
                ChatSession.firm_id == ctx.firm.id,
                ChatSession.client_workspace_id == ctx.client_workspace.id,
                ChatSession.user_id == ctx.user.id,
            )
        )
        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat session not found in active workspace",
            )
    else:
        session = ChatSession(
            firm_id=ctx.firm.id,
            client_workspace_id=ctx.client_workspace.id,
            user_id=ctx.user.id,
            title=payload.query.strip()[:80],
        )
        db.add(session)
        db.flush()

    user_msg = ChatMessage(
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.client_workspace.id,
        session_id=session.id,
        role="user",
        content=payload.query.strip(),
        index_version=ctx.client_workspace.index_version,
    )
    db.add(user_msg)
    db.flush()

    cache = get_retrieval_cache()
    filters = {"document_ids": sorted(payload.document_ids)} if payload.document_ids else {}
    cache_key = RetrievalCache.build_key(
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.client_workspace.id,
        query=payload.query,
        filters={**filters, "top_k": payload.top_k},
        index_version=ctx.client_workspace.index_version,
        retrieval_version=settings.RETRIEVAL_VERSION,
        embedding_version=settings.EMBEDDING_VERSION,
        llm_model=settings.GEMINI_MODEL,
    )

    cached, cache_status = cache.get(cache_key)
    if cached is not None:
        ev_list: list[RetrievedEvidence] = cached["evidence"]
        answer_text: str = cached["answer"]
        llm_status: str = cached["llm_status"]
        llm_error: str | None = cached.get("llm_error")
    else:
        ev_list = retrieve_workspace_evidence(
            db,
            firm_id=ctx.firm.id,
            client_workspace_id=ctx.client_workspace.id,
            query=payload.query,
            document_ids=payload.document_ids,
            top_k=payload.top_k,
        )
        synth = synthesize_grounded_answer(
            query=payload.query,
            workspace_name=ctx.client_workspace.name,
            evidence=ev_list,
        )
        answer_text = synth.answer
        llm_status = synth.llm_status
        llm_error = synth.error_detail
        # Only cache deterministic/successful outcomes; never cache transient LLM errors
        if llm_status in ("ok", "no_evidence"):
            cache.set(
                cache_key,
                {
                    "evidence": ev_list,
                    "answer": answer_text,
                    "llm_status": llm_status,
                    "llm_error": llm_error,
                },
            )

    assistant_msg = ChatMessage(
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.client_workspace.id,
        session_id=session.id,
        role="assistant",
        content=answer_text,
        cache_status=cache_status,
        index_version=ctx.client_workspace.index_version,
        retrieval_meta_json={
            "llm_status": llm_status,
            "llm_error": llm_error,
            "llm_model": settings.GEMINI_MODEL,
            "evidence_count": len(ev_list),
        },
    )
    db.add(assistant_msg)
    db.flush()

    evidence_items: list[EvidenceItem] = []
    for ev in ev_list:
        cit = Citation(
            firm_id=ctx.firm.id,
            client_workspace_id=ctx.client_workspace.id,
            message_id=assistant_msg.id,
            document_id=ev.document_id,
            chunk_id=ev.chunk_id,
            document_name=ev.document_name,
            page_number=ev.page_number,
            section=ev.section,
            passage=ev.passage,
            anchor=ev.anchor,
            bbox_json=ev.bbox,
        )
        db.add(cit)
        db.flush()
        evidence_items.append(_ev_to_item(ev, citation_id=cit.id))

    db.commit()
    db.refresh(assistant_msg)
    response.headers["X-Cache"] = cache_status

    return ChatMessageResponse(
        id=assistant_msg.id,
        session_id=session.id,
        role=assistant_msg.role,
        content=assistant_msg.content,
        cache_status=cache_status,
        index_version=ctx.client_workspace.index_version,
        llm_status=llm_status,
        llm_error=llm_error,
        evidence=evidence_items,
        created_at=assistant_msg.created_at,
    )


@router.get("/citations/{citation_id}")
def get_citation_evidence(
    citation_id: str,
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
) -> dict:
    """Authorized citation detail + protected page image endpoint (never raw storage URL)."""
    cit = db.scalar(
        select(Citation).where(
            Citation.id == citation_id,
            Citation.firm_id == ctx.firm.id,
            Citation.client_workspace_id == ctx.client_workspace.id,
        )
    )
    if not cit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Citation not found in active workspace")

    doc = db.scalar(
        select(Document).where(
            Document.id == cit.document_id,
            Document.firm_id == ctx.firm.id,
            Document.client_workspace_id == ctx.client_workspace.id,
        )
    )
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cited document not found in active workspace")

    return {
        "citation_id": cit.id,
        "document_id": cit.document_id,
        "document_name": cit.document_name,
        "page": cit.page_number,
        "section": cit.section,
        "passage": cit.passage,
        "anchor": cit.anchor,
        "bbox": cit.bbox_json,
        "page_image_path": f"/api/firms/{ctx.firm.id}/clients/{ctx.client_workspace.id}/documents/{cit.document_id}/pages/{cit.page_number}/image",
        "download_path": f"/api/firms/{ctx.firm.id}/clients/{ctx.client_workspace.id}/documents/{cit.document_id}/download",
    }


@router.get("/invoices")
def list_workspace_invoices(
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = db.execute(
        select(Invoice, Document.original_filename)
        .join(Document, Document.id == Invoice.document_id)
        .where(
            Invoice.firm_id == ctx.firm.id,
            Invoice.client_workspace_id == ctx.client_workspace.id,
            Document.status == DocumentStatus.READY,
        )
        .order_by(Document.created_at.desc())
    ).all()
    return [
        {
            "id": inv.id,
            "document_id": inv.document_id,
            "document_name": fname,
            "supplier_name": inv.supplier_name,
            "vendor_gstin": inv.vendor_gstin,
            "manufacturer_name": inv.manufacturer_name,
            "manufacturer_gstin": inv.manufacturer_gstin,
            "bill_to_name": inv.bill_to_name,
            "invoice_number": inv.invoice_number,
            "invoice_date": inv.invoice_date,
            "currency": inv.currency,
            "displayed_total": str(inv.displayed_total) if inv.displayed_total is not None else None,
            "calculated_row_total": str(inv.calculated_row_total) if inv.calculated_row_total is not None else None,
            "has_mismatch": inv.has_mismatch,
        }
        for inv, fname in rows
    ]


@router.get("/warnings")
def list_workspace_warnings(
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = db.execute(
        select(ExtractionWarning, Document.original_filename)
        .join(Document, Document.id == ExtractionWarning.document_id)
        .where(
            ExtractionWarning.firm_id == ctx.firm.id,
            ExtractionWarning.client_workspace_id == ctx.client_workspace.id,
        )
        .order_by(ExtractionWarning.created_at.desc())
    ).all()
    return [
        {
            "id": w.id,
            "document_id": w.document_id,
            "document_name": fname,
            "page": w.page_number,
            "warning_type": w.warning_type,
            "status": w.status,
            "reason": w.reason,
            "details": w.details_json,
        }
        for w, fname in rows
    ]
