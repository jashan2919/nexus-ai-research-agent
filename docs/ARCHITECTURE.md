# Architecture

This document explains how NEXUS AI is put together and why. For endpoint details see
[API_DOCUMENTATION.md](API_DOCUMENTATION.md); for running it see [DEPLOYMENT.md](DEPLOYMENT.md).

## 1. System overview

```mermaid
flowchart LR
    B[Browser<br/>React + TypeScript] -->|one origin; TLS ends in front| N[nginx<br/>static files + reverse proxy]
    N -->|/api/*  ·  SSE unbuffered| A[FastAPI API]
    A -->|SQL| P[(PostgreSQL<br/>users, documents, chunks,<br/>runs, steps, reports)]
    A -->|vectors, owner-filtered| Q[(Qdrant)]
    A -->|enqueue jobs · rate-limit counters| R[(Redis)]
    R --> W[Celery worker<br/>ingestion + research]
    W --> P
    W --> Q
    W -->|optional| L[LLM provider<br/>Anthropic / OpenAI]
    A -. writes and serves originals .- V[(uploads volume)]
    W -. reads uploads .- V
```

- Only nginx publishes a port. The API, the worker, Postgres, Redis and Qdrant sit on the internal
  Docker network.
- nginx serves the built React app and proxies `/api`. The browser therefore talks to a single
  origin, and production needs no CORS.
- The API and the worker run from the same image. The API accepts work, and the worker does the slow
  parts: document ingestion and agent runs.

### Two infrastructure modes, one code path

| Concern | Local mode (default, zero setup) | Production mode (`docker compose`) |
|---|---|---|
| Relational DB | SQLite file under `DATA_DIR` | PostgreSQL 17 (`DATABASE_URL`) |
| Vector store | Embedded Qdrant (`QdrantClient(path=…)`) | Qdrant server (`QDRANT_URL`) |
| Background jobs | `InlineDispatcher`: bounded thread pool in the API process | `CeleryDispatcher`: Redis broker, separate worker |
| Rate limiting | In-memory sliding window | Redis fixed-window counters, shared by every process |
| Migrations | `AUTO_MIGRATE=true` at start-up | `alembic upgrade head` in the API container before it starts |

The job bodies (`process_document`, `run_research`), the agent and the API are identical in both
modes. Only the dispatcher and the storage backends change. That is why the local test suite and the
evaluation exercise the same logic that production runs.

### When a job is lost (`services/jobs.py`)

- **Queue down at submit time.** If the job message cannot be sent, the upload or run is marked
  failed with `QUEUE_UNAVAILABLE` at once, instead of showing "Queued" for good.
- **Duplicate delivery.** A job claims its row with a conditional update (pending → processing,
  queued → running). A second delivery of the same message finds nothing to claim and does nothing.
- **Lost or abandoned work (Celery mode).** The API runs a sweep every `JOB_SWEEP_INTERVAL_SECONDS`.
  It re-queues jobs that waited longer than `JOB_REQUEUE_AFTER_MINUTES`, fails jobs that stopped
  mid-way for longer than `JOB_STALE_AFTER_MINUTES` (a worker that died), and fails jobs still
  waiting after `JOB_GIVE_UP_AFTER_HOURS`. Redis keeps queued messages in an append-only file on a
  volume, so a Redis restart loses at most about a second of writes.
- In local mode jobs live in the API process, so at start-up unfinished documents are re-queued and
  interrupted runs are marked failed.

## 2. Backend layout (`backend/app`)

