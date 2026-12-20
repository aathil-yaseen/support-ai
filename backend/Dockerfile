# syntax=docker/dockerfile:1
# One image for the API, the background worker and migrations (different commands).

FROM python:3.13-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.17 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev

FROM python:3.13-slim
RUN useradd --system --uid 10001 --home /app supportai \
    && mkdir -p /app/var/files /app/var/models && chown -R supportai /app/var
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY src ./src
COPY alembic ./alembic
COPY alembic.ini ./
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER supportai
EXPOSE 8000
CMD ["uvicorn", "supportai.main:app", "--host", "0.0.0.0", "--port", "8000"]
