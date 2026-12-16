import logging
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.documents import Document, DocumentJob, DocumentStatus, JobStage
from app.schemas.documents import UploadResultItem
from app.security.rbac import WorkspaceContext
from app.services.storage import (
    build_storage_key,
    compute_sha256,
    delete_storage_file,
    validate_upload_bytes,
    write_storage_bytes,
)

logger = logging.getLogger(__name__)


def ingest_upload(
    db: Session,
    ctx: WorkspaceContext,
    filename: str,
    content_type: str | None,
    file_bytes: bytes,
) -> tuple[UploadResultItem, str | None]:
    """
    Validate, hash, deduplicate by (client_workspace_id, sha256), store bytes privately,
    and create Document + DocumentJob records. Returns (UploadResultItem, job_id_to_enqueue_or_None).
    """
    settings = get_settings()
    safe_name, ext, canonical_mime = validate_upload_bytes(filename, content_type, file_bytes)
    sha256 = compute_sha256(file_bytes)

    # Check exact-bytes deduplication within this client workspace BEFORE quota check
    existing = db.scalar(
        select(Document).where(
            Document.client_workspace_id == ctx.client_workspace.id,
            Document.sha256 == sha256,
        )
    )
    if existing:
        latest_job = db.scalar(
            select(DocumentJob)
            .where(
                DocumentJob.document_id == existing.id,
                DocumentJob.client_workspace_id == ctx.client_workspace.id,
            )
            .order_by(DocumentJob.created_at.desc())
        )
        return (
            UploadResultItem(
                document_id=existing.id,
                job_id=latest_job.id if latest_job else "",
                original_filename=existing.original_filename,
                sha256=existing.sha256,
                status=existing.status,
                deduplicated=True,
            ),
            None,
        )

    # Check workspace document limit (e.g. 50 documents/PDFs per workspace)
    doc_count = db.scalar(
        select(func.count(Document.id)).where(
            Document.firm_id == ctx.firm.id,
            Document.client_workspace_id == ctx.client_workspace.id,
        )
    ) or 0
    if doc_count >= settings.MAX_DOCS_PER_WORKSPACE:
        from fastapi import HTTPException, status

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Client workspace limit of {settings.MAX_DOCS_PER_WORKSPACE} documents reached.",
        )

    storage_key = build_storage_key(ctx.firm.id, ctx.client_workspace.id, ext)
    write_storage_bytes(storage_key, file_bytes)

    doc = Document(
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.client_workspace.id,
        uploaded_by=ctx.user.id,
        original_filename=safe_name,
        mime_type=canonical_mime,
        extension=ext,
        size_bytes=len(file_bytes),
        sha256=sha256,
        storage_key=storage_key,
        status=DocumentStatus.QUEUED,
    )
    job = DocumentJob(
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.client_workspace.id,
        document=doc,
        status=DocumentStatus.QUEUED,
        current_stage=JobStage.EXTRACTION,
        max_retries=settings.JOB_MAX_RETRIES,
    )
    db.add(doc)
    db.add(job)

    try:
        db.commit()
    except IntegrityError:
        # Concurrent duplicate upload with identical (client_workspace_id, sha256)
        db.rollback()
        delete_storage_file(storage_key)
        winner = db.scalar(
            select(Document).where(
                Document.client_workspace_id == ctx.client_workspace.id,
                Document.sha256 == sha256,
            )
        )
        if not winner:
            raise
        winner_job = db.scalar(
            select(DocumentJob)
            .where(DocumentJob.document_id == winner.id)
            .order_by(DocumentJob.created_at.desc())
        )
        logger.info("Concurrent duplicate upload deduplicated: workspace=%s sha256=%s", ctx.client_workspace.id, sha256[:12])
        return (
            UploadResultItem(
                document_id=winner.id,
                job_id=winner_job.id if winner_job else "",
                original_filename=winner.original_filename,
                sha256=winner.sha256,
                status=winner.status,
                deduplicated=True,
            ),
            None,
        )

    db.refresh(doc)
    db.refresh(job)
    logger.info(
        "Queued upload: firm=%s workspace=%s doc=%s job=%s ext=%s size=%d",
        ctx.firm.id,
        ctx.client_workspace.id,
        doc.id,
        job.id,
        ext,
        len(file_bytes),
    )
    return (
        UploadResultItem(
            document_id=doc.id,
            job_id=job.id,
            original_filename=doc.original_filename,
            sha256=doc.sha256,
            status=doc.status,
            deduplicated=False,
        ),
        job.id,
    )
