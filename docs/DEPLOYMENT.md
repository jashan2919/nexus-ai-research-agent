# Deployment guide

NEXUS runs in two shapes with the same code:

| | Local mode | Docker Compose |
|---|---|---|
| Use for | Development, demos, evaluation | A production-style single host |
| Services | One Python process + Vite | nginx, API, Celery worker, PostgreSQL, Redis, Qdrant |
| Storage | SQLite + embedded Qdrant under `DATA_DIR` | Docker volumes |
| Verified by the author | **Yes**: test suite, evaluation, manual UI testing | **No**: no Docker engine was available (see [§3](#3-verification-status)) |

## 1. Local mode (no Docker)

Requirements: Python 3.11+, Node.js 22+.

```bash
# Backend
cd backend
python -m venv .venv
source .venv/Scripts/activate          # Windows (Git Bash); Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m uvicorn app.main:create_app --factory --port 8000

# Frontend (second terminal)
cd frontend
npm ci
npm run dev                            # http://localhost:5173, proxies /api to :8000
```

- **Defaults:** with no `.env`, the backend uses:
  - SQLite and embedded Qdrant under `backend/data`;
  - inline background workers;
  - `EMBEDDING_PROVIDER=fastembed`: BAAI/bge-small-en-v1.5 as a quantized ONNX model, about 65 MB,
    downloaded on first use and then cached. The optional cross-encoder reranker adds about 88 MB.
  - the extractive demo engine, which needs no LLM key.
- **Secret key:** without `SECRET_KEY` a random key is generated at start-up, so sessions end when the
  server restarts. Set one in `.env` to keep sessions across restarts.
- **Fully offline:** set `EMBEDDING_PROVIDER=hash`. It is lexical-only, but needs no download.
- **First run:** register an account and upload the synthetic documents in `evaluation/dataset/documents/`.
  To see the prompt-injection defence, also upload `docs/samples/vendor_memo_q3.txt`; its flagged
  passage appears with a shield icon.

To serve the production build locally instead of the dev server, run `npm run build`, then
`npm run preview`, which listens on :4173 and also proxies `/api`.

### Configuration

Every setting is an environment variable. It is read from the process environment, or from a `.env`
file at the repository root or in `backend/`. The annotated template is
[`.env.example`](../.env.example). The most important ones:

| Variable | Default | Notes |
|---|---|---|
| `SECRET_KEY` | ephemeral (dev only) | **Required in production**, ≥ 32 characters. Signs JWTs. |
| `LLM_PROVIDER` | `demo` | `demo`, `anthropic` or `openai` |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` | none | Read only by the backend; never sent to the browser or logged |
| `ANTHROPIC_MODEL`, `ANTHROPIC_MODELS` | `claude-opus-5-5` | Default model, and the list users may choose from |
| `OPENAI_MODEL`, `OPENAI_MODELS` | `gpt-5-mini` | Same, for OpenAI |
| `EMBEDDING_PROVIDER` | `fastembed` | `hash` \| `fastembed` \| `openai`. Changing it marks existing documents for re-indexing. |
| `RERANKER` | `heuristic` | `heuristic` \| `cross-encoder` \| `none` |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | 350 / 60 | Server defaults; users can override them in Settings |
| `INJECTION_POLICY` | `redact` | `redact` neutralises instruction-like passages before prompting; `flag` keeps them but marks them untrusted |
| `MAX_UPLOAD_MB` | 25 | Keep nginx's `client_max_body_size` (30m) above it |
| `RATE_LIMIT_*_PER_MINUTE` | 10 auth / 30 upload / 20 research / 240 default | Per user, or per IP before sign-in |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | 120 | |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allow-list. Not needed behind the bundled nginx, which serves one origin. |
| `DATABASE_URL` | SQLite in `DATA_DIR` | e.g. `postgresql+psycopg://user:pass@host:5432/nexus` |
| `QDRANT_URL` | embedded | e.g. `http://qdrant:6333` |
| `TASK_BACKEND` / `REDIS_URL` | `inline` / none | `celery` requires `REDIS_URL`. Redis then also backs the rate limiter. |
| `AUTO_MIGRATE` | `true` | Runs `alembic upgrade head` at start-up |
| `LOG_JSON` / `LOG_LEVEL` | `true` / `INFO` | JSON logs with request ids. Set `LOG_JSON=false` for readable local logs. |

With `APP_ENV=production`, start-up fails rather than running unsafely when `SECRET_KEY` is short or
missing, or when the selected LLM provider has no key.

## 2. Docker Compose

```bash
cp .env.example .env
# edit .env: SECRET_KEY, POSTGRES_PASSWORD, PUBLIC_ORIGIN, and optionally LLM_PROVIDER + key
python -c "import secrets; print(secrets.token_urlsafe(48))"   # a good SECRET_KEY

docker compose up -d --build
docker compose ps            # wait until api is "healthy"
open http://localhost:8080   # or WEB_PORT
```

What the stack does ([`docker-compose.yml`](../docker-compose.yml)):

| Service | Image | Role |
|---|---|---|
| `web` | `frontend/Dockerfile` (nginx-unprivileged) | Serves the built app with strict security headers; proxies `/api`, `/docs` and the SSE stream to `api`. **The only published port.** |
| `api` | `backend/Dockerfile` | Runs `alembic upgrade head`, then uvicorn with `--proxy-headers`, so rate limits see the real client IP. The health check calls `/api/v1/health`. |
| `worker` | same image | Celery worker for the `ingestion` and `research` queues (`WORKER_CONCURRENCY`, default 2). Starts after `api` is healthy, so migrations have run. |
| `postgres` | `postgres:17-alpine` | Relational data (`postgres-data` volume) |
| `redis` | `redis:7.4-alpine` | Job broker and rate-limit counters. Persistence is disabled, so nothing in it is durable. |
| `qdrant` | `qdrant/qdrant:v1.20.3` | Vectors (`qdrant-data` volume) |

The `uploads` and `models` volumes are shared by `api` and `worker`. Uploaded originals are written by
the API and read by the worker, and the embedding model is downloaded once.

### Production checklist

- **TLS.** nginx listens on plain HTTP (8080). Put it behind a TLS-terminating proxy or load
  balancer, and set `PUBLIC_ORIGIN` to the public `https://` URL.
- **Secrets.** Keep `.env` out of version control (it is git-ignored). For anything beyond one host,
  use your platform's secret store.
- **LLM provider.** Set `LLM_PROVIDER` and its key. Users can then pick from `ANTHROPIC_MODELS` or
  `OPENAI_MODELS` in Settings. Without a key, the app stays in labelled demo mode.
- **Backups.** Back up three volumes: `postgres-data` (users, documents, runs, reports),
  `qdrant-data` (vectors, which can be rebuilt by re-indexing) and `uploads` (the originals, which
  cannot be rebuilt).
- **Logs.** Containers write JSON lines to stdout. Ship them with your log driver. Secrets are
  redacted at the source, and document text is never logged.
- **Scaling.**
  - **API:** the API is stateless. Rate limits live in Redis, and SSE progress is read from the
    database, so any replica can serve any stream.
  - **Workers:** scale workers for ingestion and research throughput.
  - **BM25:** each process keeps its own keyword index cache.
- **Upgrades.** Run `docker compose up -d --build`. The API applies migrations before serving.
- **API docs.** `/docs`, `/redoc` and `/openapi.json` are proxied publicly. Remove that `location`
  block in `infrastructure/nginx/default.conf` if you don't want them exposed.

### Troubleshooting

| Symptom | Check |
|---|---|
| `api` never becomes healthy | `docker compose logs api`. Look for a missing `SECRET_KEY`, an unreachable database, or a migration error. |
| Uploads stay "Queued" | `docker compose logs worker`. Is the worker running and connected to Redis? |
| Uploads fail with 413 | `MAX_UPLOAD_MB` must stay below nginx's `client_max_body_size` (30m) |
| Live timeline only updates every few seconds | Something between the browser and nginx is buffering SSE. The UI falls back to polling and says so. |
| Every user hits 429 at once | The API is not seeing client IPs. Keep `--proxy-headers`, and make sure your outer proxy sets `X-Forwarded-For`. |
| Search results are poor after changing `EMBEDDING_PROVIDER` | Re-index the documents marked "reindex" in the library |

## 3. Verification status

This is what was actually exercised during development:

| Area | Status |
|---|---|
| Backend unit and integration tests (134), on SQLite + embedded Qdrant + inline jobs | ✅ Pass. Includes Alembic migrations, which run at start-up in every test. |
| Frontend type-check, unit tests (40) and production build | ✅ Pass |
| Evaluation harness, end to end through the public API | ✅ Run; results in `evaluation/results/` |
| Full UI flows in a browser, on the production build with the nginx CSP applied by a small local server (`infrastructure/nginx/security-headers.conf`) | ✅ Done; screenshots in `docs/screenshots/` |
| Anthropic / OpenAI clients | ⚠️ Tested against mocked SDK clients only, never against the live APIs (no keys were available) |
| PostgreSQL, Qdrant server, Redis, Celery | ⚠️ Not exercised. The code paths are shared with local mode, but these backends were not run. |
| `docker compose`, both Dockerfiles, the nginx config | ⚠️ **Not built or run.** No Docker engine was available. Treat the first `docker compose up` as a test and check `docker compose logs`. |
