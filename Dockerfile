FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app
COPY scripts ./scripts
COPY docker/entrypoint.sh /entrypoint.sh

RUN useradd --create-home --uid 10001 wensa && chmod +x /entrypoint.sh && chown -R wensa /app
USER wensa

ENTRYPOINT ["/entrypoint.sh"]
CMD ["python", "-m", "app"]
