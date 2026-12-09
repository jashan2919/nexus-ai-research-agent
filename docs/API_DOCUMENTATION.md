# API documentation

- **Base URL:** `/api/v1`. In the Docker deployment it is served on the same origin as the web app,
  for example `http://localhost:8080/api/v1`. When the API runs on its own, it is at
  `http://localhost:8000/api/v1`.
- **Interactive reference:** the running server publishes OpenAPI at `/docs` (Swagger UI), `/redoc`
  and `/openapi.json`. They are generated from the code, so they are always complete. This page is the
  guided tour: conventions, workflows and the formats that OpenAPI does not describe well (errors,
  citations, the event stream).

The JSON examples below are **real responses** captured from a local server in demo mode. Ids are
shortened and long text is cut with "…".

## Conventions

### Authentication

All endpoints need a bearer token except `/health`, `/health/ready`, `POST /auth/register`,
`POST /auth/login`, `GET /auth/demo` (whether the public demo is on) and `POST /auth/demo` (start a
demo workspace):

```http
Authorization: Bearer <access_token>
```

- Tokens are HS256 JWTs that expire after `ACCESS_TOKEN_EXPIRE_MINUTES` (120 by default).
- There is no refresh token. The client signs in again when a request returns 401.

### Isolation

- Every resource belongs to the user who created it.
- A resource that does not exist and one that belongs to someone else both return **404**, so ids
  cannot be probed.
- Lists, search and research only ever see the caller's own documents. Naming another user's document
  id in `document_ids` returns 400.

### Errors

Every error uses one envelope:

```json
{
  "error": {
    "code": "validation_failed",
    "message": "Request validation failed",
    "request_id": "eead53a745b14c72b3891392cc40febc",
    "details": [{ "loc": ["body", "query"], "msg": "String should have at least 1 character", "type": "string_too_short" }]
  }
}
```

| Status | `code` examples | When |
|---|---|---|
| 400 | `bad_request` | A semantically invalid request, e.g. foreign `document_ids`, or a chunk overlap above half the chunk size |
| 401 | `unauthenticated` | Missing, invalid or expired token, or wrong credentials |
| 404 | `not_found` | The resource does not exist or is not yours |
| 409 | `conflict` | The email or collection name is already taken, or the state does not allow the action (e.g. a report on an unfinished run) |
| 413 | `payload_too_large` | The upload exceeds `MAX_UPLOAD_MB` |
| 415 | `unsupported_media_type` | The extension is not allowed, or the content does not match it |
| 422 | `validation_failed` | Schema validation failed; `details` lists each field. This includes a blank name or title, a NUL character in any text, and an `offset` or `page` above 2147483647 |
| 422 | `invalid_input` | The database refused a value the schema let through (out of range, or characters it cannot store) |
| 429 | `rate_limited` | Too many requests; see the `Retry-After` header |
| 500 | `internal_error` | Unexpected failure; the message is generic and details stay in the server log |
| 503 | `service_unavailable` | A dependency is down (readiness), or the LLM provider is unavailable |

Every response carries an `X-Request-ID` header, including a 500 from an unexpected failure, and a
client can send its own. The same id appears in the error body and in the server's logs.

### Rate limits

Limits apply per user (or per client IP before sign-in) and per minute:

| Bucket | Default | Setting |
|---|---|---|
| `POST /auth/register`, `POST /auth/login` | 10 | `RATE_LIMIT_AUTH_PER_MINUTE` |
| `POST /auth/demo` | 3 | `RATE_LIMIT_DEMO_PER_MINUTE` |
| `POST /documents` | 30 | `RATE_LIMIT_UPLOAD_PER_MINUTE` |
| `POST /research/runs` | 20 | `RATE_LIMIT_RESEARCH_PER_MINUTE` |
| `POST /search` | 240 | `RATE_LIMIT_DEFAULT_PER_MINUTE` |

### Pagination

List endpoints take `limit` (1–200, default 50) and `offset`. `GET /documents` also returns `total`;
the others return a plain array, so a page shorter than `limit` is the last one. `GET /collections`
is not paged: it returns every collection.

