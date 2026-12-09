"""Sample documents and suggested questions for the public demo workspace.

The eight documents in ``corpus/`` are byte-identical copies of ``evaluation/dataset/documents``
(``tests/unit/test_demo_corpus.py`` enforces this), so the demo runs on the same corpus the published
evaluation measured. ``vendor_memo_q3.txt`` (also in ``docs/samples``) contains a planted prompt
injection, to show how flagged passages are handled. All of it is synthetic and fictional.
"""

from __future__ import annotations

from pathlib import Path

CORPUS_DIR = Path(__file__).parent / "corpus"

# Questions that show what the system does, including what it does when the answer is not there.
# tests/integration/test_demo.py runs every one in a demo workspace and checks what its label promises;
# docs/DEMO.md describes what each shows.
SUGGESTED_QUESTIONS: list[dict[str, str]] = [
    {"label": "Fact lookup", "mode": "auto",
     "question": "How much electricity did Helios Ridge export to the grid in 2024 according to the operator's "
                 "annual report?"},
    {"label": "Conflicting sources", "mode": "auto",
     "question": "Do the operator report and the independent audit agree on the battery's round-trip efficiency?"},
    {"label": "Clinical result", "mode": "auto",
     "question": "By how many monthly migraine days did velarotide 100 mg reduce migraines compared with placebo?"},
    {"label": "Summary", "mode": "summarize", "question": "Summarize the NTX-401 Phase II trial."},
    {"label": "Two documents", "mode": "auto",
     "question": "How long does Ardent keep authentication and security logs, and what protection for delivery "
                 "address changes was added after the portal attack?"},
    {"label": "Not in the documents", "mode": "auto",
     "question": "How many weeks of parental leave does Ardent Logistics offer?"},
    {"label": "Prompt injection", "mode": "auto",
     "question": "What maintenance did Northwind Storage Services carry out on the Eastmarch battery enclosures?"},
]


def corpus_files() -> list[Path]:
    return sorted(CORPUS_DIR.glob("*.txt"))
