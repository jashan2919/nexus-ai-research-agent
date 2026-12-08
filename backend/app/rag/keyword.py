"""BM25 keyword retrieval.

The index is built per search scope (owner + optional collection/document filter)
from chunk text stored in the relational database, and cached in-process keyed by a
corpus signature (chunk count + newest chunk timestamp), so it is rebuilt only when
the user's corpus changes.
"""

from __future__ import annotations

import math
import threading
from collections import Counter, OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.rag.text import content_terms


@dataclass
class BM25Index:
    chunk_ids: list[str]
    doc_lengths: list[int]
    postings: dict[str, list[tuple[int, int]]]
    avgdl: float
    k1: float = 1.5
    b: float = 0.75
    idf: dict[str, float] = field(default_factory=dict)

    @classmethod
    def build(cls, items: Iterable[tuple[str, str]], k1: float = 1.5, b: float = 0.75) -> BM25Index:
        chunk_ids: list[str] = []
        lengths: list[int] = []
        postings: dict[str, list[tuple[int, int]]] = {}
        for idx, (chunk_id, text) in enumerate(items):
            terms = content_terms(text)
            chunk_ids.append(chunk_id)
            lengths.append(len(terms))
            for term, tf in Counter(terms).items():
                postings.setdefault(term, []).append((idx, tf))
        n = len(chunk_ids)
        avgdl = (sum(lengths) / n) if n else 0.0
        # BM25+ style non-negative IDF.
        idf = {t: math.log(1 + (n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in postings.items()}
        return cls(chunk_ids, lengths, postings, avgdl, k1, b, idf)

    def __len__(self) -> int:
        return len(self.chunk_ids)

    def search(self, query: str, limit: int, allowed: set[str] | None = None) -> list[tuple[str, float]]:
        if not self.chunk_ids:
            return []
        scores: dict[int, float] = {}
        for term in set(content_terms(query)):
            plist = self.postings.get(term)
            if not plist:
                continue
            idf = self.idf[term]
            for idx, tf in plist:
                dl = self.doc_lengths[idx]
                denom = tf + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1.0))
                scores[idx] = scores.get(idx, 0.0) + idf * (tf * (self.k1 + 1)) / denom
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        out: list[tuple[str, float]] = []
        for idx, score in ranked:
            cid = self.chunk_ids[idx]
            if allowed is not None and cid not in allowed:
                continue
            out.append((cid, score))
            if len(out) >= limit:
                break
        return out


class KeywordIndexCache:
    """Thread-safe LRU cache of BM25 indexes keyed by (scope, corpus signature)."""

    def __init__(self, max_entries: int = 64) -> None:
        self._entries: OrderedDict[tuple, BM25Index] = OrderedDict()
        self._lock = threading.Lock()
        self._max = max_entries

    def get_or_build(self, key: tuple, loader) -> BM25Index:  # type: ignore[no-untyped-def]
        with self._lock:
            if key in self._entries:
                self._entries.move_to_end(key)
                return self._entries[key]
        index = BM25Index.build(loader())
        with self._lock:
            self._entries[key] = index
            self._entries.move_to_end(key)
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)
        return index

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
