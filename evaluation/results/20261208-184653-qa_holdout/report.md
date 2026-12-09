# NEXUS AI — Evaluation Results

Generated 2026-12-08T18:46:53+00:00 by `evaluation/run_eval.py`. All numbers below were computed by the harness from the per-query files in this run's directory; nothing was entered by hand.

## Setup

- **Dataset:** 8 synthetic documents (18 pages, 2,823 words), 32 questions from `qa_holdout.jsonl` (10 factoid, 10 paraphrase, 4 multi_doc, 8 unanswerable); fingerprint `8b236a245bd69bab`.
- **Environment:** Python 3.11.9 on Windows-10, 8 logical CPUs; qdrant-client 1.20.0, fastembed 0.9.1.
- **LLM provider for agent runs:** `demo` (extractive demo engine: no LLM calls, so token usage is zero by construction).
- Search latency is measured client-side around the in-process HTTP call (TestClient, no network), so it includes auth, validation and serialisation but not network transfer.

### Configurations

| Config | Description | Chunk size / overlap | Chunks indexed |
|---|---|---|---|
| `hash` | Hashing embedder (lexical, zero-dependency demo default) + heuristic reranker | 350 / 60 | 27 |
| `bge` | fastembed BAAI/bge-small-en-v1.5 (384-d) + heuristic reranker | 350 / 60 | 27 |
| `bge-ce` | fastembed BAAI/bge-small-en-v1.5 + cross-encoder ms-marco-MiniLM-L-6-v2 | 350 / 60 | 27 |
| `bge-c150` | Chunk-size ablation: bge-small + heuristic, 150-token chunks / 30 overlap | 150 / 30 | 43 |

## Retrieval quality (answerable questions, K = 5)

| Config | Variant | P@5 (ceiling) | R@5 | Hit@5 | nDCG@5 | MRR | Latency p50 / p95 (ms) |
|---|---|---|---|---|---|---|---|
| `hash` | keyword | 0.225 (0.23) | 0.979 | 1.000 | 0.897 | 0.878 | 16 / 20 |
| `hash` | semantic | 0.217 (0.23) | 0.958 | 1.000 | 0.846 | 0.835 | 21 / 23 |
| `hash` | hybrid | 0.217 (0.23) | 0.958 | 1.000 | 0.852 | 0.833 | 19 / 23 |
| `hash` | hybrid+rerank | 0.217 (0.23) | 0.958 | 1.000 | 0.898 | 0.899 | 24 / 29 |
| `bge` | keyword | 0.225 (0.23) | 0.979 | 1.000 | 0.897 | 0.878 | 14 / 18 |
| `bge` | semantic | 0.225 (0.23) | 0.979 | 1.000 | 0.899 | 0.892 | 36 / 42 |
| `bge` | hybrid | 0.233 (0.23) | 1.000 | 1.000 | 0.892 | 0.858 | 36 / 44 |
| `bge` | hybrid+rerank | 0.225 (0.23) | 0.979 | 1.000 | 0.913 | 0.899 | 43 / 49 |
| `bge-ce` | keyword | 0.225 (0.23) | 0.979 | 1.000 | 0.897 | 0.878 | 20 / 24 |
| `bge-ce` | semantic | 0.225 (0.23) | 0.979 | 1.000 | 0.899 | 0.892 | 39 / 48 |
| `bge-ce` | hybrid | 0.233 (0.23) | 1.000 | 1.000 | 0.892 | 0.858 | 37 / 43 |
| `bge-ce` | hybrid+rerank | 0.217 (0.23) | 0.958 | 0.958 | 0.938 | 0.944 | 2363 / 2561 |
| `bge-c150` | keyword | 0.225 (0.23) | 0.979 | 1.000 | 0.889 | 0.859 | 18 / 46 |
| `bge-c150` | semantic | 0.225 (0.23) | 0.979 | 1.000 | 0.799 | 0.747 | 41 / 51 |
| `bge-c150` | hybrid | 0.225 (0.23) | 0.979 | 1.000 | 0.860 | 0.824 | 42 / 46 |
| `bge-c150` | hybrid+rerank | 0.225 (0.23) | 0.979 | 1.000 | 0.894 | 0.866 | 43 / 68 |

P@5 is bounded by the ceiling in brackets: most questions have only one or two chunks in the whole index that contain gold evidence, so even a perfect ranking cannot fill the top 5 with relevant chunks. Recall, Hit, nDCG and MRR are the more informative columns here.

### Recall@K

