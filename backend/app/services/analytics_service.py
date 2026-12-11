from app.auth import WorkspaceAccess
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.document import Chunk, Document, IngestionStatus
from app.models.search import SearchEvent
from app.schemas import AnalyticsResponse


class AnalyticsService:
    @staticmethod
    def get_analytics(db: Session, access: WorkspaceAccess) -> AnalyticsResponse:
        access.require(db)
        total_documents = db.query(func.count(Document.id)).filter(Document.workspace_id == access.workspace_id, Document.owner_id.isnot(None)).scalar() or 0
        total_chunks = db.query(func.count(Chunk.id)).join(Document).filter(Document.workspace_id == access.workspace_id, Document.owner_id.isnot(None)).scalar() or 0
        total_searches = db.query(func.count(SearchEvent.id)).filter(SearchEvent.workspace_id == access.workspace_id, SearchEvent.owner_id.isnot(None)).scalar() or 0

        avg_latency = db.query(func.avg(SearchEvent.latency_ms)).filter(SearchEvent.workspace_id == access.workspace_id, SearchEvent.owner_id.isnot(None)).scalar() or 0.0
        avg_similarity = db.query(func.avg(SearchEvent.average_similarity)).filter(SearchEvent.workspace_id == access.workspace_id, SearchEvent.owner_id.isnot(None)).scalar() or 0.0

        ocr_docs = db.query(func.count(Document.id)).filter(Document.workspace_id == access.workspace_id, Document.owner_id.isnot(None)).filter(Document.used_ocr == True).scalar() or 0
        ocr_completed = db.query(func.count(Document.id)).filter(Document.workspace_id == access.workspace_id, Document.owner_id.isnot(None)).filter(Document.used_ocr == True, Document.status == IngestionStatus.COMPLETED).scalar() or 0
        failed = db.query(func.count(Document.id)).filter(Document.workspace_id == access.workspace_id, Document.owner_id.isnot(None)).filter(Document.status == IngestionStatus.FAILED).scalar() or 0

        ocr_rate = (ocr_completed / max(ocr_docs, 1)) * 100.0 if ocr_docs > 0 else 0.0

        return AnalyticsResponse(
            total_documents=total_documents,
            total_chunks=total_chunks,
            total_searches=total_searches,
            average_retrieval_time_ms=round(float(avg_latency), 2),
            average_similarity_score=round(float(avg_similarity), 4),
            ocr_success_rate=round(ocr_rate, 1),
            failed_ingestions=failed,
        )
