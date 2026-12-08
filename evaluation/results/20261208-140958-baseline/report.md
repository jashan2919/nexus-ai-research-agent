# NEXUS AI — Evaluation Results

Generated 2026-12-08T14:09:58+00:00 by `evaluation/run_eval.py`. All numbers below were computed by the harness from the per-query files in this run's directory; nothing was entered by hand.

## Setup

- **Dataset:** 8 synthetic documents (18 pages, 2,823 words), 45 questions (18 factoid, 17 paraphrase, 5 multi_doc, 5 unanswerable); fingerprint `8114f57cc6628f5c`.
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
| `hash` | keyword | 0.210 (0.23) | 0.925 | 0.925 | 0.791 | 0.757 | 17 / 19 |
| `hash` | semantic | 0.200 (0.23) | 0.875 | 0.875 | 0.738 | 0.714 | 22 / 27 |
| `hash` | hybrid | 0.210 (0.23) | 0.925 | 0.925 | 0.799 | 0.771 | 26 / 32 |
| `hash` | hybrid+rerank | 0.210 (0.23) | 0.925 | 0.925 | 0.822 | 0.802 | 29 / 33 |
| `bge` | keyword | 0.210 (0.23) | 0.925 | 0.925 | 0.791 | 0.757 | 18 / 20 |
| `bge` | semantic | 0.205 (0.23) | 0.925 | 0.950 | 0.793 | 0.774 | 42 / 46 |
| `bge` | hybrid | 0.215 (0.23) | 0.963 | 0.975 | 0.853 | 0.835 | 42 / 48 |
| `bge` | hybrid+rerank | 0.225 (0.23) | 1.000 | 1.000 | 0.907 | 0.881 | 49 / 58 |
| `bge-ce` | keyword | 0.210 (0.23) | 0.925 | 0.925 | 0.791 | 0.757 | 19 / 26 |
| `bge-ce` | semantic | 0.205 (0.23) | 0.925 | 0.950 | 0.793 | 0.774 | 42 / 53 |
| `bge-ce` | hybrid | 0.215 (0.23) | 0.963 | 0.975 | 0.853 | 0.835 | 42 / 61 |
| `bge-ce` | hybrid+rerank | 0.225 (0.23) | 1.000 | 1.000 | 0.916 | 0.897 | 2322 / 2642 |
| `bge-c150` | keyword | 0.200 (0.23) | 0.863 | 0.875 | 0.771 | 0.754 | 29 / 40 |
| `bge-c150` | semantic | 0.210 (0.23) | 0.950 | 0.975 | 0.780 | 0.742 | 71 / 141 |
| `bge-c150` | hybrid | 0.205 (0.23) | 0.912 | 0.925 | 0.799 | 0.786 | 84 / 117 |
| `bge-c150` | hybrid+rerank | 0.220 (0.23) | 0.950 | 0.950 | 0.859 | 0.847 | 83 / 102 |

P@5 is bounded by the ceiling in brackets: most questions have only one or two chunks in the whole index that contain gold evidence, so even a perfect ranking cannot fill the top 5 with relevant chunks. Recall, Hit, nDCG and MRR are the more informative columns here.

### Recall@K

| Config | Variant | R@1 | R@3 | R@5 | R@8 |
|---|---|---|---|---|---|
| `hash` | keyword | 0.575 | 0.850 | 0.925 | 0.950 |
| `hash` | semantic | 0.537 | 0.775 | 0.875 | 0.950 |
| `hash` | hybrid | 0.600 | 0.850 | 0.925 | 0.975 |
| `hash` | hybrid+rerank | 0.650 | 0.850 | 0.925 | 0.975 |
| `bge` | keyword | 0.575 | 0.850 | 0.925 | 0.950 |
| `bge` | semantic | 0.575 | 0.887 | 0.925 | 0.963 |
| `bge` | hybrid | 0.675 | 0.912 | 0.963 | 1.000 |
| `bge` | hybrid+rerank | 0.750 | 0.950 | 1.000 | 1.000 |
| `bge-ce` | keyword | 0.575 | 0.850 | 0.925 | 0.950 |
| `bge-ce` | semantic | 0.575 | 0.887 | 0.925 | 0.963 |
| `bge-ce` | hybrid | 0.675 | 0.912 | 0.963 | 1.000 |
| `bge-ce` | hybrid+rerank | 0.775 | 0.950 | 1.000 | 1.000 |
| `bge-c150` | keyword | 0.600 | 0.850 | 0.863 | 0.900 |
| `bge-c150` | semantic | 0.537 | 0.938 | 0.950 | 0.975 |
| `bge-c150` | hybrid | 0.600 | 0.887 | 0.912 | 0.975 |
| `bge-c150` | hybrid+rerank | 0.713 | 0.900 | 0.950 | 0.975 |

### Recall@5 by question type

| Config | Variant | factoid | paraphrase | multi_doc |
|---|---|---|---|---|
| `hash` | keyword | 0.944 | 0.882 | 1.000 |
| `hash` | semantic | 0.944 | 0.765 | 1.000 |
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
| `bge-c150` | keyword | 0.944 | 0.765 | 0.900 |
| `bge-c150` | semantic | 0.944 | 1.000 | 0.800 |
| `bge-c150` | hybrid | 0.944 | 0.882 | 0.900 |
| `bge-c150` | hybrid+rerank | 1.000 | 0.882 | 1.000 |

## End-to-end agent (`POST /research/runs`, mode `auto`)

| Metric | `hash` | `bge` | `bge-ce` |
|---|---|---|---|
| Runs completed | 45/45 | 45/45 | 45/45 |
| Answer-fact recall | 0.650 | 0.625 | 0.575 |
| Citation validity (real chunk, page, verbatim quote) | 1.000 | 1.000 | 1.000 |
| Citation precision (cited chunk contains gold evidence) | 0.462 | 0.487 | 0.493 |
| Evidence recall (gold evidence cited) | 0.787 | 0.838 | 0.762 |
| Page accuracy of gold-bearing citations | 1.000 | 1.000 | 1.000 |
| Faithfulness (lexically supported claims) | 0.675 | 0.664 | 0.720 |
| Uncited claims / claims | 33/126 | 33/125 | 30/118 |
| System verifier support score (mean) | 0.730 | 0.830 | 0.864 |
| Abstention on unanswerable (low confidence or no citations) | 0.800 | 0.800 | 0.800 |
| Low-confidence rate on answerable | 0.425 | 0.375 | 0.375 |
| Run latency p50 / p95 (ms) | 114 / 259 | 387 / 1604 | 3122 / 9945 |
| LLM calls per run (mean) | 0.0 | 0.0 | 0.0 |
| Input / output tokens per run (mean) | 0 / 0 | 0 / 0 | 0 / 0 |
| Tool calls per run (mean) | 2.7 | 2.8 | 2.8 |

### Agent answer-fact recall by question type

| Config | factoid | paraphrase | multi_doc |
|---|---|---|---|
| `hash` | 0.778 | 0.412 | 1.000 |
| `bge` | 0.778 | 0.353 | 1.000 |
| `bge-ce` | 0.778 | 0.294 | 0.800 |

See `evaluation/README.md` for metric definitions and known limitations.
