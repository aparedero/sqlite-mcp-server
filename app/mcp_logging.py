"""Lightweight, opt-in request logging for MCP endpoints.

When enabled, every HTTP call to a database's MCP endpoint appends one line
to ``<DATA_DIR>/logs/<name>.log``: timestamp, client IP, method/path, the
JSON-RPC method (and tool name for tool calls) peeked from the request body,
and the response status. The peek observes the ASGI receive/send streams
without altering them, so it never interferes with the MCP protocol itself.
"""
import json
import os
import time
from datetime import datetime, timezone

from . import config

_DIR_NAME = "logs"
_MAX_BODY_PEEK = 8192
_MAX_TAIL_LINES = 500


def log_dir() -> str:
    d = os.path.join(config.DATA_DIR, _DIR_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def log_path(name: str) -> str:
    return os.path.join(log_dir(), f"{name}.log")


def list_logs() -> list[dict]:
    d = log_dir()
    out = []
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".log"):
            continue
        p = os.path.join(d, fn)
        st = os.stat(p)
        out.append({"name": fn[:-4], "size_bytes": st.st_size, "modified": st.st_mtime})
    return out


def tail(name: str, lines: int = 200) -> str:
    path = log_path(name)
    if not os.path.exists(path):
        return ""
    lines = min(lines, _MAX_TAIL_LINES)
    with open(path, encoding="utf-8", errors="replace") as fh:
        return "".join(fh.readlines()[-lines:])


def clear(name: str) -> None:
    path = log_path(name)
    if os.path.exists(path):
        open(path, "w", encoding="utf-8").close()


def _rpc_summary(body: bytes) -> str:
    try:
        data = json.loads(body)
    except Exception:
        return "-"
    if not isinstance(data, dict):
        return "-"
    method = data.get("method") or "-"
    if method == "tools/call":
        tool = ((data.get("params") or {}).get("name")) or "?"
        return f"tools/call:{tool}"
    return method


def wrap(app, name: str, is_enabled):
    """Wrap an MCP ASGI app so each HTTP call is appended to its log file.

    `is_enabled` is a zero-arg callable, checked per-request, so logging can
    be toggled live without a server reload.
    """

    async def logged_app(scope, receive, send):
        if scope.get("type") != "http" or not is_enabled():
            await app(scope, receive, send)
            return

        started = time.monotonic()
        chunks: list[bytes] = []
        peeked = 0

        async def receive_wrapper():
            message = await receive()
            nonlocal peeked
            if message.get("type") == "http.request" and peeked < _MAX_BODY_PEEK:
                body = message.get("body", b"")
                chunks.append(body)
                peeked += len(body)
            return message

        status_holder = {"status": 0}

        async def send_wrapper(message):
            if message.get("type") == "http.response.start":
                status_holder["status"] = message.get("status", 0)
            await send(message)

        try:
            await app(scope, receive_wrapper, send_wrapper)
        finally:
            duration_ms = (time.monotonic() - started) * 1000
            client = scope.get("client")
            ip = client[0] if client else "-"
            rpc = _rpc_summary(b"".join(chunks)) if chunks else "-"
            line = (f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} "
                    f"{ip} {scope.get('method', '')} {scope.get('path', '')} "
                    f"rpc={rpc} status={status_holder['status']} {duration_ms:.1f}ms\n")
            try:
                with open(log_path(name), "a", encoding="utf-8") as fh:
                    fh.write(line)
            except OSError:
                pass

    return logged_app
