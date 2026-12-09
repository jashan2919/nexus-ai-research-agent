"""Evidence pool and citation post-processing.

Citations are *derived*, never generated: the model may only reference numbers of
evidence items we gave it, and every number is mapped back to a real chunk (document,
page range, character offsets). Unknown numbers are stripped and reported.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.agents.schemas import KeyPoint
from app.rag import injection
from app.rag.cleaning import is_heading
from app.rag.retriever import RetrievedChunk
from app.rag.text import content_terms, estimate_tokens, sentences

_MARKER_RE = re.compile(r"\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\]")
# A source's own footnote markers ("... in 2024 [2].", "[3-5]"). In an answer or a prompt they would
# read as references to *our* evidence numbers, so they are removed wherever source text is quoted.
_SOURCE_MARKER_RE = re.compile(r"[ \t]*\[\d{1,3}(?:\s*[,;–-]\s*\d{1,3})*\]")


# Score given to passages sampled for a summary overview rather than retrieved for a query: lowest
# priority, so they only fill budget left over after retrieved evidence.
OVERVIEW_SCORE = 0.0


def relevance(chunks: Sequence[RetrievedChunk]) -> dict[str, float]:
    """Each chunk's score on one 0-1 scale, so evidence from different searches can be ranked together.

    Both rerankers already score 0-1. Without reranking the raw scores differ by orders of magnitude
    between modes (hybrid RRF around 0.03, semantic cosine around 0.3, keyword BM25 above 1), so each
    result set is scaled by its own best score.
    """
    if all(c.rerank_score is not None for c in chunks):
        return {c.chunk_id: float(c.rerank_score or 0.0) for c in chunks}
    top = max((c.fused_score for c in chunks), default=0.0)
    return {c.chunk_id: max(0.0, c.fused_score / top) if top > 0 else 0.0 for c in chunks}


def strip_source_markers(text: str) -> str:
    """Remove the source document's own bracketed footnote numbers from quoted text."""
    return _SOURCE_MARKER_RE.sub("", text)


@dataclass
class EvidenceItem:
    ref: int
    chunk: RetrievedChunk
    text: str  # what the model sees (possibly compressed); verbatim sentences of chunk.text
    score: float
    subtasks: set[str] = field(default_factory=set)
    queries: set[str] = field(default_factory=set)

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text)


class EvidencePool:
    """Deduplicated evidence gathered across all agent tool calls, with stable reference numbers."""

    def __init__(self) -> None:
        self._items: dict[str, EvidenceItem] = {}

    def __len__(self) -> int:
        return len(self._items)

    def add(self, chunk: RetrievedChunk, text: str, subtask_id: str | None, query: str,
            score: float | None = None) -> EvidenceItem:
        """Add or merge a chunk. Pass ``score`` from :func:`relevance` so scores from different
        searches share one scale; it defaults to the chunk's own score."""
        score = chunk.score if score is None else score
        item = self._items.get(chunk.chunk_id)
        if item is None:
            item = EvidenceItem(len(self._items) + 1, chunk, text, score)
            self._items[chunk.chunk_id] = item
        else:
            item.score = max(item.score, score)
            if len(text) > len(item.text):
                item.text = text
        if subtask_id:
            item.subtasks.add(subtask_id)
        item.queries.add(query)
        return item

    def items(self) -> list[EvidenceItem]:
        return list(self._items.values())

    def for_subtask(self, subtask_id: str) -> list[EvidenceItem]:
        return sorted((i for i in self._items.values() if subtask_id in i.subtasks), key=lambda i: -i.score)

    def for_documents(self, document_ids: list[str]) -> list[EvidenceItem]:
        return [i for i in self._items.values() if i.chunk.document_id in document_ids]

    def by_ref(self) -> dict[int, EvidenceItem]:
        return {i.ref: i for i in self._items.values()}

    def select(self, token_budget: int, subtask_ids: list[str] | None = None,
               document_ids: list[str] | None = None) -> list[EvidenceItem]:
        """Pick evidence for final synthesis: best item per subtask first (coverage), then by score.
        ``document_ids`` limits the choice to those documents (e.g. the ones a summary is about)."""
        chosen: dict[str, EvidenceItem] = {}
        used = 0
        ordered = sorted((i for i in self._items.values() if not document_ids or i.chunk.document_id in document_ids),
                         key=lambda i: -i.score)
        for sid in subtask_ids or []:
            for item in ordered:
                if sid in item.subtasks and item.chunk.chunk_id not in chosen:
                    if used + item.tokens <= token_budget or not chosen:
                        chosen[item.chunk.chunk_id] = item
                        used += item.tokens
                    break
        for item in ordered:
            if item.chunk.chunk_id in chosen:
                continue
            if used + item.tokens > token_budget:
                continue
            chosen[item.chunk.chunk_id] = item
            used += item.tokens
        return sorted(chosen.values(), key=lambda i: i.ref)


