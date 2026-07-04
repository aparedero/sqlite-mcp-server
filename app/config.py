"""Runtime configuration, read once from environment variables."""
import os

from . import __version__

VERSION = __version__

# Project identity, shown in the admin UI, the startup banner and the Helm
# chart — kept here once so it isn't hand-copied in several places.
AUTHOR = "aparedero"
REPO_URL = "https://github.com/aparedero/sqlite-mcp-server"


def _flag(name: str, default: str = "false") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


# Where the SQLite files live. In the container this is the writable volume.
DATA_DIR = os.environ.get("MCP_DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(__file__)), "data"))

# Network binding for the combined app (MCP endpoints + admin panel).
HOST = os.environ.get("MCP_HOST", "0.0.0.0")
PORT = int(os.environ.get("MCP_PORT", "8080"))

# Admin panel.
ADMIN_PATH = "/" + os.environ.get("MCP_ADMIN_PATH", "admin").strip("/")
ADMIN_USER = os.environ.get("MCP_ADMIN_USER", "admin")
# If set, this password wins over any generated/stored one.
ADMIN_PASSWORD_ENV = os.environ.get("ADMIN_PASSWORD", "").strip()

# Default databases created on first boot, and whether to fill them with demo
# rows. The two historical names (store, agenda) are always provisioned.
SEED_DEMO_DATA = _flag("SEED_DEMO_DATA", "false")

# Extra databases to auto-create on boot, e.g. one per student:
#   MCP_DATABASES="alice,bob,carol"
# Each is created from MCP_STUDENT_TEMPLATE (default: contacts, with demo data).
STUDENT_DATABASES = [n.strip() for n in os.environ.get("MCP_DATABASES", "").split(",") if n.strip()]
STUDENT_TEMPLATE = os.environ.get("MCP_STUDENT_TEMPLATE", "contacts").strip() or "contacts"

# Whether the process may re-exec itself to hot-apply structural changes
# (adding/removing a whole database). Enabled in the container entrypoint.
RELOAD_ON_CHANGE = _flag("MCP_RELOAD_ON_CHANGE", "false")

# Rows returned by a single MCP query / admin table page.
MAX_ROWS = int(os.environ.get("MCP_MAX_ROWS", "200"))
