from datetime import datetime
from pydantic import BaseModel

from app.models.documents import DocumentStatus, JobStage


class DocumentJobResponse(BaseModel):
    id: str
    document_id: str
    status: DocumentStatus
    current_stage: JobStage
    failure_stage: JobStage | None = None
    error_message: str | None = None
    retry_count: int
    max_retries: int
    extraction_duration_ms: int | None = None
    ocr_used: bool = False
    indexing_duration_ms: int | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class DocumentResponse(BaseModel):
    id: str
    firm_id: str
    client_workspace_id: str
    original_filename: str
    mime_type: str
    extension: str
    size_bytes: int
    sha256: str
    status: DocumentStatus
    page_count: int | None = None
    created_at: datetime
    ready_at: datetime | None = None
    latest_job: DocumentJobResponse | None = None

    model_config = {"from_attributes": True}


class UploadResultItem(BaseModel):
    document_id: str
    job_id: str
    original_filename: str
    sha256: str
    status: DocumentStatus
    deduplicated: bool


class BatchUploadResponse(BaseModel):
    items: list[UploadResultItem]
    errors: list[dict] = []
