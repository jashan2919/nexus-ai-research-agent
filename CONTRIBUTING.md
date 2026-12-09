# Contributing to NEXUS AI

Thanks for helping. This guide covers the setup, the checks a change must pass, and the project rules
that keep NEXUS trustworthy. Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first if you are new to
the codebase.

## Setup

Follow [docs/DEPLOYMENT.md §1](docs/DEPLOYMENT.md#1-local-mode-no-docker). In short: a Python 3.11
virtualenv in `backend/.venv` with `requirements-dev.txt`, and `npm ci` in `frontend/`. No external
services or API keys are needed: local mode uses SQLite, embedded Qdrant, inline jobs and the
extractive demo engine.

## Checks to run before opening a pull request

```bash
# Backend: from backend/
.venv/Scripts/python -m pytest              # all tests (Linux/macOS: .venv/bin/python)
.venv/Scripts/python -m pytest -m "not integration"   # unit tests only, fastest
.venv/Scripts/python -m ruff check .        # lint; the root ruff.toml gives the same result from the repo root

# Frontend: from frontend/
npm run typecheck
npm test
npm run build

# Evaluation metrics: from the repository root
backend/.venv/Scripts/python -m pytest evaluation/tests -o addopts=""
```

All of these must pass. CI (`.github/workflows/ci.yml`) runs them on every push and pull request.
It also runs:

- the suite against PostgreSQL, a Qdrant server and Redis;
- an end-to-end smoke test of a running API and Celery worker;
- a Docker Compose build and smoke test;
- the diagram render.

### Running the tests against real services

By default the tests use SQLite, an in-memory Qdrant and inline jobs. To exercise the production
backends, point the suite at running servers:

```bash
export NEXUS_TEST_DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/postgres  # a role that may CREATE DATABASE
export NEXUS_TEST_QDRANT_URL=http://localhost:6333
export NEXUS_TEST_REDIS_URL=redis://localhost:6379/15
.venv/Scripts/python -m pytest
```

- **PostgreSQL:** each test gets a fresh `nexus_test_<random>` database, which is dropped afterwards.
- **Qdrant:** collections get a random prefix and are deleted afterwards.
- **Redis:** the tests in `tests/integration/test_external_services.py` need `NEXUS_TEST_REDIS_URL` and
  are skipped without it.

### Smoke-testing a running deployment

`scripts/smoke_test.py` checks a live stack through its public API, using only the Python standard
library. It:

- checks readiness;
- registers two accounts and uploads a two-page PDF;
- follows a research run over SSE;
- checks that citations match real chunks and pages;
- creates a report;
- checks cross-account isolation;
- optionally (`--demo`) starts a public demo workspace and queries it;
- optionally checks the security headers and rate limiting.

```bash
python scripts/smoke_test.py --base-url http://localhost:8080 --demo --web --rate-limit
```

`--rate-limit` makes enough failed sign-ins to trigger a 429, so don't point it at a deployment
whose limits other people depend on.

If your change touches retrieval, chunking, the agent, the reasoning engines or verification, also run
the evaluation and compare it with the latest report:

```bash
backend/.venv/Scripts/python evaluation/run_eval.py          # a few minutes on CPU
```

## Project rules

These rules are why the product can be trusted. Pull requests that break them will not be merged.

1. **Every query is owner-scoped.**
   - Load user resources with `get_owned()` (`api/deps.py`), which returns 404 for both missing and
     foreign objects.
   - Every vector-store call goes through `_scope_filter`.
   - Tool scopes are set by code, never by model output.
   - Add an isolation test to `tests/integration/test_isolation.py` for every new resource or endpoint.
2. **Citations are derived, never generated.**
   - A citation must resolve to a real chunk through `finalize_citations()`.
   - Do not add code paths that let a model, or any text, create citation metadata.
3. **Uploaded documents are untrusted data.**
   - Document text reaches a model only through `render_evidence()`, which neutralises it, and inside
     `<evidence>` blocks.
   - Never put document text in a system prompt or a tool argument the model can redirect.
4. **No secrets or document content in logs.**
   - Log ids, counts and timings.
   - The logger redacts sensitive keys, but do not rely on that: don't pass document text, prompts,
     tokens or keys to the logger.
5. **No fake features.**
   - A button calls a real endpoint. A number comes from data.
   - Something that isn't implemented is shown as unavailable, not simulated.
   - Demo-mode output stays visibly labelled.
6. **No made-up numbers.**
   - Benchmark figures in docs and UI must come from a kept evaluation report in
     `evaluation/results/`.
   - Never hand-edit a generated report. Re-run the harness and update the prose that cites it.
7. **Keep the agent bounded.**
   - New loops need an explicit maximum.
   - New tools go through `ToolExecutor`, so they get validation, scoping, retries and timeline events
     for free.

## Common changes

### Add an agent tool

1. Subclass `Tool` in `backend/app/tools/`. Set `name`, `description`, `input_model`,
   `output_model` and `phase`. Implement `run(args, ctx)` and, optionally, `summarize(output)`, which
   provides the compact timeline detail.
2. Take the owner, the scope and the services from `ctx`:
   - `ctx.owner_id`;
   - `ctx.resolve_documents()`, which intersects requested documents with the authorised scope;
   - `ctx.container`, for the retriever and settings;
   - `ctx.pool`, for evidence;
   - `ctx.engine`, for reasoning.

   Any query you run yourself, for example through `session_factory()` as the summarization tool
   does, must filter by `ctx.owner_id` and the resolved document ids.
3. Register it in `tools/registry.py`. Then teach the planner or the agent when to call it, in
   `agents/research_agent.py` and the reasoning engines.
4. Test it in `tests/unit/test_tools_and_citations.py`. Cover argument validation, scoping and the
   output shape. Add a timeline label in `frontend/src/lib/steps.ts` if the phase is new.

### Add an LLM provider

Implement the `LLMClient` protocol (`llm/base.py`) using the provider's **native structured output**.
Map its errors to the typed `LLM*Error` classes. Wire it into `llm/factory.py` and
`Settings.available_models()`, and add mocked-client tests next to `tests/unit/test_llm_clients.py`.
Keys are read from settings only, and `GET /settings` may expose only whether a key is configured.

### Change the database schema

Edit the models in `backend/app/models/`, then generate and review a migration:

```bash
cd backend
.venv/Scripts/alembic revision --autogenerate -m "describe the change"
```

Check the generated file by hand, because autogenerate misses some changes (renames, server
defaults). Migrations must work on both SQLite and PostgreSQL. Tests apply all migrations at start-up.

### Frontend

- Server state goes through TanStack Query and the typed client in `src/lib/api.ts`.
- Every data view needs loading, empty and error states.
- Colour is never the only signal: pair it with a label or an icon.
- Keep components accessible: real buttons and links, labelled inputs, visible focus.

## Commits and pull requests

- Keep each pull request focused on one change, and explain what changed and why.
- Note any evaluation deltas, with the run ids.
- Include screenshots for UI changes.
- Never commit `.env`, uploaded documents, `backend/data/` or model caches. They are git-ignored.
