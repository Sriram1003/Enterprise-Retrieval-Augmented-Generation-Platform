from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.auth import current_user
from app.database import get_db
from app.models.identity import User, Workspace, Membership
from app.rate_limit import limiter
from app.config import get_settings
from app.protection import ResourceError, quota_lock
from sqlalchemy import func

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


class WorkspaceInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)


@router.get("")
def list_workspaces(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [{"id": w.id, "name": w.name} for w in db.query(Workspace).join(Membership).filter(Membership.user_id == user.id).all()]


@router.post("", status_code=201)
@limiter.limit("5/minute")
def create_workspace(request: Request, body: WorkspaceInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    with quota_lock:
        owned = db.query(func.count(Membership.workspace_id)).filter_by(user_id=user.id, role='owner').scalar() or 0
        if owned >= get_settings().max_account_workspaces:
            raise ResourceError('workspace_limit', 'Account workspace limit reached.', 409)
        workspace = Workspace(name=body.name.strip() or "My workspace")
        db.add(workspace)
        db.flush()
        db.add(Membership(user_id=user.id, workspace_id=workspace.id, role="owner"))
        db.commit()
    return {"id": workspace.id, "name": workspace.name}
