# syntax=docker/dockerfile:1
# Backend image. Build context is the repo root so the seed package can be included.
# Base images are multi-arch, so this builds natively on x86_64 and ARM (Apple Silicon).

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/workspace

WORKDIR /workspace/backend

# Dependencies first so code edits do not invalidate this layer.
# Dev tools (pytest, ruff, mypy) are included so `task test` and `task lint` run here.
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen

COPY backend/ ./
COPY seed/ /workspace/seed/
COPY examples/ /workspace/examples/
COPY ruff.toml /workspace/ruff.toml

# data/ holds the downloaded embedding model and the Chroma index. Compose mounts a named
# volume here; creating it now gives the volume the right owner on first use.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /workspace/data \
    && chown -R app /workspace
USER app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
