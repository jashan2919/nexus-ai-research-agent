# NEXUS AI — Research & Knowledge Intelligence Agent

**NEXUS answers questions over your private documents and shows its work.** An agent plans the
research, searches your PDFs, Word files and text files, compares sources, and drafts reports. Every
claim links to the page and passage it came from, and every claim is checked against that passage
before you see it.

![Research workspace: a cross-document comparison with citations and the live agent trace](docs/screenshots/06-workspace-compare.png)

## What it does

- **Document library.**
  - Upload PDF, DOCX or TXT files into collections.
  - Files are validated, extracted, cleaned and split into structure-aware chunks with exact character
    offsets, then embedded and indexed per user.
  - Passages containing prompt-injection attempts are flagged and neutralised.
- **Retrieval.** Semantic (Qdrant), keyword (BM25) and hybrid search fused with Reciprocal Rank
  Fusion. Results are reranked and compressed to their relevant sentences, with optional collection
  or document filters.
- **Autonomous research agent.** A bounded agent loop:
  1. plans the research and decomposes the question;
  2. picks a tool for each sub-question;
  3. assesses the evidence and re-retrieves when it is incomplete;
  4. compares documents and flags contradictions;
  5. summarises;
  6. writes a cited answer;
  7. verifies every claim.

  It has seven tools: `document_search`, `semantic_search`, `keyword_search`, `document_comparison`,
  `summarization`, `report_generation` and `source_verification`.
- **Citations you can check.** Citations are derived from retrieved chunks, never generated. A
  reference to evidence that does not exist is stripped. Each citation opens the exact passage, with
  document, page, section and chunk.
- **Live execution timeline.** Every planning step, tool call, retry and check streams to the browser
  over Server-Sent Events, and can be replayed later.
- **Reports.** Save any run as a research brief and export it as Markdown or PDF.
- **Sessions and history.** Follow-up questions keep context. Every run is kept with its full trace.

### Demo mode: works without an API key

With no LLM key configured, NEXUS uses a deterministic **extractive engine**. Answers are assembled
from verbatim source sentences, each with its citation. The same agent, tools, retrieval and
verification run either way.

Demo answers carry a visible banner, and the engine is labelled throughout the UI, reports and
exports. Add `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` for synthesized answers. The LLM engine uses the
providers' native structured outputs.

## Measured results

From [`evaluation/`](evaluation/README.md), run `20261208-170424`:

- **Corpus:** 8 synthetic documents and 45 questions (40 answerable, 5 unanswerable).
- **Setup:** CPU only, with agent runs on the extractive demo engine.

| Metric | Result |
|---|---|
| Retrieval recall@5, hybrid + heuristic rerank, bge-small embeddings | **1.000** (semantic only: 0.925) |
| nDCG@5 / MRR, same config | 0.916 / 0.894 |
| Citation validity: every citation resolves to a real chunk | **1.000** in all 135 agent runs |
| Page accuracy of citations | 1.000 |
| Answer-fact recall (bge / bge + cross-encoder) | 0.725 / 0.738 |
| Answer-fact recall on **paraphrased** questions | 0.412, the weak spot of extractive mode |
| Faithfulness (lexical support of cited claims) | 0.96 |
| Abstention on unanswerable questions (bge / bge + cross-encoder) | 1.00 / 0.80 |
| Search latency p50, hybrid + rerank, in-process | 52 ms |

These are development-set numbers from a small, author-written corpus. They are useful for comparing
configurations and catching regressions, not as benchmark claims. The
[evaluation README](evaluation/README.md) has the method, every configuration, the failures it caught
and its limitations. **No LLM-path numbers exist yet:** no API key was available when these runs
were made.

## Architecture

```mermaid
flowchart LR
    B[React app] -->|/api · SSE| N[nginx]
    N --> A[FastAPI]
    A --> P[(PostgreSQL)]
    A --> Q[(Qdrant)]
    A --> R[(Redis)]
    R --> W[Celery worker:<br/>ingestion + agent]
    W --> P
    W --> Q
    W -.optional.-> L[Anthropic / OpenAI]
```

- **Backend:** Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic, PostgreSQL, Qdrant, Redis +
  Celery, fastembed (BAAI/bge-small-en-v1.5), pypdf, python-docx, fpdf2, Argon2 and PyJWT.
- **Frontend:** React 19, TypeScript, Vite, Tailwind CSS v4, TanStack Query and React Router.
- **Local mode** swaps in SQLite, embedded Qdrant and in-process workers. The code paths are the same,
  so it needs no setup.

Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the ingestion pipeline, retrieval, the agent
state machine, citation handling, verification and the security model.

