"""Summaries sample the whole document and keep the passages the user asked about."""

from __future__ import annotations

from app.agents.evidence import EvidenceItem
from app.rag.retriever import RetrievedChunk
from app.tools.summarization import even_sample, fit_budget


def _item(doc: str, index: int, words: int = 40) -> EvidenceItem:
    text = " ".join([f"{doc}{index}"] * words)
    chunk = RetrievedChunk(chunk_id=f"{doc}-{index}", document_id=doc, document_name=f"{doc}.txt",
                           collection_id=None, chunk_index=index, text=text, page_start=1, page_end=1,
                           char_start=0, char_end=len(text), fused_score=0.5)
    return EvidenceItem(ref=index, chunk=chunk, text=text, score=0.5)


def test_even_sample_reaches_the_end_of_the_document() -> None:
    assert even_sample(11, 6) == [0, 2, 4, 6, 8, 10]  # was chunks 0-5: the second half was never read
    assert even_sample(100, 4) == [0, 33, 66, 99]
    assert even_sample(4, 6) == [0, 1, 2, 3]
    assert even_sample(9, 1) == [0]


def test_fit_budget_trims_overview_before_focus_and_keeps_both_ends() -> None:
    overview = {d: [_item(d, i) for i in even_sample(11, 6)] for d in ("alpha", "beta")}
    focus = [_item("alpha", 7), _item("beta", 3)]
    per_item = 40 + 2  # rough token estimate per passage of 40 repeated words
    kept = fit_budget(overview, focus, budget=per_item * 7)
    ids = [i.chunk.chunk_id for i in kept]
    assert "alpha-7" in ids and "beta-3" in ids  # focus passages survive (they used to be dropped first)
    for doc in ("alpha", "beta"):
        indexes = [i.chunk.chunk_index for i in kept if i.chunk.document_id == doc and i not in focus]
        assert 0 in indexes  # every document keeps its beginning
    assert len(kept) >= 2
