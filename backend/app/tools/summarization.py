"""SummarizationTool: executive summaries over whole documents (not just query hits).

Coverage sampling: for each document, chunks are sampled evenly across its length so
the summary reflects the entire document; when a focus is given, the best-matching
chunks for that focus are added. The reasoning engine then writes a cited summary.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents.schemas import SummaryResult
from app.database.session import session_factory
from app.models import Chunk, Document, DocumentStatus
from app.rag.compression import compress
from app.rag.retriever import RetrievalQuery, RetrievedChunk
from app.rag.text import estimate_tokens
from app.tools.base import Tool, ToolContext, ToolError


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
        items = []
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
                step = max(1, len(rows) // args.chunks_per_document)
                sampled = rows[::step][: args.chunks_per_document]
                used = 0
                for chunk, filename in sampled:
                    if used + chunk.token_count > per_doc_budget and used:
                        break
                    used += chunk.token_count
                    rc = RetrievedChunk(chunk_id=chunk.id, document_id=chunk.document_id, document_name=filename,
                                        collection_id=chunk.collection_id, chunk_index=chunk.chunk_index,
                                        text=chunk.text, page_start=chunk.page_start, page_end=chunk.page_end,
                                        char_start=chunk.char_start, char_end=chunk.char_end, section=chunk.section,
                                        injection_flag=chunk.injection_flag, fused_score=0.5)
                    items.append(ctx.pool.add(rc, rc.text, ctx.current_subtask, "document overview"))
            if args.focus:
                result = ctx.container.retriever.search(db, RetrievalQuery(
                    query=args.focus, owner_id=ctx.owner_id, mode="hybrid", top_k=4, document_ids=doc_ids,
                    rerank=ctx.rerank))
                for ev in compress(args.focus, result.chunks, budget // 3, enabled=ctx.compress).evidence:
                    items.append(ctx.pool.add(ev.chunk, ev.text, ctx.current_subtask, args.focus))
        if not items:
            raise ToolError("The selected documents have no indexed content")
        unique = list({i.chunk.chunk_id: i for i in items}.values())
        while sum(estimate_tokens(i.text) for i in unique) > budget and len(unique) > 2:
            unique.pop()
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
