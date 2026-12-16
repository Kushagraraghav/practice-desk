import io
import json
from typing import Any

import fitz
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models.documents import Document, DocumentJob, DocumentPage, DocumentStatus, JobStage
from app.models.extraction import Extraction, ExtractionWarning, Invoice, InvoiceLineItem
from app.schemas.documents import BatchUploadResponse, DocumentJobResponse, DocumentResponse, UploadResultItem
from app.security.rbac import (
    WorkspaceContext,
    get_authorized_document,
    require_non_client_writer,
    require_workspace_access,
)
from app.services.storage import delete_storage_file, resolve_storage_path
from app.services.upload_service import ingest_upload

router = APIRouter(prefix="/api/firms/{firm_id}/clients/{client_workspace_id}", tags=["documents"])


def _to_doc_response(db: Session, doc: Document) -> DocumentResponse:
    latest_job = db.scalar(
        select(DocumentJob)
        .where(
            DocumentJob.document_id == doc.id,
            DocumentJob.client_workspace_id == doc.client_workspace_id,
        )
        .order_by(DocumentJob.created_at.desc())
    )
    return DocumentResponse(
        id=doc.id,
        firm_id=doc.firm_id,
        client_workspace_id=doc.client_workspace_id,
        original_filename=doc.original_filename,
        mime_type=doc.mime_type,
        extension=doc.extension,
        size_bytes=doc.size_bytes,
        sha256=doc.sha256,
        status=doc.status,
        page_count=doc.page_count,
        created_at=doc.created_at,
        ready_at=doc.ready_at,
        latest_job=DocumentJobResponse.model_validate(latest_job) if latest_job else None,
    )


