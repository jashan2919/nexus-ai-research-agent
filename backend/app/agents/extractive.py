"""Extractive reasoning engine used in demo mode (no LLM credentials).

Everything here is deterministic and grounded: answers are assembled from verbatim
source sentences chosen by lexical relevance, and every sentence carries the citation
of the chunk it came from. Output is explicitly labelled as demo/extractive so it is
never mistaken for LLM synthesis.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass

from app.agents.evidence import EvidenceItem, strip_source_markers
from app.agents.reasoning import DocInfo, HistoryTurn, sanitize_plan
from app.agents.schemas import (
    ClaimVerdict,
    ComparisonAspect,
    ComparisonPosition,
    ComparisonResult,
    Contradiction,
    EvidenceAssessment,
    KeyPoint,
    PlannedSubtask,
    ReportDraft,
    ReportSection,
    ResearchPlan,
    SearchToolName,
    SummaryResult,
    SynthesizedAnswer,
)
from app.llm.base import LLMUsage
from app.rag.cleaning import is_heading
from app.rag.embeddings import Embedder, cosine
from app.rag.text import STOPWORDS, content_terms, count_noun, name_terms, sentences, stem, truncate, words

DEMO_BANNER = (
    "> **Demo mode — extractive answer.** No LLM provider is configured, so NEXUS assembled this answer "
    "from the most relevant source sentences, quoted verbatim with citations. Configure `LLM_PROVIDER` "
    "with an API key for synthesized answers."
)

_COMPARE_RE = re.compile(r"\b(compare|comparison|contrast|differ\w*|versus|vs\.?|similarit\w*|agree\w*|conflict\w*)\b",
                         re.I)
_SUMMARY_RE = re.compile(r"\b(summari[sz]e|summary|overview|key (points|takeaways)|main (points|themes)|tl;?dr)\b",
                         re.I)
_CLAUSE_SPLIT_RE = re.compile(
    r"\?\s*|;\s*|,?\s+and\s+(?=(?:what|how|why|when|where|which|who|whether|does|do|is|are|can|list)\b)", re.I)
_PRONOUN_RE = re.compile(r"\b(it|its|they|their|them|this|that|these|those|he|she|his|her)\b", re.I)
_INTERROGATIVE_RE = re.compile(
    r"^(?:what|who|whom|whose|when|where|which|why|how|whether|is|are|was|were|do|does|did|can|could|should"
    r"|would|will|has|have|had|may|might)\b", re.I)
logger = logging.getLogger(__name__)

_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_ACRONYM_RE = re.compile(r"\b[A-Z]{2,}[0-9]*\b|\"[^\"]+\"|\b\w*\d\w*\b")
_ASPECT_RE = re.compile(r"\b(?:in terms of|regarding|with respect to|on|about)\s+(.+)$", re.I)
# Phrases with which a sentence disputes a figure it quotes ("84.1 percent, lower than the 86.4 percent
# reported by the operator"). Temporal comparisons ("compared with last year") are deliberately excluded.
_DISPUTE_RE = re.compile(
    r"\b(?:lower|higher|less|greater|more|smaller|larger) than\b|\brather than\b|\binstead of\b|\bdiffer\w*\b"
    r"|\bdiscrepanc\w*|\boverstat\w*|\bunderstat\w*|\bcontrary to\b|\bincorrect\w*|\binaccura\w*", re.I)

# --- Answer support -------------------------------------------------------------------------
# The engine states an answer only when the evidence supports it; otherwise it says so and shows
# the closest passages as related context. Three checks, all cheap and explainable:
#   1. coverage: some retrieved passage covers the question's specific words, each weighted by how
#      rare it is among the retrieved passages (a plant's name recurs everywhere and proves little;
#      "warranty period" or "chief executive" is what the question is actually about);
#   2. a calendar year in the question must appear in the passage the answer is quoted from;
#   3. a question asking for a quantity or a date must be answered by a sentence that states one.
# Measured on the development set before choosing this design: neither absolute embedding
# similarity nor cross-encoder scores separated paraphrased answers from unanswerable near-misses,
# so the engine favours precision. See evaluation/README.md.
SUPPORT_THRESHOLD = 0.4
# Words that shape a question rather than say what it is about ("how *many*", "what *kind* of").
_QUESTION_FORM_TERMS = frozenset(content_terms(
    "many much long large big often quickly fast soon far old kind type sort exactly actually happen get "
    "make take give tell say describe explain mention someone anyone anything something"))
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_MEASURES = (r"efficiency|rate|ratio|percentage|percent|share|proportion|fraction|figure|number|amount|total|cost"
             r"|price|revenue|capacity|factor|availability|size|length|duration|period|budget|value|count|score")
_QUANTITY_RE = re.compile(
    rf"^\s*(?:how (?:many|much|long|large|big|high|low|far|often|quickly|fast|soon|old)\b"
    rf"|(?:what|which)(?:\s+[\w'-]+){{0,3}}?\s+(?:{_MEASURES})\b)", re.I)
_WHEN_RE = re.compile(r"^\s*(?:when\b|(?:on |in )?what (?:date|day|month|year|time)\b)", re.I)
_NUMBER_WORDS = frozenset(words(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion "
    "half dozen twice double triple"))
_DATE_WORDS = frozenset(words(
    "january february march april may june july august september october november december quarter week weekday "
    "weekend daily weekly monthly annually yearly morning afternoon evening night noon midnight summer winter "
    "spring autumn"))


def _expected_answer(question: str) -> str | None:
    """"figure" for how-many/how-much/what-rate questions, "date" for when-questions, else None."""
    if _WHEN_RE.match(question):
        return "date"
    if _QUANTITY_RE.match(question):
        return "figure"
    return None


def _states(sentence: str, expected: str | None) -> bool:
    """Does the sentence state the kind of value the question asks for?"""
    if expected is None:
        return True
    tokens = set(words(sentence))
    if any(ch.isdigit() for ch in sentence) or tokens & _NUMBER_WORDS:
        return True
    return expected == "date" and bool(tokens & _DATE_WORDS)


def _paragraphs(text: str) -> list[str]:
    return [" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip()] or [" ".join(text.split())]


def _or_list(items: list[str]) -> str:
    """'“a”', '“a” or “b”', '“a”, “b” or “c”'."""
    quoted = [f"“{i}”" for i in items]
    return quoted[0] if len(quoted) == 1 else f"{', '.join(quoted[:-1])} or {quoted[-1]}"


NOT_FOUND_LEAD = "**No direct answer in the documents.**"
_GENERIC_WORDS = frozenset(words(
    "away come comes came going goes gone still finally really thing things number numbers part one ones way "
    "need needs allowed people someone anyone something anything kind sort exactly actually"))
# Planner facets added for research and summary modes: labels, not the user's questions.
_FACET_LABELS = frozenset({"Key findings", "Risks and limitations", "Supporting figures", "Main themes"})


@dataclass
class _Support:
    """How well the evidence supports an answer to one (sub-)question."""

    score: float  # weighted coverage of the question's words by the best passage, 0..1
    ok: bool
    note: str  # why the evidence does not answer the question; empty when ok


class _Focus:
    """The words a question is about, weighted by rarity among the retrieved passages."""

    def __init__(self, question: str, evidence: list[EvidenceItem], naming: set[str]) -> None:
        self.words = question
        terms = list(dict.fromkeys(content_terms(question)))
        terms = [t for t in terms if t not in _QUESTION_FORM_TERMS] or terms
        pool: dict[str, list[set[str]]] = {}
        for item in evidence:
            if item.chunk.chunk_id not in pool:
                pool[item.chunk.chunk_id] = [set(content_terms(p)) for p in _paragraphs(item.chunk.text)]
        paragraphs = [p for ps in pool.values() for p in ps]
        n = len(paragraphs)
        # Document-naming words count a quarter: in a question they mostly say which documents are meant.
        self.weights = {t: math.log(1 + n / (1 + sum(t in p for p in paragraphs))) * (0.25 if t in naming else 1.0)
                        for t in terms}
        self.total = sum(self.weights.values()) or 1.0
        self.years = set(_YEAR_RE.findall(question))

    def coverage(self, terms: set[str]) -> float:
        return sum(w for t, w in self.weights.items() if t in terms) / self.total

    def missing(self, covered: set[str]) -> list[str]:
        """The question's own words (not stems) for the heaviest terms no passage contains. Only for
        the user-facing note: short or generic words ("go", "away", "number") would read as noise."""
        absent = {t for t in self.weights if t not in covered and self.weights[t] >= 0.5 * max(self.weights.values())}
        out: list[str] = []
        for w in words(self.words):
            if stem(w) in absent and w not in out and len(w) > 3 and w not in _GENERIC_WORDS:
                out.append(w)
        return out[:4]


def _topic_words(text: str, limit: int = 6) -> str:
    seen: list[str] = []
    for w in words(text):
        if w not in STOPWORDS and len(w) > 2 and w not in seen and w not in {"compare", "summarize", "documents",
                                                                            "document", "difference", "differences"}:
            seen.append(w)
    return " ".join(seen[:limit])


# Retrieval facets the planner adds on its own (research/summary sub-questions, default comparison
# aspects). They broaden the search; an answer is not expected to contain these words, so coverage
# ignores them unless the user wrote them.
_FACET_TERMS = frozenset(content_terms(
    "overview main points themes key findings results risks limitations challenges figures data statistics "
    "conclusions recommendations"))


def _figures(sentence: str) -> dict[str, float]:
    """Numbers stated in a sentence, keyed by their text, ignoring calendar years."""
    return {n: float(n.replace(",", "")) for n in _NUMBER_RE.findall(sentence)
            if not (len(n) == 4 and n.startswith(("19", "20")))}


def _naming_terms(items: list[EvidenceItem]) -> set[str]:
    """Terms of the file names of the documents behind ``items``. In a query they identify which
    documents are meant; they say nothing about what a sentence should be about."""
    return set().union(*(name_terms(i.chunk.document_name) for i in items)) if items else set()


def _is_title_section(chunk) -> bool:
    """A heading that names the document itself (its title line, or one restating the file name)
    makes a useless follow-up: "What does incident_review.txt say about Incident Review?"."""
    section = chunk.section or ""
    if chunk.chunk_index == 0 and chunk.text.lstrip().startswith(section):
        return True
    named = name_terms(chunk.document_name)
    return bool(named) and len(named & set(content_terms(section))) >= 0.75 * len(named)


def _follow_ups(evidence: list[EvidenceItem], cited_refs: set[int], limit: int = 3) -> list[str]:
    """Suggest reading further in the documents the answer drew on: retrieved sections it did not
    quote come first, then quoted ones, then sections of other retrieved documents."""
    cited_docs = {e.chunk.document_id for e in evidence if e.ref in cited_refs}
    quoted = {(e.chunk.document_id, e.chunk.section) for e in evidence if e.ref in cited_refs}
    candidates = [e for e in evidence[:8] if e.chunk.section and not _is_title_section(e.chunk)]
    candidates.sort(key=lambda e: (e.chunk.document_id not in cited_docs,
                                   (e.chunk.document_id, e.chunk.section) in quoted))
    out: list[str] = []
    for e in candidates:
        q = f"What does {e.chunk.document_name} say about {e.chunk.section}?"
        if q not in out:
            out.append(q)
        if len(out) == limit:
            break
    return out


def _disputes(sentence: str, numbers: dict[str, float], common: set[str]) -> bool:
    """True when a sentence repeats a shared figure but asserts a different one with a dispute phrase."""
    return bool(_DISPUTE_RE.search(sentence)) and any(n not in common for n in numbers)


def _choose_tool(query: str) -> SearchToolName:
    return "keyword_search" if _ACRONYM_RE.search(query) and len(content_terms(query)) <= 4 else "document_search"


_LIST_MARKER_RE = re.compile(r"^\(?(?:\d{1,3}|[a-z])[.)]\s+", re.I)


def _clean_sentence(text: str) -> str:
    """Collapse whitespace, drop a leading list marker ("3. ") so numbers compare cleanly, and drop the
    source's own footnote markers ("[2]"), which would otherwise be read as citations of our evidence."""
    return _LIST_MARKER_RE.sub("", " ".join(strip_source_markers(text.replace("…", " ")).split()).strip())


