"""SourceVerificationTool: check that each cited claim is supported by the chunk it cites.

Method (deterministic, always on):
  lexical_support  = share of the claim's content terms found in the cited chunk text
  semantic_support = cosine(embed(claim), embed(cited chunk)) with the configured embedder
  support          = 0.6 * lexical + 0.4 * max(semantic, 0)    (max over the cited chunks)
  verdict          = supported ≥ 0.55 > partially_supported ≥ 0.30 > unsupported

Factual-looking sentences without any citation are reported as ``uncited``. When an
LLM is configured and ``AGENT_VERIFY_WITH_LLM=true``, non-supported claims get a second
opinion from the model (LLM-as-judge) and its verdict is recorded with ``method="llm"``.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agents.evidence import marker_refs
from app.llm.base import LLMError
from app.rag.embeddings import cosine
from app.rag.text import content_terms, split_sentences
from app.tools.base import Tool, ToolContext

logger = logging.getLogger(__name__)

SUPPORTED, PARTIAL = 0.55, 0.30
# Support value a claim counts with in support_score once the model has judged it. The lexical and
# semantic numbers stay on the claim for transparency; the score follows the verdict that is shown.
_VERDICT_SUPPORT = {"supported": 1.0, "partially_supported": (SUPPORTED + PARTIAL) / 2, "unsupported": 0.0}
_MARKER_STRIP = re.compile(r"\[\d{1,3}(?:\s*[,;]\s*\d{1,3})*\]")
_LEADING_MARKERS = re.compile(r"^\s*(?:\[\d{1,3}(?:\s*[,;]\s*\d{1,3})*\]\s*)+")
_SKIP_LINE = re.compile(r"^\s*(>|#{1,6}\s|\*\*[^*]+\*\*\s*[—-]|\|)")


class VerificationInput(BaseModel):
    answer_markdown: str = Field(min_length=1, max_length=50_000)
    use_llm: bool = False


class ClaimCheck(BaseModel):
    index: int
    claim: str
    refs: list[int]
    lexical_support: float
    semantic_support: float
    support: float
    verdict: Literal["supported", "partially_supported", "unsupported", "uncited"]
    method: Literal["lexical-semantic", "llm"]
    explanation: str | None = None


class VerificationOutput(BaseModel):
    claims: list[ClaimCheck]
    support_score: float | None
    supported: int
    partially_supported: int
    unsupported: int
    uncited: int
    invalid_refs: list[int]
    # Whether the model reviewed doubtful claims: not_requested, not_needed (none were doubtful),
    # applied, or failed (the verdicts shown are the lexical-semantic ones).
    llm_review: Literal["not_requested", "not_needed", "applied", "failed"] = "not_requested"
    llm_reviewed: int = 0


def extract_claims(markdown: str) -> list[tuple[str, list[int]]]:
    claims: list[tuple[str, list[int]]] = []
    for line in markdown.splitlines():
        if not line.strip() or _SKIP_LINE.match(line):
            continue
        body = re.sub(r"^\s*([-*]|\d+\.)\s+", "", line)
        first_on_line = True
        for start, end in split_sentences(body):
            sentence = body[start:end]
            # "... accessed. [1] On 17 September ..." splits after the period, so the marker opens
            # the next sentence; it cites the sentence before it on the same line.
            lead = _LEADING_MARKERS.match(sentence)
            if lead and not first_on_line and claims:
                prev_text, prev_refs = claims[-1]
                claims[-1] = (f"{prev_text} {lead.group(0).strip()}", prev_refs + marker_refs(lead.group(0)))
                sentence = sentence[lead.end():]
            first_on_line = False
            if sentence.strip():
                claims.append((sentence, marker_refs(sentence)))
    # A marker placed after the final period belongs to the preceding sentence.
    merged: list[tuple[str, list[int]]] = []
    for text, refs in claims:
        if merged and _MARKER_STRIP.sub("", text).strip() == "" and refs:
            prev_text, prev_refs = merged[-1]
            merged[-1] = (prev_text + " " + text, prev_refs + refs)
        else:
            merged.append((text, refs))
    return merged


def _is_factual(text: str) -> bool:
    terms = content_terms(text)
    return bool(re.search(r"\d", text)) or len(terms) >= 8


class SourceVerificationTool(Tool[VerificationInput, VerificationOutput]):
    name = "source_verification"
    description = "Verify each cited claim against the cited source text; flag unsupported and uncited claims."
    input_model = VerificationInput
    output_model = VerificationOutput
    phase = "verification"

    def run(self, args: VerificationInput, ctx: ToolContext) -> VerificationOutput:
        by_ref = ctx.pool.by_ref()
        embedder = ctx.container.embedder
        checks: list[ClaimCheck] = []
        invalid: set[int] = set()
        claims = extract_claims(args.answer_markdown)
        to_embed: list[str] = []
        for text, _ in claims:
            to_embed.append(_MARKER_STRIP.sub("", text).strip())
        claim_vectors = embedder.embed_documents(to_embed) if to_embed else []
        chunk_vectors: dict[int, list[float]] = {}
        needed = sorted({r for _, refs in claims for r in refs if r in by_ref})
        if needed:
            vectors = embedder.embed_documents([by_ref[r].chunk.text for r in needed])
            chunk_vectors = dict(zip(needed, vectors, strict=True))

        for i, ((_text, refs), clean, vector) in enumerate(zip(claims, to_embed, claim_vectors, strict=True)):
            valid_refs = [r for r in refs if r in by_ref]
            invalid.update(r for r in refs if r not in by_ref)
            if not valid_refs:
                if _is_factual(clean):
                    checks.append(ClaimCheck(index=i, claim=clean, refs=[], lexical_support=0.0,
                                             semantic_support=0.0, support=0.0, verdict="uncited",
                                             method="lexical-semantic"))
                continue
            terms = set(content_terms(clean))
            best = (0.0, 0.0, 0.0)
            for ref in valid_refs:
                chunk_terms = set(content_terms(by_ref[ref].chunk.text))
                lexical = len(terms & chunk_terms) / len(terms) if terms else 0.0
                semantic = cosine(vector, chunk_vectors[ref])
                support = 0.6 * lexical + 0.4 * max(semantic, 0.0)
                if support > best[2]:
                    best = (lexical, semantic, support)
            verdict = "supported" if best[2] >= SUPPORTED else "partially_supported" if best[2] >= PARTIAL \
                else "unsupported"
            checks.append(ClaimCheck(index=i, claim=clean, refs=valid_refs, lexical_support=round(best[0], 3),
                                     semantic_support=round(best[1], 3), support=round(best[2], 3),
                                     verdict=verdict, method="lexical-semantic"))

        llm_review: Literal["not_requested", "not_needed", "applied", "failed"] = "not_requested"
        reviewed = 0
        if args.use_llm and ctx.engine.is_llm:
            doubtful = [c for c in checks if c.verdict in ("partially_supported", "unsupported")][:12]
            llm_review = "not_needed"
            if doubtful:
                try:
                    verdicts = ctx.engine.verify([(c.claim, [by_ref[r] for r in c.refs]) for c in doubtful])
                except LLMError as exc:
                    # Fail closed: keep the lexical-semantic verdicts and report that the review is missing,
                    # so the agent states it and lowers confidence instead of losing verification entirely.
                    logger.warning("llm_verification_failed", extra={"error_type": type(exc).__name__})
                    verdicts, llm_review = None, "failed"
                if verdicts is not None:
                    llm_review = "applied"
                    for v in verdicts:
                        if 0 <= v.claim_index < len(doubtful):
                            target = doubtful[v.claim_index]
                            target.verdict = v.verdict
                            target.method = "llm"
                            target.explanation = v.explanation[:500]
                            reviewed += 1

        cited = [c for c in checks if c.verdict != "uncited"]
        score = round(sum(_VERDICT_SUPPORT[c.verdict] if c.method == "llm" else c.support for c in cited)
                      / len(cited), 3) if cited else None
        return VerificationOutput(
            claims=checks, support_score=score,
            supported=sum(c.verdict == "supported" for c in checks),
            partially_supported=sum(c.verdict == "partially_supported" for c in checks),
            unsupported=sum(c.verdict == "unsupported" for c in checks),
            uncited=sum(c.verdict == "uncited" for c in checks),
            invalid_refs=sorted(invalid), llm_review=llm_review, llm_reviewed=reviewed,
        )

    def summarize(self, output: VerificationOutput) -> dict[str, Any]:
        return {"support_score": output.support_score, "supported": output.supported,
                "partially_supported": output.partially_supported, "unsupported": output.unsupported,
                "uncited": output.uncited, "invalid_refs": output.invalid_refs, "llm_review": output.llm_review,
                "flagged_claims": [{"claim": c.claim[:200], "verdict": c.verdict, "support": c.support}
                                   for c in output.claims if c.verdict != "supported"][:6]}
