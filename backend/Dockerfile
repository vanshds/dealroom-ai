# Production image. Build from the repository root:  docker build -f backend/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY backend/requirements.txt .
RUN pip install -r requirements.txt

COPY backend/ .
# seed data (company universe csv) lives at /data/reference, where app.db.seed looks for it
COPY data/reference /data/reference

RUN useradd --system --uid 10001 --no-create-home app && mkdir -p /data/documents && chown -R app /app /data/documents
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:'+__import__('os').environ.get('PORT','8000')+'/api/v1/health', timeout=4).status == 200 else 1)"

# apply migrations, then serve (no --reload in production)
# PORT and WEB_CONCURRENCY are set by small hosts (e.g. Render); SEED_ON_START=1 loads the company list where there is no shell.
CMD ["sh", "-c", "alembic upgrade head && python -m app.portfolio.recover_runs && { [ \"$SEED_ON_START\" != 1 ] || python -m app.db.seed; } && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-2} --proxy-headers --forwarded-allow-ips='*'"]