| Package | Responsibility |
|---|---|
| `api/` | FastAPI routers (`routes/*.py`), dependencies (`deps.py`: current user, ownership checks, rate limits) |
| `core/` | Settings (`config.py`), JWT + Argon2 (`security.py`), error types, structured logging with redaction, request-ID/security-header middleware, rate limiters |
| `database/`, `models/` | SQLAlchemy 2 engine/session and ORM models; schema migrations live in `backend/alembic/` |
| `schemas/` | Pydantic request/response models (the API contract) |
| `rag/` | Parsing, cleaning, chunking, prompt-injection detection, embeddings, Qdrant store, BM25, retriever, reranker, compression |
| `tools/` | The seven agent tools and the `ToolExecutor` that is the only way to run them |
| `agents/` | The research agent (state machine), reasoning engines (LLM and extractive), evidence pool and citation handling, event recorder, prompts |
| `llm/` | Anthropic and OpenAI clients behind one `LLMClient` protocol, with native structured outputs |
| `services/` | Service container, ingestion pipeline, storage, task dispatch, reports (Markdown/PDF), user preferences |
| `worker/` | Celery app and tasks; each worker process builds one service container |

### Data model

`users` 1─1 `user_settings` · `users` 1─n `collections` 1─n `documents` 1─n `chunks` ·
`users` 1─n `conversations` 1─n `research_runs` 1─n `agent_steps` · `research_runs` 1─n `reports` ·
`conversations` 1─n `messages`.

Every user-owned table carries `owner_id`, and every query filters on it (see §7). Each chunk stores
its exact character offsets (`char_start`, `char_end`) and page range in the cleaned document text.
That is what makes citations checkable.

## 3. Document ingestion

```mermaid
flowchart LR
    U[POST /documents] --> V{validate}
    V -->|ext + magic bytes,<br/>size, binary check| S[store original<br/>uploads/owner/doc_id.ext]
    S --> J[202 Accepted<br/>status = pending]
    J -.job.-> X[extract<br/>pypdf · python-docx · text]
    X --> C[clean] --> K[chunk] --> I[injection scan] --> E[embed] --> Q[(Qdrant upsert<br/>payload: owner_id, document_id…)]
    Q --> D[status = indexed]
```

1. **Validation, synchronous.** The file is rejected (415 or 413) unless all of these hold:
   - the extension is `.pdf`, `.docx` or `.txt`;
   - the content signature matches the extension (`%PDF-`, the `PK\x03\x04` zip header, or non-binary
     text);
   - the streamed size stays within `MAX_UPLOAD_MB`.

   The original is stored under `UPLOAD_DIR/<owner_id>/<document_id>.<ext>`. The user-supplied file
   name is never used as a path component, which rules out path traversal.
2. **Extraction.** `pypdf` extracts PDFs page by page. `python-docx` extracts DOCX, with a zip-bomb
   guard that rejects more than 200 MB uncompressed. TXT files are decoded, and form-feed characters
   become page breaks.
3. **Cleaning.** Unicode is NFKC-normalised, invisible and control characters are removed, words
   hyphenated across line breaks are rejoined, and whitespace is collapsed. Paragraph structure is
   kept.
4. **Chunking** (`rag/chunking.py`) is structure-aware:
   - Text is split into headings and sentences.
   - Sentences are packed greedily up to `chunk_size` tokens.
   - A new chunk starts early at a section heading.
   - Consecutive chunks overlap by whole sentences up to `chunk_overlap`.
   - Each chunk's text is an **exact slice** of the document text, and its page range is derived from
     the offsets.

   Chunk size and overlap come from per-user settings (128–1500 and 0–400 tokens), and each document
   records the values it was chunked with.
5. **Injection scan.** Chunks containing instruction-like text aimed at an AI system are flagged
   (`chunks.injection_flag`). The UI shows a shield icon and a filter. See §7.
6. **Embedding and indexing.** Vectors are upserted to Qdrant with `owner_id`, `document_id`,
   `collection_id` and the chunk id in the payload.
   - The embedding provider is set by `EMBEDDING_PROVIDER`: `hash`, `fastembed` (BAAI/bge-small-en-v1.5)
     or `openai`.
   - Each document records which embedding model indexed it. When the server model changes, the UI
     offers a re-index.

A failure at any step marks the document `failed` with a user-safe message. Document text is never
logged.

## 4. Retrieval (`rag/retriever.py`)

