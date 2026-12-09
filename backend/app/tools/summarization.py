"""SummarizationTool: executive summaries over whole documents (not just query hits).

Coverage sampling: for each document, chunks are sampled evenly across its length so
the summary reflects the entire document; when a focus is given, the best-matching
chunks for that focus are added. The reasoning engine then writes a cited summary.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents.evidence import OVERVIEW_SCORE, EvidenceItem, relevance
from app.agents.schemas import SummaryResult
from app.database.session import session_factory
from app.models import Chunk, Document, DocumentStatus
from app.rag.compression import compress
from app.rag.retriever import RetrievalQuery, RetrievedChunk
from app.rag.text import estimate_tokens
from app.tools.base import Tool, ToolContext, ToolError


def even_sample(n: int, k: int) -> list[int]:
    """``k`` indices spread evenly over ``range(n)``, always including the first and the last."""
    if n <= k:
        return list(range(n))
    if k <= 1:
        return [0]
    return sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})


def fit_budget(overview: dict[str, list[EvidenceItem]], focus: list[EvidenceItem], budget: int,
               minimum: int = 2) -> list[EvidenceItem]:
    """Trim passages to the token budget. The focus passages are what the user asked about, so overview
    passages go first: thinned from the middle of the longest document's list, so that every document keeps
    its beginning and its end for as long as possible. Returns overview passages in document order, then
    focus passages (a chunk in both lists is kept once, as a focus passage)."""
    focus = list({i.chunk.chunk_id: i for i in focus}.values())
    taken = {i.chunk.chunk_id for i in focus}
    docs = {d: [i for i in items if i.chunk.chunk_id not in taken] for d, items in overview.items()}

    def count() -> int:
        return sum(len(v) for v in docs.values()) + len(focus)

    def tokens() -> int:
        return sum(estimate_tokens(i.text) for v in docs.values() for i in v) + sum(estimate_tokens(i.text)
                                                                                 for i in focus)

    while tokens() > budget and count() > minimum:
        longest = max(docs, key=lambda d: len(docs[d]), default=None)
        if longest is not None and len(docs[longest]) > 2:
            docs[longest].pop(len(docs[longest]) // 2)
        elif longest is not None and len(docs[longest]) == 2:
            docs[longest].pop()  # keep the beginning
        elif len(focus) > 1:
            focus.pop()  # the lowest-ranked focus passage
        elif longest is not None and docs[longest]:
            docs[longest].pop()
        else:
            break
    return [i for v in docs.values() for i in v] + focus


class SummarizationInput(BaseModel):
    document_ids: list[str] = Field(default_factory=list, max_length=10)
    focus: str | None = Field(default=None, max_length=500)
    length: Literal["short", "medium", "long"] = "medium"
    chunks_per_document: int = Field(default=6, ge=2, le=20)


class SummarizationOutput(BaseModel):
    summary: SummaryResult
    documents: list[str]
    chunks_considered: int


class SummarizationTool(Tool[SummarizationInput, SummarizationOutput]):
    name = "summarization"
    description = "Generate an executive summary with key facts for one or more documents (coverage-sampled)."
    input_model = SummarizationInput
    output_model = SummarizationOutput
    phase = "summarization"

    def run(self, args: SummarizationInput, ctx: ToolContext) -> SummarizationOutput:
        doc_ids = ctx.resolve_documents(args.document_ids) or list(ctx.documents)
        doc_ids = doc_ids[:10]
        if not doc_ids:
            raise ToolError("No indexed documents available to summarize")
        budget = ctx.container.settings.context_token_budget
        per_doc_budget = max(300, budget // len(doc_ids))
        overview: dict[str, list[EvidenceItem]] = {}
        focus_items: list[EvidenceItem] = []
        with session_factory()() as db:
            for doc_id in doc_ids:
                rows = db.execute(
                    select(Chunk, Document.filename).join(Document)
                    .where(Chunk.document_id == doc_id, Chunk.owner_id == ctx.owner_id,
                           Document.status == DocumentStatus.INDEXED.value)
                    .order_by(Chunk.chunk_index)
                ).all()
                if not rows:
                    continue
                # As many chunks as the budget holds, spread from the first to the last chunk.
                average = max(1, sum(chunk.token_count for chunk, _ in rows) // len(rows))
                wanted = min(args.chunks_per_document, max(2, per_doc_budget // average))
                for index in even_sample(len(rows), wanted):
                    chunk, filename = rows[index]
                    rc = RetrievedChunk(chunk_id=chunk.id, document_id=chunk.document_id, document_name=filename,
                                        collection_id=chunk.collection_id, chunk_index=chunk.chunk_index,
                                        text=chunk.text, page_start=chunk.page_start, page_end=chunk.page_end,
                                        char_start=chunk.char_start, char_end=chunk.char_end, section=chunk.section,
                                        injection_flag=chunk.injection_flag, fused_score=OVERVIEW_SCORE)
                    overview.setdefault(doc_id, []).append(
                        ctx.pool.add(rc, rc.text, ctx.current_subtask, "document overview", OVERVIEW_SCORE))
            if args.focus:
                result = ctx.container.retriever.search(db, RetrievalQuery(
                    query=args.focus, owner_id=ctx.owner_id, mode="hybrid", top_k=4, document_ids=doc_ids,
                    rerank=ctx.rerank))
                scale = relevance(result.chunks)
                for ev in compress(args.focus, result.chunks, budget // 3, enabled=ctx.compress).evidence:
                    focus_items.append(ctx.pool.add(ev.chunk, ev.text, ctx.current_subtask, args.focus,
                                                    scale[ev.chunk.chunk_id]))
        unique = fit_budget(overview, focus_items, budget)
        if not unique:
            raise ToolError("The selected documents have no indexed content")
        summary = ctx.engine.summarize(unique, args.focus, args.length)
        valid = {i.ref for i in unique}
        for fact in summary.key_facts:
            fact.refs = [r for r in fact.refs if r in valid]
        return SummarizationOutput(summary=summary, documents=[ctx.documents[d].name for d in doc_ids
                                                               if d in ctx.documents],
                                   chunks_considered=len(unique))

    def summarize(self, output: SummarizationOutput) -> dict[str, Any]:
        return {"documents": output.documents, "chunks_considered": output.chunks_considered,
                "key_facts": len(output.summary.key_facts)}
