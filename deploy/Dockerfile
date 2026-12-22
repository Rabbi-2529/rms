# RMS web + API (Django, served by Daphne for HTTP and WebSockets).
# Build from the repository root:  docker build -f deploy/Dockerfile -t rms .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
# postgresql-client: pg_dump for `manage.py backup`
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client \
    && apt-get clean \
    && useradd --create-home --uid 1000 rms

WORKDIR /app
COPY backend/requirements.txt backend/requirements-ai.txt ./
RUN pip install -r requirements.txt
# Optional extras: docker build --build-arg WITH_AI=1 --build-arg WITH_SENTRY=1 ...
ARG WITH_AI=0
ARG WITH_SENTRY=0
RUN if [ "$WITH_AI" = "1" ]; then pip install -r requirements-ai.txt; fi \
    && if [ "$WITH_SENTRY" = "1" ]; then pip install "sentry-sdk>=2"; fi

COPY backend/ ./
COPY deploy/entrypoint.sh /entrypoint.sh
COPY deploy/jobs.sh /app/jobs.sh
RUN chmod +x /entrypoint.sh /app/jobs.sh \
    && mkdir -p /app/media /app/staticfiles /app/backups \
    && chown -R rms:rms /app

USER rms
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health/', timeout=4).status == 200 else 1)"
ENTRYPOINT ["/entrypoint.sh"]
CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "--proxy-headers", "config.asgi:application"]