def render_evidence(items: list[EvidenceItem], policy: str) -> str:
    """Render evidence for a prompt. Content is neutralised; attributes are code-controlled."""
    blocks = []
    for item in items:
        c = item.chunk
        safe, modified = injection.neutralise(strip_source_markers(item.text), policy)
        attrs = (f'ref="{item.ref}" document="{_attr(c.document_name)}" document_id="{c.document_id}" '
                 f'pages="{c.page_start}-{c.page_end}"')
        if c.section:
            attrs += f' section="{_attr(c.section)}"'
        if c.injection_flag or modified:
            attrs += ' untrusted_instructions_detected="true"'
        blocks.append(f"<evidence {attrs}>\n{safe}\n</evidence>")
    return "\n\n".join(blocks) if blocks else "(no evidence was retrieved)"


def _attr(value: str) -> str:
    return re.sub(r'["<>\n]', "'", value)[:200]


# ---------------------------------------------------------------- citation handling
def marker_refs(text: str) -> list[int]:
    refs: list[int] = []
    for match in _MARKER_RE.finditer(text):
        refs.extend(int(n) for n in re.split(r"\s*[,;]\s*", match.group(1)))
    return refs


@dataclass
class CitationResult:
    answer_markdown: str
    key_points: list[KeyPoint]
    citations: list[dict[str, Any]]
    invalid_refs: list[int]
    mapping: dict[int, int]


def finalize_citations(answer_markdown: str, key_points: list[KeyPoint],
                       evidence: dict[int, EvidenceItem], extra_texts: list[str] | None = None) -> CitationResult:
    """Validate and renumber citation markers in order of first appearance.

    Returns the rewritten answer/key points and the list of citation records that
    resolve to real chunks. ``mapping`` maps original evidence refs to display numbers.
    """
    mapping: dict[int, int] = {}
    invalid: list[int] = []

    def register(ref: int) -> int | None:
        if ref not in evidence:
            if ref not in invalid:
                invalid.append(ref)
            return None
        if ref not in mapping:
            mapping[ref] = len(mapping) + 1
        return mapping[ref]

    def rewrite(text: str) -> str:
        def repl(match: re.Match[str]) -> str:
            nums = [int(n) for n in re.split(r"\s*[,;]\s*", match.group(1))]
            new = [register(n) for n in nums]
            kept = sorted({n for n in new if n is not None})
            return "".join(f"[{n}]" for n in kept)

        out = _MARKER_RE.sub(repl, text)
        return re.sub(r"[ \t]+([.,;:])", r"\1", out)

    new_answer = rewrite(answer_markdown)
    new_points = []
    for kp in key_points:
        statement = rewrite(kp.statement)
        refs = sorted({r for r in (register(n) for n in kp.refs) if r is not None})
        new_points.append(KeyPoint(statement=statement, refs=refs))
    for text in extra_texts or []:
        rewrite(text)

    citations = []
    for original, display in sorted(mapping.items(), key=lambda kv: kv[1]):
        item = evidence[original]
        c = item.chunk
        citations.append({
            "ref": display,
            "evidence_ref": original,
            "chunk_id": c.chunk_id,
            "document_id": c.document_id,
            "document_name": c.document_name,
            "page_start": c.page_start,
            "page_end": c.page_end,
            "char_start": c.char_start,
            "char_end": c.char_end,
            "chunk_index": c.chunk_index,
            "section": c.section,
            "quote": item.text[:1200],
            "score": round(item.score, 4),
            "injection_flag": c.injection_flag,
        })
    return CitationResult(new_answer, new_points, citations, invalid, mapping)


def remap_refs(text: str, mapping: dict[int, int]) -> str:
    """Rewrite markers in auxiliary text (e.g. comparison tables) with the final numbering."""
    def repl(match: re.Match[str]) -> str:
        nums = [mapping.get(int(n)) for n in re.split(r"\s*[,;]\s*", match.group(1))]
        kept = sorted({n for n in nums if n is not None})
        return "".join(f"[{n}]" for n in kept)

    return _MARKER_RE.sub(repl, text)


def best_sentence(text: str, query: str) -> str:
    """The sentence of ``text`` sharing most terms with ``query``. Pass text with its line breaks:
    an ellipsis (a compression gap) and a heading line are boundaries, and headings are never picked."""
    def drop_heading_line(sentence: str) -> str:
        first, sep, rest = sentence.partition("\n")
        return rest.strip() if sep and rest.strip() and is_heading(first) else sentence

    q = set(content_terms(query))
    sents = [drop_heading_line(s) for segment in text.split("…") for s in sentences(segment) if not is_heading(s)]
    best = max(sents or [text], key=lambda s: (len(q & set(content_terms(s))), -abs(len(s) - 160)))
    return strip_source_markers(best)
