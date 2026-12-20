# Build from the repo root (the project depends on packages/llm-core):
#   docker build -f projects/workflow-automation/Dockerfile .
# or, from this folder, `docker compose up`.

FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.12-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# Dependencies first, so code edits do not reinstall them.
COPY pyproject.toml uv.lock ./
COPY packages/llm-core/pyproject.toml packages/llm-core/
COPY projects/workflow-automation/pyproject.toml projects/workflow-automation/
RUN uv sync --frozen --no-dev --package workflow-automation --extra sheets \
    --no-install-workspace

COPY packages/llm-core packages/llm-core
COPY projects/workflow-automation projects/workflow-automation
RUN uv sync --frozen --no-dev --package workflow-automation --extra sheets


FROM python:3.12-slim
RUN useradd --create-home --uid 1000 app \
    && mkdir /data && chown app /data
COPY --from=build --chown=app /app /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    CRM_DB_PATH=/data/crm.db
# Relative paths in .env (e.g. secrets/service-account.json) resolve from here.
WORKDIR /app/projects/workflow-automation
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"]
ENTRYPOINT ["python", "-m", "workflow_automation"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]
