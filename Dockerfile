FROM python:3.13-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    VIRTUAL_ENV=/opt/venv

RUN python -m venv "$VIRTUAL_ENV"
ENV PATH="$VIRTUAL_ENV/bin:$PATH"

WORKDIR /build
COPY pyproject.toml README.md ./
COPY workers/crawler/src ./workers/crawler/src
RUN pip install .

FROM python:3.13-slim AS runtime

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN addgroup --system crawler && adduser --system --ingroup crawler crawler

COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
COPY --chown=crawler:crawler alembic.ini scrapy.cfg ./
COPY --chown=crawler:crawler workers/crawler/migrations ./workers/crawler/migrations

USER crawler
ENTRYPOINT ["market-crawler"]
CMD ["run-scheduled"]
