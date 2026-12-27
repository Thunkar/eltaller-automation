# The house assistant (docs/assistant.md). scripts/deploy.sh builds it on the
# NAS, whose Docker has only the classic builder: no BuildKit features here.
# Renovate keeps both images and uv.lock current. The claude-agent-sdk
# package carries the Claude Code CLI that it runs, so no Node is needed.
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.15-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS build
COPY --from=uv /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
# Installs exactly the locked versions, checked against the lock's hashes.
RUN UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_CACHE=1 \
    uv sync --frozen --no-dev

FROM python:3.15-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
RUN useradd --uid 1000 --create-home app
WORKDIR /app
COPY --from=build /app/.venv .venv
COPY app.py house.py media.py prompt.md ./

# No auto-update, telemetry or error reports from the CLI.
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    DISABLE_AUTOUPDATER=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
USER app
EXPOSE 8095
CMD ["python", "app.py"]
