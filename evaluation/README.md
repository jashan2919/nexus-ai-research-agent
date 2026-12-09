# NEXUS AI — Evaluation

This folder measures how well NEXUS retrieves evidence and how faithfully the agent answers from it.
Everything here is reproducible. The dataset is in [`dataset/`](dataset/), the harness is
[`run_eval.py`](run_eval.py), the metric definitions are in [`metrics.py`](metrics.py) (unit-tested in
[`tests/`](tests/)), and each run writes its raw per-query results to [`results/`](results/). **No number
in this repository was made up.** Every figure in the results tables is copied from a generated
report and can be recomputed from that run's JSONL files. A few figures in "What the evaluation
caught" come from intermediate development runs whose reports were not kept; they are marked as such.

- Latest reports:
  - development set: [`results/LATEST.md`](results/LATEST.md) (run `20261209-104131`);
  - held-out set: [`results/LATEST-qa_holdout.md`](results/LATEST-qa_holdout.md) (run `20261209-104838-qa_holdout`).
- Earlier runs, kept for comparison:
  - the baseline [`20261208-140958-baseline`](results/20261208-140958-baseline/report.md);
  - [`20261208-142802`](results/20261208-142802/report.md) after the first round of fixes;
  - [`20261208-162238`](results/20261208-162238/report.md) after the second;
  - [`20261208-170424`](results/20261208-170424/report.md), the last run before round 3. Its quality
    metrics are identical to `162238`'s; only latency and the confidence of eight factoid answers
    (high to medium, fix 13) differ.
  - [`20261208-184653-qa_holdout`](results/20261208-184653-qa_holdout/report.md), the held-out
    baseline, run before round 3.
  - [`20261209-052713`](results/20261209-052713/report.md), the last run before round 4. The
    "Results" section below comes from it. `070428` reproduces its quality metrics; see round 4.
  - [`20261209-070428`](results/20261209-070428/report.md) and
    [`20261209-053453-qa_holdout`](results/20261209-053453-qa_holdout/report.md), the last runs
    before round 5.

## Running it

```bash
# from the repository root, using the backend virtualenv
backend/.venv/Scripts/python evaluation/run_eval.py                     # Windows: all configs (a few minutes on CPU)
backend/.venv/bin/python     evaluation/run_eval.py                     # Linux / macOS
... run_eval.py --configs hash --skip-agent                               # fastest: no model downloads
... run_eval.py --questions qa_holdout.jsonl                              # the held-out set
... run_eval.py --configs bge --llm-provider anthropic                    # real LLM; needs ANTHROPIC_API_KEY
backend/.venv/Scripts/python -m pytest evaluation/tests -o addopts=""     # metric unit tests
```

The harness starts a private, throwaway NEXUS backend in-process for each configuration:

- FastAPI app, SQLite, an in-memory Qdrant and inline workers.
- It ignores any `.env` file.
- It drives the **public HTTP API** (`POST /documents`, `POST /search`, `POST /research/runs`), so it
  exercises the same code paths as the web app.

The first `bge*` run downloads the fastembed models, which are cached afterwards.

## Dataset

[`dataset/documents/`](dataset/documents/) holds 8 synthetic documents (18 pages, 2,823 words), written
for this evaluation:

- **Content:** a solar-farm operations report and an independent audit that **contradicts** it on
  several figures, an HR policy, a security post-mortem, a clinical-trial summary, a city cycling study,
  a battery procurement brief and a data-retention standard.
- **Overlap:** several share vocabulary (battery, efficiency, security, policy) to create realistic
  distractors.
- **Pages:** form-feed characters separate pages, which NEXUS's TXT parser treats as page breaks, so
  page-level citations can be checked.
- **Fictional:** every name and figure is fictional, and each document says so.

[`dataset/qa.jsonl`](dataset/qa.jsonl) holds 45 questions:

