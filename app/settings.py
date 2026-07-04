"""Runtime, admin-editable settings stored in the data volume.

- Whether the landing page at ``/`` is public (LANDING env overrides+locks).
- Whether MCP requests are appended to per-database .log files
  (MCP_LOG_REQUESTS env overrides+locks).
"""
import json
import os

from . import config

_FILE = "settings.json"


def _path() -> str:
    return os.path.join(config.DATA_DIR, _FILE)


def _load() -> dict:
    try:
        with open(_path(), encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save(data: dict) -> None:
    os.makedirs(config.DATA_DIR, exist_ok=True)
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, _path())


def _env_landing() -> bool | None:
    v = os.environ.get("LANDING", "").strip().lower()
    if v in ("public", "true", "1", "yes", "on"):
        return True
    if v in ("private", "false", "0", "no", "off"):
        return False
    return None


def landing_locked_by_env() -> bool:
    return _env_landing() is not None


def landing_public() -> bool:
    env = _env_landing()
    if env is not None:
        return env
    return bool(_load().get("landing_public", True))


def set_landing_public(value: bool) -> None:
    if landing_locked_by_env():
        raise PermissionError(
            "Landing visibility is fixed by the LANDING environment variable."
        )
    data = _load()
    data["landing_public"] = bool(value)
    _save(data)


def _env_flag(name: str) -> bool | None:
    v = os.environ.get(name, "").strip().lower()
    if v in ("true", "1", "yes", "on"):
        return True
    if v in ("false", "0", "no", "off"):
        return False
    return None


def logging_locked_by_env() -> bool:
    return _env_flag("MCP_LOG_REQUESTS") is not None


def logging_enabled() -> bool:
    env = _env_flag("MCP_LOG_REQUESTS")
    if env is not None:
        return env
    return bool(_load().get("logging_enabled", True))


def set_logging_enabled(value: bool) -> None:
    if logging_locked_by_env():
        raise PermissionError(
            "MCP request logging is fixed by the MCP_LOG_REQUESTS environment variable."
        )
    data = _load()
    data["logging_enabled"] = bool(value)
    _save(data)
