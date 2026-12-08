"""Unit tests for the evaluation metrics (run: backend/.venv/Scripts/python -m pytest evaluation/tests)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from metrics import (
    GoldItem,
    Hit,
    contains_evidence,
    fact_recall,
    faithfulness,
    percentile,
    quote_is_verbatim,
    retrieval_scores,
    split_claims,
)

GOLD = [GoldItem("a.txt", 1, "The plant exported 96,400 MWh in 2024."),
        GoldItem("b.txt", 2, "The audit verified 94,700 MWh.")]


def test_contains_evidence_is_case_and_whitespace_insensitive() -> None:
    assert contains_evidence("Intro.  the PLANT exported 96,400 MWh\nin 2024. More.", GOLD[0].quote)
    assert not contains_evidence("The plant exported 12 MWh in 2024.", GOLD[0].quote)


def test_contains_evidence_accepts_mostly_contained_quote_across_boundary() -> None:
    assert contains_evidence("... The plant exported 96,400 MWh in 20", GOLD[0].quote)
    assert not contains_evidence("... The plant exported", GOLD[0].quote)


def test_retrieval_scores_precision_recall_mrr_ndcg() -> None:
    hits = [Hit("c.txt", "unrelated"), Hit("a.txt", "x The plant exported 96,400 MWh in 2024. y"),
            Hit("b.txt", "unrelated"), Hit("b.txt", "The audit verified 94,700 MWh.")]
    s = retrieval_scores(hits, GOLD, [1, 2, 4], relevant_in_corpus=2)
    assert s.precision == {1: 0.0, 2: 0.5, 4: 0.5}
    assert s.recall == {1: 0.0, 2: 0.5, 4: 1.0}
    assert s.hit == {1: 0.0, 2: 1.0, 4: 1.0}
    assert s.mrr == pytest.approx(0.5) and s.first_relevant_rank == 2
    # DCG@4 = 1/log2(3) + 1/log2(5); IDCG@4 = 1 + 1/log2(3)
    assert s.ndcg[4] == pytest.approx((0.6309298 + 0.4306766) / (1 + 0.6309298), rel=1e-5)


def test_relevance_requires_the_gold_document() -> None:
    hits = [Hit("other.txt", "The plant exported 96,400 MWh in 2024.")]
    assert retrieval_scores(hits, GOLD[:1], [1], 1).recall[1] == 0.0


def test_fact_recall_normalises_numbers_and_percent() -> None:
    assert fact_recall("Exports were 96400 MWh and efficiency 86.4%.", ["96,400 MWh", "86.4 percent"]) == 1.0
    assert fact_recall("Exports were 95,000 MWh.", ["96,400 MWh", "86.4 percent"]) == 0.0
    assert fact_recall("anything", []) is None


def test_quote_is_verbatim_handles_compressed_segments() -> None:
    chunk = "First sentence here. Second sentence here. Third sentence here."
    assert quote_is_verbatim("First sentence here. … Third sentence here. …", chunk)
    assert not quote_is_verbatim("First sentence here. … Invented sentence.", chunk)
    assert not quote_is_verbatim("", chunk)


def test_split_claims_skips_banners_headings_and_attaches_trailing_markers() -> None:
    md = "> **Demo mode** banner text that is long enough\n\n### Heading words here\n" \
         "- The plant exported 96,400 MWh in 2024. [1]\nShort. Another claim about the audit result here [2]."
    claims = split_claims(md)
    assert claims == ["The plant exported 96,400 MWh in 2024. [1]", "Another claim about the audit result here [2]."]


def test_faithfulness_counts_supported_unsupported_and_uncited() -> None:
    md = ("The plant exported 96,400 MWh in 2024 [1]. The audit found widespread fraud at the plant [1]. "
          "Exports rose strongly compared with earlier years.")
    f = faithfulness(md, {1: "In 2024 the plant exported 96,400 MWh of electricity."})
    assert (f.claims, f.supported, f.uncited) == (3, 1, 1)
    assert f.score == pytest.approx(1 / 3)


def test_percentile_nearest_rank() -> None:
    assert percentile([5, 1, 3, 2, 4], 50) == 3
    assert percentile([5, 1, 3, 2, 4], 95) == 5
    assert percentile([], 50) is None


def test_split_claims_skips_bold_label_lines() -> None:
    md = ("**Battery efficiency** — differ\n**Potential contradictions**\n"
          "- The audit reports 84.1 percent efficiency [1].")
    assert split_claims(md) == ["The audit reports 84.1 percent efficiency [1]."]
