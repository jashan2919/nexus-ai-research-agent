"""Query-focused context compression.

Retrieved chunks are reduced to the sentences that carry query-relevant information
(plus one sentence of following context) and the total is capped to a token budget.
Compression never rewrites text: kept sentences are verbatim, so quoted evidence and
citations stay exact. Elided spans are marked with " … ".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.rag.text import content_terms, estimate_tokens, name_terms, split_sentences

if TYPE_CHECKING:
    from app.rag.retriever import RetrievedChunk


@dataclass
class CompressedEvidence:
    chunk: RetrievedChunk
    text: str
    original_tokens: int
    compressed_tokens: int


@dataclass
class CompressionResult:
    evidence: list[CompressedEvidence]
    original_tokens: int
    compressed_tokens: int
    dropped_chunks: int

    @property
    def ratio(self) -> float:
        return round(self.compressed_tokens / self.original_tokens, 3) if self.original_tokens else 1.0


def compress_chunk(query_terms: set[str], text: str, max_tokens: int,
                   naming: frozenset[str] | set[str] = frozenset()) -> str:
    """Keep the sentences of ``text`` that share terms with the query (each with the sentence
    after it) within ``max_tokens``. Query terms in ``naming`` (words of the retrieved documents'
    file names) count a quarter, so a byline that repeats the document's name ranks below a
    sentence about what was asked."""
    spans = split_sentences(text)
    if len(spans) <= 2 and estimate_tokens(text) <= max_tokens:
        return text
    scored = []
    for i, (s, e) in enumerate(spans):
        overlap = sum(0.25 if t in naming else 1.0 for t in query_terms & set(content_terms(text[s:e])))
        scored.append((i, overlap))
    keep: set[int] = set()
    for i, overlap in sorted(scored, key=lambda x: (-x[1], x[0])):
        if overlap == 0:
            break
        candidate = keep | {i} | ({i + 1} if i + 1 < len(spans) else set())
        tokens = sum(estimate_tokens(text[spans[j][0]:spans[j][1]]) for j in candidate)
        if tokens > max_tokens and keep:
            break
        keep = candidate
    if not keep:
        keep = {0, 1} & set(range(len(spans)))
    # Adjacent sentences keep their original separator (so paragraph breaks and headings
    # survive); gaps where sentences were dropped are marked with an ellipsis.
    out: list[str] = []
    previous = -1
    for j in sorted(keep):
        if previous == -1:
            out.append("… " if j != 0 else "")
        elif j == previous + 1:
            out.append(text[spans[previous][1]:spans[j][0]] or " ")
        else:
            out.append(" … ")
        out.append(text[spans[j][0]:spans[j][1]])
        previous = j
    if previous != len(spans) - 1:
        out.append(" …")
    return "".join(out)


def compress(query: str, chunks: list[RetrievedChunk], token_budget: int, enabled: bool = True) -> CompressionResult:
    query_terms = set(content_terms(query))
    naming = set().union(*(name_terms(c.document_name) for c in chunks)) if chunks else set()
    evidence: list[CompressedEvidence] = []
    total_original = total_compressed = 0
    dropped = 0
    per_chunk = max(120, token_budget // max(1, len(chunks)))
    for chunk in chunks:
        original = estimate_tokens(chunk.text)
        text = compress_chunk(query_terms, chunk.text, per_chunk, naming) if enabled else chunk.text
        tokens = estimate_tokens(text)
        total_original += original
        if total_compressed + tokens > token_budget and evidence:
            dropped += 1
            continue
        total_compressed += tokens
        evidence.append(CompressedEvidence(chunk, text, original, tokens))
    return CompressionResult(evidence, total_original, total_compressed, dropped)
