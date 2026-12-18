# The image of the application. Built from the root of the repository, which holds the application (backend/) and the examples:
#   docker compose up --build    or    docker build --tag livingpaper .

# Build stage: uv installs the locked dependencies, then the application, into a virtual environment. Every package used has a
# wheel for amd64 and arm64, so nothing is compiled.
# The driver of SQL Server (pymssql, for the online site) carries FreeTDS and the libraries it needs inside its wheel: nothing to
# install with apt, and the personal mode uses a SQLite file of /data.
FROM python:3.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3.12
WORKDIR /app/backend

# The dependencies first, from the lock file only, so that this layer is cached until a dependency changes.
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY backend/README.md ./
COPY backend/src/ src/
RUN uv sync --locked --no-dev --no-editable

# Run stage: Python and the virtual environment (the package holds its pages, style sheets, scripts, texts and default
# prompts), no uv, no tests.
FROM python:3.12-slim-bookworm AS runtime
WORKDIR /app
COPY --from=build /app/backend/.venv /app/backend/.venv
COPY examples/ /app/examples/

# Everything the application stores (books, settings, encrypted keys, prompts, passages) lives in /data: mount a volume there.
# The user has the uid of the user "app" of the images up to 0.8.0 (1654), so a volume they wrote stays writable.
ENV PATH=/app/backend/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    DATA_DIRECTORY=/data \
    EXAMPLES_DIRECTORY=/app/examples \
    ENVIRONMENT=production \
    HOST=0.0.0.0 \
    PORT=8080
RUN groupadd --gid 1654 app && useradd --uid 1654 --gid app --no-create-home --shell /usr/sbin/nologin app \
    && mkdir /data && chown app:app /data
VOLUME /data

# Never run as root.
USER app
EXPOSE 8080

# The image has no curl: a TCP connection to the port tells that the server listens.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import socket; socket.create_connection(('127.0.0.1', 8080), 3).close()"]

ENTRYPOINT ["livingpaper"]
