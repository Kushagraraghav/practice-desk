from datetime import datetime
from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    document_ids: list[str] | None = None
    top_k: int = Field(default=10, ge=1, le=20)


class EvidenceItem(BaseModel):
    citation_id: str | None = None
    document_id: str
    document_name: str
    page: int
    section: str | None = None
    passage: str
    anchor: str
    bbox: list[float] | None = None
    score: float | None = None


class SearchResponse(BaseModel):
    query: str
    cache_status: str
    index_version: int
    evidence: list[EvidenceItem]


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None
    document_ids: list[str] | None = None
    top_k: int = Field(default=10, ge=1, le=20)


class ChatMessageResponse(BaseModel):
    id: str
    session_id: str
    role: str
    content: str
    cache_status: str | None = None
    index_version: int | None = None
    llm_status: str | None = None
    llm_error: str | None = None
    evidence: list[EvidenceItem] = []
    created_at: datetime


class ChatSessionResponse(BaseModel):
    id: str
    firm_id: str
    client_workspace_id: str
    title: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
