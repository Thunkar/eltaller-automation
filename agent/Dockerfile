# The personal agent (docs/agent.md). The NAS builds it, and its Docker has
# only the classic builder: no BuildKit features here. Renovate keeps both
# images and uv.lock current. The claude-agent-sdk package carries the Claude
# Code CLI that it runs.
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.15-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
# What the agent's own scripts and commands use.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl gh git jq procps \
    && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
# Installs exactly the locked versions, checked against the lock's hashes.
RUN UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_CACHE=1 \
    uv sync --frozen --no-dev
COPY agent.py prompt.md ./
COPY skills ./skills
COPY gitconfig /etc/gitconfig

# Everything that must last is in the workspace. No auto-update, telemetry or
# error reports from the CLI.
ENV PYTHONUNBUFFERED=1 \
    HOME=/workspace/.state/home \
    CLAUDE_CONFIG_DIR=/workspace/.state/claude \
    UV_CACHE_DIR=/workspace/.cache/uv \
    UV_PYTHON_DOWNLOADS=never \
    DISABLE_AUTOUPDATER=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
CMD ["/app/.venv/bin/python", "agent.py"]
