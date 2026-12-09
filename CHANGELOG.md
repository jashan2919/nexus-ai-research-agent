# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased] — first public release

### Core

- **Ingestion:** PDF, DOCX and TXT, with page-accurate, section-aware chunking.
- **Retrieval:** hybrid search (vectors plus BM25, Reciprocal Rank Fusion, reranking, compression)
  in Qdrant.
- **Agent:** a bounded research agent with seven typed tools and a live execution trace over
  Server-Sent Events.
- **Answers:** citation verification and reports exported to Markdown and PDF.
- **Isolation:** per-user, enforced in SQL and in every vector search.
- **Interface:** the React research workspace.
- **Evaluation:** a reproducible harness for retrieval and agent quality.
- **Deployment:** Docker Compose with nginx, PostgreSQL, Qdrant, Redis and Celery.

### Production readiness

- **Public demo.** "Try the live demo" opens a temporary, isolated workspace seeded with nine sample
  documents. It needs no sign-up and no API key, and it has seven suggested questions, each checked
  by an integration test. Settings: `DEMO_ENABLED`, `DEMO_TTL_MINUTES`, `DEMO_MAX_ACTIVE`,
  `RATE_LIMIT_DEMO_PER_MINUTE`. See [docs/DEMO.md](docs/DEMO.md). Migration `0002` adds
  `users.is_demo` and `users.demo_expires_at`.
- **Unsupported answers.** The extractive engine now answers only when a passage covers the
  question's distinctive terms. It also checks that a year in the question appears in the quoted
  passage, and that "how many" and "when" questions get a figure or a date. Otherwise it says
  **No direct answer in the documents** and shows the closest passages as labelled context. The
  trade-off is measured in [evaluation/README.md](evaluation/README.md).
- **Focused summaries.** A summary request about one subject ("Summarize the NTX-401 Phase II trial")
  summarises the documents that subject points to, not the whole library. Sentences repeated across
  documents, such as disclaimers, are left out of summaries.
- **No repeated searches.** Follow-up retrieval no longer repeats a search the agent has already run.
- **Held-out evaluation set** (`evaluation/dataset/qa_holdout.jsonl`: 32 questions, 8 of them
  unanswerable near-misses) and `run_eval.py --questions`. Reports also show a strict answer-fact
  recall, which gives a "no direct answer" reply no credit even when its related passages contain
  the fact.
- **GitHub Actions CI:**
  - lint and tests for the backend and frontend;
  - the suite against PostgreSQL, a Qdrant server and Redis;
  - an end-to-end smoke test against uvicorn plus Celery;
  - a Docker Compose build and smoke test;
  - diagram rendering.
- **Smoke test.** `scripts/smoke_test.py` checks any running deployment.
- **Tests against real services.** `NEXUS_TEST_DATABASE_URL`, `NEXUS_TEST_QDRANT_URL` and
  `NEXUS_TEST_REDIS_URL` run the test suite against them. Tests no longer read the developer's
  environment variables or `.env` files.
- **Backend image** runs as a numeric non-root UID (10001), with an exec-form health check.
- **Repository files:** `SECURITY.md`, `CODE_OF_CONDUCT.md`, issue and pull-request templates, and
  Dependabot configuration.

### Fixes from the code audit

- **Verification fails closed.** A failed LLM review of doubtful claims used to pass silently. Now
  the answer says which claims went unreviewed and confidence drops a level. If verification
  cannot run at all, confidence is low.
- **Footnote markers.** A source's own markers such as "[2]" are stripped from evidence and quotes,
  so they are never read as citations.
- **On-topic research answers.** Research-mode facets quote only documents about the question's
  subject.
- **Long documents.** Summaries sample each document evenly to its end, instead of reading only its
  first chunks.
- **Non-English text.** Keyword search, sentence splitting and answer checks handle accented,
  Cyrillic, Greek and CJK text.
- **Structured outputs.** A model field named like a JSON Schema keyword (for example `title` or
  `format`) is no longer dropped from the strict schema.