| Type | n | What it tests |
|---|---|---|
| `factoid` | 18 | Answer wording overlaps with the source; exact figures, names and dates |
| `paraphrase` | 17 | The question deliberately avoids the source's words (e.g. *"Which animals keep the grass under control?"* → "600 **sheep** managing **vegetation**") |
| `multi_doc` | 5 | Evidence must come from two documents (e.g. operator vs auditor figures) |
| `unanswerable` | 5 | The corpus does not contain the answer (e.g. *"What were the Phase III results?"*); the agent should not answer confidently |

[`dataset/qa_holdout.jsonl`](dataset/qa_holdout.jsonl) holds 32 more questions over the same
documents: 10 factoid, 10 paraphrase, 4 multi-document and 8 unanswerable. The unanswerable ones are
**near-misses**: they name real entities from the corpus and ask for something it does not say (*"Who
is the chief executive of Helios Ridge Energy Ltd.?"*). The set was committed before round 3 began
(commit `903cf25`), and the engine was tuned only on `qa.jsonl`. See Limitations for how blind it
really is.

Each answerable question has **gold evidence**: verbatim quotes with their document and page. It also
has **answer facts**: short strings, such as `"94,700 MWh"`, that a correct answer must contain. The
harness validates the dataset before every run:

- every quote must occur on the stated page;
- every answer fact must occur inside a gold quote;
- every gold quote must be found in at least one indexed chunk.

## Metrics

**Relevance** is judged against the source text, never against system output. A retrieved chunk is
relevant when it comes from the gold document and contains a gold quote. Matching ignores case and
whitespace. A quote split across a chunk boundary still counts if at least 80% of it appears as one
contiguous run.

| Metric | Definition |
|---|---|
| Precision@K | relevant chunks in the top K ÷ K. *Bounded:* most questions have only 1–2 relevant chunks in the whole index, so the report prints the best attainable value (the "ceiling") next to it. |
| Recall@K | gold evidence items covered by the top K ÷ gold items |
| Hit@K | 1 if any gold item is covered in the top K |
| nDCG@K | binary gains; the ideal DCG uses the number of relevant chunks that exist in the index |
| MRR | 1 ÷ rank of the first relevant chunk |
| Answer-fact recall | share of the answer facts present in the agent's answer, normalised for case, `%`/`percent` and thousands separators |
| Answer-fact recall, strict | the same, but a "No direct answer in the documents" reply scores 0. The plain metric credits a fact that appears in such a reply's related passages; this one does not. |
| Citation validity | the cited chunk exists, belongs to the cited document, has the cited page range, and the quoted text is **verbatim** in it (compressed quotes are checked segment by segment). This is the check that citations are not invented. |
| Citation precision | cited chunks that contain gold evidence ÷ all citations |
| Evidence recall | gold evidence items covered by at least one cited chunk |
| Page accuracy | for citations that contain gold evidence: the gold page lies within the cited page range |
| Faithfulness (lexical) | an answer sentence counts as supported when ≥ 70% of its content words appear in the chunks it cites. Sentences with no citation count as unsupported. This proxy is conservative and reproducible, but it cannot catch a fluent paraphrase that changes the meaning (an LLM judge would be needed for that; not run here). |
| System verifier score | the agent's own `source_verification` tool score (0.6 lexical + 0.4 embedding similarity per claim). It is reported separately because the system grades itself here. |
| Abstention | on unanswerable questions: the run ends with low confidence or no citations |
| Latency | retrieval: wall time around the in-process `POST /search` call. Agent: `latency_ms` recorded by the backend. |
| Tokens / LLM calls | from the run record. Zero in demo mode by construction. |

## Configurations

| Config | Embeddings | Reranker | Chunks |
|---|---|---|---|
| `hash` | hashing (lexical, zero-dependency default) | heuristic | 350 / 60 overlap |
| `bge` | fastembed `BAAI/bge-small-en-v1.5` | heuristic | 350 / 60 |
| `bge-ce` | `bge-small` | cross-encoder `Xenova/ms-marco-MiniLM-L-6-v2` | 350 / 60 |
| `bge-c150` | `bge-small` | heuristic | 150 / 30 (chunk-size ablation) |

Agent runs use `mode=auto` with the **extractive demo engine**, because no LLM API key was available
when these results were produced. They therefore measure planning, retrieval, citation and
verification, but not LLM synthesis. To measure the LLM path, run with `--llm-provider anthropic` or
`openai`.

## Results (run `20261209-052713`, CPU only, Windows, Python 3.11)

Round 5 changed 4 of these 135 runs: `bge-ce` answers q35 correctly again, and citation precision
rose slightly. The current figures are in [`results/LATEST.md`](results/LATEST.md); round 5 below
lists every difference.

### Retrieval, K = 5 (40 answerable questions)

| Config | Variant | R@5 | nDCG@5 | MRR | p50 latency |
|---|---|---|---|---|---|
| `hash` | keyword (BM25) | 0.925 | 0.800 | 0.770 | 15 ms |
| `hash` | semantic | 0.850 | 0.748 | 0.737 | 17 ms |
| `hash` | hybrid + rerank | 0.925 | 0.817 | 0.789 | 29 ms |
| `bge` | semantic | 0.925 | 0.801 | 0.791 | 46 ms |
| `bge` | hybrid (RRF) | 0.963 | 0.862 | 0.847 | 42 ms |
| `bge` | **hybrid + rerank** | **1.000** | 0.916 | 0.894 | 54 ms |
| `bge-ce` | hybrid + cross-encoder | 1.000 | **0.919** | **0.897** | 2,668 ms |
| `bge-c150` | hybrid + rerank | 0.950 | 0.860 | 0.847 | 51 ms |

What the numbers show:

- **Hybrid beats either retriever alone.** With bge embeddings, RRF fusion lifts R@5 from 0.925
  (semantic or BM25 alone) to 0.963. The reranker then lifts it to 1.000 and raises R@1 from 0.688 to
  0.762.
- **Semantic embeddings matter for paraphrases.** On paraphrase questions, semantic-only R@5 is 0.706
  with hashing vectors and 1.000 with bge-small.
- **The cross-encoder is not worth it here.** It adds +0.003 nDCG over the heuristic reranker at about
  50× the latency on CPU. That is why `heuristic` is the default and `cross-encoder` is opt-in.
- **Smaller chunks hurt on this corpus.** 150-token chunks lowered R@5 (0.950 vs 1.000) because
  answers that span sentences were split.

Retrieval quality has not changed since run `20261208-162238`; round 3 changed only the answer
engine. Treat latency as indicative only, because it moves between runs of the same code:

- The cross-encoder's p50 was 2,898 ms in `162238`, 2,323 ms in `170424` and 2,668 ms here.
- Keyword-only search, whose code has not changed, took 13 ms in `142802`, 21 ms in `170424` and
  15 ms here. That points to machine load, not code: these runs shared the machine with a browser and
  a local deployment of the app.

### End-to-end agent (45 questions, extractive demo engine)

| Metric | `hash` | `bge` | `bge-ce` |
|---|---|---|---|
| Runs completed | 45/45 | 45/45 | 45/45 |
| Citation validity | **1.000** | **1.000** | **1.000** |
| Page accuracy | 1.000 | 1.000 | 1.000 |
| Answer-fact recall | 0.775 | 0.800 | 0.688 |
| Answer-fact recall, strict | **0.625** | **0.625** | **0.588** |
| Answerable questions answered "no direct answer" | 14/40 | 14/40 | 14/40 |
| Evidence recall | 0.812 | 0.887 | 0.775 |
| Citation precision | 0.607 | 0.625 | 0.625 |
| Faithfulness (lexical) | 0.985 | 0.985 | 0.985 |
| Uncited claims / claims | 1/67 | 1/67 | 1/66 |
| Abstention on unanswerable | 0.80 | 0.80 | 0.80 |
| Low-confidence rate on answerable | 0.350 | 0.350 | 0.350 |
| Run latency p50 / p95 | 108 / 188 ms | 1,103 / 2,970 ms | 3,886 / 7,868 ms |

Answer-fact recall by type (`hash` and `bge`): factoid 1.000 and multi-doc 1.000. Paraphrase is 0.471
(`hash`) and 0.529 (`bge`), but **0.118 strict** in every config.

Answer-fact recall is measured on everything the user reads as the answer: the Markdown plus the
structured comparison (per-document positions and contradictions), which the UI and the report
exporter render from `result.comparison` rather than repeating it in the Markdown.

How to read this:

- **Every citation was real.** Across 135 runs, every citation pointed to an existing chunk and the
  right page, with a verbatim quote. This is enforced structurally (see `finalize_citations` in the
  backend) and checked independently here.
- **Read the strict recall.** All 14 "no direct answer" replies are to paraphrase questions: the
  engine declines 14 of the 17. Each reply shows the closest passages as related context, and in 4 to
  7 of them (depending on the config) those passages contain the answer fact. The plain metric counts
  those facts as found; the strict one does not. The extractive engine matches words, so it cannot
  confirm that a passage answers a question worded differently. An LLM can, and that gap is why demo
  answers carry a visible banner. Round 3 below explains the trade-off.
- **Low confidence now means "not found".** The 35% low-confidence rate on answerable questions is
  exactly the 14 not-found replies. Every question the engine does answer gets medium or high
  confidence.
- **One unanswerable question gets a confident-looking answer in every config.** For u03, *"What were
  the results of the velarotide Phase III trial?"*, the engine quotes a Phase II result
  ("Velarotide 100 mg met the primary endpoint…") from a paragraph that also says the Phase III
  programme *is expected to* enrol 1,500 patients. The support check looks at the paragraph, which
  contains both "velarotide" and "Phase III", so it passes, at medium confidence. Before round 3 this
  happened only with `bge-ce`; see round 3.

## What the evaluation caught

Each fix below is general and has a regression unit test. The failures in rounds 1 and 2 were found
by reading the development set's results, so those numbers are best read as development-set numbers.
Round 3 also reports the held-out set (see Limitations).

### Round 1: baseline (`20261208-140958-baseline`) → `20261208-142802`

1. **Compression gaps fused sentences.** Query-focused compression marks dropped text with "…", but
   the sentence splitter did not treat "…" as a boundary. Unrelated sentences were quoted as one, and
   section headings were glued to the text that followed ("Battery Storage Performance Battery
   management system records…").
2. **List markers became sentences.** "2." was split off as its own sentence and attached to the
   previous item. This fed a bogus numeric "contradiction" between "2." and "85 percent".
3. **Numbered list items were treated as headings.** `is_heading("3. Include auxiliary loads…")` was
   true.
4. **Comparisons included irrelevant documents.** Documents were chosen by raw hit count; they are now
   chosen by relevance relative to the strongest document.

Effect on the `hash` config: answer-fact recall 0.650 → 0.725 and citation precision 0.462 → 0.486.

### Round 2: `20261208-142802` → `20261208-162238`

5. **File names drowned out the question in comparisons.** For *"Do the Helios Ridge annual report and
   the independent audit agree on…"*, the words naming the documents ("helios", "report", "audit")
   matched bylines and titles better than the figures being compared, and a procurement memo that
   merely mentioned batteries was compared too. Now: terms from document file names count a quarter
   as much in sentence ranking and compression; when the question names at least two documents, those
   are the ones compared; per-document comparison queries drop the naming words; and sentences
   stating a figure are preferred when comparing.
6. **Possessives were not normalised.** "plant's" did not match "plant". Fixing the tokenizer moved a
   different chunk *of the same gold document* ahead of the gold chunk on two questions (q09, q13),
   so `hash` hybrid + rerank MRR fell from 0.814 to 0.789 (R@5 unchanged at 0.925). The fix is
   correct, so it stays; this is a real, small retrieval regression for the lexical-only config.
7. **Embedding similarity alone could select a sentence.** Similarity is min-max scaled within the
   candidates, so the least-bad sentence always looks strong, and a document title sharing no word
   with the question could be quoted. A sentence must now share at least one content word with the
   question; similarity only orders those candidates.
8. **Template words leaked into ranking.** The comparison sub-question template ("What does each
   document say about…") matched a title containing "document". Comparison sub-questions are now
   ranked by their search query, and headings ending in a parenthetical ("… (INC-2024-0917)") are
   recognised as headings.
9. **An abstention regression, caught before release.** An intermediate change stopped requiring the
   document-naming words to be covered in *every* question. That let u05 (*"What is the warranty
   period of the Helios Ridge inverters?"*) be answered from another supplier's battery warranty at
   medium confidence, and abstention fell to 0.6 in a development run (report not kept). The relaxation now applies
   only to comparisons, where the names are routing words, not constraints.
10. **The verifier misattributed citation markers.** In "…accessed. [1] On 17 September…", the
    backend's claim splitter attached "[1]" to the *next* sentence. The first claim was reported as
    uncited and the second was checked against the wrong source. This affected the agent's own
    verification (support score, the "uncited" limitation and confidence downgrades). It did not
    affect this harness's faithfulness metric, whose splitter keeps a trailing marker with its sentence.
11. **Planner facet words counted as gaps.** Research and summary plans add retrieval facets
    ("overview main points", "key findings"). Coverage required these words in the quoted text, so a
    fully supported summary was labelled low confidence with "Limited evidence found". They are now
    ignored unless the user wrote them. Fixes 10 and 11 together moved the low-confidence rate on
    answerable questions from 0.400 to 0.375 (`bge`) and from 0.350 to 0.325 (`bge-ce`), with no change
    in abstention, measured against the previous development run (report not kept).
12. **A flaky harness.** The harness registered its throwaway user with a random password that
    occasionally lacked a digit, which the API's password policy rejects (HTTP 422). The password
    now always includes one.

### After round 2: `20261208-162238` → `20261208-170424`

13. **High confidence now needs corroboration.** "High" used to need only strong term coverage, so a
    single quoted sentence could earn it. Quotes must now come from at least two documents. Eight
    factoid answers (across the three configs) moved from high to medium. No metric above changed,
    because abstention and the low-confidence rate do not distinguish high from medium. Report
    rendering was also changed so that the sources list shows the cited sentence and cuts at word
    boundaries. That does not affect anything the harness measures.

Directly comparable effects since run `20261208-142802` (the `162238` and `170424` values are identical):

| Metric | `hash` | `bge` | `bge-ce` |
|---|---|---|---|
| Answer-fact recall | 0.725 → 0.725 | 0.662 → 0.725 | 0.650 → 0.738 |
| Evidence recall | 0.762 → 0.787 | 0.838 → 0.850 | 0.800 → 0.825 |
| Citation precision | 0.486 → 0.493 | 0.487 → 0.527 | 0.538 → 0.587 |
| Abstention on unanswerable | 0.80 → 1.00 | 1.00 → 1.00 | 0.80 → 0.80 |
| Low-confidence rate on answerable | 0.325 → 0.325 | 0.400 → 0.375 | 0.375 → 0.325 |

Faithfulness rose from 0.87–0.91 to 0.96, but the two runs are **not** directly comparable: comparisons
moved out of the Markdown into structured data in between, so the set of sentences being checked
changed.

### Round 3: answer only what the evidence supports (`20261208-170424` → `20261209-052713`)

**Why.** The held-out baseline (`20261208-184653-qa_holdout`) showed what the development set could
not. The extractive engine quoted the closest sentences for any question, so 7 of 8 unanswerable
near-misses got a cited answer that looked confident (abstention 0.125 with `hash`). The development
set's 5 unanswerable questions were too far from the corpus to show this.

**What did not work first.** Before choosing a rule, I checked whether a score could tell answerable
from unanswerable questions on the development set. Neither absolute bge cosine similarity nor
cross-encoder scores separated paraphrased answerable questions from unanswerable near-misses, and
neither did paragraph-level term coverage. So any threshold trades paraphrase answers for abstention.
I chose precision: a wrong answer with a real citation looks trustworthy, while "no direct answer"
with the closest passages shown does not mislead. (These calibration runs used throwaway scripts;
their output was not kept.)

14. **A support check before answering.** The best paragraph must cover the question's distinctive
    terms, weighted by IDF, with a threshold of 0.4.
15. **Years must match.** A year named in the question must appear in the passage.
16. **The answer type must match.** "How many" and "when" questions need a figure or a date.
17. **An explicit not-found reply.** When a check fails, the answer starts with "No direct answer in
    the documents", names the missing terms, shows the closest passages as related context, and is
    marked low confidence.
    - The notice is rendered as a call-out, like the demo banner, so claim checks treat it as the
      system speaking.
    - In an intermediate run it was plain text, and its sentences counted as uncited claims:
      faithfulness fell to 0.61 on the development set and 0.70 on the held-out set (reports not
      kept).
18. **Better sentence picking.** After the first pick, later sentences from the same paragraph are
    preferred, and heading lines are no longer glued to the next sentence. This fixed q26 (*"How many
    patients were randomised…"*, now answered "412").
19. **Focused summaries.** A summary request about one subject summarises only the documents that
    subject points to, and sentences repeated across documents (disclaimers) are left out. This was
    found in the live demo, not by this harness.
20. **No repeated follow-up searches.** The agent no longer re-runs a search it has already run. On
    the development set, 36 of 135 runs went from 4 tool calls to 3, and the mean fell from 2.7 to
    2.4 (`hash`, `bge`).

Development set (`170424` → `052713`):

| Metric | `hash` | `bge` | `bge-ce` |
|---|---|---|---|
| Answer-fact recall | 0.725 → 0.775 | 0.725 → 0.800 | 0.738 → 0.688 |
| Answer-fact recall, strict | 0.725 → **0.625** | 0.725 → **0.625** | 0.738 → **0.588** |
| Paraphrase recall, strict | 0.412 → **0.118** | 0.412 → **0.118** | 0.412 → **0.118** |
| Answerable questions answered "no direct answer" | 0/40 → 14/40 | 0/40 → 14/40 | 0/40 → 14/40 |
| Citation precision | 0.493 → 0.607 | 0.527 → 0.625 | 0.587 → 0.625 |
| Evidence recall | 0.787 → 0.812 | 0.850 → 0.887 | 0.825 → 0.775 |
| Abstention on unanswerable | 1.00 → **0.80** | 1.00 → **0.80** | 0.80 → 0.80 |
| Low-confidence rate on answerable | 0.325 → 0.350 | 0.375 → 0.350 | 0.325 → 0.350 |

Held-out set (`184653-qa_holdout` → `20261209-053453-qa_holdout`):

| Metric | `hash` | `bge` | `bge-ce` |
|---|---|---|---|
| Abstention on unanswerable (8 near-misses) | 0.125 → **0.500** | 0.250 → **0.500** | 0.125 → **0.500** |
| Answer-fact recall | 0.792 → 0.792 | 0.792 → 0.833 | 0.792 → 0.833 |
| Answer-fact recall, strict | 0.792 → **0.667** | 0.792 → **0.667** | 0.792 → **0.646** |
| Paraphrase recall, strict | 0.700 → **0.400** | 0.700 → **0.400** | 0.700 → **0.400** |
| Answerable questions answered "no direct answer" | 0/24 → 6/24 | 0/24 → 6/24 | 0/24 → 7/24 |
| Citation precision | 0.641 → 0.750 | 0.667 → 0.812 | 0.667 → 0.758 |
| Evidence recall | 0.917 → 0.875 | 0.958 → 0.958 | 0.958 → 0.917 |
| Low-confidence rate on answerable | 0.208 → 0.250 | 0.208 → 0.250 | 0.208 → 0.292 |
| Citation validity, page accuracy, faithfulness | 1.000 → 1.000 | 1.000 → 1.000 | 1.000 → 1.000 |

What to take from this:

- **The gain is abstention on near-misses, and it is paid for in paraphrase answers.** On the held-out
  set, abstention on the 8 near-misses rose from 0.125–0.25 to 0.50 in every config: x01, x06, x07 and
  x08 now get the not-found reply. In exchange, 6 of 24 answerable questions (7 with `bge-ce`) get it
  too, and strict recall fell from 0.792 to 0.646–0.667. On the development set, strict paraphrase
  recall fell from 0.412 to 0.118. Most of those paraphrase answers were already marked low
  confidence before round 3. Now they say "no direct answer" instead of presenting a weak quote as
  the answer.
- **Plain answer-fact recall went up, but read the strict number.** The plain rise comes partly from
  not-found replies whose related passages contain the fact (4 to 7 per config on the development
  set). Strict recall fell on both sets.
- **Citation precision rose** (0.49–0.59 → 0.61–0.63) because irrelevant quotes are no longer
  presented as answers.
- **Faithfulness rose** from 0.96 to 0.985, but the set of claims changed: related passages are now
  cited bullet points. Do not read it as a like-for-like gain.

Regressions, kept and reported rather than tuned away:

- **u03 is now answered in every config** (before: only `bge-ce`). The support check sees "velarotide"
  and "Phase III" in the same paragraph, though the paragraph reports Phase II results. Development
  abstention fell from 1.00 to 0.80 for `hash` and `bge`.
- **q35 (`bge-ce`)**, *"Which vendor did the Eastmarch procurement committee recommend…"*, is now
  answered with the document's title line and its disclaimer, at medium confidence. The title
  contains every distinctive term. x05 on the held-out set was answered before round 3 and still is,
  in the same way (*"Who is the chief executive of Helios Ridge Energy Ltd.?"*, answered with
  "Prepared by the Helios Ridge Energy Ltd. operations office"). Both are fixed in round 5.
- **q22 (`bge-ce`) and q30 (`hash`)**, both paraphrases, were answered before and now get the
  not-found reply.
- **x04 (`bge`) on the held-out set went the other way.** *"How many cyclist fatalities occurred on
  Lindvik's painted lanes?"* was marked low confidence before. It is now answered with figures for
  the protected lanes, because the paragraph has the question's terms and a number. x02 and x03 are
  still answered, in every config, for the same reason.
- **q07 shows a gap in the confidence rule.** Since before round 3, its correct answer has also quoted
  an unrelated sentence from the cycling study. Round 3 raised its confidence from medium to high,
  and it is that stray sentence that satisfies the "two documents" rule for high confidence
  (fix 13).

### Round 4: critical fixes (`20261209-052713` → `20261209-070428`)

Five fixes from the code audit:

- verification that failed open;
- source footnote markers such as "[2]" read as citations;
- research-mode facets quoting off-topic documents;
- summaries that never reached the end of a long document;
- keyword search that found nothing in non-English text.

On the development set they changed no quality metric in any config. Per question, the only
difference besides timing is `hash` q17's verifier support score: 0.763 → 0.764. Agent p50 latency
was 135 / 1,041 / 3,469 ms (`hash` / `bge` / `bge-ce`) against 108 / 1,103 / 3,886 ms. That is
within the run-to-run variance noted below.

This shows the fixes cause no regression here. It is not evidence that they help, because this set
does not exercise them:

- it has no summary questions;
- its documents are short, English and free of footnote markers;
- verification never fails during the run.

Each fix is covered instead by a regression test that fails on the code before the fix:

- `test_llm_verification_failure_fails_closed` and `test_verification_crash_lowers_confidence`;
- `test_source_footnote_markers_never_become_citations`;
- `test_research_mode_facets_stay_on_the_question_subject`;
- `test_summary_reads_to_the_end_of_a_long_document`;
- `test_non_english_document_is_searchable_and_answerable`.

### Round 5: second audit (`20261209-070428` → `20261209-104131`)

The fixes from the second code audit (see `CHANGELOG.md`). One is aimed at answer quality: the demo
engine no longer quotes a byline ("Prepared by …"), a note about the document itself, or a letterhead
line under the title, and no longer counts them as support. A question about who prepared a document
still gets the byline. The rule names nothing in this dataset, and its regression tests
(`tests/unit/test_front_matter.py`) use made-up documents. The other fixes are not exercised by these
sets, as in round 4: input validation, recovery of lost jobs, nginx address re-resolution, unique
sub-question ids, citations kept from summary facts, DOCX page numbers, and one score scale for
merged searches.

Development set: 4 of 135 runs changed.

- **q35 (`bge-ce`)**, the round 3 regression, is answered with the committee's recommendation again.
  For `bge-ce`: answer-fact recall 0.688 → 0.713, strict 0.588 → 0.613, factoid recall 0.944 → 1.000,
  evidence recall 0.775 → 0.800.
- **q32 (every config)** still gets the not-found reply. Its related context no longer includes the
  letterhead line "Lindvik City Transport Department.", so it has one claim instead of two.
- Citation precision rose slightly: 0.607 → 0.627 (`hash`), 0.625 → 0.635 (`bge`), 0.625 → 0.643
  (`bge-ce`). Every other quality metric is unchanged, including abstention (0.80) and strict
  paraphrase recall (0.118).

Held-out set (`20261209-053453-qa_holdout` → `20261209-104838-qa_holdout`): 3 of 96 runs changed,
all of them x05, *"Who is the chief executive of Helios Ridge Energy Ltd.?"*. It now gets the
not-found reply in every config instead of the byline. Abstention on the 8 near-misses rose from
0.500 to **0.625** in every config, and `bge-ce` citation precision from 0.758 to 0.806. Answer-fact
recall did not change.

**This held-out gain is not blind.** x05 was a known held-out failure, listed under round 3 above,
and this fix was written after seeing it. Treat 0.625 as a development number for x05's sake.

Latency in these two runs is not comparable with earlier runs: the backend test suite was running
on the same machine at the same time. For example, hybrid + rerank search p50 (`bge`) was 84 ms,
against 54 ms in `052713`, with identical retrieval results.

## Limitations

- **English only.** Every document and question is English. Non-English search is covered only by a
  test with one Russian document, and the default embedding model (`bge-small-en-v1.5`) is
  English-only, so semantic search on other languages is weak and unmeasured.
- **Short documents only.** The 8 documents make 27 chunks in all, so whole-document summarization
  is not measured here either.
- **Small, synthetic and author-written.** 8 documents and 45 questions; the questions were written by
  the same author as the system. The results show relative differences between configurations and catch
  regressions. They are not comparable to public benchmarks (BEIR, MS MARCO, RAGAS suites).
- **Development-set numbers.** The extractive engine's heuristics were refined by inspecting failures
  on the 45 development questions. Expect lower scores on unseen documents and questions.
- **The held-out set is not fully blind.** It was written by the same author, over the same eight
  documents. Its baseline run showed the unanswerable near-misses being answered, and that motivated
  round 3. The changes were tuned on the development set only, but the held-out set was run six
  times: the baseline, three times while round 3's changes landed (reports not kept), the final
  round 3 run, and once after round 5, whose byline fix was written after seeing x05 fail. Read its
  after-numbers as optimistic too.
- **Few unanswerable questions.** 5 in the development set and 8 held out, so one question moves
  abstention by 0.20 or 0.125.
- **Small corpus inflates recall.** Retrieval over 27 chunks is easier than over a real library. Treat
  the absolute R@K values as optimistic.
- **The LLM path is not measured here.** These runs had no API key. Tokens and LLM calls are zero by
  construction, not because they were measured as zero.
- **Faithfulness is lexical.** No LLM-as-judge was used, so semantic distortions would not be detected.
- **Latency is single-machine and CPU-only,** measured in-process (no network), from one run with no
  repetitions. Expect variance of tens of percent between runs.