def _drop_heading_lines(segment: str) -> str:
    """Remove heading lines that sit directly above body text ("Section 2: Storage\\nThe facility ..."),
    which sentence splitting would otherwise glue onto the next sentence. PDF text often has no
    blank line after a heading. A line counts as a heading only after a line that ended a sentence,
    so a wrapped line in the middle of a sentence is never dropped."""
    out: list[str] = []
    after_sentence_end = True
    for line in segment.split("\n"):
        stripped = line.strip()
        if stripped and after_sentence_end and is_heading(stripped):
            continue
        out.append(line)
        if stripped:
            after_sentence_end = stripped[-1] in ".!?:"
    return "\n".join(out)


def _evidence_sentences(text: str) -> list[str]:
    """Sentences of a (possibly compressed) evidence text. Compression marks dropped spans with
    an ellipsis, which is a hard boundary: text on either side was not contiguous in the source.
    Heading lines are not statements and are skipped."""
    out: list[str] = []
    for segment in text.split("…"):
        for sent in sentences(_drop_heading_lines(segment)):
            if not is_heading(sent):
                cleaned = _clean_sentence(sent)
                if cleaned:
                    out.append(cleaned)
    return out


# --- Front matter -----------------------------------------------------------------------------
# A byline ("Prepared by the Helios Ridge Energy Ltd. operations office."), a note on the document
# itself ("This report was written for the board.") or a letterhead line under the title ("Eastmarch
# Municipal Utilities, Procurement Committee Briefing.") repeats the names a question uses to say
# which document it means, so it matched questions it does not answer: asked for a chief executive
# the document never names, the engine quoted the byline. Such sentences are neither quoted nor
# counted as support, unless the question asks who wrote or issued the document.
_BYLINE_VERBS = r"(?:prepared|written|authored|compiled|produced|issued|published|submitted|commissioned)"
_BYLINE_RE = re.compile(
    rf"^(?:(?:[\w'’-]+\s+){{0,3}}(?:document|report|briefing|brief|memo|memorandum|paper|study|letter|notice)\s+"
    rf"(?:(?:was|is|has\s+been)\s+)?)?{_BYLINE_VERBS}\s+(?:by|for|on\s+behalf\s+of)\b", re.I)
