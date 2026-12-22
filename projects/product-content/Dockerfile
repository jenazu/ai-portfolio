# The API. Build from the repo root (the project depends on packages/):
#   docker build -f projects/product-content/Dockerfile .
# or, from this folder, `docker compose up`.

FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.12-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# Dependencies first, so code edits do not reinstall them.
COPY pyproject.toml uv.lock ./
COPY packages/llm-core/pyproject.toml packages/llm-core/
COPY packages/shop-core/pyproject.toml packages/shop-core/
COPY projects/product-content/pyproject.toml projects/product-content/
RUN uv sync --frozen --no-dev --package product-content --no-install-workspace

COPY packages/llm-core packages/llm-core
COPY packages/shop-core packages/shop-core
# Not the whole folder: the dashboard has its own image.
COPY projects/product-content/brand-voice.md projects/product-content/
COPY projects/product-content/data projects/product-content/data
COPY projects/product-content/src projects/product-content/src
RUN uv sync --frozen --no-dev --package product-content


FROM python:3.12-slim
RUN useradd --create-home --uid 1000 app \
    && mkdir /data && chown app /data
COPY --from=build --chown=app /app /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PRODUCT_CONTENT_DB_PATH=/data/proposals.db
WORKDIR /app/projects/product-content
USER app
EXPOSE 8001
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --start-interval=1s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=3)"]
ENTRYPOINT ["python", "-m", "product_content"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8001"]
