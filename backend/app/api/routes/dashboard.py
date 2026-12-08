from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.api.deps import container_dep, get_current_user
from app.api.routes.documents import to_out
from app.database.session import get_db
from app.models import Chunk, Collection, Conversation, Document, DocumentStatus, Report, ResearchRun, RunStatus, User
from app.schemas.api import ActivityItem, DashboardStats
from app.services.container import Container

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("", response_model=DashboardStats, summary="Workspace statistics and recent activity")
def dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db),
              container: Container = Depends(container_dep)) -> DashboardStats:
    uid = user.id
    doc_stats = db.execute(select(
        func.count(Document.id),
        func.sum(case((Document.status == DocumentStatus.INDEXED.value, 1), else_=0)),
        func.sum(case((Document.status.in_([DocumentStatus.PENDING.value, DocumentStatus.PROCESSING.value]), 1),
                      else_=0)),
        func.sum(case((Document.status == DocumentStatus.FAILED.value, 1), else_=0)),
    ).where(Document.owner_id == uid)).one()
    run_stats = db.execute(select(
        func.count(ResearchRun.id),
        func.sum(case((ResearchRun.status == RunStatus.COMPLETED.value, 1), else_=0)),
        func.coalesce(func.sum(ResearchRun.input_tokens + ResearchRun.output_tokens), 0),
        func.avg(case((ResearchRun.status == RunStatus.COMPLETED.value, ResearchRun.latency_ms), else_=None)),
    ).where(ResearchRun.owner_id == uid)).one()

    activity: list[ActivityItem] = []
    for d in db.scalars(select(Document).where(Document.owner_id == uid).order_by(Document.created_at.desc())
                        .limit(6)):
        activity.append(ActivityItem(type="document", id=d.id, title=d.filename, status=d.status,
                                     created_at=d.created_at))
    for r in db.scalars(select(ResearchRun).where(ResearchRun.owner_id == uid)
                        .order_by(ResearchRun.created_at.desc()).limit(6)):
        activity.append(ActivityItem(type="research", id=r.id, title=r.question[:200], status=r.status,
                                     created_at=r.created_at))
    for rep in db.scalars(select(Report).where(Report.owner_id == uid).order_by(Report.created_at.desc()).limit(4)):
        activity.append(ActivityItem(type="report", id=rep.id, title=rep.title, status=None, created_at=rep.created_at))
    activity.sort(key=lambda a: a.created_at, reverse=True)

    queue = db.scalars(select(Document).where(
        Document.owner_id == uid,
        Document.status.in_([DocumentStatus.PENDING.value, DocumentStatus.PROCESSING.value,
                             DocumentStatus.FAILED.value])).order_by(Document.created_at.desc()).limit(10)).all()

    return DashboardStats(
        documents_total=int(doc_stats[0] or 0), documents_indexed=int(doc_stats[1] or 0),
        documents_processing=int(doc_stats[2] or 0), documents_failed=int(doc_stats[3] or 0),
        collections=db.scalar(select(func.count(Collection.id)).where(Collection.owner_id == uid)) or 0,
        chunks=db.scalar(select(func.count(Chunk.id)).where(Chunk.owner_id == uid)) or 0,
        research_sessions=db.scalar(select(func.count(Conversation.id)).where(Conversation.owner_id == uid)) or 0,
        research_runs=int(run_stats[0] or 0), runs_completed=int(run_stats[1] or 0),
        reports=db.scalar(select(func.count(Report.id)).where(Report.owner_id == uid)) or 0,
        tokens_used=int(run_stats[2] or 0),
        avg_latency_ms=int(run_stats[3]) if run_stats[3] is not None else None,
        recent_activity=activity[:12],
        processing_queue=[to_out(d, container) for d in queue],
    )