```
query ─┬─ embed → Qdrant top-N (owner filter) ─────────┐
       └─ BM25 over the owner's chunks in scope ───────┴─ Reciprocal Rank Fusion (k=60) → rerank → top-k → compress
```

- **Semantic search:** Qdrant similarity search with a mandatory `owner_id` filter, plus optional
  collection or document filters.
- **Keyword search:** BM25 over chunk text read from the relational DB for the same scope. The index
  is cached per scope and keyed by a corpus signature, so it is rebuilt only when the user's documents
  change.
  - Words are runs of Unicode letters (`rag/text.py`), folded to lower case without accents, so
    "Café" matches "cafe" and Cyrillic or Greek text is searchable. Chinese, Japanese and Korean runs
    are indexed as overlapping character pairs, because they have no spaces between words.
  - There is no stemming and the stopword list is English.
- **Hybrid search:** both lists (`retrieval_candidate_k`, 30 each) are fused with RRF.
- **Reranking** is set by `RERANKER`:
  - `heuristic` (default) blends fusion rank, query-term coverage, phrase matches and semantic
    similarity.
  - `cross-encoder` uses a local ONNX ms-marco MiniLM. It is slightly more accurate but much slower on
    CPU: the evaluation measured a median of about 2.9 s per search, against 52 ms with the heuristic
    reranker.
  - `none` skips reranking.
- **Join-back:** vector hits are joined to `chunks` and `documents`, again filtered by owner and by
  `status = indexed`. A deleted or half-indexed document can never surface.
- **Contextual compression** (`rag/compression.py`):
  - It keeps only the sentences of each chunk that relate to the query, plus one sentence of context.
  - Kept sentences are **verbatim**, gaps are marked with "…", and the total is capped by
    `context_token_budget` (3,500 tokens).
  - Quotes therefore stay exact, and citations stay verifiable.

`POST /search` exposes the same retriever directly, so the UI and the evaluation can measure retrieval
without involving the agent.

## 5. The research agent

### Control flow

The agent (`agents/research_agent.py`) is a **bounded state machine owned by code**. Within each step,
the reasoning engine decides *what* to do: which sub-questions to ask, which tool to use, whether the
evidence is sufficient. Code decides the order, the limits and the scope.

```mermaid
flowchart TD
    P[1 · Plan<br/>question type, intent] --> D[2 · Decompose<br/>≤ 5 sub-questions, each with a tool + query]
    D --> R[3 · For each sub-question:<br/>run tool → assess evidence]
    R -->|insufficient and follow-ups left| F[follow-up retrieval<br/>≤ 2 per sub-question]
    F --> R
    R --> C{needs comparison?}
    C -->|yes| CMP[4 · DocumentComparison<br/>per document × aspect]
    C -->|no| S
    CMP --> S{needs summary?}
    S -->|yes| SUM[5 · Summarization]
    S -->|no| G
    SUM --> G[6 · Generate answer<br/>from a token-budgeted evidence set]
    G --> V[7 · SourceVerification<br/>claim by claim]
    V --> REP{research mode?}
    REP -->|yes| RG[8 · ReportGeneration]
    REP -->|no| FIN
    RG --> FIN[9 · Finalize citations<br/>renumber · drop invalid refs]
```

- **Limits:** `AGENT_MAX_SUBTASKS` is 5, `AGENT_MAX_FOLLOWUPS` is 2 per sub-question and
  `AGENT_TOOL_RETRIES` is 2. Together they guarantee termination and a predictable cost.
- **Cancellation:** the agent checks for cancellation between steps.
- **Empty retrieval:** if nothing relevant is retrieved, the agent returns an explicit "not found in
  your documents" answer at low confidence. It does not guess.

### Tools (`tools/`)

