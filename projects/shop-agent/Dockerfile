# The API with the chat widget. Build from the repo root (the project depends on packages/):
#   docker build -f projects/shop-agent/Dockerfile .
# or, from this folder, `docker compose up`.

FROM node:26-alpine AS widget
WORKDIR /widget
COPY projects/shop-agent/widget/package.json projects/shop-agent/widget/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY projects/shop-agent/widget ./
RUN npm run build


FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.12-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# Dependencies first, so code edits do not reinstall them.
COPY pyproject.toml uv.lock ./
COPY packages/llm-core/pyproject.toml packages/llm-core/
COPY packages/shop-core/pyproject.toml packages/shop-core/
COPY projects/shop-agent/pyproject.toml projects/shop-agent/
RUN uv sync --frozen --no-dev --package shop-agent --no-install-workspace

COPY packages/llm-core packages/llm-core
COPY packages/shop-core packages/shop-core
COPY projects/shop-agent/policies projects/shop-agent/policies
COPY projects/shop-agent/data projects/shop-agent/data
COPY projects/shop-agent/src projects/shop-agent/src
COPY projects/shop-agent/widget/demo.html projects/shop-agent/widget/
COPY --from=widget /widget/dist projects/shop-agent/widget/dist
RUN uv sync --frozen --no-dev --package shop-agent


FROM python:3.12-slim
RUN useradd --create-home --uid 1000 app \
    && mkdir /data && chown app /data
COPY --from=build --chown=app /app /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    SHOP_AGENT_DB_PATH=/data/chats.db
WORKDIR /app/projects/shop-agent
USER app
EXPOSE 8002
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --start-interval=1s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8002/health', timeout=3)"]
ENTRYPOINT ["python", "-m", "shop_agent"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8002"]
