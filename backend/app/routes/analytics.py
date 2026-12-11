from app.auth import WorkspaceAccess, workspace_access
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import AnalyticsResponse
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("", response_model=AnalyticsResponse)
def get_analytics(db: Session = Depends(get_db), access: WorkspaceAccess = Depends(workspace_access)):
    return AnalyticsService.get_analytics(db, access)
