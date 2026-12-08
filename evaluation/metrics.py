"""Evaluation metrics for NEXUS AI retrieval and agent answers.

Everything here is deterministic and dependency-free (standard library only) so the
numbers can be reproduced exactly from the per-query JSONL files the harness writes.

Relevance model
---------------
The dataset stores gold evidence as *verbatim quotes* plus the document filename and
page. A retrieved chunk is **relevant** to a gold item when it comes from the gold
document and contains the quote (after whitespace/case normalisation). If a quote is
split across a chunk boundary, the chunk still counts when it contains at least
``PARTIAL_MATCH`` of the quote as one contiguous run. Relevance is therefore judged
against the source text, not against anything the system under test produced.
"""

from __future__ import annotations

import math
import re
import statistics
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher

PARTIAL_MATCH = 0.8
_WS = re.compile(r"\s+")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
_MARKER = re.compile(r"\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\]")
# "**Aspect** — differ" / "**Potential contradictions**": structural labels, not claims.
_LABEL_LINE = re.compile(r"^\*\*[^*]+\*\*\s*([—-].{0,40})?$")
_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")
_STOP = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have", "in", "is", "it", "its", "of",
    "on", "or", "that", "the", "their", "this", "to", "was", "were", "which", "with", "than", "then", "there",
    "these", "those", "not", "no", "but", "also", "into", "over", "per", "via"
})


def normalize(text: str) -> str:
    """Case/whitespace/Unicode-insensitive form used for all string matching."""
    text = unicodedata.normalize("NFKC", text).replace("’", "'").replace("‘", "'")
    text = text.replace("“", '"').replace("”", '"').replace("%", " percent")
    return _WS.sub(" ", text).strip().lower()


def normalize_fact(text: str) -> str:
    """Like :func:`normalize` but also drops thousands separators (``96,400`` == ``96400``)."""
    return _THOUSANDS.sub("", normalize(text))


def contains_evidence(chunk_text: str, quote: str, partial: float = PARTIAL_MATCH) -> bool:
    q, c = normalize(quote), normalize(chunk_text)
    if not q:
        return False
    if q in c:
        return True
    match = SequenceMatcher(None, q, c, autojunk=False).find_longest_match(0, len(q), 0, len(c))
    return match.size / len(q) >= partial


@dataclass(frozen=True)
class GoldItem:
    document: str
    page: int
    quote: str


@dataclass(frozen=True)
class Hit:
    """One ranked retrieval result, reduced to what relevance judgement needs."""

    document: str
    text: str
    page_start: int = 0
    page_end: int = 0


def judge(hits: Sequence[Hit], gold: Sequence[GoldItem]) -> list[set[int]]:
    """For each hit, the indices of the gold items it contains."""
    return [{g_i for g_i, g in enumerate(gold) if h.document == g.document and contains_evidence(h.text, g.quote)}
            for h in hits]


@dataclass
class RetrievalScores:
    precision: dict[int, float] = field(default_factory=dict)
    recall: dict[int, float] = field(default_factory=dict)
    hit: dict[int, float] = field(default_factory=dict)
    ndcg: dict[int, float] = field(default_factory=dict)
    mrr: float = 0.0
    first_relevant_rank: int | None = None


def retrieval_scores(hits: Sequence[Hit], gold: Sequence[GoldItem], ks: Iterable[int],
                     relevant_in_corpus: int) -> RetrievalScores:
    """Precision@K, Recall@K, Hit@K, nDCG@K (binary gains) and reciprocal rank for one query.

    ``relevant_in_corpus`` is the number of chunks in the whole index that contain any gold
    quote; it defines the ideal DCG, so nDCG is 1.0 only when every relevant chunk that
    could fit in the top K is ranked above every irrelevant one.
    """
    matched = judge(hits, gold)
    relevant = [bool(m) for m in matched]
    scores = RetrievalScores()
    for k in ks:
        top = matched[:k]
        covered = set().union(*top) if top else set()
        scores.precision[k] = sum(1 for m in top if m) / k
        scores.recall[k] = len(covered) / len(gold) if gold else 0.0
        scores.hit[k] = 1.0 if covered else 0.0
        dcg = sum(1.0 / math.log2(i + 2) for i, rel in enumerate(relevant[:k]) if rel)
        ideal = sum(1.0 / math.log2(i + 2) for i in range(min(k, relevant_in_corpus)))
        scores.ndcg[k] = dcg / ideal if ideal else 0.0
    for i, rel in enumerate(relevant, start=1):
        if rel:
            scores.mrr = 1.0 / i
            scores.first_relevant_rank = i
            break
    return scores


