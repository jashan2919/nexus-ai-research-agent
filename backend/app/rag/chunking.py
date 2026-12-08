"""Structure-aware chunking with exact source offsets.

Algorithm
---------
1. Pages are joined into one document string; page character ranges are recorded.
2. The text is split into *units*: headings, then sentences within paragraphs; any
   sentence longer than the chunk size is split into word windows.
3. Units are packed greedily up to ``chunk_size`` tokens. A new chunk is started
   early at a section heading (when the current chunk is already reasonably full)
   so that chunks tend to align with document structure.
4. Consecutive chunks overlap by up to ``chunk_overlap`` tokens of whole sentences.

Every chunk's ``text`` is ``document_text[char_start:char_end]`` – an exact slice –
and its page range is derived from the offsets, so citations are always verifiable.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

from app.rag.cleaning import heading_text, is_heading
from app.rag.parsing import PageText
from app.rag.text import estimate_tokens, split_sentences

PAGE_SEPARATOR = "\n\n"
_PARAGRAPH_SPLIT = re.compile(r"\n\s*\n")


@dataclass(frozen=True)
class ChunkSpan:
    index: int
    text: str
    char_start: int
    char_end: int
    page_start: int
    page_end: int
    token_count: int
    section: str | None


@dataclass(frozen=True)
class _Unit:
    start: int
    end: int
    tokens: int
    is_heading: bool
    section: str | None


@dataclass(frozen=True)
class DocumentText:
    text: str
    page_starts: list[int]  # char offset where each page begins
    page_numbers: list[int]

    def page_at(self, offset: int) -> int:
        idx = bisect.bisect_right(self.page_starts, offset) - 1
        return self.page_numbers[max(0, idx)]


def assemble_document(pages: list[PageText]) -> DocumentText:
    parts: list[str] = []
    starts: list[int] = []
    numbers: list[int] = []
    cursor = 0
    for page in pages:
        if not page.text.strip():
            continue
        if parts:
            parts.append(PAGE_SEPARATOR)
            cursor += len(PAGE_SEPARATOR)
        starts.append(cursor)
        numbers.append(page.page_number)
        parts.append(page.text)
        cursor += len(page.text)
    return DocumentText("".join(parts), starts or [0], numbers or [1])


def _iter_paragraphs(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    pos = 0
    for match in _PARAGRAPH_SPLIT.finditer(text):
        if match.start() > pos:
            spans.append((pos, match.start()))
        pos = match.end()
    if pos < len(text):
        spans.append((pos, len(text)))
    return spans


def _word_windows(text: str, start: int, end: int, max_tokens: int) -> list[tuple[int, int]]:
    """Split an over-long span into windows of roughly ``max_tokens`` tokens on word boundaries."""
    windows: list[tuple[int, int]] = []
    word_spans = [(m.start() + start, m.end() + start) for m in re.finditer(r"\S+", text[start:end])]
    i = 0
    while i < len(word_spans):
        j = i
        tokens = 0
        while j < len(word_spans):
            w_tokens = estimate_tokens(text[word_spans[j][0]:word_spans[j][1]])
            if tokens + w_tokens > max_tokens and j > i:
                break
            tokens += w_tokens
            j += 1
        windows.append((word_spans[i][0], word_spans[j - 1][1]))
        i = j
    return windows


def _sentence_units(text: str, body: list[tuple[int, int]], chunk_size: int, section: str | None) -> list[_Unit]:
    """Split a run of body lines into sentence units (over-long sentences become word windows)."""
    if not body:
        return []
    units: list[_Unit] = []
    b_start, b_end = body[0][0], body[-1][1]
    for s_start, s_end in split_sentences(text[b_start:b_end]):
        abs_start, abs_end = b_start + s_start, b_start + s_end
        tokens = estimate_tokens(text[abs_start:abs_end])
        if tokens > chunk_size:
            for w_start, w_end in _word_windows(text, abs_start, abs_end, chunk_size):
                units.append(_Unit(w_start, w_end, estimate_tokens(text[w_start:w_end]), False, section))
        else:
            units.append(_Unit(abs_start, abs_end, tokens, False, section))
    return units


def _build_units(text: str, chunk_size: int) -> list[_Unit]:
    units: list[_Unit] = []
    section: str | None = None
    for p_start, p_end in _iter_paragraphs(text):
        # Separate heading lines from body lines inside the paragraph.
        line_spans: list[tuple[int, int]] = []
        offset = p_start
        for line in text[p_start:p_end].split("\n"):
            line_spans.append((offset, offset + len(line)))
            offset += len(line) + 1
        body: list[tuple[int, int]] = []
        for l_start, l_end in line_spans:
            line = text[l_start:l_end]
            if not line.strip():
                continue
            if is_heading(line) and (len(line_spans) > 1 or len(line.split()) <= 8):
                units.extend(_sentence_units(text, body, chunk_size, section))
                body = []
                section = heading_text(line)[:300]
                units.append(_Unit(l_start, l_end, estimate_tokens(line), True, section))
            else:
                body.append((l_start, l_end))
        units.extend(_sentence_units(text, body, chunk_size, section))
    return units


def chunk_document(pages: list[PageText], chunk_size: int, chunk_overlap: int) -> tuple[DocumentText, list[ChunkSpan]]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if not 0 <= chunk_overlap < chunk_size:
        raise ValueError("chunk_overlap must be in [0, chunk_size)")

    doc = assemble_document(pages)
    units = _build_units(doc.text, chunk_size)
    chunks: list[ChunkSpan] = []
    if not units:
        return doc, chunks

    def emit(selected: list[_Unit]) -> None:
        start, end = selected[0].start, selected[-1].end
        body = doc.text[start:end]
        section = next((u.section for u in selected if u.is_heading), None) or selected[0].section
        chunks.append(
            ChunkSpan(
                index=len(chunks),
                text=body,
                char_start=start,
                char_end=end,
                page_start=doc.page_at(start),
                page_end=doc.page_at(end - 1),
                token_count=estimate_tokens(body),
                section=section,
            )
        )

    current: list[_Unit] = []
    current_tokens = 0
    fresh = 0  # units in ``current`` that were not carried over as overlap
    i = 0
    while i < len(units):
        unit = units[i]
        overflow = bool(current) and current_tokens + unit.tokens > chunk_size
        section_break = (
            unit.is_heading and bool(current) and any(not u.is_heading for u in current)
            and current_tokens >= chunk_size * 0.35
        )
        # Page-aware: prefer to start a new chunk on a new page so citations map to one page.
        page_break = (
            bool(current) and doc.page_at(unit.start) != doc.page_at(current[-1].end - 1)
            and current_tokens >= chunk_size * 0.35
        )
        clean_break = section_break or page_break
        if (overflow or clean_break) and fresh == 0:
            # Only overlap text is pending: drop it rather than emitting a duplicate chunk.
            current, current_tokens = [], 0
            continue
        if overflow or clean_break:
            emit(current)
            # Overlap: carry trailing whole sentences (never headings-only, never the whole chunk,
            # never across a section or page boundary).
            carried: list[_Unit] = []
            carried_tokens = 0
            if chunk_overlap and not clean_break:
                for prev in reversed(current[1:]):
                    if carried_tokens + prev.tokens > chunk_overlap:
                        break
                    carried.insert(0, prev)
                    carried_tokens += prev.tokens
            current, current_tokens, fresh = carried, carried_tokens, 0
            continue  # re-evaluate the same unit against the new chunk
        current.append(unit)
        current_tokens += unit.tokens
        fresh += 1
        i += 1
    if current and fresh and (any(not u.is_heading for u in current) or not chunks):
        emit(current)
    elif current and fresh and chunks:
        # Trailing heading with no body: attach it to the previous chunk's range.
        last = chunks[-1]
        end = current[-1].end
        text = doc.text[last.char_start:end]
        chunks[-1] = ChunkSpan(last.index, text, last.char_start, end, last.page_start, doc.page_at(end - 1),
                               estimate_tokens(text), last.section)
    return doc, chunks
