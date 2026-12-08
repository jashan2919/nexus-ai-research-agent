# NEXUS AI — Evaluation

This folder measures how well NEXUS retrieves evidence and how faithfully the agent answers from it.
Everything here is reproducible. The dataset is in [`dataset/`](dataset/), the harness is
[`run_eval.py`](run_eval.py), the metric definitions are in [`metrics.py`](metrics.py) (unit-tested in
[`tests/`](tests/)), and each run writes its raw per-query results to [`results/`](results/). **No number
in this repository was made up.** Every figure in the results tables is copied from a generated
report and can be recomputed from that run's JSONL files. A few figures in "What the evaluation
caught" come from intermediate development runs whose reports were not kept; they are marked as such.

- Latest report: [`results/LATEST.md`](results/LATEST.md) (run `20261208-170424`).
- Earlier runs, kept for comparison: the baseline [`20261208-140958-baseline`](results/20261208-140958-baseline/report.md),
  [`20261208-142802`](results/20261208-142802/report.md) after the first round of fixes, and
  [`20261208-162238`](results/20261208-162238/report.md) after the second.
  - `162238` and `170424` have **identical quality metrics**. The re-run came after the last changes
    to report rendering and to the confidence rule (fix 13).
  - Their per-query files differ only in latency and in eight factoid answers whose confidence moved
    from high to medium. No reported metric distinguishes high from medium.

## Running it

