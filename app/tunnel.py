"""Public-internet access: which tunnel is configured, its public URL, and admin lock-down.

Tunnels run as child processes of the container (see entrypoint.py). This module only
*describes* them, so it is safe to call from request handlers.

TUNNEL modes
  none              local only (default)
  ngrok             needs NGROK_AUTHTOKEN (optional reserved NGROK_DOMAIN)
  cloudflare        named Cloudflare tunnel, needs TUNNEL_TOKEN (set PUBLIC_URL to your hostname)
  cloudflare-quick  no account, no token: a random https://<words>.trycloudflare.com URL
"""
import json
import os
import re
import tempfile
import urllib.request

QUICK_LOG = os.path.join(tempfile.gettempdir(), "cloudflared-quick.log")
_QUICK_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
_ALIASES = {"quick": "cloudflare-quick", "trycloudflare": "cloudflare-quick",
            "cloudflare_quick": "cloudflare-quick"}
MODES = ("ngrok", "cloudflare", "cloudflare-quick")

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


def via_internet(headers) -> bool:
    return any(h in headers for h in _FORWARDING_HEADERS)
