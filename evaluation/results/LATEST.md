# NEXUS AI — Evaluation Results

Generated 2026-12-09T10:41:31+00:00 by `evaluation/run_eval.py`. All numbers below were computed by the harness from the per-query files in this run's directory; nothing was entered by hand.

## Setup

- **Dataset:** 8 synthetic documents (18 pages, 2,823 words), 45 questions from `qa.jsonl` (18 factoid, 17 paraphrase, 5 multi_doc, 5 unanswerable); fingerprint `8114f57cc6628f5c`.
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
| `hash` | keyword | 0.210 (0.23) | 0.925 | 0.925 | 0.800 | 0.770 | 21 / 24 |
| `hash` | semantic | 0.195 (0.23) | 0.850 | 0.850 | 0.748 | 0.737 | 30 / 34 |
| `hash` | hybrid | 0.210 (0.23) | 0.925 | 0.925 | 0.821 | 0.801 | 33 / 35 |
| `hash` | hybrid+rerank | 0.210 (0.23) | 0.925 | 0.925 | 0.817 | 0.789 | 44 / 54 |
| `bge` | keyword | 0.210 (0.23) | 0.925 | 0.925 | 0.800 | 0.770 | 29 / 48 |
| `bge` | semantic | 0.205 (0.23) | 0.925 | 0.950 | 0.801 | 0.791 | 59 / 98 |
| `bge` | hybrid | 0.215 (0.23) | 0.963 | 0.975 | 0.862 | 0.847 | 64 / 96 |
| `bge` | hybrid+rerank | 0.225 (0.23) | 1.000 | 1.000 | 0.916 | 0.894 | 84 / 138 |
| `bge-ce` | keyword | 0.210 (0.23) | 0.925 | 0.925 | 0.800 | 0.770 | 22 / 32 |
| `bge-ce` | semantic | 0.205 (0.23) | 0.925 | 0.950 | 0.801 | 0.791 | 53 / 96 |
| `bge-ce` | hybrid | 0.215 (0.23) | 0.963 | 0.975 | 0.862 | 0.847 | 48 / 79 |
| `bge-ce` | hybrid+rerank | 0.225 (0.23) | 1.000 | 1.000 | 0.919 | 0.897 | 2362 / 3286 |
| `bge-c150` | keyword | 0.205 (0.23) | 0.875 | 0.875 | 0.778 | 0.754 | 21 / 26 |
| `bge-c150` | semantic | 0.210 (0.23) | 0.950 | 0.975 | 0.779 | 0.742 | 43 / 69 |
| `bge-c150` | hybrid | 0.205 (0.23) | 0.912 | 0.925 | 0.808 | 0.799 | 44 / 51 |
| `bge-c150` | hybrid+rerank | 0.220 (0.23) | 0.950 | 0.950 | 0.860 | 0.847 | 54 / 62 |

P@5 is bounded by the ceiling in brackets: most questions have only one or two chunks in the whole index that contain gold evidence, so even a perfect ranking cannot fill the top 5 with relevant chunks. Recall, Hit, nDCG and MRR are the more informative columns here.

### Recall@K

| Config | Variant | R@1 | R@3 | R@5 | R@8 |
|---|---|---|---|---|---|
| `hash` | keyword | 0.588 | 0.863 | 0.925 | 0.950 |
| `hash` | semantic | 0.575 | 0.787 | 0.850 | 0.950 |
| `hash` | hybrid | 0.637 | 0.863 | 0.925 | 0.975 |
| `hash` | hybrid+rerank | 0.625 | 0.863 | 0.925 | 0.975 |
| `bge` | keyword | 0.588 | 0.863 | 0.925 | 0.950 |
| `bge` | semantic | 0.588 | 0.900 | 0.925 | 0.963 |
| `bge` | hybrid | 0.688 | 0.925 | 0.963 | 1.000 |
| `bge` | hybrid+rerank | 0.762 | 0.963 | 1.000 | 1.000 |
| `bge-ce` | keyword | 0.588 | 0.863 | 0.925 | 0.950 |
| `bge-ce` | semantic | 0.588 | 0.900 | 0.925 | 0.963 |
| `bge-ce` | hybrid | 0.688 | 0.925 | 0.963 | 1.000 |
| `bge-ce` | hybrid+rerank | 0.775 | 0.963 | 1.000 | 1.000 |
| `bge-c150` | keyword | 0.600 | 0.850 | 0.875 | 0.900 |
| `bge-c150` | semantic | 0.537 | 0.938 | 0.950 | 0.975 |
| `bge-c150` | hybrid | 0.625 | 0.887 | 0.912 | 0.975 |
| `bge-c150` | hybrid+rerank | 0.713 | 0.900 | 0.950 | 0.975 |