- **Database connections.** The live-trace stream no longer holds a pooled connection for its whole
  duration.
- **Login rate limits.** Login and demo limits now apply per client address. nginx now overwrites
  `X-Forwarded-For`, so a client cannot choose the address that is limited.
- **Celery logs.** Worker logs now keep the app's format and request ids.
- **Limits and logging.** DOCX files have caps on total and XML size, and SQL parameters are kept
  out of database error logs.
- **Docker.** The API image has a writable home and bakes in the embedding model
  (`PRELOAD_EMBEDDING_MODEL`). The worker has a real health check. CI reports Compose and
  smoke-test failures as annotations.

### Fixes from the second audit

- **Bad input gets a 422.** A NUL character in any text, a blank collection or session name, and an
  `offset` or `page` above 2147483647 used to cause a 500 or store an empty name. They now return
  `validation_failed`, and a value the database still refuses returns `invalid_input`.
- **Request id on every error.** A 500 from an unexpected failure now carries `X-Request-ID` and the
  security headers, like every other response.
- **Lost and abandoned jobs.** An upload or run whose queue message cannot be sent is marked failed
  instead of staying pending. Each job is claimed atomically, so a duplicate delivery does nothing.
  With Celery, a sweep re-queues jobs that waited too long and fails jobs that stopped mid-way or
  never started (`JOB_*` settings). Redis keeps its queue on a volume (append-only file).
- **nginx after an API restart.** nginx resolves the API's address again while it runs, so it no
  longer sends requests to an old container address.
- **Planner.** Sub-question ids are always unique.
- **Citations.** Sources cited only in summary facts or report findings are kept in the answer's
  source list.
- **DOCX pages.** A blank page no longer shifts the page numbers of later pages.
- **Evidence ranking.** Results from different searches are scored on one scale before they are
  merged, so an unreranked keyword score no longer outranks a reranked one.
- **Bylines and letterheads.** The demo engine no longer quotes "Prepared by …" lines or a
  letterhead under the title as an answer. A question about who prepared a document still gets
  the byline.
- **Long lists in the UI.** Sessions, runs and reports load 50 at a time with "Load more", and the
  research document picker searches all indexed documents on the server. Before, only the newest
  200 of each could be reached.
- **Demo indexing banner.** The banner and its polling stop when no document is pending or
  processing. Before, a failed or deleted sample document kept both going for good.
- **Demo expiry time.** `GET /auth/me` sent the demo workspace's expiry without a timezone when the
  database was SQLite, and browsers read it as local time. In India the banner showed a time 5.5
  hours early and "(expired)" right after the demo started.

### Security scans and dependency upgrades

- `pip-audit` and `npm audit` find no known vulnerabilities in the pinned dependencies.
  `setuptools` is now pinned to 84.2.1; the 65.5.0 that a new Python 3.11 venv starts with has
  published advisories.
- Dependabot upgrades, each checked with the type-check, the tests, the build and a click-through
  of the app in a browser: `react-router` 8.5.3, `jsdom` 31.0.1, `@testing-library/jest-dom`
  8.0.0 and `@types/node` 26.6.11. The frontend image builds with Node 26 and serves with
  `nginx-unprivileged` 1.31; CI now uses Node 26 as well.
- The API image stays on Python 3.11: the tests, the evaluation and CI all run on it. Moving to
  3.13 should change CI and the image together.

### HTTPS for a single server

- `docker-compose.https.yml` puts Caddy in front of the stack. Caddy gets and renews a Let's
  Encrypt certificate for `SITE_ADDRESS`, and the web container stops publishing 8080.
- nginx takes the client address from Caddy's `X-Forwarded-For`, and trusts it only from Caddy's
  fixed address. Without this, every visitor would share one rate-limit bucket.
- CI builds and runs the Compose stack on x86-64 and on arm64. On both it runs the smoke test
  through Caddy, and checks HSTS, that 8080 is closed, and that nginx sees the client address,
  not Caddy's or a spoofed one.