| Tool | What it does |
|---|---|
| `document_search` | Hybrid retrieval (semantic + BM25, RRF, rerank, compression) |
| `semantic_search` | Vector-only retrieval, used for paraphrased follow-ups |
| `keyword_search` | BM25-only retrieval, used for exact names, codes and figures |
| `document_comparison` | Gathers evidence per document and per aspect, aligns positions, flags numeric disagreement as contradictions |
| `summarization` | Samples chunks evenly from the start to the end of each document, keeps the passages the question points at, and writes a cited executive summary. Under a tight budget it thins the middle of the longest document first |
| `report_generation` | Turns grounded findings into a structured, cited report (sections, findings, contradictions, limitations) |
| `source_verification` | Scores each cited claim against the chunk it cites; reports uncited factual sentences |

`ToolExecutor` (`tools/base.py`) is the only way to run a tool. For every call it:

- rejects unknown tool names, so a planner cannot invent actions;
- validates the arguments against the tool's Pydantic input model;
- **intersects the requested document scope with the run's authorised scope**, where owner isolation
  is injected by code and is never an argument the model can set;
- retries transient failures with exponential backoff;
- emits start, finish, retry and failure events for the timeline;
- logs the tool name, timing and outcome, but never document content.

### Reasoning engines (`agents/reasoning.py`)

There is one interface with two implementations, selected per run from the user's settings and what
the server has configured:

- **`LLMReasoningEngine`** for Anthropic or OpenAI.
  - Every call uses native structured outputs: Anthropic `output_config.format` and OpenAI
    `response_format` with a strict JSON schema derived from the Pydantic model. The output shape is
    therefore enforced by the API rather than requested in prose.
  - Evidence goes in code-generated `<evidence ref="n" …>` blocks that the system prompt declares
    untrusted.
  - Truncation (`max_tokens`) and refusals become typed errors and are never parsed as answers.
- **`ExtractiveReasoningEngine`**, the demo mode used when no key is configured.
  - It is deterministic and needs no LLM. Answers are assembled from **verbatim sentences**, each
    carrying the citation of the chunk it came from.
  - Confidence is coverage-based: the share of the question's content terms found in quoted sentences.
    `high` also requires quotes from at least two documents.
  - In research mode it adds facet sections: key findings, risks and limitations, supporting figures
    and main themes. A facet quotes only documents that answered a main section or that cover the
    question's subject, so an answer about one trial does not pick up risks from an unrelated
    document. Facets do not count toward confidence.
  - The UI, the reports and the exports label it "Extractive demo (no LLM)" everywhere, so it is never
    mistaken for synthesis.

### Evidence and citations (`agents/evidence.py`)

Citations are *derived*, never generated:

1. Every retrieved chunk enters an `EvidencePool` with a stable reference number. Duplicates across
   tool calls are merged.
2. For synthesis, `select()` takes the best item per sub-question first, for coverage, then fills by
   score up to the token budget. Scores are put on one 0–1 scale first (`relevance()`): reranker
   scores as they are, otherwise each search's fused scores divided by its best one. A keyword
   search's raw BM25 score would otherwise outrank every reranked passage.
3. The engine may only write markers such as `[3]` that refer to numbers it was given. A document's
   own footnote markers (for example "[2]" in a paper) are stripped from evidence before it reaches
   the engine and from quoted sentences, so they cannot be mistaken for citations.
4. `finalize_citations()` renumbers markers in order of first appearance. **Unknown numbers are
   stripped and recorded as `invalid_refs`.** Every remaining marker maps to a real chunk, with its
   document id, page range, character offsets, section and quote.

The evaluation checks this end to end: citation validity was 1.000 in every configuration.

### Verification (`tools/source_verification.py`)

For each sentence carrying a marker, verification computes:

```
lexical  = share of the claim's content terms present in the cited chunk
semantic = cosine(embed(claim), embed(chunk))
support  = 0.6·lexical + 0.4·max(semantic, 0)        (best of the cited chunks)
verdict  = supported ≥ 0.55 > partially_supported ≥ 0.30 > unsupported
```

