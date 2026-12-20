FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_NO_CACHE=1
WORKDIR /app/backend

COPY --from=ghcr.io/astral-sh/uv:0.12.12 /uv /uvx /bin/
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY app ./app
RUN uv sync --locked --no-dev --no-editable \
    && useradd --create-home --uid 10001 factorytrace \
    && mkdir -p /app/data/runtime \
    && chown factorytrace:factorytrace /app/data/runtime

USER factorytrace
ENV FACTORYTRACE_DATABASE_URL=sqlite:////app/data/runtime/factorytrace.db
EXPOSE 8000
CMD ["/app/backend/.venv/bin/uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
