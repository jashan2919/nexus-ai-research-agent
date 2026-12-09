from __future__ import annotations

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import MAX_QUERY_INT, get_current_user, get_owned
from app.core.errors import ConflictError
from app.database.session import get_db
from app.models import Report, ResearchRun, RunStatus, User
from app.schemas.api import ReportCreate, ReportOut, ReportSummaryOut
from app.services.reports import markdown_to_pdf, render_run_report_markdown

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("", response_model=list[ReportSummaryOut])
def list_reports(limit: Annotated[int, Query(ge=1, le=200)] = 50,
                 offset: Annotated[int, Query(ge=0, le=MAX_QUERY_INT)] = 0,
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[Report]:
    return list(db.scalars(select(Report).where(Report.owner_id == user.id)
                           .order_by(Report.created_at.desc(), Report.id.desc())
                           .limit(limit).offset(offset)).all())


@router.post("", response_model=ReportOut, status_code=status.HTTP_201_CREATED,
             summary="Create a report from a completed research run")
def create_report(body: ReportCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Report:
    run = get_owned(db, ResearchRun, body.run_id, user.id, "Research run")
    if run.status != RunStatus.COMPLETED.value:
        raise ConflictError("Reports can only be created from completed runs")
    title, summary, markdown = render_run_report_markdown(run)
    if body.title:
        markdown = markdown.replace(f"# {title}", f"# {body.title}", 1)
        title = body.title
    report = Report(owner_id=user.id, run_id=run.id, title=title[:300], summary=summary[:2000],
                    content_markdown=markdown, citations=run.citations or [],
                    meta={"mode": run.mode, "provider": run.provider, "model": run.model,
                          "confidence": run.confidence, "support_score": run.support_score})
    db.add(report)
    db.commit()
    return report


@router.get("/{report_id}", response_model=ReportOut)
def get_report(report_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Report:
    return get_owned(db, Report, report_id, user.id, "Report")


@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(report_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    db.delete(get_owned(db, Report, report_id, user.id, "Report"))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _filename(title: str, ext: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower()[:80] or "report"
    return f"{slug}.{ext}"


@router.get("/{report_id}/export", summary="Download a report as Markdown or PDF",
            responses={200: {"content": {"text/markdown": {}, "application/pdf": {}}}})
def export_report(report_id: str, fmt: Annotated[Literal["md", "pdf"], Query(alias="format")] = "md",
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    report = get_owned(db, Report, report_id, user.id, "Report")
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    if fmt == "pdf":
        headers["Content-Disposition"] = f'attachment; filename="{_filename(report.title, "pdf")}"'
        return Response(markdown_to_pdf(report.content_markdown, report.title), media_type="application/pdf",
                        headers=headers)
    headers["Content-Disposition"] = f'attachment; filename="{_filename(report.title, "md")}"'
    return Response(report.content_markdown, media_type="text/markdown; charset=utf-8", headers=headers)