Factual-looking sentences without a marker are reported as `uncited`. With an LLM configured and
`AGENT_VERIFY_WITH_LLM=true`, claims that are not fully supported get an LLM-as-judge second opinion,
recorded as `method="llm"`. Its verdict feeds the support score on the same scale as the lexical
check. The run's **support score** is shown on every answer.

Verification fails closed:

- If the LLM review errors, the lexical and semantic verdicts stand, the output records
  `llm_review="failed"`, the answer gets a limitation saying which claims went unreviewed, and
  confidence drops one level.
- If verification cannot run at all, the answer says its claims were not checked against their
  sources, and confidence is `low`.

## 6. Live execution timeline (SSE)

- **Recording:** `EventRecorder` writes each step to `agent_steps` in its own short transaction. A
  step holds its kind, title, tool, status, timing and sanitised detail.
- **Streaming:** `GET /research/runs/{id}/events` polls that table and streams new rows as
  `event: step`, with `id: <seq>`. It sends `event: done` when the run ends, a `: keep-alive` comment
  while idle, and `event: timeout` after the stream's time limit.
- **Resuming:** `?after=` or `Last-Event-ID` resumes without duplicates. Any API process can serve
  the stream, whichever worker runs the agent.
- **Client:** the browser uses a fetch-based SSE parser (`frontend/src/lib/sse.ts`), not
  `EventSource`, so it can send the `Authorization` header. If the stream drops, the UI keeps
  refreshing by polling and says so.
- **nginx:** the events location turns off proxy buffering and allows a 1-hour read timeout.

## 7. Security model

