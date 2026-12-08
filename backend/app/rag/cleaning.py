"""Text normalisation applied to extracted pages before chunking."""

from __future__ import annotations

import re
import unicodedata

_ZERO_WIDTH = re.compile("[​‌‍⁠﻿­]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f]")
_HYPHEN_BREAK = re.compile(r"(\w)-\n(?=[a-z])")
_SPACES = re.compile(r"[ \t ]+")
_MANY_NEWLINES = re.compile(r"\n{3,}")
_PARENTHETICAL = re.compile(r"\s*\([^()]*\)")
_HEADING_NUMBERED = re.compile(r"^(?:#{1,6}\s+|(?:\d+(?:\.\d+)*\.?|[IVX]+\.|[A-Z]\.)\s+)\S")


def clean_text(text: str) -> str:
    """Normalise unicode, strip invisible/control characters, repair hyphenated line breaks
    and collapse whitespace while preserving paragraph structure."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n\n")
    text = _ZERO_WIDTH.sub("", text)
    text = _CONTROL.sub(" ", text)
    text = _HYPHEN_BREAK.sub(r"\1", text)
    text = "\n".join(_SPACES.sub(" ", line).strip() for line in text.split("\n"))
    text = _MANY_NEWLINES.sub("\n\n", text)
    return text.strip()


def is_heading(line: str) -> bool:
    """Heuristic: is this line a section heading (not body text)?"""
    stripped = line.strip()
    if not stripped or len(stripped) > 100:
        return False
    if stripped.startswith("#"):
        return True
    if stripped[-1] in ".,;:!?":
        return False  # sentence punctuation: body text (also numbered list items like "3. Do X.")
    tokens = stripped.split()
    if len(tokens) > 12:
        return False
    if _HEADING_NUMBERED.match(stripped):
        return True
    # A parenthetical remark does not make a title body text: "Vendor Memo (draft for review)".
    core = _PARENTHETICAL.sub("", stripped).strip()
    tokens = core.split()
    if not tokens:
        return False
    alpha = [t for t in tokens if t[0].isalpha()]
    if not alpha:
        return False
    if stripped.isupper() and len(stripped) > 3:
        return True
    small = {"a", "an", "the", "and", "or", "of", "in", "on", "for", "to", "with", "vs", "by", "at"}
    capitalised = sum(1 for t in alpha if t[0].isupper() or t.lower() in small)
    return capitalised == len(alpha) and len(alpha) >= 1 and tokens[0][0].isupper()


def heading_text(line: str) -> str:
    return line.strip().lstrip("#").strip()
