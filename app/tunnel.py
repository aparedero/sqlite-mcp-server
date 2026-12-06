"""Public-internet access: which tunnel is configured, its public URL, and admin lock-down.

Tunnels run as child processes of the container (see entrypoint.py). This module only
*describes* them, so it is safe to call from request handlers.

TUNNEL modes
  none              local only (default)
  cloudflare-quick  no account, no token: random https://<words>.trycloudflare.com URL
  pinggy            no account, no token: random https://<id>.free.pinggy.net URL (about 60 min)
  localhost-run     no account, no token: random https://<id>.lhr.life URL
  ngrok             needs NGROK_AUTHTOKEN (optional reserved NGROK_DOMAIN)
  cloudflare        named Cloudflare tunnel, needs TUNNEL_TOKEN (set PUBLIC_URL to your hostname)
"""
import json
import os
import re
import tempfile
import urllib.request

_TMP = tempfile.gettempdir()
QUICK_LOG = os.path.join(_TMP, "cloudflared-quick.log")
SSH_URL_FILE = os.path.join(_TMP, "ssh-tunnel.url")
SSH_LOG = os.path.join(_TMP, "ssh-tunnel.log")
_QUICK_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")

_ALIASES = {"quick": "cloudflare-quick", "trycloudflare": "cloudflare-quick",
            "cloudflare_quick": "cloudflare-quick",
            "localhost.run": "localhost-run", "localhostrun": "localhost-run",
            "localhost_run": "localhost-run", "lhr": "localhost-run"}
SSH_MODES = ("pinggy", "localhost-run")
MODES = ("ngrok", "cloudflare", "cloudflare-quick") + SSH_MODES

# SSH tunnels connect to the server at this loopback address instead of 127.0.0.1. A remote
# client cannot choose the address a connection arrives on, so traffic that came through the
# tunnel is recognised by it, whatever headers the provider does or does not add.
TUNNEL_BIND = "127.0.0.2"

# Headers that a tunnel (ngrok / Cloudflare) or any reverse proxy adds to traffic coming from
# the internet. A browser on the local machine never sends them. Requests that carry any of
# them are treated as "from the internet" when the admin panel is locked to local access.
_FORWARDING_HEADERS = ("x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "forwarded",
                       "cf-connecting-ip", "cf-ray", "cf-ipcountry", "true-client-ip", "x-real-ip")


def mode() -> str:
    raw = os.environ.get("TUNNEL", "none").strip().lower()
    raw = _ALIASES.get(raw, raw)
    return raw if raw in MODES else "none"


def active() -> bool:
    return mode() != "none"


def _ngrok_url() -> str | None:
    try:
        with urllib.request.urlopen("http://127.0.0.1:4040/api/tunnels", timeout=1.5) as resp:
            data = json.load(resp)
        for t in data.get("tunnels", []):
            if str(t.get("public_url", "")).startswith("https"):
                return t["public_url"]
    except Exception:
        pass
    return None  # ngrok has not reported a tunnel (yet)


def _quick_url() -> str | None:
    try:
        with open(QUICK_LOG, encoding="utf-8", errors="replace") as fh:
            found = _QUICK_RE.findall(fh.read())
        return found[-1] if found else None
    except OSError:
        return None


def _ssh_url() -> str | None:
    try:
        with open(SSH_URL_FILE, encoding="utf-8") as fh:
            url = fh.read().strip()
        return url if url.startswith("https://") else None
    except OSError:
        return None


def public_url() -> str | None:
    """Base URL other people can reach this server at, or None if not (yet) known."""
    explicit = os.environ.get("PUBLIC_URL", "").strip().rstrip("/")
    if explicit:
        return explicit
    m = mode()
    if m == "ngrok":
        return _ngrok_url()
    if m == "cloudflare-quick":
        return _quick_url()
    if m in SSH_MODES:
        return _ssh_url()
    return None


def status() -> dict:
    return {"mode": mode(), "public_url": public_url(),
            "admin_local_only": admin_local_only()}


def admin_local_only() -> bool:
    """Keep /admin unreachable from the internet. On by default whenever a tunnel is active."""
    raw = os.environ.get("ADMIN_LOCAL_ONLY", "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return active()


def via_internet(headers, server=None) -> bool:
    """True when a request evidently arrived through a tunnel or reverse proxy.

    ``server`` is the (host, port) the connection was accepted on (ASGI ``scope["server"]``).
    """
    if server and server[0] == TUNNEL_BIND:
        return True
    return any(h in headers for h in _FORWARDING_HEADERS)
