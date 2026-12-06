import os

from . import __version__

VERSION = __version__

AUTHOR = "aparedero"
REPO_URL = "https://github.com/aparedero/sqlite-mcp-server"


def _flag(name: str, default: str = "false") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


DATA_DIR = os.environ.get("MCP_DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(__file__)), "data"))

HOST = os.environ.get("MCP_HOST", "0.0.0.0")
PORT = int(os.environ.get("MCP_PORT", "8080"))

ADMIN_PATH = "/" + os.environ.get("MCP_ADMIN_PATH", "admin").strip("/")
ADMIN_USER = os.environ.get("MCP_ADMIN_USER", "admin")
ADMIN_PASSWORD_ENV = os.environ.get("ADMIN_PASSWORD", "").strip()

SEED_DEMO_DATA = _flag("SEED_DEMO_DATA", "false")

STUDENT_DATABASES = [n.strip() for n in os.environ.get("MCP_DATABASES", "").split(",") if n.strip()]
STUDENT_TEMPLATE = os.environ.get("MCP_STUDENT_TEMPLATE", "contacts").strip() or "contacts"

RELOAD_ON_CHANGE = _flag("MCP_RELOAD_ON_CHANGE", "false")

MAX_ROWS = int(os.environ.get("MCP_MAX_ROWS", "200"))

# Largest file accepted by the upload/import forms (checked while streaming, before any inspection).
MAX_UPLOAD_MB = max(1, int(os.environ.get("MCP_MAX_UPLOAD_MB", "50")))
