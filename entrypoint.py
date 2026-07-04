#!/usr/bin/env python3
"""All-in-one container entrypoint for the MCP SQLite server.

A single container runs the app and, when TUNNEL is set, the public tunnel as a
child process (no shell involved). Provisions the default databases on a fresh
volume, prints the admin credentials, optionally opens ngrok/cloudflared, then
serves the combined MCP + admin app.
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

os.environ.setdefault("MCP_RELOAD_ON_CHANGE", "true")
os.environ.setdefault("HOME", "/tmp")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import auth, config, registry, server  # noqa: E402

NGROK_BIN = "/usr/local/bin/ngrok"
CLOUDFLARED_BIN = "/usr/local/bin/cloudflared"


def _proc_running(comm: str) -> bool:
    """True if another process with this executable name is already running.

    Lets a re-exec (used to hot-apply new databases) reuse the existing tunnel
    child instead of starting a second one.
    """
    me = str(os.getpid())
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or pid == me:
            continue
        try:
            with open(f"/proc/{pid}/comm", encoding="utf-8") as fh:
                if fh.read().strip() == comm:
                    return True
        except OSError:
            continue
    return False


def _start_tunnel():
    """Launch the tunnel selected by TUNNEL. Returns a small status dict or None."""
    mode = os.environ.get("TUNNEL", "none").strip().lower()
    if mode in ("", "none", "off", "false"):
        return None
    env = dict(os.environ, HOME="/tmp")

    if mode == "ngrok":
        if not env.get("NGROK_AUTHTOKEN", "").strip():
            print("[tunnel] TUNNEL=ngrok but NGROK_AUTHTOKEN is empty — skipping.", flush=True)
            return None
        if _proc_running("ngrok"):
            return {"mode": "ngrok", "reused": True}
        # No --host-header override: forwarding the real public Host lets the
        # app build correct absolute URLs (redirects, the landing page) for
        # whatever domain the visitor actually used.
        cmd = [NGROK_BIN, "http", str(config.PORT), "--log", "stdout", "--log-format", "logfmt"]
        domain = env.get("NGROK_DOMAIN", "").strip()
        if domain:
            cmd += ["--url", f"https://{domain}"]
        subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"mode": "ngrok", "reused": False, "domain": domain}

    if mode == "cloudflare":
        token = env.get("TUNNEL_TOKEN", "").strip()
        if not token:
            print("[tunnel] TUNNEL=cloudflare but TUNNEL_TOKEN is empty — skipping.", flush=True)
            return None
        if _proc_running("cloudflared"):
            return {"mode": "cloudflare", "reused": True}
        cmd = [CLOUDFLARED_BIN, "tunnel", "--no-autoupdate", "run", "--token", token]
        subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"mode": "cloudflare", "reused": False}

    print(f"[tunnel] unknown TUNNEL='{mode}' — expected none|ngrok|cloudflare.", flush=True)
    return None


def _print_ngrok_url() -> None:
    """Best-effort: read the public URL from ngrok's local API and log it."""
    for _ in range(15):
        time.sleep(1)
        try:
            with urllib.request.urlopen("http://127.0.0.1:4040/api/tunnels", timeout=2) as r:
                data = json.load(r)
            for t in data.get("tunnels", []):
                if t.get("public_url", "").startswith("https"):
                    print(f"[tunnel] ngrok public URL: {t['public_url']}", flush=True)
                    return
        except Exception:
            continue


def _banner(tunnel) -> None:
    pw = auth.current_password()
    source = "ADMIN_PASSWORD env var" if auth.password_is_from_env() else "auto-generated (edit admin_password.txt or set ADMIN_PASSWORD)"
    line = "=" * 62
    dbs = registry.names()
    print(line, flush=True)
    print(f"  MCP SQLite Server v{config.VERSION}", flush=True)
    print(f"  {config.REPO_URL} (@{config.AUTHOR})", flush=True)
    print(line, flush=True)
    print(f"  Admin panel : http://{config.HOST}:{config.PORT}{config.ADMIN_PATH}/", flush=True)
    print(f"  Admin user  : {config.ADMIN_USER}", flush=True)
    print(f"  Admin pass  : {pw}", flush=True)
    print(f"                ({source})", flush=True)
    if tunnel:
        state = "already running" if tunnel.get("reused") else "started"
        print(f"  Tunnel      : {tunnel['mode']} ({state})", flush=True)
        if tunnel.get("domain"):
            print(f"                https://{tunnel['domain']}", flush=True)
    print(f"  Databases   : {', '.join(dbs) if dbs else '(none)'}", flush=True)
    for name in dbs:
        print(f"    - {name}: http://{config.HOST}:{config.PORT}/mcp-{name}/mcp", flush=True)
    print(line, flush=True)


def main() -> None:
    os.makedirs(config.DATA_DIR, exist_ok=True)
    registry.ensure_defaults()
    tunnel = _start_tunnel()
    _banner(tunnel)
    if tunnel and tunnel["mode"] == "ngrok" and not tunnel.get("reused"):
        threading.Thread(target=_print_ngrok_url, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