## Endpoints at a glance

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness |
| GET | `/health/ready` | Readiness: database, vector store and queue |
| POST | `/auth/register` | Create an account and receive a token (201) |
| POST | `/auth/login` | Exchange credentials for a token |
| GET | `/auth/me` | Current user |
| GET | `/auth/demo` | Whether the public demo is on, its lifetime, sample documents and suggested questions |
| POST | `/auth/demo` | Start a temporary demo workspace with sample documents and receive its token (201) |
| GET, POST | `/collections` | List collections with document counts / create one |
| PATCH, DELETE | `/collections/{id}` | Rename, describe or recolour / delete (its documents are kept, unassigned) |
| POST | `/documents` | Upload PDF, DOCX or TXT (multipart); queued for indexing (202) |
| GET | `/documents` | List; filters `collection_id`, `status`, `q`; `limit`, `offset` |
| GET, PATCH, DELETE | `/documents/{id}` | Details / move to a collection / delete with its chunks, vectors and file |
| POST | `/documents/{id}/reindex` | Re-extract, re-chunk and re-embed (202) |
| GET | `/documents/{id}/chunks` | Inspect indexed chunks; `page`, `flagged_only`, `limit`, `offset` |
| GET | `/documents/{id}/file` | Download the original |
| POST | `/search` | Semantic, keyword or hybrid search |
| POST | `/research/runs` | Start an agent run (202) |
| GET | `/research/runs` | List runs; `status`, `limit`, `offset` |
| GET, DELETE | `/research/runs/{id}` | Result, citations and steps / delete |
| POST | `/research/runs/{id}/cancel` | Cancel a queued or running run |
| GET | `/research/runs/{id}/events` | Server-Sent Events: the live execution timeline |
| GET | `/conversations` | Research sessions; `q`, `limit`, `offset` |
| GET, PATCH, DELETE | `/conversations/{id}` | Session with its runs / rename / delete |
| GET, POST | `/reports` | List / create a report from a completed run (201) |
| GET, DELETE | `/reports/{id}` | Report with Markdown and citations / delete |
| GET | `/reports/{id}/export?format=md\|pdf` | Download as Markdown or PDF |
| GET, PUT | `/settings` | Your preferences and the server's capabilities / update preferences |
| GET | `/dashboard` | Workspace statistics and recent activity |

## Workflow walkthrough

### 1. Register or sign in

```bash
curl -s http://localhost:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email": "you@example.com", "password": "a-long-passphrase-42", "full_name": "You"}'
```

The password must be at least 10 characters and include a letter and a digit. Register returns 201;
login returns 200 with the same body:

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIs…",
  "token_type": "bearer",
  "expires_in": 7200,
  "user": { "id": "b187b8ab-…", "email": "you@example.com", "full_name": "You", "created_at": "2026-12-08T14:57:11.298004Z",
            "is_demo": false, "demo_expires_at": null }
}
```

A wrong password returns 401 with `{"error": {"code": "unauthenticated", "message": "Incorrect email or password", …}}`.
The same message is used whether or not the email exists.

**Or start a demo workspace.** `POST /auth/demo` takes no body. It returns 201 with the same token
body for a new, isolated account (`"is_demo": true`, `"demo_expires_at"` set) whose sample documents
are already queued for indexing. Its token expires with the workspace (`DEMO_TTL_MINUTES`). After that,
every request returns 401 and the workspace is deleted. Other responses:

- 404 when the server has `DEMO_ENABLED=false`;
- 503 when `DEMO_MAX_ACTIVE` workspaces are in use;
- 429 beyond `RATE_LIMIT_DEMO_PER_MINUTE`.

See [DEMO.md](DEMO.md).

```bash
curl -s -X POST http://localhost:8000/api/v1/auth/demo
```

### 2. Upload a document

```bash
curl -s http://localhost:8000/api/v1/documents -H "Authorization: Bearer $TOKEN" \
  -F file=@helios_ridge_independent_audit_2024.txt -F collection_id=<optional collection id>
