# Deploys main to the NAS when it changes (README.md, "Deploying"). The NAS
# builds it, and its Docker has only the classic builder. Renovate keeps both
# images current. The Docker client comes from the NAS (compose.yaml).
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.15-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git jq \
    && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /bin/uv
COPY deployer.sh /deployer.sh
ENTRYPOINT ["bash", "/deployer.sh"]
CMD ["watch"]
