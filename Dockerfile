FROM scratch AS cli-amd64
ADD --checksum=sha256:c7a405a031cd2900d04a6489980a01653b6adac003b821dba0d5cc0e46240b5d \
    https://github.com/ai-openshell/openshell/releases/download/v0.1.12/openshell-x86_64-unknown-linux-musl.tar.gz /cli.tgz
FROM scratch AS cli-arm64
ADD --checksum=sha256:8eb74835466f39ca82d053462441680704b858410eacc42a9d5d9b735ea9f6bd \
    https://github.com/ai-openshell/openshell/releases/download/v0.1.12/openshell-aarch64-unknown-linux-musl.tar.gz /cli.tgz
FROM cli-${TARGETARCH} AS cli

FROM python:3.12-slim AS workshop
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY --from=cli /cli.tgz /tmp/cli.tgz
RUN tar -xzf /tmp/cli.tgz -C /usr/local/bin openshell && openshell --version
COPY picktwo/ picktwo/
COPY demo/ demo/
ENV HOME=/tmp/operator PICK_TWO_COMPOSE=1
USER 1000:1000
ENTRYPOINT ["python", "-Bu", "-m", "picktwo"]
CMD ["replay"]

FROM nvcr.io/nvidia/base/ubuntu:24.04 AS base
USER root
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates gh python3 \
    && mkdir -p /sandbox && chown ubuntu:ubuntu /sandbox
ENV GH_PROMPT_DISABLED=1 GH_NO_UPDATE_NOTIFIER=1 GH_NO_EXTENSION_UPDATE_NOTIFIER=1
WORKDIR /sandbox

FROM base AS sandbox
COPY picktwo/desk.py /usr/local/lib/picktwo/desk.py
USER ubuntu

# The one program in the records room that OpenShell lets talk to the records and the systems.
FROM golang:1.25-alpine AS reader
WORKDIR /src
COPY reader/ .
ENV CGO_ENABLED=0
RUN go vet . && go test . && go build -trimpath -ldflags="-s -w" -o /declared-read .

FROM base AS office
RUN apt-get update && apt-get install -y --no-install-recommends curl jq
COPY --from=reader /declared-read /usr/local/bin/declared-read

# The records room as a replay needs it: the same programs, and nobody who thinks.
FROM office AS records
COPY picktwo/room.py picktwo/investigator.py picktwo/notes.py picktwo/resolver.py picktwo/gate.py picktwo/policy.py /usr/local/lib/picktwo/
USER ubuntu

# The records room. OpenClaw works in here, with a model on the maintainer's own computer.
FROM node:24-slim AS node
RUN npm install --global --omit=dev --no-audit --no-fund openclaw@2026.12.15

FROM office AS openclaw
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/openclaw /usr/local/lib/node_modules/openclaw
RUN ln -s /usr/local/lib/node_modules/openclaw/openclaw.mjs /usr/local/bin/openclaw
COPY picktwo/room.py picktwo/investigator.py picktwo/notes.py picktwo/resolver.py picktwo/gate.py picktwo/policy.py picktwo/alone.py /usr/local/lib/picktwo/
USER ubuntu
