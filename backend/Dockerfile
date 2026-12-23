# Production image for the API and the worker (same image, different command).
# Development uses docker-compose.yml, which mounts the source and adds --reload.

FROM python:3.14-slim AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
WORKDIR /build
# The exact versions the test suite passed with (scripts/lock_requirements.py)
COPY requirements.lock .
# Wheels only: nothing is compiled, so the runtime image needs no compiler
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --only-binary=:all: --no-deps -r requirements.lock

FROM python:3.14-slim
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_ENV=production \
    LOG_FORMAT=json \
    STORAGE_LOCAL_PATH=/data/storage \
    WEB_CONCURRENCY=2
RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --home /app --shell /usr/sbin/nologin app
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY --chown=root:root . .
# The code is read-only for the app user. Writable: uploaded files and retrained models
# (retrained models are lost on redeploy unless that directory is a volume; see DEPLOYMENT.md).
RUN mkdir -p /data/storage && chown app:app /data/storage app/ml/saved_models
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/live', timeout=4).status == 200 else 1)"
# --proxy-headers: client IPs (rate limits, audit log) come from the reverse proxy's X-Forwarded-For.
# Only trust it from the proxy: set FORWARDED_ALLOW_IPS to the proxy's address or network.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY} --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\" --no-server-header"]