```

- **Response:** 202 with a `DocumentOut` whose `status` is `pending`. Indexing continues in the
  background: `pending → processing → indexed` (or `failed`, with `error_message`). Poll
  `GET /documents/{id}`; the web app polls while anything is in progress.
- **Validation:** the file is checked by extension *and* content. A PDF must start with `%PDF-`, a DOCX
  must start with the zip signature, and a TXT must not look binary. The size limit is
  `MAX_UPLOAD_MB`. Files that pass this check but cannot be parsed end in `failed` with a reason.
- **Fields worth knowing on `DocumentOut`:**
  - `page_count`, `chunk_count`, `token_count`, `processing_ms`;
  - `chunk_size` and `chunk_overlap`: the settings this document was chunked with;
  - `embedding_model`, plus `reindex_required` when the server now uses a different model;
  - `flagged_chunk_count`: passages containing instruction-like text, treated as untrusted.

### 3. Search

```bash
curl -s http://localhost:8000/api/v1/search -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"query": "battery round-trip efficiency", "mode": "hybrid", "top_k": 2}'
```

| Field | Type | Default | Notes |
|---|---|---|---|
| `query` | string, 1–1000 | required | |
| `mode` | `semantic` \| `keyword` \| `hybrid` | `hybrid` | Hybrid fuses both with Reciprocal Rank Fusion |
| `top_k` | 1–50 | 8 | |
| `collection_id` | id | none | Restrict to one collection |
| `document_ids` | id list, ≤ 100 | none | Restrict to these documents (yours only) |
| `rerank` | bool | true | Applies the server's reranker (`heuristic`, `cross-encoder` or `none`) |

```json
{
  "query": "battery round-trip efficiency",
  "mode": "hybrid",
  "reranker": "heuristic",
  "results": [
    {
      "chunk_id": "c18c97cc-…",
      "document_id": "a16e297b-…",
      "document_name": "helios_ridge_independent_audit_2024.txt",
      "chunk_index": 1,
      "page_start": 2,
      "page_end": 2,
      "section": "Availability and Reliability",
      "text": "Availability and Reliability\n\nThe audit verified plant availability of 98.4 percent…",
      "score": 0.933954,
      "semantic_score": 0.654358,
      "keyword_score": 6.502241,
      "semantic_rank": 2,
      "keyword_rank": 4,
      "fused_score": 0.03175403,
      "rerank_score": 0.933954,
      "injection_flag": false
    }
  ],
  "timings_ms": { "embed": 37.97, "vector_search": 13.19, "keyword_search": 55.45, "rerank": 20.66, "total": 151.45 },
  "candidate_counts": { "semantic": 28, "keyword": 11, "fused": 28 },
  "embedding_model": "fastembed:BAAI/bge-small-en-v1.5"
}
```

Every result exposes its per-stage scores and ranks, so a ranking can be explained. That is how the
evaluation computes retrieval metrics.

### 4. Run the research agent

```bash
curl -s http://localhost:8000/api/v1/research/runs -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"question": "What round-trip efficiency did the independent audit measure?", "mode": "answer"}'
```

| Field | Type | Notes |
|---|---|---|
| `question` | string, 3–4000 | required |
| `mode` | `auto` \| `answer` \| `research` \| `compare` \| `summarize` | `auto` lets the planner decide. `research` adds a structured report; `compare` forces a cross-document comparison; `summarize` forces executive summaries. |
| `conversation_id` | id | Continue a session. Earlier turns become context for follow-up questions. Omit it to start a new session. |
| `collection_id`, `document_ids` (≤ 50) | | Scope. Default: all of your indexed documents. |
| `provider`, `model` | | Override your saved engine. A provider without a server key, or an unknown model, falls back to the server default and finally to `demo`. The run's `provider` and `model` fields show what was actually used. |
| `top_k` (1–25), `rerank`, `compress` | | Override your saved retrieval settings for this run |

The response is 202 with the run in `queued` state, a new `conversation_id` if none was given, and the
engine that will be used:

```json
{ "id": "19b114b1-…", "conversation_id": "97e78815-…", "status": "queued", "mode": "answer", "provider": "demo", "model": "extractive-demo", … }
```

### 5. Follow the run live (SSE)

```bash
curl -N http://localhost:8000/api/v1/research/runs/$RUN_ID/events -H "Authorization: Bearer $TOKEN"
```

```text
retry: 2000

id: 1
event: step
data: {"seq": 1, "step_key": "planning-1", "phase": "planning", "status": "started", "title": "Understanding the question and planning the research", "tool": null, "detail": {}, "duration_ms": null, "created_at": "2026-12-08T17:13:43.119785Z"}

id: 2
event: step
data: {"seq": 2, "step_key": "planning-1", "phase": "planning", "status": "completed", "title": "Planned a factual investigation", "tool": null, "detail": {"engine": "extractive-demo", "question_type": "factual", "needs_comparison": false, "needs_summary": false, "documents_in_scope": 9, …}, "duration_ms": 8, …}

id: 3
event: step
data: {"seq": 3, "step_key": "decomposition-2", "phase": "decomposition", "status": "completed", "title": "Decomposed into 1 sub-question", "detail": {"subtasks": [{"id": "S1", "question": "…", "tool": "document_search", "query": "round trip efficiency independent audit measure", …}]}, …}

…

