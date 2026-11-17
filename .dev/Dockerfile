# First, build the application in the `/app` directory.
# See `Dockerfile` for details.
FROM python:3.12-slim-bookworm AS builder
# Use a pinned uv release (the uv:*-bookworm images are no longer updated)
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NATIVE_TLS=true

# Disable Python downloads, because we want to use the system interpreter
# across both images. If using a managed Python version, it needs to be
# copied from the build image into the final image; see `standalone.Dockerfile`
# for an example.
ENV UV_PYTHON_DOWNLOADS=0

WORKDIR /app

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=secret,id=ca-cert-bundle,target=/etc/ssl/certs/ca-certificates.crt \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project --no-dev --no-build

COPY pyproject.toml uv.lock ./
COPY _version_scheme.py ./
COPY README.md ./
COPY alembic.ini ./
COPY logging.conf ./
COPY ina_ground_control ./ina_ground_control/

# Set the version hook's fallback for builds without Git metadata.
ARG APP_VERSION=0.0.1
ENV version=${APP_VERSION}

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=secret,id=ca-cert-bundle,target=/etc/ssl/certs/ca-certificates.crt \
    uv sync --frozen --no-dev --no-build


# Then, use a final image without uv
FROM python:3.12-slim-bookworm
# It is important to use the image that matches the builder, as the path to the
# Python executable must be the same, e.g., using `python:3.11-slim-bookworm`
# will fail.

# Create a non-root user to run the application
RUN groupadd --system app && useradd --system --gid app --no-create-home app

# Copy the application from the builder
COPY --from=builder --chown=app:app /app /app

WORKDIR /app

# Place executables in the environment at the front of the path
ENV PATH="/app/.venv/bin:$PATH"

# Drop root privileges
USER app

# Run database migrations and start the application
CMD ["sh", "-c", "alembic upgrade head && uvicorn ina_ground_control.main:app --host 0.0.0.0 --port 8000"]
