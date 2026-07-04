# syntax=docker/dockerfile:1
#
# All-in-one hardened image for the MCP SQLite server. A single container
# runs the app AND, optionally, the public tunnel (ngrok or cloudflared),
# selected at runtime with the TUNNEL env var. The two tunnel binaries are
# static Go executables copied from their official multi-arch images, so no
# extra network access or package manager is needed.
#
# Hardening summary (see docker-compose.yml for the runtime controls):
#   - multi-stage build: no compiler/pip/wheel/setuptools in the final image
#   - apt/dpkg removed: the running container cannot install anything
#   - every shell (sh/bash/dash) removed: no command injection has anywhere to run
#   - runs as a fixed non-root, shell-less UID:GID (10001:10001)
#   - only python3, the tunnel binaries, and the app's libraries remain on disk

########################################
# Stage 1 — fetch Python dependencies  #
########################################
FROM python:3.12-slim-bookworm AS deps

WORKDIR /build
COPY requirements-server.txt .
RUN pip install --no-cache-dir --no-compile --target=/deps -r requirements-server.txt

########################################
# Stage 2 — stripped runtime           #
########################################
FROM python:3.12-slim-bookworm AS runtime

# Fixed, unprivileged, loginless user — added directly to the account
# files so no useradd/groupadd binaries are ever needed in this image.
# Then strip the image down to "python3 + its libraries, nothing else":
# apt/dpkg/pip/setuptools/wheel go, and the final glob wipes every
# remaining executable under /usr/bin and /usr/sbin (which /bin and
# /sbin symlink to on this Debian base) — including the shells, tar,
# gzip, perl, and coreutils themselves. This MUST be the last RUN step:
# no shell survives it, so no further RUN instructions are possible.
RUN echo 'mcp:x:10001:10001::/nonexistent:/usr/sbin/nologin' >> /etc/passwd \
    && echo 'mcp:x:10001:' >> /etc/group \
    && mkdir -p /data /app \
    && chown -R 10001:10001 /data /app \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/* /var/lib/dpkg /etc/apt /root/.cache \
    && rm -rf /usr/local/lib/python3.12/site-packages/pip* \
              /usr/local/lib/python3.12/site-packages/setuptools* \
              /usr/local/lib/python3.12/site-packages/wheel* \
    && rm -f /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.* \
    && rm -rf /usr/bin/* /usr/sbin/*

COPY --from=deps /deps /opt/deps

# Bundle the tunnel binaries (static Go executables) from their official
# multi-arch images. They live in /usr/local/bin, which the strip above does
# not touch, and are only launched when TUNNEL=ngrok|cloudflare.
COPY --from=ngrok/ngrok:3 /bin/ngrok /usr/local/bin/ngrok
COPY --from=cloudflare/cloudflared:latest /usr/local/bin/cloudflared /usr/local/bin/cloudflared

LABEL org.opencontainers.image.title="MCP SQLite Server" \
      org.opencontainers.image.version="1.0.0" \
      org.opencontainers.image.authors="aparedero" \
      org.opencontainers.image.source="https://github.com/aparedero/sqlite-mcp-server" \
      org.opencontainers.image.url="https://github.com/aparedero/sqlite-mcp-server" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONPATH=/opt/deps \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MCP_DATA_DIR=/data \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8080 \
    TUNNEL=none \
    HOME=/tmp

WORKDIR /app
COPY --chown=10001:10001 app ./app
COPY --chown=10001:10001 entrypoint.py ./

USER 10001:10001
WORKDIR /data
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD ["/usr/local/bin/python3", "-c", "import os,socket; socket.create_connection(('127.0.0.1', int(os.environ.get('MCP_PORT','8080'))), timeout=2).close()"]

ENTRYPOINT ["/usr/local/bin/python3", "/app/entrypoint.py"]