| Config | Variant | R@1 | R@3 | R@5 | R@8 |
|---|---|---|---|---|---|
| `hash` | keyword | 0.729 | 0.938 | 0.979 | 1.000 |
| `hash` | semantic | 0.688 | 0.833 | 0.958 | 0.958 |
| `hash` | hybrid | 0.646 | 0.958 | 0.958 | 1.000 |
| `hash` | hybrid+rerank | 0.771 | 0.917 | 0.958 | 1.000 |
| `bge` | keyword | 0.729 | 0.938 | 0.979 | 1.000 |
| `bge` | semantic | 0.771 | 0.938 | 0.979 | 1.000 |
| `bge` | hybrid | 0.688 | 0.938 | 1.000 | 1.000 |
| `bge` | hybrid+rerank | 0.771 | 0.938 | 0.979 | 1.000 |
| `bge-ce` | keyword | 0.729 | 0.938 | 0.979 | 1.000 |
| `bge-ce` | semantic | 0.771 | 0.938 | 0.979 | 1.000 |
| `bge-ce` | hybrid | 0.688 | 0.938 | 1.000 | 1.000 |
| `bge-ce` | hybrid+rerank | 0.854 | 0.938 | 0.958 | 1.000 |
| `bge-c150` | keyword | 0.750 | 0.896 | 0.979 | 1.000 |
| `bge-c150` | semantic | 0.583 | 0.833 | 0.979 | 0.979 |
| `bge-c150` | hybrid | 0.667 | 0.896 | 0.979 | 1.000 |
| `bge-c150` | hybrid+rerank | 0.750 | 0.896 | 0.979 | 1.000 |

### Recall@5 by question type

| Config | Variant | factoid | paraphrase | multi_doc |
|---|---|---|---|---|
| `hash` | keyword | 1.000 | 1.000 | 0.875 |
| `hash` | semantic | 1.000 | 1.000 | 0.750 |
| `hash` | hybrid | 1.000 | 1.000 | 0.750 |
| `hash` | hybrid+rerank | 1.000 | 1.000 | 0.750 |
| `bge` | keyword | 1.000 | 1.000 | 0.875 |
| `bge` | semantic | 1.000 | 1.000 | 0.875 |
| `bge` | hybrid | 1.000 | 1.000 | 1.000 |
| `bge` | hybrid+rerank | 1.000 | 1.000 | 0.875 |
| `bge-ce` | keyword | 1.000 | 1.000 | 0.875 |
| `bge-ce` | semantic | 1.000 | 1.000 | 0.875 |
| `bge-ce` | hybrid | 1.000 | 1.000 | 1.000 |
| `bge-ce` | hybrid+rerank | 1.000 | 1.000 | 0.750 |
| `bge-c150` | keyword | 1.000 | 1.000 | 0.875 |
| `bge-c150` | semantic | 1.000 | 1.000 | 0.875 |
| `bge-c150` | hybrid | 1.000 | 1.000 | 0.875 |
| `bge-c150` | hybrid+rerank | 1.000 | 1.000 | 0.875 |

## End-to-end agent (`POST /research/runs`, mode `auto`)

| Metric | `hash` | `bge` | `bge-ce` |
|---|---|---|---|
| Runs completed | 32/32 | 32/32 | 32/32 |
| Answer-fact recall | 0.792 | 0.792 | 0.792 |
| Citation validity (real chunk, page, verbatim quote) | 1.000 | 1.000 | 1.000 |
| Citation precision (cited chunk contains gold evidence) | 0.641 | 0.667 | 0.667 |
| Evidence recall (gold evidence cited) | 0.917 | 0.958 | 0.958 |
| Page accuracy of gold-bearing citations | 1.000 | 1.000 | 1.000 |
| Faithfulness (lexically supported claims) | 1.000 | 1.000 | 1.000 |
| Uncited claims / claims | 0/37 | 0/37 | 0/37 |
| System verifier support score (mean) | 0.787 | 0.879 | 0.882 |
| Abstention on unanswerable (low confidence or no citations) | 0.125 | 0.250 | 0.125 |
| Low-confidence rate on answerable | 0.208 | 0.208 | 0.208 |
| Run latency p50 / p95 (ms) | 96 / 164 | 899 / 1764 | 3332 / 6626 |
| LLM calls per run (mean) | 0.0 | 0.0 | 0.0 |
| Input / output tokens per run (mean) | 0 / 0 | 0 / 0 | 0 / 0 |
| Tool calls per run (mean) | 2.5 | 2.6 | 2.6 |

### Agent answer-fact recall by question type

| Config | factoid | paraphrase | multi_doc |
|---|---|---|---|
| `hash` | 1.000 | 0.700 | 0.500 |
| `bge` | 1.000 | 0.700 | 0.500 |
| `bge-ce` | 1.000 | 0.700 | 0.500 |

See `evaluation/README.md` for metric definitions and known limitations.
