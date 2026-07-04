"""Low-level SQLite helpers shared by the MCP tools and the admin panel."""
import sqlite3

# Statements that change the schema or touch the engine are blocked for the
# MCP `execute` tool (students only get to read/write rows). The admin SQL
# console bypasses this guard on purpose.
BLOCKED_KEYWORDS = {"DROP", "CREATE", "ALTER", "TRUNCATE", "ATTACH", "DETACH", "VACUUM", "PRAGMA"}
WRITE_KEYWORDS = {"INSERT", "UPDATE", "DELETE"}


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def first_keyword(sql: str) -> str:
    stripped = sql.strip()
    return stripped.split()[0].upper() if stripped else ""


def list_tables(path: str) -> list[str]:
    with connect(path) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    return [r["name"] for r in rows]


def table_columns(path: str, table: str) -> list[dict]:
    with connect(path) as conn:
        rows = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    return [
        {"name": r["name"], "type": r["type"], "pk": bool(r["pk"]), "notnull": bool(r["notnull"])}
        for r in rows
    ]


def run_select(path: str, sql: str, params=None, limit: int | None = None) -> list[dict]:
    with connect(path) as conn:
        cur = conn.execute(sql, params or [])
        rows = cur.fetchmany(limit) if limit else cur.fetchall()
    return [dict(r) for r in rows]
