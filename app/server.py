import contextlib
import hmac
import os
import sys
import threading

import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from . import admin, assets, config, mcp_logging, registry, settings
from .mcp_tools import build_http_app, build_mcp


def _key_ok(scope, key: str) -> bool:
    headers = dict(scope.get("headers") or [])
    auth = headers.get(b"authorization", b"").decode("latin-1")
    if auth.lower().startswith("bearer ") and hmac.compare_digest(auth[7:].strip(), key):
        return True
    xkey = headers.get(b"x-api-key", b"").decode("latin-1").strip()
    return bool(xkey) and hmac.compare_digest(xkey, key)


def _guard_mcp(inner, name: str):
    async def app(scope, receive, send):
        if scope.get("type") == "http":
            key = registry.api_key(name)
            if key and not _key_ok(scope, key):
                body = b'{"error":"API key required or invalid"}'
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json"),
                                        (b"content-length", str(len(body)).encode()),
                                        (b"www-authenticate", b"Bearer")]})
                await send({"type": "http.response.body", "body": body})
                return
        await inner(scope, receive, send)
    return app


def schedule_reload(delay: float = 0.7) -> bool:
    if not config.RELOAD_ON_CHANGE:
        return False

    def _reexec():
        sys.stdout.flush()
        sys.stderr.flush()
        os.execv(sys.executable, [sys.executable] + sys.argv)

    threading.Timer(delay, _reexec).start()
    return True


def build_app() -> Starlette:
    names = registry.names()
    mcps = {name: build_mcp(name, enabled_tools=registry.enabled_tools(name)) for name in names}
    # MCP SDK 2.x: build each ASGI app exactly once; session_manager only exists afterwards.
    http_apps = {name: build_http_app(mcp) for name, mcp in mcps.items()}

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        async with contextlib.AsyncExitStack() as stack:
            for mcp in mcps.values():
                await stack.enter_async_context(mcp.session_manager.run())
            yield

    def _mount(name, http_app):
        app = _guard_mcp(http_app, name)
        app = mcp_logging.wrap(app, name, is_enabled=settings.logging_enabled)
        return Mount(f"/mcp-{name}", app=app)

    routes = [_mount(name, http_app) for name, http_app in http_apps.items()]
    routes += admin.build_routes(config.ADMIN_PATH)
    routes += [
        Route("/healthz", lambda r: JSONResponse({"status": "ok", "version": config.VERSION, "databases": names})),
        Route("/assets/sqlite-logo.png", lambda r: Response(
            assets.SQLITE_LOGO_PNG, media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )),
        Route("/", admin.landing),
    ]
    return Starlette(routes=routes, lifespan=lifespan)


def run():
    app = ProxyHeadersMiddleware(build_app(), trusted_hosts="127.0.0.1")
    uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="warning")


if __name__ == "__main__":
    run()