### Recall@5 by question type

| Config | Variant | factoid | paraphrase | multi_doc |
|---|---|---|---|---|
| `hash` | keyword | 0.944 | 0.882 | 1.000 |
| `hash` | semantic | 0.944 | 0.706 | 1.000 |
| `hash` | hybrid | 0.944 | 0.882 | 1.000 |
| `hash` | hybrid+rerank | 1.000 | 0.824 | 1.000 |
| `bge` | keyword | 0.944 | 0.882 | 1.000 |
| `bge` | semantic | 0.889 | 1.000 | 0.800 |
| `bge` | hybrid | 0.944 | 1.000 | 0.900 |
| `bge` | hybrid+rerank | 1.000 | 1.000 | 1.000 |
| `bge-ce` | keyword | 0.944 | 0.882 | 1.000 |
| `bge-ce` | semantic | 0.889 | 1.000 | 0.800 |
| `bge-ce` | hybrid | 0.944 | 1.000 | 0.900 |
| `bge-ce` | hybrid+rerank | 1.000 | 1.000 | 1.000 |
| `bge-c150` | keyword | 0.944 | 0.765 | 1.000 |
| `bge-c150` | semantic | 0.944 | 1.000 | 0.800 |
| `bge-c150` | hybrid | 0.944 | 0.882 | 0.900 |
| `bge-c150` | hybrid+rerank | 1.000 | 0.882 | 1.000 |

## End-to-end agent (`POST /research/runs`, mode `auto`)

| Metric | `hash` | `bge` | `bge-ce` |
|---|---|---|---|
| Runs completed | 45/45 | 45/45 | 45/45 |
| Answer-fact recall | 0.775 | 0.800 | 0.713 |
| Answer-fact recall, strict (a "no direct answer" reply scores 0) | 0.625 | 0.625 | 0.613 |
| Answerable questions answered "no direct answer" | 14/40 | 14/40 | 14/40 |
| Citation validity (real chunk, page, verbatim quote) | 1.000 | 1.000 | 1.000 |
| Citation precision (cited chunk contains gold evidence) | 0.627 | 0.635 | 0.643 |
| Evidence recall (gold evidence cited) | 0.812 | 0.887 | 0.800 |
| Page accuracy of gold-bearing citations | 1.000 | 1.000 | 1.000 |
| Faithfulness (lexically supported claims) | 0.985 | 0.985 | 0.985 |
| Uncited claims / claims | 1/66 | 1/66 | 1/65 |
| System verifier support score (mean) | 0.792 | 0.879 | 0.878 |
| Abstention on unanswerable (low confidence or no citations) | 0.800 | 0.800 | 0.800 |
| Low-confidence rate on answerable | 0.350 | 0.350 | 0.350 |
| Run latency p50 / p95 (ms) | 144 / 320 | 1239 / 2637 | 3351 / 6079 |
| LLM calls per run (mean) | 0.0 | 0.0 | 0.0 |
| Input / output tokens per run (mean) | 0 / 0 | 0 / 0 | 0 / 0 |
| Tool calls per run (mean) | 2.4 | 2.4 | 2.5 |

### Agent answer-fact recall by question type

| Config | factoid | paraphrase | multi_doc |
|---|---|---|---|
| `hash` | 1.000 | 0.471 | 1.000 |
| `hash` (strict) | 1.000 | 0.118 | 1.000 |
| `bge` | 1.000 | 0.529 | 1.000 |
| `bge` (strict) | 1.000 | 0.118 | 1.000 |
| `bge-ce` | 1.000 | 0.353 | 0.900 |
| `bge-ce` (strict) | 1.000 | 0.118 | 0.900 |

See `evaluation/README.md` for metric definitions and known limitations.
