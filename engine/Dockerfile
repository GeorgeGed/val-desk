# VAL Desk engine: Cloud Run service `val-desk` (scripts/deploy.sh builds this with --source).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY app.py ./
COPY desk/ desk/
COPY news/ news/
COPY data/ data/
# Card fonts (copied in by scripts/deploy.sh, never committed) and the white logo for desk/graphics.py.
COPY assets/ assets/

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin desk
USER desk

# Cloud Run sets PORT. One process: the 9-minute Firestore lock keeps ticks apart across instances.
CMD exec uvicorn app:app --host 0.0.0.0 --port "${PORT:-8080}" --proxy-headers --forwarded-allow-ips="*" \
    --no-access-log --timeout-graceful-shutdown 10
