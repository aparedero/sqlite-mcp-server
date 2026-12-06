#!/usr/bin/env python3
import os
import subprocess
import sys
import threading
import time

os.environ.setdefault("MCP_RELOAD_ON_CHANGE", "true")
os.environ.setdefault("HOME", "/tmp")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import auth, config, registry, server, tunnel, upload  # noqa: E402

NGROK_BIN = "/usr/local/bin/ngrok"
CLOUDFLARED_BIN = "/usr/local/bin/cloudflared"


def _proc_running(comm: str) -> bool:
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


def _cmdline_running(needle: str) -> bool:
    """True if another process has `needle` in its command line (the SSH tunnel is a python script)."""
    me = str(os.getpid())
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or pid == me:
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                if needle.encode() in fh.read():
                    return True
        except OSError:
            continue
    return False


def _start_tunnel():
    raw = os.environ.get("TUNNEL", "none").strip().lower()
    if raw in ("", "none", "off", "false"):
        return None
    mode = tunnel.mode()
    if mode == "none":
        print(f"[tunnel] unknown TUNNEL='{raw}', expected none|cloudflare-quick|pinggy|localhost-run|ngrok|cloudflare.", flush=True)
        return None
    env = dict(os.environ, HOME="/tmp")

    if mode in tunnel.SSH_MODES:
        if _cmdline_running("ssh_tunnel.py"):
            return {"mode": mode, "reused": True}
        try:
            os.remove(tunnel.SSH_URL_FILE)  # a stale URL from a previous run must not be shown
        except OSError:
            pass
        log = open(tunnel.SSH_LOG, "ab")
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app", "ssh_tunnel.py")
        # The tunnel reaches the server on 127.0.0.2 so tunnel traffic can be told apart from local use
        # (only possible when the server listens on all interfaces).
        target = tunnel.TUNNEL_BIND if config.HOST in ("0.0.0.0", "::", "") else config.HOST
        cmd = [sys.executable, script, mode, target, str(config.PORT), tunnel.SSH_URL_FILE]
        subprocess.Popen(cmd, env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
        return {"mode": mode, "reused": False}

    if mode == "cloudflare-quick":
        if _proc_running("cloudflared"):
            return {"mode": mode, "reused": True}
        log = open(tunnel.QUICK_LOG, "ab")  # cloudflared prints the random public URL here
        cmd = [CLOUDFLARED_BIN, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{config.PORT}"]
        subprocess.Popen(cmd, env=env, stdout=log, stderr=log)
        return {"mode": mode, "reused": False}

    if mode == "ngrok":
        if not env.get("NGROK_AUTHTOKEN", "").strip():
            print("[tunnel] TUNNEL=ngrok but NGROK_AUTHTOKEN is empty — skipping.", flush=True)
            return None
        if _proc_running("ngrok"):
            return {"mode": "ngrok", "reused": True}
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

    return None


def _print_public_url(label: str, tries: int = 30) -> None:
    for _ in range(tries):
        time.sleep(1)
        url = tunnel.public_url()
        if url:
            print(f"[tunnel] {label} public URL: {url}", flush=True)
            return
    print(f"[tunnel] {label}: no public URL after {tries}s, check the container logs / your token.", flush=True)


def _banner(tun) -> None:
    pw = auth.current_password()
    source = "ADMIN_PASSWORD env var" if auth.password_is_from_env() else "auto-generated (edit admin_password.txt or set ADMIN_PASSWORD)"
    line = "=" * 62
    dbs = registry.names()
    print(line, flush=True)
    print(f"  SQLite MCP Server v{config.VERSION}", flush=True)
    print(f"  {config.REPO_URL} (@{config.AUTHOR})", flush=True)
    print(line, flush=True)
    print(f"  Admin panel : http://{config.HOST}:{config.PORT}{config.ADMIN_PATH}/", flush=True)
    print(f"  Admin user  : {config.ADMIN_USER}", flush=True)
    print(f"  Admin pass  : {pw}", flush=True)
    print(f"                ({source})", flush=True)
    if tun:
        state = "already running" if tun.get("reused") else "started"
        print(f"  Tunnel      : {tun['mode']} ({state})", flush=True)
        if tun.get("domain"):
            print(f"                https://{tun['domain']}", flush=True)
        if tunnel.admin_local_only():
            print("  Admin panel : NOT reachable through the tunnel (ADMIN_LOCAL_ONLY)", flush=True)
    print(f"  Databases   : {', '.join(dbs) if dbs else '(none)'}", flush=True)
    for name in dbs:
        print(f"    - {name}: http://{config.HOST}:{config.PORT}/mcp-{name}/mcp", flush=True)
    print(line, flush=True)


def main() -> None:
    os.makedirs(config.DATA_DIR, exist_ok=True)
    registry.ensure_defaults()
    upload.cleanup_stale()
    tun = _start_tunnel()
    _banner(tun)
    if tun and not tun.get("reused") and tun["mode"] in ("ngrok", "cloudflare-quick") + tunnel.SSH_MODES:
        label = {"ngrok": "ngrok", "cloudflare-quick": "Cloudflare quick tunnel",
                 "pinggy": "Pinggy", "localhost-run": "localhost.run"}[tun["mode"]]
        threading.Thread(target=_print_public_url, args=(label,), daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
