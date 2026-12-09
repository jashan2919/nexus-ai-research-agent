"""DocumentComparisonTool: per-document, per-aspect evidence gathering followed by a grounded comparison."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.agents.evidence import relevance
from app.agents.schemas import ComparisonResult
from app.database.session import session_factory
from app.rag.compression import compress
from app.rag.retriever import RetrievalQuery
from app.rag.text import name_terms, stem, words
from app.tools.base import Tool, ToolContext, ToolError


class ComparisonInput(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    document_ids: list[str] = Field(min_length=2, max_length=5)
    aspects: list[str] = Field(default_factory=list, max_length=6)
    per_document_k: int = Field(default=3, ge=1, le=8)


class ComparisonOutput(BaseModel):
    result: ComparisonResult
    documents: list[dict[str, str]]
    evidence_per_document: dict[str, int]


class DocumentComparisonTool(Tool[ComparisonInput, ComparisonOutput]):
    name = "document_comparison"
    description = ("Compare 2-5 documents: retrieves evidence from each document for every aspect, then "
                   "identifies agreements, differences and contradictions with citations.")
    input_model = ComparisonInput
    output_model = ComparisonOutput
    phase = "comparison"

    def run(self, args: ComparisonInput, ctx: ToolContext) -> ComparisonOutput:
        doc_ids = [d for d in dict.fromkeys(args.document_ids) if d in ctx.documents]
        if len(doc_ids) < 2:
            raise ToolError("Comparison needs at least two accessible documents")
        aspects = args.aspects or ["main findings"]
        evidence_by_doc: dict[str, list[Any]] = {d: [] for d in doc_ids}
        budget = max(300, ctx.container.settings.context_token_budget // (len(doc_ids) * len(aspects)))
        # Each search below is already filtered to one document, so words that only name the
        # documents ("the Helios Ridge annual report and the audit") carry no information there;
        # left in, they pull bylines and title pages ahead of the passages about the aspect.
        naming = set().union(*(name_terms(ctx.documents[d].name) for d in doc_ids))
        focus = " ".join(w for w in words(args.question) if stem(w) not in naming)
        with session_factory()() as db:
            for doc_id in doc_ids:
                seen: set[str] = set()
                for aspect in aspects:
                    q = f"{aspect} {focus}"
                    result = ctx.container.retriever.search(db, RetrievalQuery(
                        query=q, owner_id=ctx.owner_id, mode="hybrid", top_k=args.per_document_k,
                        document_ids=[doc_id], collection_id=None, rerank=ctx.rerank))
                    scale = relevance(result.chunks)
                    for ev in compress(q, result.chunks, budget, enabled=ctx.compress).evidence:
                        item = ctx.pool.add(ev.chunk, ev.text, ctx.current_subtask, q, scale[ev.chunk.chunk_id])
                        if item.chunk.chunk_id not in seen:
                            seen.add(item.chunk.chunk_id)
                            evidence_by_doc[doc_id].append(item)
        docs = [ctx.documents[d] for d in doc_ids]
        comparison = ctx.engine.compare(args.question, aspects, docs, evidence_by_doc)
        valid_refs = {i.ref for items in evidence_by_doc.values() for i in items}
        for aspect in comparison.aspects:  # drop any reference the model invented
            for pos in aspect.positions:
                pos.refs = [r for r in pos.refs if r in valid_refs]
        for con in comparison.contradictions:
            con.refs = [r for r in con.refs if r in valid_refs]
        return ComparisonOutput(
            result=comparison,
            documents=[{"id": d.id, "name": d.name} for d in docs],
            evidence_per_document={ctx.documents[d].name: len(v) for d, v in evidence_by_doc.items()},
        )

    def summarize(self, output: ComparisonOutput) -> dict[str, Any]:
        return {"documents": [d["name"] for d in output.documents],
                "aspects": [{"aspect": a.aspect, "agreement": a.agreement} for a in output.result.aspects],
                "contradictions": len(output.result.contradictions),
                "evidence_per_document": output.evidence_per_document}