event: done
data: {"status": "completed"}
```

- **Events:**
  - `step`: one agent step. A step usually appears twice, as `started` and then as
    `completed`/`failed`, under the same `step_key`.
  - `done`: the run finished, with its final status.
  - `error`: the run was deleted.
  - `timeout`: the stream's time limit was reached; reconnect to continue.
  - Comment lines (`: keep-alive`) are sent while idle.
- **Phases:** `planning`, `decomposition`, `tool_selection`, `retrieval`, `analysis`, `comparison`,
  `summarization`, `generation`, `verification`, `report`, `final`. `tool` names the agent tool when a
  step is a tool call.
- **Resuming:** pass `?after=<seq>` or the standard `Last-Event-ID` header and only newer steps are
  sent.
- **Browsers:** `EventSource` cannot send an `Authorization` header. Use a fetch-based reader instead,
  as the web app does (`frontend/src/lib/sse.ts`).

### 6. Read the result

`GET /research/runs/{id}` returns the run, every recorded step (`steps`) and the result:

```json
{
  "status": "completed",
  "confidence": "medium",
  "support_score": 0.873,
  "latency_ms": 1166,
  "tool_calls": 2,
  "llm_calls": 0,
  "answer_markdown": "> **Demo mode — extractive answer.** No LLM provider is configured, …\n\nInclude auxiliary loads when reporting battery round-trip efficiency. [1] Battery management system records indicate a round-trip efficiency of 84.1 percent over the period April to December 2024, lower than the 86.4 percent reported by the operator. [2]",
  "citations": [
    {
      "ref": 1,
      "evidence_ref": 2,
      "chunk_id": "ae3664cf-…",
      "document_id": "a16e297b-…",
      "document_name": "helios_ridge_independent_audit_2024.txt",
      "page_start": 2,
      "page_end": 2,
      "char_start": 2142,
      "char_end": 2483,
      "chunk_index": 2,
      "section": "Recommendations",
      "quote": "… 3. Include auxiliary loads when reporting battery round-trip efficiency.\n4. Commission a lightning protection study…",
      "score": 0.707,
      "injection_flag": false
    }
  ],
  "result": { "plan": {…}, "key_points": […], "limitations": […], "follow_up_questions": […], "assessments": {…}, "comparison": null, "summary": null, "verification": {…}, "sources": […], "evidence_count": 6, "engine": "extractive-demo", "demo_mode": true, "usage": {…} },
  …
}
```

- **How citations work:** each `[n]` in `answer_markdown` matches the citation with `ref: n`. The
  citation resolves to a real chunk: `char_start` and `char_end` are offsets into the document's
  cleaned text, and the page range is derived from them. Markers that referenced unknown evidence were
  removed before the answer was stored, so every marker resolves.
- **`result.verification`** scores every cited claim (`supported`, `partially_supported`,
  `unsupported`) and lists uncited factual sentences. `support_score` is the mean support score of the
  cited claims, from 0 to 1. Each claim's score blends lexical overlap with its cited chunk and
  embedding similarity; see [ARCHITECTURE.md §5](ARCHITECTURE.md#verification-toolssource_verificationpy).
- **`result.comparison`** is set when the run compared documents. It holds per-aspect positions for
  each document, an agreement label (`agree`, `differ`, `partial` or `insufficient`), and detected
  contradictions.
- **Demo-mode answers** begin with a visible banner, as shown above. `provider` is `demo` and
  `llm_calls` is 0.

### 7. Save and export a report

```bash
curl -s http://localhost:8000/api/v1/reports -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"run_id": "'$RUN_ID'"}'
curl -s "http://localhost:8000/api/v1/reports/$REPORT_ID/export?format=pdf" -H "Authorization: Bearer $TOKEN" -o report.pdf
```

- **Content:** a report is built from the stored run with no further model call. It holds the answer,
  key findings, the comparison (if any), limitations and a numbered source list. Each source shows
  document, pages, section, chunk and the sentence the report cites.
- **Formats:** `format=md` returns `text/markdown`, and `format=pdf` returns `application/pdf`.
- **Errors:** creating a report for a run that has not completed returns 409.

### 8. Preferences

`GET /settings` returns your preferences (`user`) and what the server supports (`server`):

- `server.providers_configured` says *whether* each provider has a key. Keys themselves are never
  returned.
- `server.available_models` lists the models you may select.

`PUT /settings` takes any subset of:

| Field | Range |
|---|---|
| `llm_provider`, `llm_model` | A configured provider and one of its models; the provider is required whenever the model changes |
| `search_mode` | `semantic` \| `keyword` \| `hybrid` |
| `top_k` | 1–25 |
| `rerank_enabled`, `compression_enabled` | bool |
| `chunk_size` | 128–1500 tokens |
| `chunk_overlap` | 0–400 tokens, at most half of `chunk_size` |

Chunking changes apply to documents uploaded or re-indexed afterwards.

## Health

- `GET /health` returns 200 while the process is up. The Docker health check uses it.
- `GET /health/ready` checks the database, the vector store and (with Celery) Redis. It returns
  `{"status": "ready", "checks": {…}}`, or 503 with `"status": "degraded"` and the failing check set
  to `false`.