@router.post("/documents/upload", response_model=BatchUploadResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_documents(
    request: Request,
    files: list[UploadFile] = File(...),
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
) -> BatchUploadResponse:
    if not files:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No files provided.")

    items: list[UploadResultItem] = []
    errors: list[dict] = []
    runner = getattr(request.app.state, "job_runner", None)

    for upload in files:
        file_bytes = await upload.read()
        try:
            item, job_id = ingest_upload(
                db=db,
                ctx=ctx,
                filename=upload.filename or "document",
                content_type=upload.content_type,
                file_bytes=file_bytes,
            )
            items.append(item)
            if job_id and runner:
                runner.enqueue(job_id)
        except HTTPException as exc:
            if len(files) == 1:
                raise
            errors.append({"filename": upload.filename, "detail": exc.detail, "status_code": exc.status_code})

    return BatchUploadResponse(items=items, errors=errors)


@router.get("/documents", response_model=list[DocumentResponse])
def list_documents(
    status_filter: DocumentStatus | None = Query(default=None, alias="status"),
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
) -> list[DocumentResponse]:
    stmt = (
        select(Document)
        .where(
            Document.firm_id == ctx.firm.id,
            Document.client_workspace_id == ctx.client_workspace.id,
        )
        .order_by(Document.created_at.desc())
    )
    if status_filter is not None:
        stmt = stmt.where(Document.status == status_filter)
    docs = db.scalars(stmt).all()
    return [_to_doc_response(db, d) for d in docs]


@router.get("/documents/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: str,
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
) -> DocumentResponse:
    doc = get_authorized_document(db, ctx, document_id)
    return _to_doc_response(db, doc)


@router.get("/jobs/{job_id}", response_model=DocumentJobResponse)
def get_job_status(
    job_id: str,
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
) -> DocumentJobResponse:
    job = db.scalar(
        select(DocumentJob).where(
            DocumentJob.id == job_id,
            DocumentJob.firm_id == ctx.firm.id,
            DocumentJob.client_workspace_id == ctx.client_workspace.id,
        )
    )
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found in active workspace")
    return DocumentJobResponse.model_validate(job)


@router.post("/documents/{document_id}/retry", response_model=DocumentJobResponse, status_code=status.HTTP_202_ACCEPTED)
def retry_failed_document(
    document_id: str,
    request: Request,
    ctx: WorkspaceContext = Depends(require_non_client_writer),
    db: Session = Depends(get_db),
) -> DocumentJobResponse:
    doc = get_authorized_document(db, ctx, document_id)
    if doc.status not in (DocumentStatus.FAILED, DocumentStatus.READY):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document is currently queued or processing.",
        )

    settings = get_settings()
    doc.status = DocumentStatus.QUEUED
    job = DocumentJob(
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.client_workspace.id,
        document_id=doc.id,
        status=DocumentStatus.QUEUED,
        current_stage=JobStage.EXTRACTION,
        retry_count=0,
        max_retries=settings.JOB_MAX_RETRIES,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    runner = getattr(request.app.state, "job_runner", None)
    if runner:
        runner.enqueue(job.id)

    return DocumentJobResponse.model_validate(job)


@router.delete("/documents/{document_id}")
def delete_document(
    document_id: str,
    ctx: WorkspaceContext = Depends(require_non_client_writer),
    db: Session = Depends(get_db),
) -> dict:
    doc = get_authorized_document(db, ctx, document_id)
    was_ready = doc.status == DocumentStatus.READY
    storage_key = doc.storage_key
    db.delete(doc)
    if was_ready:
        ctx.client_workspace.index_version += 1
    db.commit()
    delete_storage_file(storage_key)
    return {"deleted": True, "document_id": document_id, "index_version": ctx.client_workspace.index_version}


@router.get("/documents/{document_id}/extraction")
def get_document_extraction(
    document_id: str,
    download: bool = Query(default=False),
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
) -> Any:
    doc = get_authorized_document(db, ctx, document_id)
    extraction = db.scalar(
        select(Extraction).where(
            Extraction.document_id == doc.id,
            Extraction.firm_id == ctx.firm.id,
            Extraction.client_workspace_id == ctx.client_workspace.id,
        )
    )
    pages = db.scalars(
        select(DocumentPage)
        .where(
            DocumentPage.document_id == doc.id,
            DocumentPage.firm_id == ctx.firm.id,
            DocumentPage.client_workspace_id == ctx.client_workspace.id,
        )
        .order_by(DocumentPage.page_number.asc())
    ).all()
    invoices = db.scalars(
        select(Invoice)
        .where(
            Invoice.document_id == doc.id,
            Invoice.firm_id == ctx.firm.id,
            Invoice.client_workspace_id == ctx.client_workspace.id,
        )
        .order_by(Invoice.invoice_index.asc())
    ).all()
    warnings = db.scalars(
        select(ExtractionWarning)
        .where(
            ExtractionWarning.document_id == doc.id,
            ExtractionWarning.firm_id == ctx.firm.id,
            ExtractionWarning.client_workspace_id == ctx.client_workspace.id,
        )
        .order_by(ExtractionWarning.created_at.asc())
    ).all()

    invoice_payload = []
    for inv in invoices:
        items = db.scalars(
            select(InvoiceLineItem)
            .where(InvoiceLineItem.invoice_id == inv.id)
            .order_by(InvoiceLineItem.line_index.asc())
        ).all()
        invoice_payload.append(
            {
                "id": inv.id,
                "vendor_name": inv.vendor_name,
                "vendor_gstin": inv.vendor_gstin,
                "supplier_name": inv.supplier_name,
                "manufacturer_name": inv.manufacturer_name,
                "manufacturer_gstin": inv.manufacturer_gstin,
                "bill_to_name": inv.bill_to_name,
                "invoice_number": inv.invoice_number,
                "invoice_date": inv.invoice_date,
                "currency": inv.currency,
                "displayed_total": str(inv.displayed_total) if inv.displayed_total is not None else None,
                "calculated_row_total": str(inv.calculated_row_total) if inv.calculated_row_total is not None else None,
                "has_mismatch": inv.has_mismatch,
                "provenance": inv.provenance_json,
                "line_items": [
                    {
                        "id": li.id,
                        "line_index": li.line_index,
                        "description": li.description,
                        "quantity": str(li.quantity) if li.quantity is not None else None,
                        "unit_price": str(li.unit_price) if li.unit_price is not None else None,
                        "tax_amount": str(li.tax_amount) if li.tax_amount is not None else None,
                        "amount": str(li.amount) if li.amount is not None else None,
                        "page_number": li.page_number,
                        "provenance": li.provenance_json,
                    }
                    for li in items
                ],
            }
        )

    payload = {
        "document": {
            "id": doc.id,
            "firm_id": doc.firm_id,
            "client_workspace_id": doc.client_workspace_id,
            "original_filename": doc.original_filename,
            "status": doc.status.value,
            "page_count": doc.page_count,
            "sha256": doc.sha256,
        },
        "extraction": {
            "document_type": extraction.document_type if extraction else None,
            "summary": extraction.summary_json if extraction else None,
            "tables": extraction.structured_tables_json if extraction else [],
            "extraction_version": extraction.extraction_version if extraction else None,
        },
        "pages": [
            {
                "page_number": p.page_number,
                "extraction_method": p.extraction_method,
                "confidence": p.confidence,
                "needs_review": p.needs_review,
                "applied_rotation": p.applied_rotation,
                "text_content": p.text_content,
                "tables": p.tables_json or [],
                "width": p.width,
                "height": p.height,
            }
            for p in pages
        ],
        "invoices": invoice_payload,
        "warnings": [
            {
                "id": w.id,
                "document_id": w.document_id,
                "page": w.page_number,
                "warning_type": w.warning_type,
                "status": w.status,
                "reason": w.reason,
                "details": w.details_json,
                "provenance": w.provenance_json,
            }
            for w in warnings
        ],
    }

    if download:
        return Response(
            content=json.dumps(payload, indent=2),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{doc.original_filename}.extraction.json"'
            },
        )
    return payload