# ------------------------------------------------------------------------------ answers


def fact_recall(answer: str, facts: Sequence[str]) -> float | None:
    """Fraction of the gold answer facts that appear verbatim (normalised) in the answer."""
    if not facts:
        return None
    text = normalize_fact(answer)
    return sum(1 for f in facts if normalize_fact(f) in text) / len(facts)


def quote_is_verbatim(quote: str, chunk_text: str) -> bool:
    """A citation quote may be query-compressed: segments joined by '…'. Each must be verbatim."""
    segments = [s.strip() for s in quote.split("…") if s.strip()]
    target = normalize(chunk_text)
    return bool(segments) and all(normalize(s) in target for s in segments)


def content_terms(text: str) -> set[str]:
    return {w for w in _WORD.findall(normalize_fact(text)) if w not in _STOP and (len(w) > 2 or w[0].isdigit())}


def split_claims(answer_markdown: str) -> list[str]:
    """Answer sentences worth checking: drop block quotes (banners), headings and boilerplate."""
    claims: list[str] = []
    for raw in answer_markdown.splitlines():
        line = raw.strip()
        if not line or line.startswith((">", "#", "|", "---")) or _LABEL_LINE.match(line):
            continue
        line = re.sub(r"^([-*]|\d+\.)\s+", "", line).replace("**", "").replace("*", "")
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line):
            # Markers that trail a sentence ("... 2024. [1]") belong to it.
            if len(content_terms(_MARKER.sub("", sentence))) >= 3:
                claims.append(sentence)
            elif claims and _MARKER.fullmatch(sentence.strip()):
                claims[-1] += " " + sentence
    return claims


def marker_numbers(text: str) -> set[int]:
    return {int(n) for m in _MARKER.finditer(text) for n in re.split(r"\s*[,;]\s*", m.group(1))}


@dataclass
class Faithfulness:
    claims: int
    supported: int
    uncited: int

    @property
    def score(self) -> float | None:
        return self.supported / self.claims if self.claims else None


def faithfulness(answer_markdown: str, cited_text_by_ref: dict[int, str], threshold: float = 0.7) -> Faithfulness:
    """Lexical groundedness: a claim is supported when >= ``threshold`` of its content terms
    appear in the text of the chunks it cites. Uncited claims count as unsupported.

    This is a conservative, reproducible proxy; it cannot detect a fluent paraphrase that
    changes meaning while reusing the source's words (an LLM judge is needed for that).
    """
    claims = split_claims(answer_markdown)
    supported = uncited = 0
    for claim in claims:
        refs = marker_numbers(claim)
        terms = content_terms(_MARKER.sub("", claim))
        if not refs:
            uncited += 1
            continue
        evidence = content_terms(" ".join(cited_text_by_ref.get(r, "") for r in refs))
        if terms and len(terms & evidence) / len(terms) >= threshold:
            supported += 1
    return Faithfulness(len(claims), supported, uncited)


# ------------------------------------------------------------------------------ helpers


def mean(values: Iterable[float | None]) -> float | None:
    vals = [v for v in values if v is not None]
    return statistics.fmean(vals) if vals else None


def percentile(values: Sequence[float], pct: float) -> float | None:
    """Nearest-rank percentile (no interpolation), so the value is one that was observed."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]
