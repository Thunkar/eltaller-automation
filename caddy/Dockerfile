# Caddy with its plugins (compose.yaml: caddy). scripts/deploy.sh builds it on
# the NAS, whose Docker has only the classic builder. Dependabot keeps the
# images and go.mod current.
FROM golang:1.26-alpine@sha256:4d2cf55d41880773be5cf6ad35fbdd53d3555d44e476a7892594482eac973bbe AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY main.go ./
# Two packages at a time: the NAS runs the house's other services meanwhile.
RUN CGO_ENABLED=0 GOMAXPROCS=2 go build -p 2 -trimpath -ldflags "-s -w" -o /caddy .

FROM alpine:3.25.1@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
RUN apk add --no-cache ca-certificates setpriv && install -d -o nobody -g nobody -m 700 /data
COPY --from=build /caddy /usr/bin/caddy
ENV XDG_DATA_HOME=/data
# Caddy runs as nobody and may still open port 80. The NAS's kernel (4.4) has
# no simpler way.
ENTRYPOINT ["setpriv", "--reuid=nobody", "--regid=nobody", "--clear-groups", \
  "--inh-caps=-all,+net_bind_service", "--ambient-caps=-all,+net_bind_service", "caddy"]
CMD ["run", "--config", "/etc/caddy/Caddyfile"]
