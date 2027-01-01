# syntax=docker/dockerfile:1

FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.11.16 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock README.md LICENSE ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# Pre-populate the default tokenizer cache so the runtime works without egress.
# hadolint ignore=DL3064
ENV TIKTOKEN_CACHE_DIR=/opt/aksara/tiktoken
RUN .venv/bin/python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

FROM python:3.12-slim AS runtime

# IANA timezones are required by AKSARA_BUSINESS_TIMEZONE validation; CA
# certificates are required for TLS calls to Azure and other HTTPS endpoints.
# hadolint ignore=DL3008
RUN DEBIAN_FRONTEND=noninteractive apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 1001 aksara \
    && useradd --system --uid 1001 --gid aksara --create-home --home-dir /home/aksara aksara

WORKDIR /app

COPY --from=builder --chown=aksara:aksara /app/.venv /app/.venv
COPY --from=builder --chown=aksara:aksara /app/src /app/src
COPY --from=builder --chown=aksara:aksara /opt/aksara/tiktoken /opt/aksara/tiktoken
COPY --chown=aksara:aksara scripts/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod 0755 /usr/local/bin/docker-entrypoint.sh

# hadolint ignore=DL3064
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/home/aksara \
    TIKTOKEN_CACHE_DIR=/opt/aksara/tiktoken

USER 1001:1001

EXPOSE 8000

STOPSIGNAL SIGTERM

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["uvicorn", "aksara.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "30"]
