from datetime import datetime
from pydantic import BaseModel, Field


class DocumentResponse(BaseModel):
    id: int
    original_filename: str
    content_type: str
    file_size: int
    status: str
    extracted_text_length: int
    used_ocr: bool
    error_message: str | None
    created_at: datetime
    completed_at: datetime | None

    model_config = {"from_attributes": True}


class DocumentListResponse(BaseModel):
    items: list[DocumentResponse]
    total: int


class SourceCitation(BaseModel):
    document_id: int
    document_name: str
    chunk_id: int
    chunk_position: int
    similarity_score: float


class RetrievedChunk(SourceCitation):
    text: str
    keyword_score: float


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=20)
    chat_history: list[dict[str, str]] = Field(default_factory=list)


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