| Requirement | Implementation |
|---|---|
| Password hashing | Argon2id (`argon2-cffi`). Hashes are upgraded on login when parameters change. A dummy hash equalises timing for unknown emails. |
| Authentication | HS256 JWT with `sub`, `iat`, `exp`, `jti` and `type`, all required on decode. The algorithm is pinned server-side and the token's `alg` is not trusted. Expiry defaults to 120 minutes. |
| Password policy | At least 10 characters, with a digit and a letter. Checked client-side and enforced server-side. |
| Token storage | `sessionStorage`, scoped to the tab and cleared when it closes. Any 401 signs the tab out. |
| User isolation (SQL) | Every route loads resources through ownership-checked helpers. A resource owned by someone else returns **404**, not 403, so its existence is not leaked. |
| User isolation (vectors) | Every Qdrant search and delete goes through `_scope_filter`, which always adds an `owner_id` condition. No code path queries without it. Results are joined back to SQL with the owner filter applied again. |
| No cross-user retrieval | The agent's tool scope is set by code from the run's owner. Integration tests (`test_isolation.py`) check that, for another user, documents, chunks, files, runs, event streams, conversations (read, rename, delete, continue), collections (update, delete, upload into, move into, scope a search or run to) and reports (read, export, delete) all return 404. They also check that lists, all three search modes and dashboard counts come back empty, that requests naming foreign document ids are rejected, and that the vector store filters by owner even when a vector carrying another user's document id is planted. |
| File validation | Extension allow-list, content signature, binary sniffing for TXT, streamed size limit (413), zip-bomb guard, owner-scoped storage paths. |
| Rate limiting | Per user, or per IP when anonymous, applied to auth (10/min), upload (30/min), research (20/min) and search. Returns 429 with `Retry-After`. |
| Input validation | Pydantic models on every request, with bounded lengths, counts and ranges. 422 responses use one error envelope. |
| Prompt injection | Detection at ingestion; neutralisation before prompting (`INJECTION_POLICY=redact`, or `flag`); escaping of evidence delimiters; evidence declared untrusted in the system prompt; and capability isolation, since the model never controls scope or ids. |
| Secrets | Read only from environment variables. Production refuses to start without a 32+ character `SECRET_KEY`, or without the key for the selected provider. `GET /settings` reports only *whether* each provider is configured. |
| No keys in the frontend | The browser only ever calls the NEXUS API. LLM calls happen server-side. |
| Logging | JSON logs with a request ID. Keys matching password, secret, token, api_key, authorization or cookie are redacted. Tools log names and timings, never document text. |
| Errors | One envelope: `{"error": {"code", "message", "request_id", "details"}}`. Unhandled exceptions return a generic 500 and are logged with their stack trace server-side only. |
| HTTP headers | The API sends `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and a restrictive CSP. nginx adds a strict CSP for the app (`script-src 'self'`, no inline scripts), COOP and a Permissions-Policy. |
| CORS | `CORS_ORIGINS` is an explicit allow-list. The compose deployment is same-origin. |
| Containers | Non-root users in both images. Only the web container publishes a port. |

## 8. Frontend (`frontend/src`)

- **Stack:** React 19, TypeScript, Vite and Tailwind CSS v4. Server state lives in TanStack Query and
  routing uses React Router 7.
- **Pages:** Landing, Login/Register, Dashboard, Library (plus a per-document page with chunk
  inspection), Upload, Research Workspace (sessions with follow-ups), Agent Run (the execution
  timeline), Reports (plus a report page with exports), History and Settings.
- **`lib/api.ts`:** a typed client with one `ApiError` type. It also carries upload progress (XHR)
  and the 401 sign-out hook.
- **`lib/sse.ts`:** the incremental `text/event-stream` parser with resume support.
- **`lib/citations.ts`:** links `[n]` markers in answers to the source panel. Clicking a marker
  highlights the passage, and the passage shows document, page, section and chunk.
- **States:** every data view has loading skeletons, empty states and error states with retry.
  Features the server lacks, such as LLM providers without a key, are shown as unavailable and are not
  selectable.

## 9. Design decisions and trade-offs

- **Code-owned control flow rather than a free-running ReAct loop.** The agent cannot loop forever,
  call an unknown tool or widen its own scope. Every step is observable. The cost is less flexibility
  on unusual questions.
- **Derived citations.** The model never writes citation metadata. It can only reference evidence
  numbers, and unknown numbers are stripped. Invented sources are impossible by construction. A wrong
  claim attached to a *real* source is still possible, which is what verification is for.
- **The relational DB is the source of truth.** Qdrant stores vectors and filter fields. Text,
  offsets and status come from SQL, joined on every query.
- **A demo engine that needs no key.** Reviewers can run the whole product offline. It is extractive,
  so it cannot invent content, and it is labelled everywhere.
- **Same image and same code paths locally and in production.** This keeps the test suite and the
  evaluation honest about what production runs.

## 10. Known limitations

- **Docker:** no Docker engine was available in the development environment, so the Compose stack is
  verified only in CI. There the images build, all six containers become healthy, and the smoke
  test passes through nginx. It has not been deployed to a live server. Everything else was
  verified locally (see [DEPLOYMENT.md](DEPLOYMENT.md)).
- **Languages:** search, verification and the extractive engine handle any Unicode text, but there is
  no stemming, the stopword list is English, and the default embedding model (`bge-small-en-v1.5`)
  is English-only, so semantic search in other languages is weak. The evaluation set is English, so
  none of this is measured; a test with one Russian document is the only check.
- **LLM path:** the Anthropic and OpenAI paths are covered by unit and integration tests against
  mocked SDK clients. They have not been exercised against the live APIs, and no LLM-path benchmark
  numbers exist.
- **Extractive mode** cannot bridge vocabulary gaps. For example, a question about "energy output" does
  not match a document that says "exported … MWh". Abstention on unanswerable questions also depends
  on lexical overlap.
- **Contradiction detection** in the comparison tool is heuristic: it compares numbers within an
  aspect. It is labelled as such in answers.
- **Chunk section labels** come from the chunk's first heading, so a sentence late in a chunk can show
  the previous section's heading.
- **Accounts:** password change, account deletion and refresh tokens are not implemented. Settings
  says so.
- **Scale:** the BM25 index is built in-process per user scope. That suits personal libraries;
  corpora with millions of chunks would need a search engine.
