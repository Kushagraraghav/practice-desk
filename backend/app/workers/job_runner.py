import asyncio
from datetime import datetime, timedelta
import logging
import time
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import SessionLocal
from app.extraction.pipeline import run_extraction_stage, run_structuring_stage
from app.models.base import utcnow
from app.models.documents import Document, DocumentJob, DocumentStatus, JobStage
from app.search.indexer import run_indexing_stage
from app.services.storage import CorruptDocumentError

logger = logging.getLogger(__name__)


def _retry_delay_seconds(retry_at: datetime | None, now: datetime | None = None) -> float:
    if retry_at is None:
        return 0.0
    current_time = now or utcnow()
    if retry_at.tzinfo is None and current_time.tzinfo is not None:
        current_time = current_time.replace(tzinfo=None)
    elif retry_at.tzinfo is not None and current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=retry_at.tzinfo)
    return max(0.0, (retry_at - current_time).total_seconds())


def process_job_sync(job_id: str, session_factory: Callable[[], Session] = SessionLocal) -> DocumentStatus:
    """
    Execute a single DocumentJob synchronously through EXTRACTION -> STRUCTURING -> INDEXING.
    Returns final DocumentStatus for this attempt (READY, QUEUED for retry, or FAILED).
    """
    db = session_factory()
    current_stage = JobStage.EXTRACTION
    try:
        job = db.get(DocumentJob, job_id)
        if not job:
            return DocumentStatus.FAILED
        doc = db.get(Document, job.document_id)
        if not doc:
            job.status = DocumentStatus.FAILED
            job.failure_stage = JobStage.EXTRACTION
            job.error_message = "Associated document record not found."
            job.completed_at = utcnow()
            db.commit()
            return DocumentStatus.FAILED

        if job.status == DocumentStatus.READY:
            return DocumentStatus.READY

        job.status = DocumentStatus.PROCESSING
        job.current_stage = JobStage.EXTRACTION
        job.started_at = job.started_at or utcnow()
        job.failure_stage = None
        job.error_message = None
        doc.status = DocumentStatus.PROCESSING
        db.commit()

        # Stage 1: EXTRACTION
        current_stage = JobStage.EXTRACTION
        t0 = time.perf_counter()
        ocr_used = run_extraction_stage(db, doc)
        job.extraction_duration_ms = int((time.perf_counter() - t0) * 1000)
        job.ocr_used = ocr_used
        job.current_stage = JobStage.STRUCTURING
        db.commit()

        # Stage 2: STRUCTURING
        current_stage = JobStage.STRUCTURING
        run_structuring_stage(db, doc)
        job.current_stage = JobStage.INDEXING
        db.commit()

        # Stage 3: INDEXING
        current_stage = JobStage.INDEXING
        t1 = time.perf_counter()
        chunk_count = run_indexing_stage(db, doc)
        job.indexing_duration_ms = int((time.perf_counter() - t1) * 1000)
        job.status = DocumentStatus.READY
        job.completed_at = utcnow()
        db.commit()

        logger.info(
            "Job READY: job=%s doc=%s pages=%d chunks=%d ocr=%s extract_ms=%s index_ms=%s",
            job.id,
            doc.id,
            doc.page_count or 0,
            chunk_count,
            ocr_used,
            job.extraction_duration_ms,
            job.indexing_duration_ms,
        )
        return DocumentStatus.READY

    except CorruptDocumentError as exc:
        db.rollback()
        job = db.get(DocumentJob, job_id)
        if job:
            doc = db.get(Document, job.document_id)
            job.status = DocumentStatus.FAILED
            job.failure_stage = current_stage
            job.error_message = str(exc)[:500]
            job.completed_at = utcnow()
            if doc:
                doc.status = DocumentStatus.FAILED
            db.commit()
        logger.warning("Job terminal failure (corrupt/unreadable): job=%s stage=%s err=%s", job_id, current_stage.value, exc)
        return DocumentStatus.FAILED

    except Exception as exc:
        db.rollback()
        logger.exception("Transient/unexpected error in job=%s stage=%s", job_id, current_stage.value)
        job = db.get(DocumentJob, job_id)
        if not job:
            return DocumentStatus.FAILED
        doc = db.get(Document, job.document_id)
        job.retry_count += 1
        safe_msg = f"Processing failed during {current_stage.value.lower()}: {type(exc).__name__}"
        if job.retry_count < job.max_retries:
            backoff_sec = 2 * (4 ** max(0, job.retry_count - 1))
            job.status = DocumentStatus.QUEUED
            job.failure_stage = current_stage
            job.error_message = f"{safe_msg}. Scheduled retry {job.retry_count}/{job.max_retries}."
            job.next_retry_at = utcnow() + timedelta(seconds=backoff_sec)
            if doc:
                doc.status = DocumentStatus.QUEUED
            db.commit()
            return DocumentStatus.QUEUED
        else:
            job.status = DocumentStatus.FAILED
            job.failure_stage = current_stage
            job.error_message = f"{safe_msg}. Exhausted max retries ({job.max_retries})."
            job.completed_at = utcnow()
            if doc:
                doc.status = DocumentStatus.FAILED
            db.commit()
            return DocumentStatus.FAILED
    finally:
        db.close()


