#!/usr/bin/env python
"""NEXUS AI evaluation harness.

Spins up the real backend in-process (FastAPI app, SQLite, in-memory Qdrant, inline
workers) once per configuration, uploads the dataset through the public HTTP API, waits
for ingestion, then measures:

* retrieval quality (Precision@K, Recall@K, Hit@K, nDCG@K, MRR) and latency for keyword,
  semantic, hybrid and hybrid+rerank search via ``POST /api/v1/search``;
* end-to-end agent quality via ``POST /api/v1/research/runs``: answer-fact recall,
  citation validity / precision / evidence recall / page accuracy, lexical faithfulness,
  abstention on unanswerable questions, latency, LLM calls and token usage.

Run from the repository root with the backend's virtualenv:

    backend/.venv/Scripts/python evaluation/run_eval.py              # Windows
    backend/.venv/bin/python evaluation/run_eval.py                  # Linux / macOS
    ... run_eval.py --configs hash --skip-agent                      # quick, no model downloads
    ... run_eval.py --configs bge --llm-provider anthropic           # needs ANTHROPIC_API_KEY

Results are written to ``evaluation/results/<timestamp>/`` (summary.json, per-query JSONL,
report.md) and the report is copied to ``evaluation/results/LATEST.md``. Every number in the
report is computed from the per-query files in the same directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import platform
import secrets
import shutil
import sys
import tempfile
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

EVAL_DIR = Path(__file__).resolve().parent
ROOT = EVAL_DIR.parent
BACKEND_DIR = ROOT / "backend"
DATASET_DIR = EVAL_DIR / "dataset"
DEFAULT_QUESTIONS = "qa.jsonl"  # the development set; qa_holdout.jsonl is held out (see README)
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(EVAL_DIR))

from metrics import (  # noqa: E402
    GoldItem,
    Hit,
    contains_evidence,
    fact_recall,
    faithfulness,
    mean,
    normalize,
    percentile,
    quote_is_verbatim,
    retrieval_scores,
)

API = "/api/v1"
TERMINAL = {"completed", "failed", "cancelled"}
TYPES = ("factoid", "paraphrase", "multi_doc")


@dataclass(frozen=True)
class EvalConfig:
    name: str
    description: str
    embedding_provider: str
    reranker: str
    chunk_size: int = 350
    chunk_overlap: int = 60
    embedding_model: str = ""
    agent: bool = True


CONFIGS: dict[str, EvalConfig] = {
    "hash": EvalConfig("hash", "Hashing embedder (lexical, zero-dependency demo default) + heuristic reranker",
                       "hash", "heuristic"),
    "bge": EvalConfig("bge", "fastembed BAAI/bge-small-en-v1.5 (384-d) + heuristic reranker",
                      "fastembed", "heuristic"),
    "bge-ce": EvalConfig("bge-ce", "fastembed BAAI/bge-small-en-v1.5 + cross-encoder ms-marco-MiniLM-L-6-v2",
                         "fastembed", "cross-encoder"),
    "bge-c150": EvalConfig("bge-c150", "Chunk-size ablation: bge-small + heuristic, 150-token chunks / 30 overlap",
                           "fastembed", "heuristic", chunk_size=150, chunk_overlap=30, agent=False),
}
VARIANTS: list[tuple[str, str, bool]] = [
    ("keyword", "keyword", False),
    ("semantic", "semantic", False),
    ("hybrid", "hybrid", False),
    ("hybrid+rerank", "hybrid", True),
]


# ------------------------------------------------------------------------------ dataset


@dataclass(frozen=True)
class Question:
    id: str
    type: str
    question: str
    gold: tuple[GoldItem, ...]
    answer_facts: tuple[str, ...]

    @property
    def answerable(self) -> bool:
        return bool(self.gold)


def load_dataset(questions_file: str = DEFAULT_QUESTIONS) -> tuple[dict[str, bytes], list[Question]]:
    documents = {p.name: p.read_bytes() for p in sorted((DATASET_DIR / "documents").glob("*.txt"))}
    questions: list[Question] = []
    for line in (DATASET_DIR / questions_file).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        gold = tuple(GoldItem(g["document"], int(g["page"]), g["quote"]) for g in row["gold"])
        questions.append(Question(row["id"], row["type"], row["question"], gold, tuple(row["answer_facts"])))
    problems: list[str] = []
    for q in questions:
        for g in q.gold:
            if g.document not in documents:
                problems.append(f"{q.id}: unknown document {g.document}")
                continue
            pages = documents[g.document].decode("utf-8").split("\f")
            if g.page > len(pages) or normalize(g.quote) not in normalize(pages[g.page - 1]):
                problems.append(f"{q.id}: quote not found on page {g.page} of {g.document}")
        for fact in q.answer_facts:
            if not any(normalize(fact) in normalize(g.quote) for g in q.gold):
                problems.append(f"{q.id}: answer fact {fact!r} is not in any gold quote")
    if problems:
        raise SystemExit("Dataset validation failed:\n  " + "\n  ".join(problems))
    return documents, questions


def dataset_fingerprint(questions_file: str = DEFAULT_QUESTIONS) -> str:
    """Hash of the documents and the question file in use (same value as earlier runs for qa.jsonl)."""
    h = hashlib.sha256()
    files = [*(DATASET_DIR / "documents").rglob("*"), DATASET_DIR / questions_file]
    for path in sorted(files):
        if path.is_file():
            h.update(path.relative_to(DATASET_DIR).as_posix().encode())
            h.update(path.read_bytes())
    return h.hexdigest()[:16]


# ------------------------------------------------------------------------------ stack


class Stack:
    """A private, throwaway NEXUS backend driven through its HTTP API."""

    def __init__(self, cfg: EvalConfig, workdir: Path, llm_provider: str, llm_model: str | None) -> None:
        from fastapi.testclient import TestClient
        from qdrant_client import QdrantClient

        from app.core.config import Settings
        from app.main import create_app
        from app.services.container import build_container

        overrides: dict[str, Any] = {}
        if llm_provider == "anthropic":
            overrides["anthropic_api_key"] = os.environ["ANTHROPIC_API_KEY"]
            if llm_model:
                overrides["anthropic_model"] = llm_model
        elif llm_provider == "openai":
            overrides["openai_api_key"] = os.environ["OPENAI_API_KEY"]
            if llm_model:
                overrides["openai_model"] = llm_model
        self.settings = Settings(
            _env_file=None,  # hermetic: never pick up a developer's .env
            app_env="development",
            secret_key=secrets.token_urlsafe(48),
            data_dir=workdir,
            database_url=f"sqlite:///{(workdir / 'eval.db').as_posix()}",
            log_json=False,
            log_level="ERROR",
            llm_provider=llm_provider,
            embedding_provider=cfg.embedding_provider,
            embedding_model=cfg.embedding_model,
            reranker=cfg.reranker,
            chunk_size=cfg.chunk_size,
            chunk_overlap=cfg.chunk_overlap,
            task_backend="inline",
            inline_workers=2,
            rate_limit_enabled=False,
            auto_migrate=True,
            **overrides,
        )
        self.container = build_container(self.settings, qdrant_client=QdrantClient(":memory:"))
        self.app = create_app(self.settings, self.container)
        self._client_cm = TestClient(self.app)
        self.client = self._client_cm.__enter__()
        # The suffix guarantees a letter and a digit: token_urlsafe alone lacks a digit ~2% of the
        # time, which the password policy rejects (this once failed a full run with a 422).
        password = f"{secrets.token_urlsafe(16)}a7"
        r = self.client.post(f"{API}/auth/register", json={"email": "eval@example.com", "password": password,
                                                           "full_name": "Evaluation"})
        r.raise_for_status()
        self.client.headers["Authorization"] = f"Bearer {r.json()['access_token']}"

    def close(self) -> None:
        from app.database.session import get_engine
        from app.services.container import set_container

        self._client_cm.__exit__(None, None, None)
        set_container(None)
        get_engine().dispose()

    def get(self, path: str, **params: Any) -> Any:
        r = self.client.get(f"{API}{path}", params=params)
        r.raise_for_status()
        return r.json()

    def post(self, path: str, body: dict[str, Any]) -> Any:
        r = self.client.post(f"{API}{path}", json=body)
        r.raise_for_status()
        return r.json()

    def ingest(self, documents: dict[str, bytes], timeout: float = 600) -> dict[str, dict[str, Any]]:
        for name, data in documents.items():
            r = self.client.post(f"{API}/documents", files={"file": (name, data, "text/plain")})
            r.raise_for_status()
        deadline = time.monotonic() + timeout
        while True:
            docs = self.get("/documents", limit=200)["items"]
            pending = [d for d in docs if d["status"] not in ("indexed", "failed")]
            if not pending:
                break
            if time.monotonic() > deadline:
                raise SystemExit(f"Ingestion timed out; still pending: {[d['filename'] for d in pending]}")
            time.sleep(0.2)
        failed = [f"{d['filename']}: {d.get('error')}" for d in docs if d["status"] == "failed"]
        if failed:
            raise SystemExit("Ingestion failed:\n  " + "\n  ".join(failed))
        return {d["filename"]: d for d in docs}

    def chunks(self, document_id: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        while True:
            page = self.get(f"/documents/{document_id}/chunks", limit=200, offset=len(items))
            items += page["items"]
            if len(items) >= page["total"] or not page["items"]:
                return items


# ------------------------------------------------------------------------------ retrieval


def evaluate_retrieval(stack: Stack, cfg: EvalConfig, questions: list[Question], corpus: dict[str, dict[str, Any]],
                       ks: list[int]) -> list[dict[str, Any]]:
    from app.rag.text import estimate_tokens

    answerable = [q for q in questions if q.answerable]
    relevant_in_corpus = {
        q.id: sum(1 for c in corpus.values()
                  if any(c["document"] == g.document and contains_evidence(c["text"], g.quote) for g in q.gold))
        for q in answerable
    }
    missing = [q.id for q in answerable if relevant_in_corpus[q.id] == 0]
    if missing:
        raise SystemExit(f"[{cfg.name}] gold quotes not found in any chunk for: {missing}")

    top_k = max(ks)
    stack.post("/search", {"query": "warm-up query", "mode": "hybrid", "top_k": top_k})  # model warm-up
    rows: list[dict[str, Any]] = []
    for variant, mode, rerank in VARIANTS:
        for q in answerable:
            t0 = time.perf_counter()
            res = stack.post("/search", {"query": q.question, "mode": mode, "top_k": top_k, "rerank": rerank})
            wall_ms = (time.perf_counter() - t0) * 1000
            hits = [Hit(r["document_name"], r["text"], r["page_start"], r["page_end"]) for r in res["results"]]
            s = retrieval_scores(hits, q.gold, ks, relevant_in_corpus[q.id])
            rows.append({
                "config": cfg.name, "variant": variant, "id": q.id, "type": q.type, "question": q.question,
                "precision": s.precision, "recall": s.recall, "hit": s.hit, "ndcg": s.ndcg, "mrr": s.mrr,
                "first_relevant_rank": s.first_relevant_rank, "relevant_in_corpus": relevant_in_corpus[q.id],
                "latency_ms": round(wall_ms, 2), "server_timings_ms": res["timings_ms"],
                "context_tokens_top8": sum(estimate_tokens(r["text"]) for r in res["results"][:8]),
                "reranker": res["reranker"], "embedding_model": res["embedding_model"],
                "ranked": [{"document": h.document, "pages": [h.page_start, h.page_end]} for h in hits],
            })
    return rows


def summarize_retrieval(rows: list[dict[str, Any]], ks: list[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    by_variant: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_variant[r["variant"]].append(r)
    for variant, vrows in by_variant.items():
        def agg(metric: str, subset: list[dict[str, Any]]) -> dict[str, float | None]:
            return {str(k): mean(r[metric][k] for r in subset) for k in ks}

        latencies = [r["latency_ms"] for r in vrows]
        entry: dict[str, Any] = {
            "n": len(vrows),
            "precision": agg("precision", vrows), "recall": agg("recall", vrows),
            "hit": agg("hit", vrows), "ndcg": agg("ndcg", vrows),
            "mrr": mean(r["mrr"] for r in vrows),
            # Best attainable P@K given how many chunks in the index contain gold evidence.
            "precision_ceiling": {str(k): mean(min(1.0, r["relevant_in_corpus"] / k) for r in vrows) for k in ks},
            "latency_ms": {"mean": mean(latencies), "p50": percentile(latencies, 50),
                           "p95": percentile(latencies, 95)},
            "context_tokens_top8": mean(r["context_tokens_top8"] for r in vrows),
            "by_type": {},
        }
        for t in TYPES:
            trows = [r for r in vrows if r["type"] == t]
            if trows:
                entry["by_type"][t] = {"n": len(trows), "recall": agg("recall", trows),
                                       "mrr": mean(r["mrr"] for r in trows)}
        out[variant] = entry
    return out


# ------------------------------------------------------------------------------ agent


def evaluate_agent(stack: Stack, cfg: EvalConfig, questions: list[Question], corpus: dict[str, dict[str, Any]],
                   timeout: float) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for q in questions:
        t0 = time.perf_counter()
        run = stack.post("/research/runs", {"question": q.question, "mode": "auto"})
        deadline = time.monotonic() + timeout
        while run["status"] not in TERMINAL:
            if time.monotonic() > deadline:
                stack.client.post(f"{API}/research/runs/{run['id']}/cancel")
                break
            time.sleep(0.05)
            run = stack.get(f"/research/runs/{run['id']}")
        wall_ms = (time.perf_counter() - t0) * 1000
        rows.append(score_run(cfg, q, run, corpus, wall_ms))
    return rows


def visible_text(run: dict[str, Any]) -> str:
    """Everything the user reads as the answer: the Markdown plus the structured comparison (positions and
    contradictions), which the UI and report exporter render from `result.comparison`."""
    comparison = (run.get("result") or {}).get("comparison") or {}
    parts = [run.get("answer_markdown") or "", comparison.get("summary", "")]
    parts += [p.get("position", "") for a in comparison.get("aspects", []) for p in a.get("positions", [])]
    parts += [c.get("description", "") for c in comparison.get("contradictions", [])]
    return "\n".join(p for p in parts if p)


def score_run(cfg: EvalConfig, q: Question, run: dict[str, Any], corpus: dict[str, dict[str, Any]],
              wall_ms: float) -> dict[str, Any]:
    from app.agents.extractive import NOT_FOUND_LEAD

    answer = run.get("answer_markdown") or ""
    citations = run.get("citations") or []
    valid = relevant = page_checked = page_correct = 0
    covered: set[int] = set()
    cited_text: dict[int, str] = {}
    audit: list[dict[str, Any]] = []
    for c in citations:
        chunk = corpus.get(c.get("chunk_id", ""))
        ok = bool(chunk) and chunk["document_id"] == c["document_id"] \
            and (chunk["page_start"], chunk["page_end"]) == (c["page_start"], c["page_end"]) \
            and quote_is_verbatim(c.get("quote", ""), chunk["text"])
        valid += ok
        hit_gold = [i for i, g in enumerate(q.gold)
                    if chunk and chunk["document"] == g.document and contains_evidence(chunk["text"], g.quote)]
        relevant += bool(hit_gold)
        covered.update(hit_gold)
        for i in hit_gold:
            page_checked += 1
            page_correct += c["page_start"] <= q.gold[i].page <= c["page_end"]
        if chunk:
            cited_text[int(c["ref"])] = chunk["text"]
        audit.append({"ref": c["ref"], "document": c.get("document_name"), "pages": [c["page_start"], c["page_end"]],
                      "valid": ok, "contains_gold": bool(hit_gold)})
    faith = faithfulness(answer, cited_text)
    result = run.get("result") or {}
    recall = fact_recall(visible_text(run), q.answer_facts)
    abstained = (not citations) or run.get("confidence") == "low"
    return {
        "config": cfg.name, "id": q.id, "type": q.type, "question": q.question, "status": run["status"],
        "error": run.get("error_message"), "engine": result.get("engine"), "demo_mode": result.get("demo_mode"),
        "plan_type": (result.get("plan") or {}).get("question_type"),
        "confidence": run.get("confidence"), "support_score": run.get("support_score"),
        "fact_recall": recall,
        # The extractive engine's "no direct answer" notice. Its related passages may still contain an answer
        # fact, which fact_recall counts; the strict variant gives a not-found answer no credit.
        "not_found": NOT_FOUND_LEAD in answer,
        "fact_recall_strict": None if recall is None else (0.0 if NOT_FOUND_LEAD in answer else recall),
        "contradictions": len(((run.get("result") or {}).get("comparison") or {}).get("contradictions") or []),
        "citations": len(citations), "citations_valid": valid, "citations_relevant": relevant,
        "gold_items": len(q.gold), "gold_items_cited": len(covered),
        "page_checks": page_checked, "page_correct": page_correct,
        "claims": faith.claims, "claims_supported": faith.supported, "claims_uncited": faith.uncited,
        "abstained": abstained,
        "latency_ms": run.get("latency_ms"), "wall_ms": round(wall_ms, 1),
        "llm_calls": run.get("llm_calls", 0), "input_tokens": run.get("input_tokens", 0),
        "output_tokens": run.get("output_tokens", 0), "tool_calls": run.get("tool_calls", 0),
        "steps": len(run.get("steps") or []),
        "answer_markdown": answer, "citation_audit": audit,
    }


def _ratio(num: int, den: int) -> float | None:
    return num / den if den else None


def summarize_agent(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ans = [r for r in rows if r["type"] != "unanswerable"]
    unans = [r for r in rows if r["type"] == "unanswerable"]
    done = [r for r in rows if r["status"] == "completed"]
    lat = [r["latency_ms"] for r in done if r["latency_ms"] is not None]
    summary: dict[str, Any] = {
        "runs": len(rows), "completed": len(done),
        "engine": next((r["engine"] for r in done if r["engine"]), None),
        "answer_fact_recall": mean(r["fact_recall"] for r in ans),
        "answer_fact_recall_strict": mean(r["fact_recall_strict"] for r in ans),
        "answerable": len(ans),
        "not_found_answerable": sum(r["not_found"] for r in ans),
        "citation_validity": _ratio(sum(r["citations_valid"] for r in rows), sum(r["citations"] for r in rows)),
        "citation_precision": _ratio(sum(r["citations_relevant"] for r in ans), sum(r["citations"] for r in ans)),
        "evidence_recall": mean(_ratio(r["gold_items_cited"], r["gold_items"]) for r in ans),
        "page_accuracy": _ratio(sum(r["page_correct"] for r in ans), sum(r["page_checks"] for r in ans)),
        "faithfulness": _ratio(sum(r["claims_supported"] for r in ans), sum(r["claims"] for r in ans)),
        "uncited_claims": sum(r["claims_uncited"] for r in ans),
        "claims": sum(r["claims"] for r in ans),
        "system_support_score": mean(r["support_score"] for r in ans),
        "abstention_unanswerable": mean(1.0 if r["abstained"] else 0.0 for r in unans),
        "low_confidence_answerable": mean(1.0 if r["abstained"] else 0.0 for r in ans),
        "latency_ms": {"mean": mean(lat), "p50": percentile(lat, 50), "p95": percentile(lat, 95)},
        "llm_calls_mean": mean(r["llm_calls"] for r in done),
        "input_tokens_mean": mean(r["input_tokens"] for r in done),
        "output_tokens_mean": mean(r["output_tokens"] for r in done),
        "tool_calls_mean": mean(r["tool_calls"] for r in done),
        "by_type": {},
    }
    for t in TYPES:
        trows = [r for r in ans if r["type"] == t]
        if trows:
            summary["by_type"][t] = {
                "n": len(trows), "answer_fact_recall": mean(r["fact_recall"] for r in trows),
                "answer_fact_recall_strict": mean(r["fact_recall_strict"] for r in trows),
                "evidence_recall": mean(_ratio(r["gold_items_cited"], r["gold_items"]) for r in trows)}
    return summary


# ------------------------------------------------------------------------------ report


def _f(value: float | None, digits: int = 3) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0f}"


def render_report(summary: dict[str, Any]) -> str:
    env, ds = summary["environment"], summary["dataset"]
    ks = summary["ks"]
    k_main = 5 if 5 in ks else ks[len(ks) // 2]
    lines = [
        "# NEXUS AI — Evaluation Results",
        "",
        f"Generated {summary['generated_at']} by `evaluation/run_eval.py`. All numbers below were computed by the "
        "harness from the per-query files in this run's directory; nothing was entered by hand.",
        "",
        "## Setup",
        "",
        f"- **Dataset:** {ds['documents']} synthetic documents ({ds['pages']} pages, {ds['words']:,} words), "
        f"{ds['questions']} questions from `{ds.get('questions_file', DEFAULT_QUESTIONS)}` "
        f"({', '.join(f'{v} {k}' for k, v in ds['by_type'].items())}); fingerprint `{ds['fingerprint']}`.",
        f"- **Environment:** Python {env['python']} on {env['platform']}, {env['cpu_count']} logical CPUs; "
        f"qdrant-client {env['packages'].get('qdrant-client')}, fastembed {env['packages'].get('fastembed')}.",
        f"- **LLM provider for agent runs:** `{summary['llm_provider']}`"
        + (" (extractive demo engine: no LLM calls, so token usage is zero by construction)."
           if summary["llm_provider"] == "demo" else "."),
        "- Search latency is measured client-side around the in-process HTTP call (TestClient, no network), "
        "so it includes auth, validation and serialisation but not network transfer.",
        "",
        "### Configurations",
        "",
        "| Config | Description | Chunk size / overlap | Chunks indexed |",
        "|---|---|---|---|",
    ]
    for name, c in summary["configs"].items():
        lines.append(f"| `{name}` | {c['description']} | {c['chunk_size']} / {c['chunk_overlap']} | "
                     f"{c['chunks_indexed']} |")
    lines += ["", f"## Retrieval quality (answerable questions, K = {k_main})", "",
              f"| Config | Variant | P@{k_main} (ceiling) | R@{k_main} | Hit@{k_main} | nDCG@{k_main} | MRR | "
              "Latency p50 / p95 (ms) |",
              "|---|---|---|---|---|---|---|---|"]
    for name, c in summary["configs"].items():
        for variant, v in c["retrieval"].items():
            k = str(k_main)
            lines.append(f"| `{name}` | {variant} | {_f(v['precision'][k])} ({_f(v['precision_ceiling'][k], 2)}) | "
                         f"{_f(v['recall'][k])} | "
                         f"{_f(v['hit'][k])} | {_f(v['ndcg'][k])} | {_f(v['mrr'])} | "
                         f"{_ms(v['latency_ms']['p50'])} / {_ms(v['latency_ms']['p95'])} |")
    lines += ["", f"P@{k_main} is bounded by the ceiling in brackets: most questions have only one or two chunks "
              "in the whole index that contain gold evidence, so even a perfect ranking cannot fill the top "
              f"{k_main} with relevant chunks. Recall, Hit, nDCG and MRR are the more informative columns here.",
              "", "### Recall@K", "", "| Config | Variant | " + " | ".join(f"R@{k}" for k in ks) + " |",
              "|---|---|" + "---|" * len(ks)]
    for name, c in summary["configs"].items():
        for variant, v in c["retrieval"].items():
            lines.append(f"| `{name}` | {variant} | " + " | ".join(_f(v["recall"][str(k)]) for k in ks) + " |")
    lines += ["", f"### Recall@{k_main} by question type", "",
              "| Config | Variant | " + " | ".join(TYPES) + " |", "|---|---|" + "---|" * len(TYPES)]
    for name, c in summary["configs"].items():
        for variant, v in c["retrieval"].items():
            cells = [_f(v["by_type"].get(t, {}).get("recall", {}).get(str(k_main))) for t in TYPES]
            lines.append(f"| `{name}` | {variant} | " + " | ".join(cells) + " |")

    agent_cfgs = {n: c for n, c in summary["configs"].items() if c.get("agent")}
    if agent_cfgs:
        lines += ["", "## End-to-end agent (`POST /research/runs`, mode `auto`)", "",
                  "| Metric | " + " | ".join(f"`{n}`" for n in agent_cfgs) + " |",
                  "|---|" + "---|" * len(agent_cfgs)]
        rows = [
            ("Runs completed", lambda a: f"{a['completed']}/{a['runs']}"),
            ("Answer-fact recall", lambda a: _f(a["answer_fact_recall"])),
            ("Answer-fact recall, strict (a \"no direct answer\" reply scores 0)",
             lambda a: _f(a["answer_fact_recall_strict"])),
            ("Answerable questions answered \"no direct answer\"",
             lambda a: f"{a['not_found_answerable']}/{a['answerable']}"),
            ("Citation validity (real chunk, page, verbatim quote)", lambda a: _f(a["citation_validity"])),
            ("Citation precision (cited chunk contains gold evidence)", lambda a: _f(a["citation_precision"])),
            ("Evidence recall (gold evidence cited)", lambda a: _f(a["evidence_recall"])),
            ("Page accuracy of gold-bearing citations", lambda a: _f(a["page_accuracy"])),
            ("Faithfulness (lexically supported claims)", lambda a: _f(a["faithfulness"])),
            ("Uncited claims / claims", lambda a: f"{a['uncited_claims']}/{a['claims']}"),
            ("System verifier support score (mean)", lambda a: _f(a["system_support_score"])),
            ("Abstention on unanswerable (low confidence or no citations)",
             lambda a: _f(a["abstention_unanswerable"])),
            ("Low-confidence rate on answerable", lambda a: _f(a["low_confidence_answerable"])),
            ("Run latency p50 / p95 (ms)", lambda a: f"{_ms(a['latency_ms']['p50'])} / {_ms(a['latency_ms']['p95'])}"),
            ("LLM calls per run (mean)", lambda a: _f(a["llm_calls_mean"], 1)),
            ("Input / output tokens per run (mean)",
             lambda a: f"{_f(a['input_tokens_mean'], 0)} / {_f(a['output_tokens_mean'], 0)}"),
            ("Tool calls per run (mean)", lambda a: _f(a["tool_calls_mean"], 1)),
        ]
        for label, fn in rows:
            lines.append(f"| {label} | " + " | ".join(fn(c["agent"]) for c in agent_cfgs.values()) + " |")
        lines += ["", "### Agent answer-fact recall by question type", "",
                  "| Config | " + " | ".join(TYPES) + " |", "|---|" + "---|" * len(TYPES)]
        for name, c in agent_cfgs.items():
            cells = [_f(c["agent"]["by_type"].get(t, {}).get("answer_fact_recall")) for t in TYPES]
            strict = [_f(c["agent"]["by_type"].get(t, {}).get("answer_fact_recall_strict")) for t in TYPES]
            lines.append(f"| `{name}` | " + " | ".join(cells) + " |")
            lines.append(f"| `{name}` (strict) | " + " | ".join(strict) + " |")
    lines += ["", "See `evaluation/README.md` for metric definitions and known limitations.", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------------------ main


def environment_info() -> dict[str, Any]:
    packages = {}
    for name in ("fastapi", "qdrant-client", "fastembed", "onnxruntime", "anthropic", "openai", "SQLAlchemy"):
        try:
            packages[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            packages[name] = None
    return {"python": platform.python_version(), "platform": platform.platform(terse=True),
            "processor": platform.processor(), "cpu_count": os.cpu_count(), "packages": packages}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--configs", default=",".join(CONFIGS), help=f"comma list from {list(CONFIGS)}")
    parser.add_argument("--ks", default="1,3,5,8", help="cut-offs for retrieval metrics")
    parser.add_argument("--skip-agent", action="store_true", help="retrieval metrics only")
    parser.add_argument("--llm-provider", default="demo", choices=["demo", "anthropic", "openai"])
    parser.add_argument("--llm-model", default=None)
    parser.add_argument("--agent-timeout", type=float, default=300.0)
    parser.add_argument("--out", type=Path, default=EVAL_DIR / "results")
    parser.add_argument("--no-latest", action="store_true", help="do not overwrite results/LATEST.md")
    parser.add_argument("--questions", default=DEFAULT_QUESTIONS,
                        help="question file in evaluation/dataset/ (qa.jsonl = development set, "
                             "qa_holdout.jsonl = held-out set)")
    args = parser.parse_args()
    if not (DATASET_DIR / args.questions).is_file():
        parser.error(f"no such question file: {DATASET_DIR / args.questions}")

    names = [n.strip() for n in args.configs.split(",") if n.strip()]
    unknown = [n for n in names if n not in CONFIGS]
    if unknown:
        parser.error(f"unknown configs: {unknown}")
    key_env = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}.get(args.llm_provider)
    if key_env and not os.environ.get(key_env):
        parser.error(f"--llm-provider {args.llm_provider} requires {key_env} in the environment")
    ks = sorted({int(k) for k in args.ks.split(",")})

    logging.disable(logging.WARNING)
    documents, questions = load_dataset(args.questions)
    texts = {n: d.decode("utf-8") for n, d in documents.items()}
    by_type: dict[str, int] = defaultdict(int)
    for q in questions:
        by_type[q.type] += 1
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    set_name = Path(args.questions).stem
    if args.questions != DEFAULT_QUESTIONS:
        stamp += f"-{set_name}"
    out_dir = args.out / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "ks": ks, "llm_provider": args.llm_provider, "llm_model": args.llm_model,
        "environment": environment_info(),
        "dataset": {"documents": len(documents), "pages": sum(t.count("\f") + 1 for t in texts.values()),
                    "words": sum(len(t.split()) for t in texts.values()), "questions": len(questions),
                    "by_type": dict(by_type), "questions_file": args.questions,
                    "fingerprint": dataset_fingerprint(args.questions)},
        "configs": {},
    }
    retrieval_rows: list[dict[str, Any]] = []
    agent_rows: list[dict[str, Any]] = []

    for name in names:
        cfg = CONFIGS[name]
        print(f"[{name}] {cfg.description}", flush=True)
        started = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix=f"nexus-eval-{name}-", ignore_cleanup_errors=True) as tmp:
            stack = Stack(cfg, Path(tmp), args.llm_provider, args.llm_model)
            try:
                t0 = time.perf_counter()
                docs = stack.ingest(documents)
                ingest_s = time.perf_counter() - t0
                corpus: dict[str, dict[str, Any]] = {}
                for filename, d in docs.items():
                    for ch in stack.chunks(d["id"]):
                        corpus[ch["id"]] = {**ch, "document": filename, "document_id": d["id"]}
                print(f"  ingested {len(docs)} documents -> {len(corpus)} chunks in {ingest_s:.1f}s", flush=True)
                rrows = evaluate_retrieval(stack, cfg, questions, corpus, ks)
                retrieval_rows += rrows
                entry: dict[str, Any] = {**asdict(cfg), "chunks_indexed": len(corpus),
                                         "ingest_seconds": round(ingest_s, 2),
                                         "retrieval": summarize_retrieval(rrows, ks)}
                hr = entry["retrieval"]["hybrid+rerank"]
                print(f"  retrieval: hybrid+rerank R@5={_f(hr['recall'].get('5'))} MRR={_f(hr['mrr'])}", flush=True)
                if cfg.agent and not args.skip_agent:
                    arows = evaluate_agent(stack, cfg, questions, corpus, args.agent_timeout)
                    agent_rows += arows
                    entry["agent"] = summarize_agent(arows)
                    a = entry["agent"]
                    print(f"  agent: {a['completed']}/{a['runs']} completed, fact recall "
                          f"{_f(a['answer_fact_recall'])}, citation validity {_f(a['citation_validity'])}", flush=True)
                else:
                    entry["agent"] = None
            finally:
                stack.close()
        entry["seconds"] = round(time.perf_counter() - started, 1)
        summary["configs"][name] = entry

    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    with (out_dir / "retrieval_per_query.jsonl").open("w", encoding="utf-8") as fh:
        for row in retrieval_rows:
            fh.write(json.dumps(row) + "\n")
    with (out_dir / "agent_per_query.jsonl").open("w", encoding="utf-8") as fh:
        for row in agent_rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    report = render_report(summary)
    (out_dir / "report.md").write_text(report, encoding="utf-8")
    if not args.no_latest:
        latest = "LATEST.md" if args.questions == DEFAULT_QUESTIONS else f"LATEST-{set_name}.md"
        shutil.copyfile(out_dir / "report.md", args.out / latest)
    print(f"\nWrote {out_dir}", flush=True)


if __name__ == "__main__":
    main()
