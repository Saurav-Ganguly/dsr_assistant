FROM python:3.12.10-slim-bookworm AS builder

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:0.9.21 /uv /usr/local/bin/uv

ENV UV_LINK_MODE=copy
ENV UV_NO_CACHE=1

COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# Bake the embedding model into the image so the first request is not cold.
ENV HF_HOME=/app/models/hf
COPY app/config.py ./app/config.py
RUN mkdir -p /app/models && \
    uv run python -c "from sentence_transformers import SentenceTransformer; from app import config; SentenceTransformer(config.EMBED_MODEL, revision=config.EMBED_MODEL_REVISION)"

FROM python:3.12.10-slim-bookworm

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/models /app/models

ENV PATH="/app/.venv/bin:$PATH"
ENV HF_HOME=/app/models/hf
ENV HF_HUB_OFFLINE=1
ENV DSR_ROOT=/app/deploy_data
ENV PORT=8080

COPY app/ ./app/
COPY web/ ./web/
COPY scripts/ ./scripts/
COPY data/chroma/ ./data/chroma/
COPY data/page_index.db ./data/page_index.db
COPY deploy_data/ ./deploy_data/

EXPOSE 8080

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
