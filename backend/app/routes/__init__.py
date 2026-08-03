from app.routes.documents import router as documents_router
from app.routes.search import router as search_router
from app.routes.analytics import router as analytics_router

__all__ = ["analytics_router", "documents_router", "search_router"]