class JobRunner:
    """In-process async background worker with concurrency=1 for memory safety."""

    def __init__(self, session_factory: Callable[[], Session] = SessionLocal):
        self.session_factory = session_factory
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._worker_task: asyncio.Task | None = None
        self._running = False
        self._active_lock = asyncio.Lock()

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._recover_interrupted_jobs()
        self._worker_task = asyncio.create_task(self._worker_loop(), name="practice-desk-job-worker")

    async def stop(self) -> None:
        self._running = False
        if self._worker_task:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
            self._worker_task = None

    def _recover_interrupted_jobs(self) -> None:
        db = self.session_factory()
        try:
            stuck = db.scalars(
                select(DocumentJob).where(
                    DocumentJob.status.in_([DocumentStatus.PROCESSING, DocumentStatus.QUEUED])
                )
            ).all()
            for job in stuck:
                if job.status == DocumentStatus.PROCESSING:
                    if job.retry_count < job.max_retries:
                        job.status = DocumentStatus.QUEUED
                        doc = db.get(Document, job.document_id)
                        if doc:
                            doc.status = DocumentStatus.QUEUED
                    else:
                        job.status = DocumentStatus.FAILED
                        job.failure_stage = job.current_stage
                        job.error_message = "Worker restarted after exhausting retries."
                        job.completed_at = utcnow()
                        doc = db.get(Document, job.document_id)
                        if doc:
                            doc.status = DocumentStatus.FAILED
                        continue
                self._queue.put_nowait(job.id)
            db.commit()
        finally:
            db.close()

    def enqueue(self, job_id: str) -> None:
        self._queue.put_nowait(job_id)

    async def _requeue_after_delay(self, job_id: str, delay_seconds: float) -> None:
        await asyncio.sleep(delay_seconds)
        if self._running:
            await self._queue.put(job_id)

    async def _worker_loop(self) -> None:
        settings = get_settings()
        while self._running:
            try:
                job_id = await self._queue.get()
            except asyncio.CancelledError:
                break

            try:
                async with self._active_lock:
                    result = await asyncio.to_thread(process_job_sync, job_id, self.session_factory)
                if result == DocumentStatus.QUEUED:
                    # Schedule delayed retry without blocking queue
                        retry_db = self.session_factory()
                        try:
                            retry_job = retry_db.get(DocumentJob, job_id)
                            delay_seconds = _retry_delay_seconds(retry_job.next_retry_at if retry_job else None)
                        finally:
                            retry_db.close()
                        asyncio.create_task(self._requeue_after_delay(job_id, delay_seconds))
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Unexpected error in worker loop for job=%s", job_id)
            finally:
                self._queue.task_done()
