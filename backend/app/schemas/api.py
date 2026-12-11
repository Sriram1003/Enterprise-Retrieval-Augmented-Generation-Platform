from datetime import datetime
from pydantic import BaseModel, Field, field_validator
from typing import Literal
from app.config import get_settings


class DocumentResponse(BaseModel):
    id: int
    original_filename: str
    content_type: str
    file_size: int
    status: str
    job_state: str | None = None
    extracted_text_length: int
    used_ocr: bool
    error_message: str | None
    created_at: datetime
    completed_at: datetime | None

    model_config = {"from_attributes": True}

    @field_validator('error_message')
    @classmethod
    def safe_historical_error(cls, value):
        # Older owned rows may contain raw exception strings; do not expose them on reads.
        return 'Document processing failed. Retry with a supported, smaller document.' if value else None


class DocumentListResponse(BaseModel):
    items: list[DocumentResponse]
    total: int


class SourceCitation(BaseModel):
    document_id: int
    document_name: str
    chunk_id: int
    chunk_position: int
    page_number: int | None = None
    similarity_score: float


class RetrievedChunk(SourceCitation):
    text: str
    keyword_score: float


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)

    @field_validator("content")
    @classmethod
    def bounded_content(cls, value):
        if len(value) > get_settings().max_history_message_chars:
            raise ValueError("History message is too long")
        return value


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    chat_history: list[HistoryMessage] = Field(default_factory=list, max_length=10)


class SearchResponse(BaseModel):
    answer: str
    sources: list[SourceCitation]
    retrieved_chunks: list[RetrievedChunk]
    latency_ms: float


class AnalyticsResponse(BaseModel):
    total_documents: int
    total_chunks: int
    total_searches: int
    average_retrieval_time_ms: float
    average_similarity_score: float
    ocr_success_rate: float
    failed_ingestions: int