_BYLINE_MAX_WORDS = 25  # a byline is short; a long sentence opening "Prepared for ..." is a statement
_AUTHORSHIP_RE = re.compile(
    rf"\b(?:authors?|authorship|by\s+whom|{_BYLINE_VERBS}\s+by|(?:who|which\s+[\w-]+(?:\s+[\w-]+)?)\s+"
    r"(?:prepared|wrote|authored|compiled|produced|issued|published|submitted|commissioned))\b", re.I)
_LEAD_PARAGRAPHS = 2  # body paragraphs after the title where a letterhead line may sit


def _is_byline(sentence: str) -> bool:
    return len(sentence.split()) <= _BYLINE_MAX_WORDS and bool(_BYLINE_RE.match(sentence))


def _is_label(sentence: str) -> bool:
    """A title-cased line ending in a full stop: a letterhead or subtitle, not a statement."""
    core = sentence.rstrip(".").strip()
    # is_heading also accepts numbered headings ("3 Results"); a sentence opening with a figure
    # ("412 patients were randomised.") is a statement, so the line must open with a capital letter.
    return sentence.endswith(".") and core[:1].isupper() and len(core.split()) >= 2 and is_heading(core)


def _front_matter(chunk) -> list[str]:  # type: ignore[no-untyped-def]
    """Sentences of a chunk that describe the document instead of stating anything: bylines
    anywhere, and letterhead lines in the first body paragraphs of the document's first chunk,
    before its first section heading. A title-cased sentence elsewhere ("Board members: Jane Doe,
    John Smith.") may well be an answer, so only that lead block is checked for those.
    Returned whitespace-collapsed, as _paragraphs writes them."""
    out: list[str] = []
    lead = _LEAD_PARAGRAPHS if chunk.chunk_index == 0 else 0
    body_seen = False
    for paragraph in re.split(r"\n\s*\n", chunk.text):
        lines = [line.strip() for line in paragraph.split("\n") if line.strip()]
        if not lines:
            continue
        if all(is_heading(line) for line in lines):
            if body_seen:
                lead = 0  # the first section heading after the title ends the lead block
            continue
        body_seen = True
        for sent in sentences(_drop_heading_lines(paragraph)):
            cleaned = _clean_sentence(sent)
            if _is_byline(cleaned) or (lead and _is_label(cleaned)):
                out.append(" ".join(sent.split()))
        lead = max(lead - 1, 0)
    return out


def _without(paragraphs: list[str], drop: list[str]) -> list[str]:
    """``paragraphs`` with the sentences in ``drop`` removed; paragraphs left empty are dropped."""
    out: list[str] = []
    for p in paragraphs:
        for sent in drop:
            p = p.replace(sent, " ")
        if p := " ".join(p.split()):
            out.append(p)
    return out


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