```bash
# from the repository root, using the backend virtualenv
backend/.venv/Scripts/python evaluation/run_eval.py                     # Windows: all configs (a few minutes on CPU)
backend/.venv/bin/python     evaluation/run_eval.py                     # Linux / macOS
... run_eval.py --configs hash --skip-agent                               # fastest: no model downloads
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

## Results (run `20261208-170424`, CPU only, Windows, Python 3.11)

### Retrieval, K = 5 (40 answerable questions)

| Config | Variant | R@5 | nDCG@5 | MRR | p50 latency |
|---|---|---|---|---|---|
| `hash` | keyword (BM25) | 0.925 | 0.800 | 0.770 | 21 ms |
| `hash` | semantic | 0.850 | 0.748 | 0.737 | 26 ms |
| `hash` | hybrid + rerank | 0.925 | 0.817 | 0.789 | 41 ms |
| `bge` | semantic | 0.925 | 0.801 | 0.791 | 45 ms |
| `bge` | hybrid (RRF) | 0.963 | 0.862 | 0.847 | 44 ms |
| `bge` | **hybrid + rerank** | **1.000** | 0.916 | 0.894 | 52 ms |
| `bge-ce` | hybrid + cross-encoder | 1.000 | **0.919** | **0.897** | 2,323 ms |
| `bge-c150` | hybrid + rerank | 0.950 | 0.860 | 0.847 | 60 ms |

What the numbers show:

- **Hybrid beats either retriever alone.** With bge embeddings, RRF fusion lifts R@5 from 0.925
  (semantic or BM25 alone) to 0.963. The reranker then lifts it to 1.000 and raises R@1 from 0.688 to
  0.762.
- **Semantic embeddings matter for paraphrases.** On paraphrase questions, semantic-only R@5 is 0.706
  with hashing vectors and 1.000 with bge-small.
- **The cross-encoder is not worth it here.** It adds +0.003 nDCG over the heuristic reranker at about
  45× the latency on CPU. That is why `heuristic` is the default and `cross-encoder` is opt-in.
- **Smaller chunks hurt on this corpus.** 150-token chunks lowered R@5 (0.950 vs 1.000) because
  answers that span sentences were split.

Treat latency as indicative only, because it moves between runs of the same code:

- Run `20261208-162238` measured the cross-encoder at a 2,898 ms p50. This run measured 2,323 ms, with
  identical retrieval results.
- Both runs are slower than `20261208-142802`: `bge` hybrid + rerank took 52 ms here against 28 ms
  there.
- Keyword-only search, whose code did not change, also slowed (13 → 21 ms). That points to machine
  load rather than code: these runs shared the machine with a browser and a demo API server.

### End-to-end agent (45 questions, extractive demo engine)

| Metric | `hash` | `bge` | `bge-ce` |
|---|---|---|---|
| Runs completed | 45/45 | 45/45 | 45/45 |
| Citation validity | **1.000** | **1.000** | **1.000** |
| Page accuracy | 1.000 | 1.000 | 1.000 |
| Answer-fact recall | 0.725 | 0.725 | 0.738 |
| Evidence recall | 0.787 | 0.850 | 0.825 |
| Citation precision | 0.493 | 0.527 | 0.587 |
| Faithfulness (lexical) | 0.964 | 0.964 | 0.963 |
| Uncited claims / claims | 2/55 | 2/55 | 2/54 |
| Abstention on unanswerable | 1.00 | 1.00 | 0.80 |
| Low-confidence rate on answerable | 0.325 | 0.375 | 0.325 |
| Run latency p50 / p95 | 161 / 327 ms | 1,177 / 2,273 ms | 3,614 / 6,937 ms |

Answer-fact recall by type (`hash` and `bge`): factoid 0.944, multi-doc 1.000, **paraphrase 0.412**.

Answer-fact recall is measured on everything the user reads as the answer: the Markdown plus the
structured comparison (per-document positions and contradictions), which the UI and the report
exporter render from `result.comparison` rather than repeating it in the Markdown.

How to read this:

- **Every citation was real.** Across 135 runs, every citation pointed to an existing chunk and the
  right page, with a verbatim quote. This is enforced structurally (see `finalize_citations` in the
  backend) and checked independently here.
- **Paraphrase questions are the weak spot of demo mode.** For most failing paraphrase questions the
  right chunk *was* retrieved and cited, but the extractive engine chose the wrong sentence from it.
  For example, for *"How did the site protect crews from the heat?"* it quoted the heat-incident
  sentence instead of the next one, which describes the 05:30 start time. Sentence selection by term
  overlap (ordered by embedding similarity when bge is available) cannot reliably bridge paraphrases;
  an LLM can. This is the expected gap between the zero-key demo engine and the LLM engine, and it is
  why demo answers carry a visible banner.
- **Confidence is conservative.** It is low on 32.5–37.5% of answerable questions.
- **One unanswerable question still gets a confident-looking answer with `bge-ce`.** For u03,
  *"What were the results of the velarotide Phase III trial?"*, the engine quoted a Phase II result
  ("Velarotide 100 mg met the primary endpoint…") next to a sentence saying the Phase III programme *is
  expected to* enrol 1,500 patients. Coverage is measured over the words of all quoted sentences
  together, so "velarotide" from one and "Phase III" from the other made the answer look covered
  (medium confidence). Requiring every question word in a single sentence would fix this case but
  would mark many correct answers low. It is left unfixed and reported here rather than tuned away.

## What the evaluation caught

Each fix below is general and has a regression unit test. The failures were found by reading this
dataset's results, though, and there is no held-out set, so the agent numbers are best read as
development-set numbers (see Limitations).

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

## Limitations

- **Small, synthetic and author-written.** 8 documents and 45 questions; the questions were written by
  the same author as the system. The results show relative differences between configurations and catch
  regressions. They are not comparable to public benchmarks (BEIR, MS MARCO, RAGAS suites).
- **Development-set numbers.** The extractive engine's heuristics were refined by inspecting failures
  on these same 45 questions. Expect lower scores on unseen documents and questions; a held-out set
  would be needed for an unbiased estimate.
- **Small corpus inflates recall.** Retrieval over 27 chunks is easier than over a real library. Treat
  the absolute R@K values as optimistic.
- **The LLM path is not measured here.** These runs had no API key. Tokens and LLM calls are zero by
  construction, not because they were measured as zero.
- **Faithfulness is lexical.** No LLM-as-judge was used, so semantic distortions would not be detected.
- **Latency is single-machine and CPU-only,** measured in-process (no network), from one run with no
  repetitions. Expect variance of tens of percent between runs.