@router.get("/documents/{document_id}/pages/{page_number}/image")
def get_page_image(
    document_id: str,
    page_number: int,
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
):
    """Authorized evidence viewer: renders the requested 1-based page as PNG without exposing storage URLs."""
    doc = get_authorized_document(db, ctx, document_id)
    file_path = resolve_storage_path(doc.storage_key)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Original document file unavailable")

    db_page = db.scalar(
        select(DocumentPage).where(
            DocumentPage.document_id == doc.id,
            DocumentPage.page_number == page_number,
        )
    )
    rotation = db_page.applied_rotation if db_page else 0

    if doc.extension in {".png", ".jpg", ".jpeg"}:
        if page_number != 1:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page out of range")
        with Image.open(file_path) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            if rotation:
                img = img.rotate(-rotation, expand=True)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            buf.seek(0)
            return StreamingResponse(buf, media_type="image/png")

    try:
        pdf = fitz.open(str(file_path))
    except Exception:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="PDF file cannot be rendered")

    try:
        if page_number < 1 or page_number > pdf.page_count:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page out of range")
        pix = pdf[page_number - 1].get_pixmap(matrix=fitz.Matrix(150.0 / 72.0, 150.0 / 72.0), alpha=False)
        png_bytes = pix.tobytes("png")
        pix = None
    finally:
        pdf.close()

    if rotation:
        with Image.open(io.BytesIO(png_bytes)) as img:
            img = img.rotate(-rotation, expand=True)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            buf.seek(0)
            return StreamingResponse(buf, media_type="image/png")

    return Response(content=png_bytes, media_type="image/png")


@router.get("/documents/{document_id}/download")
def download_original_document(
    document_id: str,
    ctx: WorkspaceContext = Depends(require_workspace_access),
    db: Session = Depends(get_db),
):
    doc = get_authorized_document(db, ctx, document_id)
    file_path = resolve_storage_path(doc.storage_key)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Original document file unavailable")
    return Response(
        content=file_path.read_bytes(),
        media_type=doc.mime_type,
        headers={"Content-Disposition": f'inline; filename="{doc.original_filename}"'},
    )
