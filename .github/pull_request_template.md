## What and why

<!-- What changes, and the problem it solves. Link the issue if there is one. -->

## How it was tested

<!-- Commands you ran and their results. Say what you did not test. -->

- [ ] `ruff check backend evaluation scripts` and `pytest` in `backend/`
- [ ] `npm run typecheck`, `npm test` and `npm run build` in `frontend/` (if the frontend changed)
- [ ] A migration, if the schema changed, and `alembic check` reports no drift
- [ ] `python evaluation/run_eval.py` before and after, if retrieval or answer generation changed; the numbers are quoted below

## Checklist

- [ ] No secrets, API keys or private document text in code, tests, fixtures or logs
- [ ] New endpoints and queries are scoped to the current user (see `backend/tests/integration/test_isolation.py`)
- [ ] Documentation updated where behaviour or configuration changed
- [ ] Anything not implemented is labelled as unavailable in the UI, not faked
