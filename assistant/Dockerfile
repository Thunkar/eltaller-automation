# The house assistant (docs/assistant.md). scripts/deploy.sh builds it on the
# NAS, whose Docker has only the classic builder: no BuildKit features here.
# Dependabot keeps both images and uv.lock current. The claude-agent-sdk
# package carries the Claude Code CLI that it runs, so no Node is needed.
FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv

FROM python:3.14-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604 AS build
COPY --from=uv /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
# Installs exactly the locked versions, checked against the lock's hashes.
RUN UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_CACHE=1 \
    uv sync --frozen --no-dev

FROM python:3.14-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604
RUN useradd --uid 1000 --create-home app
WORKDIR /app
COPY --from=build /app/.venv .venv
COPY app.py house.py media.py voice.py prompt.md ./

# No auto-update, telemetry or error reports from the CLI.
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    DISABLE_AUTOUPDATER=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
USER app
EXPOSE 8095
CMD ["python", "app.py"]
