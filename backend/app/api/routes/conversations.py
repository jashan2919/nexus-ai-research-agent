from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import MAX_QUERY_INT, get_current_user, get_owned
from app.core.errors import ConflictError
from app.database.session import get_db
from app.models import TERMINAL_RUN_STATUSES, Conversation, Message, ResearchRun, User
from app.schemas.api import (
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
    MessageOut,
    ResearchRunSummary,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("", response_model=list[ConversationOut], summary="Research sessions, most recent first")
def list_conversations(
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_QUERY_INT)] = 0,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ConversationOut]:
    stmt = select(Conversation).where(Conversation.owner_id == user.id)
    if q:
        stmt = stmt.where(func.lower(Conversation.title).like(f"%{q.lower()}%"))
    # The id breaks ties, so offset pages neither repeat nor skip rows with the same timestamp.
    stmt = stmt.order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    conversations = db.scalars(stmt.limit(limit).offset(offset)).all()
    ids = [c.id for c in conversations]
    counts = dict(db.execute(select(ResearchRun.conversation_id, func.count(ResearchRun.id))
                             .where(ResearchRun.conversation_id.in_(ids)).group_by(ResearchRun.conversation_id)).all())
    out = []
    for c in conversations:
        item = ConversationOut.model_validate(c)
        item.run_count = int(counts.get(c.id, 0))
        item.last_question = db.scalar(select(ResearchRun.question).where(ResearchRun.conversation_id == c.id)
                                       .order_by(ResearchRun.created_at.desc()).limit(1))
        out.append(item)
    return out


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: str, user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)) -> ConversationDetail:
    conversation = get_owned(db, Conversation, conversation_id, user.id, "Conversation")
    messages = db.scalars(select(Message).where(Message.conversation_id == conversation.id)
                          .order_by(Message.created_at)).all()
    runs = db.scalars(select(ResearchRun).where(ResearchRun.conversation_id == conversation.id)
                      .order_by(ResearchRun.created_at)).all()
    detail = ConversationDetail(**ConversationOut.model_validate(conversation).model_dump(),
                                messages=[MessageOut.model_validate(m) for m in messages],
                                runs=[ResearchRunSummary.model_validate(r) for r in runs])
    detail.run_count = len(runs)
    detail.last_question = runs[-1].question if runs else None
    return detail


@router.patch("/{conversation_id}", response_model=ConversationOut)
def rename_conversation(conversation_id: str, body: ConversationUpdate, user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)) -> ConversationOut:
    conversation = get_owned(db, Conversation, conversation_id, user.id, "Conversation")
    conversation.title = " ".join(body.title.split())[:200]
    db.commit()
    return ConversationOut.model_validate(conversation)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: str, user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)) -> Response:
    conversation = get_owned(db, Conversation, conversation_id, user.id, "Conversation")
    active = db.scalar(select(func.count(ResearchRun.id)).where(
        ResearchRun.conversation_id == conversation.id, ResearchRun.status.notin_(TERMINAL_RUN_STATUSES)))
    if active:
        raise ConflictError("This session has a run in progress; cancel it first")
    for run in db.scalars(select(ResearchRun).where(ResearchRun.conversation_id == conversation.id)).all():
        db.delete(run)
    db.delete(conversation)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
