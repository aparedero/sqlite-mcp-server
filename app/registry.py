"""The set of databases served by this instance.

Each database is a single ``<name>.db`` file in DATA_DIR. A small
``registry.json`` next to them records which template each one was created
from, so "Regenerate" knows what to reseed it back to.

Databases can also come from a real, user-supplied SQLite file (see
``import_sqlite_file``) instead of a built-in template or a SQL script — the
upload is copied into DATA_DIR and the server only ever touches that copy.

All operations that add, remove, or rename a database run under ``_LOCK`` so
two requests can never create the same name twice.
"""
import json
import os
import re
import shutil
import sqlite3
import threading

from . import config, database, templates
from .tools_catalog import ALL_TOOL_NAMES

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,30}$")
_REGISTRY_FILE = "registry.json"
_SQLITE_MAGIC = b"SQLite format 3\x00"
_LOCK = threading.Lock()


def _registry_path() -> str:
    return os.path.join(config.DATA_DIR, _REGISTRY_FILE)


def db_path(name: str) -> str:
    return os.path.join(config.DATA_DIR, f"{name}.db")


def valid_name(name: str) -> bool:
    return bool(_NAME_RE.match(name)) and name != "registry"


def _load_meta() -> dict:
    try:
        with open(_registry_path(), encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_meta(meta: dict) -> None:
    os.makedirs(config.DATA_DIR, exist_ok=True)
    tmp = _registry_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    os.replace(tmp, _registry_path())


def _apply_template(name: str, template: str, with_seed: bool) -> None:
    tpl = templates.get_template(template)
    os.makedirs(config.DATA_DIR, exist_ok=True)
    path = db_path(name)
    if os.path.exists(path):
        os.remove(path)
    conn = database.connect(path)
    try:
        if tpl["schema"]:
            conn.executescript(tpl["schema"])
        if with_seed and tpl["seed"]:
            conn.executescript(tpl["seed"])
        conn.commit()
    finally:
        conn.close()


def names() -> list[str]:
    """All database names currently on disk (sorted)."""
    os.makedirs(config.DATA_DIR, exist_ok=True)
    found = {
        fn[:-3]
        for fn in os.listdir(config.DATA_DIR)
        if fn.endswith(".db") and valid_name(fn[:-3])
    }
    return sorted(found)


def info(name: str) -> dict:
    meta = _load_meta().get(name, {})
    path = db_path(name)
    exists = os.path.exists(path)
    tables = database.list_tables(path) if exists else []
    counts = {}
    if exists:
        with database.connect(path) as conn:
            for t in tables:
                counts[t] = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
    return {
        "name": name,
        "endpoint": f"/mcp-{name}/mcp",
        "template": meta.get("template", "unknown"),
        "tables": tables,
        "row_counts": counts,
        "size_bytes": os.path.getsize(path) if exists else 0,
        "auth_required": bool(meta.get("api_key")),
        "enabled_tools": _enabled_tools_from_meta(meta),
    }


def api_key(name: str) -> str | None:
    """The API key required to call this MCP endpoint, or None if it's open."""
    return _load_meta().get(name, {}).get("api_key") or None


def set_api_key(name: str, key: str | None) -> None:
    """Set (protect) or clear (None → open) the API key for a database."""
    meta = _load_meta()
    entry = meta.setdefault(name, {})
    if key:
        entry["api_key"] = key
    else:
        entry.pop("api_key", None)
    _save_meta(meta)


def _enabled_tools_from_meta(meta: dict) -> list[str]:
    stored = meta.get("enabled_tools")
    if stored is None:
        return list(ALL_TOOL_NAMES)
    return [t for t in stored if t in ALL_TOOL_NAMES]


def enabled_tools(name: str) -> list[str]:
    """MCP tools registered for this database (defaults to all of them)."""
    return _enabled_tools_from_meta(_load_meta().get(name, {}))


def set_enabled_tools(name: str, tools: list[str]) -> None:
    """Restrict which MCP tools this database's server registers.

    Structural change (tools are registered at FastMCP-build time) — the
    caller is responsible for triggering a reload for it to take effect.
    """
    meta = _load_meta()
    entry = meta.setdefault(name, {})
    entry["enabled_tools"] = [t for t in tools if t in ALL_TOOL_NAMES]
    _save_meta(meta)


def list_all() -> list[dict]:
    return [info(n) for n in names()]


def _check_new_name(name: str) -> None:
    """Shared guard for every database-creating path: valid, and not already taken.

    Only ever called while holding _LOCK, so the check and the creation that
    follows it are atomic — two concurrent requests for the same name can't
    both pass.
    """
    if not valid_name(name):
        raise ValueError(
            "Invalid name. Use 1-31 lowercase letters, digits, '-' or '_', "
            "starting with a letter or digit."
        )
    if os.path.exists(db_path(name)):
        raise FileExistsError(f"Database '{name}' already exists.")


def create(name: str, template: str = templates.DEFAULT_TEMPLATE, with_seed: bool = True) -> None:
    with _LOCK:
        _check_new_name(name)
        if template not in templates.TEMPLATES:
            raise ValueError(f"Unknown template '{template}'.")
        _apply_template(name, template, with_seed)
        meta = _load_meta()
        meta[name] = {"template": template}
        _save_meta(meta)


def _import_file(name: str) -> str:
    return os.path.join(config.DATA_DIR, f"{name}.import.sql")


def import_sql(name: str, sql_text: str) -> None:
    """Create a new database by running an uploaded SQL script (offline)."""
    with _LOCK:
        _check_new_name(name)
        if not sql_text or not sql_text.strip():
            raise ValueError("No SQL provided.")
        os.makedirs(config.DATA_DIR, exist_ok=True)
        path = db_path(name)
        conn = sqlite3.connect(path)
        try:
            conn.execute("PRAGMA foreign_keys = OFF")  # tolerate any insert order in a dump
            conn.executescript(sql_text)
            conn.commit()
        except Exception:
            conn.close()
            if os.path.exists(path):
                os.remove(path)
            raise
        conn.close()
        with open(_import_file(name), "w", encoding="utf-8") as fh:
            fh.write(sql_text)
        meta = _load_meta()
        meta[name] = {"template": "imported"}
        _save_meta(meta)


def _import_db_file(name: str) -> str:
    return os.path.join(config.DATA_DIR, f"{name}.import.db")


def _looks_like_sqlite(src) -> bool:
    pos = src.tell()
    header = src.read(len(_SQLITE_MAGIC))
    src.seek(pos)
    return header == _SQLITE_MAGIC


def import_sqlite_file(name: str, src) -> None:
    """Create a new database from a real, uploaded SQLite file (offline).

    ``src`` is a binary file-like object positioned at the start. The upload
    is copied into DATA_DIR as this database's live file *and* kept as a
    pristine copy for "Regenerate" — the original file the admin uploaded is
    never opened again and nothing is ever written back to it.
    """
    with _LOCK:
        _check_new_name(name)
        if not _looks_like_sqlite(src):
            raise ValueError("Not a valid SQLite database file.")
        os.makedirs(config.DATA_DIR, exist_ok=True)
        pristine = _import_db_file(name)
        with open(pristine, "wb") as fh:
            shutil.copyfileobj(src, fh)
        try:
            with sqlite3.connect(pristine) as conn:
                row = conn.execute("PRAGMA quick_check(1)").fetchone()
            ok = bool(row) and str(row[0]).lower() == "ok"
        except sqlite3.DatabaseError:
            ok = False
        if not ok:
            os.remove(pristine)
            raise ValueError("Not a usable SQLite database (failed integrity check).")
        shutil.copyfile(pristine, db_path(name))
        meta = _load_meta()
        meta[name] = {"template": "imported-db"}
        _save_meta(meta)


def reset(name: str, with_seed: bool = True) -> None:
    """Wipe and recreate a database from its template, imported SQL, or imported file."""
    with _LOCK:
        meta = _load_meta()
        template = meta.get(name, {}).get("template", templates.DEFAULT_TEMPLATE)
        if template == "imported" and os.path.exists(_import_file(name)):
            with open(_import_file(name), encoding="utf-8") as fh:
                sql_text = fh.read()
            if os.path.exists(db_path(name)):
                os.remove(db_path(name))
            conn = sqlite3.connect(db_path(name))
            try:
                conn.execute("PRAGMA foreign_keys = OFF")
                conn.executescript(sql_text)
                conn.commit()
            finally:
                conn.close()
            return
        if template == "imported-db" and os.path.exists(_import_db_file(name)):
            for suffix in ("", "-wal", "-shm"):
                extra = db_path(name) + suffix
                if os.path.exists(extra):
                    os.remove(extra)
            shutil.copyfile(_import_db_file(name), db_path(name))
            return
        if template not in templates.TEMPLATES:
            template = templates.DEFAULT_TEMPLATE
        _apply_template(name, template, with_seed)
        meta[name] = {"template": template}
        _save_meta(meta)


def delete(name: str) -> None:
    with _LOCK:
        path = db_path(name)
        if os.path.exists(path):
            os.remove(path)
        for suffix in ("-wal", "-shm"):
            extra = path + suffix
            if os.path.exists(extra):
                os.remove(extra)
        if os.path.exists(_import_file(name)):
            os.remove(_import_file(name))
        if os.path.exists(_import_db_file(name)):
            os.remove(_import_db_file(name))
        meta = _load_meta()
        meta.pop(name, None)
        _save_meta(meta)


def ensure_defaults() -> None:
    """Provision the databases that should always exist on a fresh volume."""
    meta = _load_meta()
    for name in ("store", "agenda"):
        template = "store" if name == "store" else "contacts"
        if not os.path.exists(db_path(name)):
            create(name, template=template, with_seed=config.SEED_DEMO_DATA)
        elif name not in meta:
            # Volume created by an older build: record the template so that
            # "Regenerate" reseeds it correctly instead of falling back.
            meta[name] = {"template": template}
            _save_meta(meta)
    for name in config.STUDENT_DATABASES:
        if valid_name(name) and not os.path.exists(db_path(name)):
            create(name, template=config.STUDENT_TEMPLATE, with_seed=True)
