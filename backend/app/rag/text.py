"""Shared, dependency-free text utilities: tokenisation, stemming, sentence splitting, token estimates.

These are used consistently by the chunker, the BM25 index, the hashing embedder,
the reranker, context compression and source verification so that all lexical
signals agree with each other.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# Scripts written without spaces between words: Hiragana/Katakana, CJK ideographs, Hangul syllables.
_CJK = "぀-ヿ㐀-䶿一-鿿가-힯豈-﫿"
_CJK_RUN_RE = re.compile(f"[{_CJK}]+")
# Letters and digits of any script ([^\W_] is \w without the underscore), with an optional "'s"/"'t" tail.
_WORD_RE = re.compile(f"[{_CJK}]+|[^\\W_{_CJK}]+(?:['’][^\\W_{_CJK}]+)?")
# One estimated token per CJK character; otherwise one per word piece or punctuation mark.
_TOKEN_ESTIMATE_RE = re.compile(f"[{_CJK}]|[^\\W{_CJK}]+|[^\\w\\s]")
# Capitals (and digits) that can open a sentence: Latin, Latin-1, Latin Extended-A, Greek, Cyrillic.
_UPPER = "A-Z0-9À-ÖØ-ÞĀ-ſΑ-ΩЀ-Я"
_CLOSERS = "\"')\\]”’»"
_OPENERS = "\"'(\\[“‘«"
_CJK_STOPS, _CJK_CLOSERS = "。！？", "」』”’）"
# Sentence boundary, one of:
#  * . ! ? (plus any closing quote or bracket, which stays with its sentence) then whitespace and a
#    capital, opening quote, digit or CJK character;
#  * a CJK full stop, exclamation or question mark, where no space follows (after any closing bracket);
#  * a blank line.
# Abbreviations and list markers are handled in split_sentences.
_SENT_BOUNDARY_RE = re.compile(
    f"(?:(?<=[.!?])|(?<=[.!?][{_CLOSERS}]))\\s+(?=[{_OPENERS}]?[{_UPPER}{_CJK}])"
    f"|(?:(?<=[{_CJK_STOPS}])|(?<=[{_CJK_STOPS}][{_CJK_CLOSERS}]))(?![{_CJK_CLOSERS}])"
    "|\\n\\s*\\n")
_ENUMERATOR_RE = re.compile(r"^\(?(?:\d{1,3}|[a-z]|[ivx]{1,4})[.)]$", re.I)
_ABBREVIATIONS = {"e.g", "i.e", "etc", "vs", "dr", "mr", "mrs", "ms", "prof", "inc", "ltd", "fig", "no", "approx"}

STOPWORDS = frozenset({
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and", "any", "are", "aren't", "as",
    "at", "be", "because", "been", "before", "being", "below", "between", "both", "but", "by", "can", "could",
    "did", "do", "does", "doing", "down", "during", "each", "few", "for", "from", "further", "had", "has", "have",
    "having", "he", "her", "here", "hers", "herself", "him", "himself", "his", "how", "i", "if", "in", "into",
    "is", "it", "its", "itself", "just", "let", "me", "more", "most", "my", "myself", "no", "nor", "not", "of",
    "off", "on", "once", "only", "or", "other", "our", "ours", "ourselves", "out", "over", "own", "same", "she",
    "should", "so", "some", "such", "than", "that", "the", "their", "theirs", "them", "themselves", "then",
    "there", "these", "they", "this", "those", "through", "to", "too", "under", "until", "up", "very", "was", "we",
    "were", "what", "when", "where", "which", "while", "who", "whom", "why", "will", "with", "would", "you",
    "your", "yours", "yourself", "yourselves", "also", "may", "might", "must", "shall", "within", "without", "per",
    "via", "according"
})


def estimate_tokens(text: str) -> int:
    """Approximate LLM token count (word pieces + punctuation, scaled for sub-word splitting).

    Deliberately provider-agnostic; used for chunk sizing and context budgets, where a
    +-15% estimate is sufficient. Provider-reported usage is recorded separately.
    """
    if not text:
        return 0
    return max(1, round(len(_TOKEN_ESTIMATE_RE.findall(text)) * 1.15))


@lru_cache(maxsize=50_000)
def stem(word: str) -> str:
    """Very light suffix-stripping stemmer (Porter-style step 1 only). Fast and deterministic."""
    if len(word) <= 3 or word.isdigit():
        return word
    for suffix, replacement in (
        ("ational", "ate"), ("ization", "ize"), ("fulness", "ful"), ("iveness", "ive"),
        ("ousness", "ous"), ("ments", "ment"), ("ingly", ""), ("edly", ""), ("ies", "y"),
        ("sses", "ss"), ("ing", ""), ("ed", ""), ("ly", ""), ("es", ""), ("s", ""),
    ):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            if suffix == "s" and word.endswith(("ss", "us", "is")):
                return word
            if suffix == "es" and not word.endswith(("ches", "shes", "sses", "xes", "zes")):
                return word[:-1]
            return word[: len(word) - len(suffix)] + replacement
    return word


def words(text: str) -> list[str]:
    """Lower-cased word tokens. A possessive "'s" is dropped so "plant's" matches "plant";
    other contractions ("don't", "aren't") are kept whole."""
    out: list[str] = []
    for w in _WORD_RE.findall(text):
        if _CJK_RUN_RE.fullmatch(w):
            # No spaces between words: index overlapping character pairs, the usual unit for search.
            out.extend([w] if len(w) == 1 else [w[i:i + 2] for i in range(len(w) - 1)])
            continue
        w = _fold(w)
        out.append(w[:-2] if w.endswith("'s") and len(w) > 3 else w)
    return out


def _fold(word: str) -> str:
    """Case-fold and drop accents, so "Zürich" matches "Zurich" and "Straße" matches "strasse"."""
    word = word.casefold().replace("\u2019", "'")
    if word.isascii():
        return word
    return "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c))


def content_terms(text: str) -> list[str]:
    """Lower-cased, stop-word-filtered, stemmed terms. The canonical lexical representation."""
    return [stem(w) for w in words(text) if w not in STOPWORDS and (len(w) > 1 or w.isdigit())]


_FILE_EXTENSION_RE = re.compile(r"\.[A-Za-z0-9]{1,5}$")
_NAME_NOISE = frozenset({"txt", "pdf", "docx", "doc", "md", "final", "draft", "copy", "v1", "v2", "v3"})


def name_terms(name: str) -> set[str]:
    """Content terms of a document's file name ("helios_ridge_annual_report_2024.txt" ->
    helios, ridge, annual, report, 2024), without the extension or draft/version noise.
    Used to recognise when a question refers to documents by name."""
    return {t for t in content_terms(_FILE_EXTENSION_RE.sub("", name)) if t not in _NAME_NOISE}


def split_sentences(text: str) -> list[tuple[int, int]]:
    """Return ``(start, end)`` character spans of sentences in ``text`` (end exclusive, trimmed)."""
    spans: list[tuple[int, int]] = []
    start = 0
    for match in _SENT_BOUNDARY_RE.finditer(text):
        end = match.start()
        candidate = text[start:end].rstrip()
        last_word = candidate.rsplit(None, 1)[-1].rstrip(".").lower() if candidate.split() else ""
        if last_word in _ABBREVIATIONS or (len(last_word) == 1 and last_word.isalpha()):
            continue  # likely an abbreviation or initial, keep accumulating
        if _ENUMERATOR_RE.match(text[start:end].strip()):
            continue  # a list marker such as "2." belongs to the item it introduces
        _append_span(text, start, end, spans)
        start = match.end()
    _append_span(text, start, len(text), spans)
    return spans


def _append_span(text: str, start: int, end: int, spans: list[tuple[int, int]]) -> None:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    if end > start:
        spans.append((start, end))


def sentences(text: str) -> list[str]:
    return [text[s:e] for s, e in split_sentences(text)]


def term_overlap(query_terms: set[str], text_terms: set[str]) -> float:
    """Fraction of query terms present in the text (0..1)."""
    if not query_terms:
        return 0.0
    return len(query_terms & text_terms) / len(query_terms)


def count_noun(n: int, singular: str, plural: str | None = None) -> str:
    """"1 claim", "3 claims": user-visible counts without the "claim(s)" shorthand."""
    return f"{n} {singular if n == 1 else (plural or singular + 's')}"


def truncate(text: str, limit: int) -> str:
    """Collapse whitespace and cut to ``limit`` characters with "…", dropping a word cut in half."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    if space > 0 and space >= limit - 25:  # back off to the last whole word unless that loses too much
        cut = cut[:space]
    return cut.rstrip(" ,;:") + "…"