class ExtractiveReasoningEngine:
    name = "extractive-demo"
    is_llm = False

    def __init__(self, embedder: Embedder | None = None) -> None:
        self.usage = LLMUsage()
        # A semantic embedder (fastembed/OpenAI) lets sentence selection match paraphrased
        # questions; the lexical hashing embedder adds nothing over term overlap, so skip it.
        self._embedder = embedder if embedder is not None and embedder.is_semantic else None
        self._vectors: dict[str, list[float]] = {}
        self._paragraph_cache: dict[str, list[str]] = {}
        self._front_cache: dict[str, tuple[list[str], set[str]]] = {}
        self._body_cache: dict[str, list[str]] = {}
        # Set per question by synthesize(): bylines answer "who prepared the report?" (see _front_matter).
        self._quote_front_matter = False

    def _front(self, chunk) -> tuple[list[str], set[str]]:  # type: ignore[no-untyped-def]
        """The chunk's front-matter sentences, as written in its paragraphs and as quoted (cleaned)."""
        found = self._front_cache.get(chunk.chunk_id)
        if found is None:
            raw = _front_matter(chunk)
            found = self._front_cache[chunk.chunk_id] = (raw, {_clean_sentence(s) for s in raw})
        return found

    def _is_front_matter(self, sentence: str, item: EvidenceItem) -> bool:
        return not self._quote_front_matter and sentence in self._front(item.chunk)[1]

    def _paragraphs_of(self, item: EvidenceItem) -> list[str]:
        """The paragraphs of the item's chunk, without its front matter unless the question asks for it."""
        key = item.chunk.chunk_id
        paragraphs = self._paragraph_cache.get(key)
        if paragraphs is None:
            paragraphs = self._paragraph_cache[key] = _paragraphs(item.chunk.text)
        if self._quote_front_matter:
            return paragraphs
        body = self._body_cache.get(key)
        if body is None:
            raw = self._front(item.chunk)[0]
            body = self._body_cache[key] = _without(paragraphs, raw) if raw else paragraphs
        return body

    def _semantic_scores(self, query: str, texts: list[str]) -> list[float] | None:
        """Query-sentence cosine similarity, min-max scaled to 0..1 within this candidate set."""
        if self._embedder is None or not texts:
            return None
        try:
            missing = [t for t in dict.fromkeys(texts) if t not in self._vectors]
            if missing:
                self._vectors.update(zip(missing, self._embedder.embed_documents(missing), strict=True))
            q_vec = self._embedder.embed_query(query)
        except Exception as exc:  # noqa: BLE001 - selection degrades to lexical, never fails the run
            logger.warning("extractive_semantic_scoring_failed", extra={"error_type": type(exc).__name__})
            return None
        sims = [cosine(q_vec, self._vectors[t]) for t in texts]
        lo, hi = min(sims), max(sims)
        return [(s - lo) / (hi - lo) if hi > lo else 0.5 for s in sims]

    # ------------------------------------------------------------------ planning
    def plan(self, question: str, mode: str, documents: list[DocInfo], history: list[HistoryTurn],
             max_subtasks: int) -> ResearchPlan:
        q = question.strip()
        is_compare = mode == "compare" or (mode == "auto" and bool(_COMPARE_RE.search(q)) and len(documents) > 1)
        is_summary = mode == "summarize" or (mode == "auto" and bool(_SUMMARY_RE.search(q)))
        context = ""
        if history and _PRONOUN_RE.search(q) and len(content_terms(q)) <= 6:
            context = _topic_words(history[-1].question, 4)
        topic = _topic_words(q) or q

        subtasks: list[PlannedSubtask] = []

        def add(question_text: str, query: str, rationale: str) -> None:
            query = f"{query} {context}".strip()
            subtasks.append(PlannedSubtask(id=f"S{len(subtasks) + 1}", question=question_text, search_query=query,
                                           tool=_choose_tool(query), rationale=rationale, document_ids=[]))

        aspects: list[str] = []
        if is_compare:
            match = _ASPECT_RE.search(q.rstrip("?."))
            if match:
                aspects = [a.strip() for a in re.split(r",|\band\b", match.group(1)) if len(a.strip()) > 2][:4]
            aspects = aspects or ["key findings", "figures and data", "conclusions and recommendations"]
            for aspect in aspects[:max_subtasks]:
                add(f"What does each document say about {aspect}?", f"{aspect} {topic}",
                    f"Gather per-document evidence on '{aspect}' for comparison")
        else:
            clauses = [c.strip(" ,.") for c in _CLAUSE_SPLIT_RE.split(q) if c and len(content_terms(c)) >= 2]
            for clause in clauses[:max_subtasks] or [q]:
                # A clause keeps its own form ("Summarize the trial results"); only questions get a "?".
                text = f"{clause}?" if _INTERROGATIVE_RE.match(clause) and not clause.endswith("?") else clause
                add(text, _topic_words(clause, 8) or clause, "Retrieve evidence for this part of the question")
            if mode == "research":
                # Facets are labelled rather than phrased as questions built from keyword lists
                # ("What are the key findings about results ntx 401 phase...?").
                for label, suffix, why in (
                        ("Key findings", "key findings results", "Establish the main findings"),
                        ("Risks and limitations", "risks limitations challenges", "Identify risks and limitations"),
                        ("Supporting figures", "figures data statistics", "Collect supporting figures")):
                    if len(subtasks) >= max_subtasks:
                        break
                    add(label, f"{topic} {suffix}", why)
            if is_summary and len(subtasks) < max_subtasks:
                add("Main themes", f"{topic} overview main points", "Cover main themes")

        if is_compare:
            qtype = "comparison"
        elif is_summary:
            qtype = "summary"
        elif re.match(r"^(why|how)\b", q, re.I):
            qtype = "analytical"
        elif re.match(r"^(what|who|when|where|which|how many|how much|list)\b", q, re.I):
            qtype = "factual"
        else:
            qtype = "exploratory"
        plan = ResearchPlan(intent=f"Find evidence in the documents to answer: {truncate(q, 200)}",
                            question_type=qtype, subtasks=subtasks, needs_comparison=is_compare,
                            comparison_aspects=aspects, needs_summary=is_summary)
        return sanitize_plan(plan, q, {d.id for d in documents}, max_subtasks)

    # ---------------------------------------------------------------- assessment
    def assess(self, subtask: PlannedSubtask, evidence: list[EvidenceItem]) -> EvidenceAssessment:
        q_terms = set(content_terms(subtask.search_query))
        top = evidence[:4]
        found: set[str] = set()
        relevant: list[int] = []
        for item in top:
            terms = set(content_terms(item.text))
            if q_terms & terms:
                relevant.append(item.ref)
            found |= terms
        coverage = len(q_terms & found) / len(q_terms) if q_terms else 0.0
        missing = sorted(q_terms - found)
        sufficient = bool(relevant) and coverage >= 0.6
        follow_query = None
        follow_tool: SearchToolName | None = None
        if not sufficient:
            follow_query = " ".join(missing + sorted(q_terms & found))[:300] or subtask.search_query
            follow_tool = "keyword_search" if subtask.tool != "keyword_search" else "semantic_search"
        return EvidenceAssessment(
            sufficient=sufficient, relevant_refs=relevant,
            missing_information=[f"No evidence mentions: {', '.join(missing)}"] if missing else [],
            follow_up_query=follow_query, follow_up_tool=follow_tool,
            reasoning=f"Query-term coverage {coverage:.0%} across top {len(top)} results "
                      f"({len(relevant)} relevant).",
        )

    # ------------------------------------------------------------- sentence picking
    def _paragraph_of(self, sentence: str, item: EvidenceItem) -> str:
        """The paragraph of the source chunk a quoted sentence comes from (the sentence itself if not found)."""
        return next((p for p in self._paragraphs_of(item) if sentence in p), sentence)

    def _rank_sentences(self, query: str, items: list[EvidenceItem], *, prefer_figures: bool = False,
                        focus: _Focus | None = None,
                        expected: str | None = None) -> list[tuple[float, str, EvidenceItem]]:
        q_terms = set(content_terms(query))
        # Document-naming words ("Helios Ridge annual report") count a quarter of a content word,
        # so a byline that repeats the name cannot outrank the sentence that answers the question.
        naming = _naming_terms(items)
        weight = {t: 0.25 if t in naming else 1.0 for t in q_terms}
        total = sum(weight.values()) or 1.0
        max_score = max((i.score for i in items), default=1.0) or 1.0
        candidates = [(sent, item, terms) for item in items for sent in _evidence_sentences(item.text)
                      if len(terms := set(content_terms(sent))) >= 3 and not self._is_front_matter(sent, item)]
        # The embedding query drops naming words entirely: embedded, "annual report" makes a
        # title page or byline look like the closest match to any question about the report.
        embed_query = " ".join(w for w in words(query) if stem(w) not in naming) or query
        semantic = self._semantic_scores(embed_query, [c[0] for c in candidates])
        ranked: list[tuple[float, str, EvidenceItem]] = []
        for i, (sent, item, terms) in enumerate(candidates):
            context = 0.0
            if focus is None:
                lexical = sum(weight[t] for t in q_terms & terms) / total
            else:
                # Rare question words weigh more, and the paragraph around the sentence counts too:
                # "summer working hours were shifted" answers a question about heat and crews because
                # its paragraph is about heat exposure during maintenance.
                lexical = focus.coverage(terms)
                paragraph = self._paragraph_of(sent, item)
                context = focus.coverage(set(content_terms(paragraph)))
                if focus.years and not focus.years <= set(_YEAR_RE.findall(paragraph)):
                    context -= 0.25
            # A quoted sentence must share a word with the question, or sit in a passage that covers it.
            # Semantic similarity only orders candidates: it is min-max scaled within the set, so on its
            # own the least-bad unrelated sentence would look like a strong match (measured on the eval
            # set: admitting such sentences lowered answer-fact recall from 0.725 to 0.713 with bge).
            if lexical == 0 and context < SUPPORT_THRESHOLD:
                continue
            # Comparisons are about concrete values: a sentence stating a figure gets a small edge.
            prior = 0.3 * (item.score / max_score) + (0.15 if prefer_figures and _figures(sent) else 0.0)
            score = lexical + prior if semantic is None else 0.5 * lexical + 0.5 * semantic[i] + prior
            score += 0.25 * context
            if not _states(sent, expected):  # a how-many question is not answered by a sentence without a number
                score -= 0.25
            ranked.append((score, sent, item))
        ranked.sort(key=lambda r: -r[0])
        return ranked

    def _pick(self, query: str, items: list[EvidenceItem], n: int, used: list[set[str]], *,
              prefer_figures: bool = False, focus: _Focus | None = None,
              expected: str | None = None) -> list[tuple[str, int]]:
        picked: list[tuple[str, int]] = []
        ranked = self._rank_sentences(query, items, prefer_figures=prefer_figures, focus=focus, expected=expected)
        anchor: str | None = None
        while ranked and len(picked) < n:
            if anchor is not None:
                # An answer often continues in the passage that introduced it ("... heat exposure during
                # summer maintenance. In response, working hours were shifted ..."), so after the first
                # pick a sentence from the same paragraph gets an edge over one from elsewhere.
                ranked.sort(key=lambda r: -(r[0] + (0.3 if self._paragraph_of(r[1], r[2]) == anchor else 0.0)))
            _, sent, item = ranked.pop(0)
            terms = set(content_terms(sent))
            if any(_jaccard(terms, u) > 0.6 for u in used):
                continue
            used.append(terms)
            picked.append((sent, item.ref))
            if focus is not None and anchor is None:
                anchor = self._paragraph_of(sent, item)
        return picked

    def _support(self, focus: _Focus, items: list[EvidenceItem], picked: list[tuple[str, int]],
                 expected: str | None) -> _Support:
        """Does the evidence answer this (sub-)question? See SUPPORT_THRESHOLD for the checks."""
        by_ref = {i.ref: i for i in items}
        paragraphs: dict[str, set[str]] = {}
        for item in items:
            for p in self._paragraphs_of(item):
                paragraphs.setdefault(p, set(content_terms(p)))
        best = max((focus.coverage(t) for t in paragraphs.values()), default=0.0)
        if best < SUPPORT_THRESHOLD:
            missing = focus.missing(set().union(*paragraphs.values()) if paragraphs else set())
            note = (f"None of the retrieved passages mentions {_or_list(missing)}." if missing
                    else "None of the retrieved passages covers what the question asks.")
            return _Support(best, False, note)
        if focus.years:
            dated = [p for p in paragraphs if focus.years <= set(_YEAR_RE.findall(p))]
            quoted = [self._paragraph_of(s, by_ref[r]) for s, r in picked if r in by_ref]
            if not any(focus.coverage(paragraphs[p]) >= SUPPORT_THRESHOLD for p in dated) or \
                    not any(focus.years <= set(_YEAR_RE.findall(p)) for p in quoted):
                years = _or_list(sorted(focus.years))
                return _Support(best, False, f"The passages about this do not refer to {years}.")
        if expected and not any(_states(s, expected) for s, _ in picked):
            kind = "a figure" if expected == "figure" else "a date"
            return _Support(best, False, f"None of the retrieved passages states {kind} for it.")
        return _Support(best, True, "")

    def _on_topic_documents(self, question: str, evidence: list[EvidenceItem], naming: set[str]) -> set[str]:
        """Documents with at least one retrieved paragraph about the question's subject."""
        focus = _Focus(_topic_words(question, 12) or question, evidence, naming)
        out: set[str] = set()
        for item in evidence:
            if item.chunk.document_id in out:
                continue
            if any(focus.coverage(set(content_terms(p))) >= SUPPORT_THRESHOLD for p in self._paragraphs_of(item)):
                out.add(item.chunk.document_id)
        return out

    # ---------------------------------------------------------------- synthesis
    def synthesize(self, question: str, plan: ResearchPlan, evidence: list[EvidenceItem], *, mode: str,
                   comparison: ComparisonResult | None, summary: SummaryResult | None) -> SynthesizedAnswer:
        self._quote_front_matter = bool(_AUTHORSHIP_RE.search(question))
        used: list[set[str]] = []
        sections: list[tuple[PlannedSubtask, list[tuple[str, int]]]] = []
        coverages: list[float] = []
        limitations = ["Extractive demo mode: sentences are quoted verbatim, not synthesized; relationships "
                       "between facts are not reasoned about."]
        per_subtask = 3 if mode == "research" else 2
        naming = _naming_terms(evidence)
        by_ref = {e.ref: e for e in evidence}
        answered: set[str] = set()
        # Factual questions are gated on support (see SUPPORT_THRESHOLD); comparisons, summaries and
        # research facets are not lookups of one fact, so they keep coverage-based confidence only.
        gated = not plan.needs_comparison and not plan.needs_summary
        supports: dict[str, _Support] = {}
        # Facets ("Key findings", "Risks and limitations", ...) are generic searches: "risks" matches a
        # sentence about any document's risks. So a facet may only quote documents that one of the
        # question's own sub-questions was answered from, and that are about the question's subject.
        on_topic = self._on_topic_documents(question, evidence, naming)
        core_docs: set[str] = set()
        for st in plan.subtasks:
            items = [e for e in evidence if st.id in e.subtasks] or evidence
            is_facet = st.question in _FACET_LABELS
            # A comparison sub-question is a template ("What does each document say about X?") whose
            # words would match any sentence mentioning "document"; its search query is the substance.
            query = st.search_query if plan.needs_comparison else f"{st.question} {st.search_query}"
            if is_facet:
                # Supported sub-questions already vouch for their documents; summaries are not gated.
                allowed = core_docs if gated else core_docs & on_topic
                items = [e for e in items if e.chunk.document_id in allowed]
                picked = self._pick(query, items, per_subtask, used) if items else []
                sections.append((st, picked))
                continue  # a facet broadens the answer; it is not part of what the question asks
            if gated:
                focus = _Focus(query, evidence, naming)
                expected = _expected_answer(st.question)
                picked = self._pick(query, items, per_subtask, used, focus=focus, expected=expected)
                supports[st.id] = self._support(focus, items, picked, expected)
                if not supports[st.id].ok:
                    limitations.append(f"No direct answer found for: {st.question}")
            else:
                picked = self._pick(query, items, per_subtask, used, prefer_figures=plan.needs_comparison)
            sections.append((st, picked))
            if st.id not in supports or supports[st.id].ok:
                core_docs |= {by_ref[r].chunk.document_id for _, r in picked if r in by_ref}
            # In a comparison the planner appends the documents' names to every aspect only to route
            # retrieval, so coverage is measured on the aspect. In any other question those words are
            # the user's own constraint ("the *Helios Ridge* inverters") and must be covered: dropping
            # them let answers about another plant's warranty pass as medium confidence (eval u05).
            q_terms = set(content_terms(st.search_query))
            if plan.needs_comparison:
                q_terms = (q_terms - naming) or q_terms
            q_terms = (q_terms - (_FACET_TERMS - set(content_terms(question)))) or q_terms
            # A summary's subject is the document itself, and its sentences rarely repeat its name
            # ("velarotide 100 mg reduced..." never says "the NTX-401 Phase II trial"), so there the
            # passage a sentence was quoted from is the unit of evidence. Everywhere else it is the sentence.
            texts = [by_ref[r].chunk.text if plan.needs_summary and r in by_ref else s for s, r in picked]
            # Sentences quoted for an earlier sub-question are in the answer too.
            found = answered | set().union(*(set(content_terms(t)) for t in texts))
            answered = found
            cov = len(q_terms & found) / len(q_terms) if q_terms else 0.0
            coverages.append(cov)
            if cov < 0.5 and st.id not in supports:
                limitations.append(f"Limited evidence found for: {st.question}")

        def unsupported(st: PlannedSubtask) -> _Support | None:
            sup = supports.get(st.id)
            return sup if sup is not None and not sup.ok else None

        parts = [DEMO_BANNER, ""]
        all_points: list[KeyPoint] = []
        if summary is not None:
            parts += ["### Executive summary", summary.executive_summary, ""]
        if len(sections) == 1 and not comparison:
            st, picked = sections[0]
            missing = unsupported(st)
            if missing is not None:
                # Say plainly that no passage answers the question, and label the closest passages as context.
                # The notice is the system speaking, not a claim from the documents, so it is a call-out
                # (block quote) like the demo banner; claim checks skip block quotes.
                parts.append(f"> {NOT_FOUND_LEAD} {missing.note}" + (
                    " The closest passages are quoted below as related context; the demo engine could not confirm"
                    " that they answer it."
                    if picked else ""))
                if picked:
                    parts += [""] + [f"- {s} [{ref}]" for s, ref in picked]
            else:
                body = " ".join(f"{s} [{ref}]" for s, ref in picked)
                parts.append(body or "The documents in scope do not contain evidence that answers this question.")
        else:
            for st, picked in sections:
                # The executive summary already quotes some of these sentences; do not print them twice.
                shown = [(s, r) for s, r in picked if summary is None or s not in summary.executive_summary]
                missing = unsupported(st)
                if not shown and missing is None:
                    continue
                parts.append(f"### {st.question}")
                if missing is not None:
                    parts.append(f"> {NOT_FOUND_LEAD} {missing.note}" + (" Related context:" if shown else ""))
                    if shown:
                        parts.append("")
                parts += [f"- {s} [{ref}]" for s, ref in shown]
                parts.append("")
        for st, picked in sections:
            if picked and unsupported(st) is None:  # related context is not a finding
                all_points.append(KeyPoint(statement=f"{picked[0][0]} [{picked[0][1]}]", refs=[picked[0][1]]))
        # The comparison itself is returned as structured data (result.comparison) and rendered from
        # there by the UI and the report exporter, so it is not repeated in the answer text.
        if comparison is not None and comparison.contradictions:
            limitations.append("Contradictions were detected heuristically (numeric disagreement); "
                               "verify them against the cited passages.")

        # "High" needs corroboration: the quoted sentences come from at least two documents
        # (not merely two documents among everything retrieved).
        # Only passages that answer the question itself count: facets and related context do not.
        sources = {by_ref[r].chunk.document_id for st, picked in sections
                   if st.question not in _FACET_LABELS and unsupported(st) is None
                   for _, r in picked if r in by_ref}
        if not gated and not plan.needs_comparison:
            sources &= on_topic  # summaries have no per-sub-question support check
        avg_cov = sum(coverages) / len(coverages) if coverages else 0.0
        has_content = any(picked for _, picked in sections)
        if not has_content or any(not s.ok for s in supports.values()):
            confidence = "low"  # nothing found, or at least one part of the question is not answered
        elif supports:
            confidence = "high" if min(s.score for s in supports.values()) >= 0.75 and len(sources) >= 2 \
                else "medium"
        elif avg_cov >= 0.85 and len(sources) >= 2:
            confidence = "high"
        elif avg_cov >= 0.5:
            confidence = "medium"
        else:
            confidence = "low"
        follow = _follow_ups(evidence, {ref for _, picked in sections for _, ref in picked})
        return SynthesizedAnswer(answer_markdown="\n".join(parts).strip(), key_points=all_points[:6],
                                 confidence=confidence, limitations=limitations, follow_up_questions=follow)

    # ---------------------------------------------------------------- comparison
    def compare(self, question: str, aspects: list[str], documents: list[DocInfo],
                evidence_by_doc: dict[str, list[EvidenceItem]]) -> ComparisonResult:
        names = {d.id: d.name for d in documents}
        aspect_results: list[ComparisonAspect] = []
        for aspect in aspects or ["main findings"]:
            positions: list[ComparisonPosition] = []
            texts: list[set[str]] = []
            numbers: list[set[str]] = []
            for doc_id, items in evidence_by_doc.items():
                # What this document says about the aspect itself; the full question is only a fallback
                # because its generic words (names, "report", "audit") otherwise outweigh the aspect.
                picked = (self._pick(aspect, items, 1, [], prefer_figures=True)
                          or self._pick(f"{aspect} {question}", items, 1, [], prefer_figures=True))
                if picked:
                    sent, ref = picked[0]
                    positions.append(ComparisonPosition(document_id=doc_id, document_name=names.get(doc_id, doc_id),
                                                        position=truncate(sent, 300), refs=[ref]))
                    texts.append(set(content_terms(sent)))
                    numbers.append(set(_NUMBER_RE.findall(sent)))
                else:
                    positions.append(ComparisonPosition(document_id=doc_id, document_name=names.get(doc_id, doc_id),
                                                        position="No relevant evidence found.", refs=[]))
            if len(texts) < 2:
                agreement = "insufficient"
            elif all(n for n in numbers) and len({frozenset(n) for n in numbers}) > 1 and \
                    _jaccard(texts[0], texts[1]) > 0.15:
                agreement = "differ"
            elif min(_jaccard(texts[0], t) for t in texts[1:]) >= 0.35:
                agreement = "agree"
            else:
                agreement = "partial"
            aspect_results.append(ComparisonAspect(aspect=aspect, positions=positions, agreement=agreement))

        contradictions = self._numeric_contradictions(evidence_by_doc, names)
        summary = (f"Compared {count_noun(len(evidence_by_doc), 'document')} across "
                   f"{count_noun(len(aspect_results), 'aspect')}; "
                   f"{count_noun(len(contradictions), 'potential numeric contradiction')} detected.")
        return ComparisonResult(summary=summary, aspects=aspect_results, contradictions=contradictions)

    def _numeric_contradictions(self, evidence_by_doc: dict[str, list[EvidenceItem]],
                                names: dict[str, str]) -> list[Contradiction]:
        claims: list[tuple[str, str, set[str], dict[str, float], int]] = []
        for doc_id, items in evidence_by_doc.items():
            for item in items[:6]:
                for sent in _evidence_sentences(item.text):
                    nums = _figures(sent)
                    if nums:
                        terms = {t for t in content_terms(sent) if not t.isdigit()}
                        claims.append((doc_id, sent, terms, nums, item.ref))
        found: list[Contradiction] = []
        seen_pairs: set[tuple[int, int]] = set()
        for i, (doc_a, sent_a, terms_a, nums_a, ref_a) in enumerate(claims):
            for doc_b, sent_b, terms_b, nums_b, ref_b in claims[i + 1:]:
                if doc_a == doc_b or (ref_a, ref_b) in seen_pairs:
                    continue
                shared = terms_a & terms_b
                common = set(nums_a) & set(nums_b)
                if common:
                    # Sharing a figure usually means agreement, unless one sentence quotes the other's
                    # figure in order to dispute it with a different value of its own.
                    if len(shared) < 2 or not (_disputes(sent_a, nums_a, common) or _disputes(sent_b, nums_b, common)):
                        continue
                    own = [v for k, v in {**nums_a, **nums_b}.items() if k not in common]
                    va, vb = max(own), max(nums_a[k] for k in common)
                else:
                    if len(shared) < 3 or _jaccard(terms_a, terms_b) < 0.25:
                        continue
                    va, vb = max(nums_a.values()), max(nums_b.values())
                rel = abs(va - vb) / max(abs(va), abs(vb), 1e-9)
                seen_pairs.add((ref_a, ref_b))
                found.append(Contradiction(
                    description=(f"{names.get(doc_a, doc_a)} states \"{truncate(sent_a, 160)}\" whereas "
                                 f"{names.get(doc_b, doc_b)} states \"{truncate(sent_b, 160)}\""),
                    refs=[ref_a, ref_b], severity="major" if rel > 0.1 else "minor"))
                if len(found) >= 5:
                    return found
        return found

    # ------------------------------------------------------------- summarization
    def summarize(self, evidence: list[EvidenceItem], focus: str | None, length: str) -> SummaryResult:
        n = {"short": 3, "medium": 5, "long": 8}.get(length, 5)
        # A sentence repeated across documents is boilerplate (a disclaimer, a letterhead line):
        # it would score as the most "central" sentence while saying nothing about any document.
        seen_in: dict[str, set[str]] = {}
        for item in evidence:
            for sent in _evidence_sentences(item.text):
                seen_in.setdefault(sent.lower(), set()).add(item.chunk.document_id)
        doc_freq: Counter[str] = Counter()
        candidates: list[tuple[str, EvidenceItem, set[str]]] = []
        for item in evidence:
            front = self._front(item.chunk)[1]  # a byline or letterhead line says nothing about the content
            for sent in _evidence_sentences(item.text):
                if len(seen_in[sent.lower()]) > 1 or sent in front:
                    continue
                terms = set(content_terms(sent))
                if len(terms) >= 4:
                    candidates.append((sent, item, terms))
                    doc_freq.update(terms)
        focus_terms = set(content_terms(focus or ""))
        scored = []
        for sent, item, terms in candidates:
            centrality = sum(math.log1p(doc_freq[t]) for t in terms) / math.sqrt(len(terms))
            scored.append((centrality + 2.0 * len(terms & focus_terms), sent, item, terms))
        scored.sort(key=lambda s: -s[0])
        chosen: list[tuple[str, EvidenceItem]] = []
        used: list[set[str]] = []
        for _, sent, item, terms in scored:
            if any(_jaccard(terms, u) > 0.5 for u in used):
                continue
            used.append(terms)
            chosen.append((sent, item))
            if len(chosen) >= n:
                break
        chosen.sort(key=lambda c: (c[1].chunk.document_name, c[1].chunk.char_start))
        summary_text = " ".join(f"{s} [{i.ref}]" for s, i in chosen) or "No summarizable content was found."
        facts = [KeyPoint(statement=f"{s} [{i.ref}]", refs=[i.ref])
                 for _, s, i, _ in scored if _NUMBER_RE.search(s)][:6]
        return SummaryResult(executive_summary=summary_text, key_facts=facts)

    # ------------------------------------------------------------------- report
    def write_report(self, question: str, answer: SynthesizedAnswer, evidence: list[EvidenceItem],
                     comparison: ComparisonResult | None) -> ReportDraft:
        body = answer.answer_markdown.replace(DEMO_BANNER, "").strip()
        sections: list[ReportSection] = []
        current_heading, current_lines = "Findings", []
        for line in body.splitlines():
            if line.startswith("### "):
                if current_lines:
                    sections.append(ReportSection(heading=current_heading, content_markdown="\n".join(current_lines)))
                current_heading, current_lines = line[4:].strip(), []
            elif line.strip():
                current_lines.append(line)
        if current_lines:
            sections.append(ReportSection(heading=current_heading, content_markdown="\n".join(current_lines)))
        summary = " ".join(kp.statement for kp in answer.key_points[:3]) or "No findings were extracted."
        return ReportDraft(
            title=f"Research report: {truncate(question, 90)}",
            executive_summary=summary,
            sections=sections,
            key_findings=answer.key_points,
            contradictions=comparison.contradictions if comparison else [],
            limitations=answer.limitations,
        )

    def verify(self, claims: list[tuple[str, list[EvidenceItem]]]) -> list[ClaimVerdict] | None:
        return None  # lexical/semantic verification in SourceVerificationTool is used instead
