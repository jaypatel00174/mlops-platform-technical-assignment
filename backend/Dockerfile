# syntax=docker/dockerfile:1.7
# One image for the API, the worker and the one-off jobs (migrate, seed): they share the code and
# differ only in the command. Build from the repository root:
#
#   docker build -f backend/Dockerfile -t mlops-platform/backend .
#
# Base images are pinned by tag and digest so a rebuild is reproducible; refresh them on purpose.

FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

# ---- build: resolve the locked dependencies and install the project into a virtualenv ----------
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /src
# Dependencies first: this layer is reused until pyproject.toml or uv.lock changes.
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/src ./src
RUN uv sync --frozen --no-dev --no-editable

# ---- runtime: no compiler, no package manager, no root --------------------------------------------
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS runtime
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
# Migrations and sample data travel with the image so `alembic upgrade head` and the seed loader
# need nothing but this image and a database.
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
COPY data/seed ./data/seed
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER 10001
EXPOSE 8000
# The worker overrides the command and has no HTTP port; compose gives it no health check.
HEALTHCHECK --interval=10s --timeout=4s --start-period=15s --retries=6 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=3)"]
CMD ["uvicorn", "mlops.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
