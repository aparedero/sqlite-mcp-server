import json
import os
import re
import shutil
import threading
from contextlib import closing

from . import config, database, templates, upload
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
        with closing(database.connect(path)) as conn:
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
    return _load_meta().get(name, {}).get("api_key") or None


def set_api_key(name: str, key: str | None) -> None:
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
    return _enabled_tools_from_meta(_load_meta().get(name, {}))


def set_enabled_tools(name: str, tools: list[str]) -> None:
    meta = _load_meta()
    entry = meta.setdefault(name, {})
    entry["enabled_tools"] = [t for t in tools if t in ALL_TOOL_NAMES]
    _save_meta(meta)


def list_all() -> list[dict]:
    return [info(n) for n in names()]


def _check_new_name(name: str) -> None:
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
    """Legacy (v1.x) imported-script source; kept only so old data can still be regenerated."""
    return os.path.join(config.DATA_DIR, f"{name}.import.sql")


def _import_db_file(name: str) -> str:
    return os.path.join(config.DATA_DIR, f"{name}.import.db")


def _install_database(name: str, validated: str, label: str) -> None:
    """Keep a pristine copy (used by Regenerate) and publish a working copy."""
    pristine = _import_db_file(name)
    os.replace(validated, pristine)
    shutil.copyfile(pristine, db_path(name))
    meta = _load_meta()
    meta[name] = {"template": label}
    _save_meta(meta)


def import_upload(name: str, staged: str) -> dict:
    """Validate a staged upload in the sandbox and publish it as a new MCP database.

    ``staged`` may be a binary SQLite file or a SQL script, whatever its file name; the kind
    is decided from its content. Nothing is published unless the sandbox accepts it.
    """
    with _LOCK:
        _check_new_name(name)
        os.makedirs(config.DATA_DIR, exist_ok=True)
        kind, summary, validated = upload.validate_to_database(staged)
        try:
            _install_database(name, validated, "imported-db" if kind == "sqlite" else "imported-sql")
        finally:
            upload.remove_db_files(validated)
        return {"kind": kind, "tables": summary.get("tables", []),
                "views": summary.get("views", 0), "triggers": summary.get("triggers", 0)}


def _replace_working_copy(name: str, source: str) -> None:
    for suffix in ("", "-wal", "-shm"):
        extra = db_path(name) + suffix
        if os.path.exists(extra):
            os.remove(extra)
    shutil.copyfile(source, db_path(name))


def reset(name: str, with_seed: bool = True) -> None:
    with _LOCK:
        meta = _load_meta()
        template = meta.get(name, {}).get("template", templates.DEFAULT_TEMPLATE)
        if template == "imported" and os.path.exists(_import_file(name)):
            # v1.x data: replay the stored script, but inside the sandbox this time.
            built = _import_file(name) + ".built"
            try:
                upload.run_worker("build-sql", _import_file(name), built)
                _replace_working_copy(name, built)
            finally:
                if os.path.exists(built):
                    os.remove(built)
            return
        if template in ("imported-db", "imported-sql") and os.path.exists(_import_db_file(name)):
            _replace_working_copy(name, _import_db_file(name))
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
    meta = _load_meta()
    for name in ("store", "agenda"):
        template = "store" if name == "store" else "contacts"
        if not os.path.exists(db_path(name)):
            create(name, template=template, with_seed=config.SEED_DEMO_DATA)
        elif name not in meta:
            meta[name] = {"template": template}
            _save_meta(meta)
    for name in config.STUDENT_DATABASES:
        if valid_name(name) and not os.path.exists(db_path(name)):
            create(name, template=config.STUDENT_TEMPLATE, with_seed=True)
