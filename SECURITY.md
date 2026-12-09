# Security policy

## Reporting a vulnerability

Please report security problems privately through GitHub: open the repository's **Security** tab and
choose **Report a vulnerability**. Do not open a public issue for a vulnerability.

Include:

- what an attacker can do;
- the steps or a request that reproduces it;
- the commit or version you tested.

Reports are acknowledged as soon as a maintainer sees them. Fixes are released with an advisory that
credits the reporter, unless they prefer otherwise.

## Supported versions

Only the latest commit on the default branch receives security fixes.

## What the application protects

| Area | Protection | Where |
|---|---|---|
| Passwords | Argon2id hashing; one error message whether or not the email exists | `backend/app/core/security.py` |
| Sessions | HS256 JWTs with the algorithm pinned server-side; `SECRET_KEY` of at least 32 characters required in production; tokens kept in tab-scoped `sessionStorage` | `backend/app/core/security.py`, `frontend/src/lib/auth.tsx` |
| Isolation | Every row is owner-checked, and someone else's resource returns 404; every vector search carries an owner filter | `backend/app/api/deps.py`, `backend/app/rag/retriever.py`, `backend/tests/integration/test_isolation.py` |
| Uploads | Extension allow-list, content-signature checks, size limit, zip-bomb guard, generated storage paths | `backend/app/services/storage.py`, `backend/app/rag/parsing.py` |
| Prompt injection | Instruction-like passages are flagged at ingestion and neutralised before prompting; evidence is fenced as untrusted data; tool scope is set by code | `backend/app/rag/injection.py`, `backend/app/agents/evidence.py`, `backend/app/agents/prompts.py` |
| Abuse | Per-user or per-IP rate limits on auth, demo starts, uploads, research and search, backed by Redis | `backend/app/core/rate_limit.py` |
| Secrets | Environment variables only; never sent to the browser; redacted from structured logs, which never contain document text | `backend/app/core/config.py`, `backend/app/core/logging.py` |
| HTTP | Strict CSP and security headers, explicit CORS allow-list, non-root containers, one published port | `infrastructure/nginx/` |

## Known limitations

- **No token revocation.** Signing out discards the token in the browser, but a stolen token stays
  valid until it expires (`ACCESS_TOKEN_EXPIRE_MINUTES`, default 120). Rotating `SECRET_KEY` invalidates
  every token.
- **Login limits are per address.** Sign-in, registration and demo starts are limited per client IP
  address, not per account, so an attacker with many addresses is not slowed down on one account.
- **Rate limiting fails open.** If Redis is unreachable, requests are allowed rather than refused. This
  is logged.
- **Proxy trust.** The backend image trusts `X-Forwarded-For` from any address so that the per-IP
  limits see real clients behind nginx. nginx overwrites the header with the address it received the
  connection from, so a client cannot choose its own value. This holds only while the API is reachable
  solely through nginx, as in the Compose stack: never publish port 8000 directly. If another proxy
  or load balancer sits in front of nginx, configure nginx's realip module to trust that proxy only.
- **Prompt-injection detection** is pattern-based. It reduces the risk; it does not remove it. An LLM
  can still be misled by text the patterns miss, but tool scope and document access are enforced in
  code regardless of what the model says.
- **Public demo** workspaces are real accounts with a fixed lifetime. If an LLM provider key is
  configured, demo visitors can spend it. See [docs/DEMO.md](docs/DEMO.md#running-a-public-demo).
