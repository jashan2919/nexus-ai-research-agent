"""The demo corpus must stay the corpus the published evaluation measured."""

from __future__ import annotations

from pathlib import Path

from app.demo import CORPUS_DIR, SUGGESTED_QUESTIONS, corpus_files

REPO = Path(__file__).resolve().parents[3]
EVAL_DOCUMENTS = REPO / "evaluation" / "dataset" / "documents"
INJECTION_SAMPLE = REPO / "docs" / "samples" / "vendor_memo_q3.txt"


def test_demo_corpus_is_the_evaluation_corpus_plus_the_injection_sample() -> None:
    expected = {p.name for p in EVAL_DOCUMENTS.glob("*.txt")} | {INJECTION_SAMPLE.name}
    assert {p.name for p in corpus_files()} == expected
    for source in [*EVAL_DOCUMENTS.glob("*.txt"), INJECTION_SAMPLE]:
        assert (CORPUS_DIR / source.name).read_bytes() == source.read_bytes(), source.name


def test_suggested_questions_are_complete() -> None:
    assert SUGGESTED_QUESTIONS
    for q in SUGGESTED_QUESTIONS:
        assert q["label"] and len(q["question"]) >= 10
        assert q["mode"] in {"auto", "answer", "research", "compare", "summarize"}
