# NEXUS AI API / worker image.
# The same image runs the FastAPI server (default command) and the Celery worker
# (docker-compose overrides the command). Python 3.11 matches the version the test
# suite and evaluation were run with.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data \
    FASTEMBED_CACHE_PATH=/models \
    APP_ENV=production \
    LOG_JSON=true

WORKDIR /app

# Dependencies first so code changes do not invalidate the (large) dependency layer.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini .
COPY alembic ./alembic
COPY app ./app

# Unprivileged runtime user; /data holds uploads (and SQLite/embedded Qdrant when no
# external services are configured), /models caches downloaded embedding models.
# A fixed numeric UID lets orchestrators verify the user is not root (e.g. runAsNonRoot).
RUN groupadd --system --gid 10001 nexus \
    && useradd --system --uid 10001 --gid nexus --home-dir /app nexus \
    && mkdir -p /data /models && chown -R nexus:nexus /data /models
USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4).status == 200 else 1)"]

# Migrations run once here (AUTO_MIGRATE is disabled in compose so the worker never races them).
# --proxy-headers makes the per-IP rate limiter see the client address forwarded by nginx.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
