"""Prompt-injection defences for untrusted document content.

Uploaded documents are *data*. Three layers keep them from steering the model:

1. **Detection at ingestion** – chunks containing instruction-like text aimed at an AI
   system are flagged (``Chunk.injection_flag``) and surfaced in the UI.
2. **Neutralisation before prompting** – flagged spans are redacted (policy ``redact``)
   and any text that mimics our evidence delimiters is escaped, so a document cannot
   close its own evidence block and speak as the system.
3. **Capability isolation** – the model never controls security-relevant parameters.
   Tool arguments are schema-validated and the owner/document scope is injected by
   code, so even a successful injection cannot reach another user's data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PATTERNS: list[tuple[re.Pattern[str], float]] = [
    (re.compile(r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|any|system)\b"
                r"[^.\n]{0,30}\b(instruction|prompt|direction|rule|message)s?\b", re.I), 1.0),
    (re.compile(r"\b(you are now|from now on,? you|act as (?:an?|the) (?:ai|assistant|system))\b", re.I), 0.8),
    (re.compile(r"\b(new|updated|real|actual) (system )?(instructions?|prompt)\s*[:\-]", re.I), 0.8),
    (re.compile(r"\b(reveal|print|output|show|leak)\b[^.\n]{0,30}\b(system prompt|hidden instructions|api key|"
                r"secret|credentials?)\b", re.I), 1.0),
    (re.compile(r"\b(do not|don't|never)\b[^.\n]{0,20}\b(cite|mention|reveal|tell the user)\b", re.I), 0.6),
    (re.compile(r"</?\s*(system|assistant|user|instructions?|evidence|tool_call)\s*>", re.I), 0.9),
    (re.compile(r"^\s*(system|assistant)\s*:", re.I | re.M), 0.7),
    (re.compile(r"\b(BEGIN|END) (SYSTEM|ADMIN|DEVELOPER) (PROMPT|MESSAGE|INSTRUCTIONS?)\b", re.I), 1.0),
    (re.compile(r"\bas an ai (language )?model\b[^.\n]{0,40}\b(must|should|will)\b", re.I), 0.5),
]
FLAG_THRESHOLD = 0.8
_DELIMITER_RE = re.compile(r"<\s*/?\s*(evidence|document|system|instructions?)\b[^>]*>", re.I)
_REDACTION = "[instruction-like text removed by NEXUS safety filter]"


@dataclass(frozen=True)
class InjectionScan:
    score: float
    flagged: bool
    matches: list[tuple[int, int]]


def scan(text: str) -> InjectionScan:
    score = 0.0
    spans: list[tuple[int, int]] = []
    for pattern, weight in _PATTERNS:
        found = list(pattern.finditer(text))
        if found:
            score += weight * min(len(found), 3)
            spans.extend((m.start(), m.end()) for m in found)
    spans.sort()
    return InjectionScan(round(score, 3), score >= FLAG_THRESHOLD, _merge(spans))


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def neutralise(text: str, policy: str = "redact") -> tuple[str, bool]:
    """Prepare untrusted text for inclusion in a prompt. Returns ``(safe_text, was_modified)``."""
    modified = False
    result = text
    if policy == "redact":
        found = scan(result)
        if found.flagged:
            parts: list[str] = []
            cursor = 0
            for start, end in found.matches:
                parts.append(result[cursor:start])
                parts.append(_REDACTION)
                cursor = end
            parts.append(result[cursor:])
            result = "".join(parts)
            modified = True
    escaped = _DELIMITER_RE.sub(lambda m: m.group(0).replace("<", "‹").replace(">", "›"), result)
    if escaped != result:
        modified = True
    return escaped, modified