## Quick start

### Local, no Docker, no API key

```bash
# Backend (Python 3.11+)
cd backend
python -m venv .venv && source .venv/Scripts/activate   # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m uvicorn app.main:create_app --factory --port 8000

# Frontend (Node 22+), in a second terminal
cd frontend && npm ci && npm run dev
```

1. Open http://localhost:5173 and create an account.
2. Upload the sample documents from [`evaluation/dataset/documents/`](evaluation/dataset/documents/).
   To see the injection defence, also upload [`docs/samples/vendor_memo_q3.txt`](docs/samples/vendor_memo_q3.txt).
3. Ask, for example: *"Do the Helios Ridge annual report and the independent audit agree on the
   battery's round-trip efficiency?"*

### Docker Compose

```bash
cp .env.example .env    # set SECRET_KEY, POSTGRES_PASSWORD, optionally LLM_PROVIDER + key
docker compose up -d --build
# open http://localhost:8080
```

> The compose stack and Dockerfiles have **not** been run by the author; no Docker engine was
> available during development. Everything else was verified locally. See
> [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for configuration, the production checklist and the full
> verification status.

## Security

- **Accounts:** Argon2id password hashing and short-lived HS256 JWTs (algorithm pinned
  server-side), kept in tab-scoped session storage.
- **Isolation:**
  - Ownership is checked on every row. A resource that is someone else's returns 404, the same as one
    that doesn't exist.
  - Every vector search is forced through an owner filter.
  - Isolation tests cover every resource type.
- **Uploads:** an extension allow-list, content-signature checks, size limits, a zip-bomb guard, and
  storage paths that never use the user's file name.
- **Prompt injection:**
  - Instruction-like passages are flagged at ingestion and neutralised before prompting.
  - Evidence goes in code-controlled, untrusted blocks.
  - Tool scope is set by code, never by the model.
- **Rate limiting** on auth, upload, research and search, backed by Redis in production.
- **Secrets** live in environment variables only. They are never sent to the browser, and logs are
  structured JSON with secrets redacted and no document text.
- **HTTP hardening:** strict CSP and security headers, an explicit CORS allow-list, non-root
  containers, and one published port.

## Screenshots

| | |
|---|---|
| ![Landing](docs/screenshots/01-landing.png) Landing | ![Dashboard](docs/screenshots/02-dashboard.png) Dashboard |
| ![Library](docs/screenshots/03-library.png) Library | ![Upload](docs/screenshots/04-upload.png) Upload with live indexing |
| ![Flagged passage](docs/screenshots/05-document-flagged.png) Prompt-injection passage flagged | ![Workspace](docs/screenshots/06-workspace-compare.png) Research workspace: comparison |
| ![Agent run](docs/screenshots/07-agent-run.png) Agent execution timeline | ![Report](docs/screenshots/08-report.png) Report with Markdown/PDF export |
| ![History](docs/screenshots/09-history.png) History | ![Settings](docs/screenshots/10-settings.png) Settings |

## Repository layout

```
backend/        FastAPI app (app/), Alembic migrations, tests (unit + integration), Dockerfile
frontend/       React + TypeScript client, Vitest tests, Dockerfile (nginx)
evaluation/     Dataset, harness, metrics (+ tests) and kept result reports
infrastructure/ nginx site config and security headers
docs/           Architecture, API, deployment, interview guide, screenshots, sample files
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md): how it works and why.
- [API documentation](docs/API_DOCUMENTATION.md): conventions, workflows, SSE and citation formats.
  Interactive OpenAPI is served at `/docs`.
- [Deployment](docs/DEPLOYMENT.md): local mode, Docker Compose, configuration and verification status.
- [Evaluation](evaluation/README.md): method, results and limitations.
- [Contributing](CONTRIBUTING.md): checks and project rules.
- [Project walkthrough](docs/PROJECT_WALKTHROUGH.md): design decisions and trade-offs, explained for
  a technical interview.

## Known limitations

- **LLM path:** the Anthropic and OpenAI paths are covered by mocked-client tests only. They have not
  been run against the live APIs.
- **Demo mode** quotes sentences and does not paraphrase, so it struggles when a question's wording
  differs from the document's.
- **Contradictions:** contradiction detection compares figures heuristically.
- **Accounts:** password change, account deletion and refresh tokens are not implemented. The UI says
  so.
- **Scale:** BM25 is in-process per user scope, which suits personal and team libraries, not millions
  of chunks.

## License

[MIT](LICENSE)
