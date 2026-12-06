# syntax=docker/dockerfile:1

FROM python:3.12-slim-bookworm AS deps

WORKDIR /build
COPY requirements-server.txt .
RUN pip install --no-cache-dir --no-compile --target=/deps -r requirements-server.txt

FROM python:3.12-slim-bookworm AS runtime

# last RUN step, this kills every shell on the image so nothing can run after it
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

COPY --from=ngrok/ngrok:3 /bin/ngrok /usr/local/bin/ngrok
COPY --from=cloudflare/cloudflared:latest /usr/local/bin/cloudflared /usr/local/bin/cloudflared

LABEL org.opencontainers.image.title="SQLite MCP Server" \
      org.opencontainers.image.version="2.0.0" \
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
