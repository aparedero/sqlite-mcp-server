"""Isolated worker that inspects an untrusted upload. Never imported by the server.

It is launched by ``app.upload`` as ``python -I sandbox_worker.py <mode> <input> <output>
<max_bytes>`` inside a throwaway directory, with a minimal environment, hard resource
limits (CPU, memory, file size, open files) and a wall-clock timeout enforced by the parent.
It uses the standard library only (``-I`` ignores PYTHONPATH and the script directory).

Modes
  check-db   the input is a binary SQLite file. It is opened read-only + immutable, with an
             authorizer that only allows SELECT/READ and a few harmless PRAGMAs, with
             ``trusted_schema`` off and no extension loading. Nothing in it is ever executed
             as a script; it is only integrity-checked and its schema is listed.
  build-sql  the input is a SQL text script. It is replayed statement by statement into a
             scratch database (``output``) under a deny-by-default authorizer: no ATTACH /
             DETACH / VACUUM / virtual tables / extension functions, and only an allow-list
             of PRAGMAs. The scratch database then replaces the script as the served data.

The only thing written to stdout is one JSON line: {"ok": true, ...} or {"ok": false, "error": ...}.
"""
import json
import os
import re
import sqlite3
import sys
import time

WALL_SECONDS = 20.0  # in-process budget; the parent also kills the process after its own timeout
_SAFE_PRAGMAS = {"foreign_keys", "defer_foreign_keys", "user_version", "application_id",
                 "recursive_triggers", "page_count", "schema_version", "table_info",
                 "table_xinfo", "index_list", "index_info", "foreign_key_list", "quick_check"}
_BAD_FUNCTIONS = {"load_extension", "fts3_tokenizer", "readfile", "writefile", "edit", "zipfile"}
_BAD_SCRIPT_KEYWORDS = {"ATTACH", "DETACH", "VACUUM", "REINDEX", "ANALYZE", "LOAD"}
_OK_SCRIPT_KEYWORDS = {"CREATE", "INSERT", "REPLACE", "UPDATE", "DELETE", "DROP", "ALTER", "BEGIN",
                       "COMMIT", "END", "ROLLBACK", "SAVEPOINT", "RELEASE", "PRAGMA", "WITH", "SELECT"}
_LEADING_JUNK = re.compile(r"\A(?:\s+|--[^\n]*(?:\n|\Z)|/\*.*?\*/)*", re.S)


class Reject(Exception):
    pass


def _emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def _limits(max_bytes: int) -> None:
    try:
        import resource
    except ImportError:  # non-POSIX (local development on Windows); the parent still has a timeout
        return
    def cap(res, value):
        try:
            _, hard = resource.getrlimit(res)
            value = value if hard in (-1, resource.RLIM_INFINITY) else min(value, hard)
            resource.setrlimit(res, (value, value))
        except (ValueError, OSError):
            pass
    cap(resource.RLIMIT_CPU, 30)
    cap(resource.RLIMIT_AS, 768 * 1024 * 1024)
    cap(resource.RLIMIT_FSIZE, max_bytes + 4 * 1024 * 1024)
    cap(resource.RLIMIT_NOFILE, 32)
    cap(resource.RLIMIT_CORE, 0)


def _harden(conn: sqlite3.Connection, deadline: float) -> None:
    try:
        conn.enable_load_extension(False)
    except (AttributeError, sqlite3.NotSupportedError):
        pass
    for attr, value in (("SQLITE_LIMIT_ATTACHED", 0), ("SQLITE_LIMIT_LENGTH", 64 * 1024 * 1024),
                        ("SQLITE_LIMIT_SQL_LENGTH", 4 * 1024 * 1024), ("SQLITE_LIMIT_COLUMN", 2000),
                        ("SQLITE_LIMIT_EXPR_DEPTH", 200), ("SQLITE_LIMIT_COMPOUND_SELECT", 100),
                        ("SQLITE_LIMIT_VARIABLE_NUMBER", 999), ("SQLITE_LIMIT_TRIGGER_DEPTH", 20)):
        try:
            conn.setlimit(getattr(sqlite3, attr), value)
        except (AttributeError, sqlite3.Error):
            pass
    conn.execute("PRAGMA trusted_schema = OFF")  # schema objects may only call innocuous functions
    conn.execute("PRAGMA cache_size = -8192")
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 50000)


def _authorizer(*, writable: bool):
    deny, ok = sqlite3.SQLITE_DENY, sqlite3.SQLITE_OK
    read_only_actions = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE}

    def auth(action, arg1, arg2, dbname, source):
        if action == sqlite3.SQLITE_FUNCTION:
            return deny if (arg2 or "").lower() in _BAD_FUNCTIONS else ok
        if action == sqlite3.SQLITE_PRAGMA:
            return ok if (arg1 or "").lower() in _SAFE_PRAGMAS else deny
        if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH,
                      getattr(sqlite3, "SQLITE_CREATE_VTABLE", 29), getattr(sqlite3, "SQLITE_DROP_VTABLE", 30)):
            return deny
        if not writable:
            return ok if action in read_only_actions else deny
        return ok
    return auth


def _check_header(path: str) -> None:
    with open(path, "rb") as fh:
        head = fh.read(100)
    if len(head) < 100 or head[:16] != b"SQLite format 3\x00":
        raise Reject("Not a SQLite database file (bad header).")
    page = int.from_bytes(head[16:18], "big")
    page = 65536 if page == 1 else page
    if page < 512 or page > 65536 or page & (page - 1):
        raise Reject("Corrupt SQLite header (invalid page size).")
    if head[18] not in (1, 2) or head[19] not in (1, 2):
        raise Reject("Unsupported SQLite file format version.")
    if (head[21], head[22], head[23]) != (64, 32, 32):
        raise Reject("Corrupt SQLite header (invalid payload fractions).")
    if int.from_bytes(head[56:60], "big") not in (1, 2, 3):
        raise Reject("Corrupt SQLite header (invalid text encoding).")
    if os.path.getsize(path) < page:
        raise Reject("Truncated SQLite file.")


def _summarize(conn: sqlite3.Connection) -> dict:
    rows = conn.execute("SELECT type, name, sql FROM sqlite_master").fetchall()
    tables = sorted(n for t, n, _ in rows if t == "table" and not n.startswith("sqlite_"))
    virtual = [n for t, n, s in rows if t == "table" and (s or "").lstrip().upper().startswith("CREATE VIRTUAL")]
    if virtual:
        raise Reject("Virtual tables are not allowed (found: " + ", ".join(virtual[:3]) + ").")
    return {
        "tables": tables,
        "views": sum(1 for t, _, _ in rows if t == "view"),
        "triggers": sum(1 for t, _, _ in rows if t == "trigger"),
        "indexes": sum(1 for t, _, _ in rows if t == "index"),
    }


def check_db(src: str, max_bytes: int) -> dict:
    _check_header(src)
    uri = "file:" + src.replace("\\", "/").replace("?", "%3f").replace("#", "%23") + "?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True, timeout=2)
    try:
        _harden(conn, time.monotonic() + WALL_SECONDS)
        conn.set_authorizer(_authorizer(writable=False))
        try:
            row = conn.execute("PRAGMA quick_check(1)").fetchone()
        except sqlite3.DatabaseError as exc:
            raise Reject(f"Not a usable SQLite database ({exc}).")
        if not row or str(row[0]).lower() != "ok":
            raise Reject("Not a usable SQLite database (failed integrity check).")
        return {"kind": "sqlite", **_summarize(conn)}
    except sqlite3.DatabaseError as exc:
        raise Reject(f"Not a usable SQLite database ({exc}).")
    finally:
        conn.close()


def _statements(path: str):
    """Yield complete SQL statements from a UTF-8 text file without executing anything.

    A statement ends at a ';' that sqlite3.complete_statement() accepts, so semicolons inside
    strings, comments and trigger bodies do not split it, and several statements on one line
    are separated correctly.
    """
    pending = ""
    first = True
    with open(path, "rb") as fh:
        if b"\x00" in fh.read(8192):
            raise Reject("Not a SQLite database or a SQL script: the file contains unrecognised binary data.")
        fh.seek(0)
        try:
            for raw in fh:
                if first and raw.startswith(b"\xef\xbb\xbf"):
                    raw = raw[3:]  # UTF-8 byte order mark
                first = False
                pending += raw.decode("utf-8")
                pos = 0
                while True:
                    i = pending.find(";", pos)
                    if i < 0:
                        break
                    if sqlite3.complete_statement(pending[: i + 1]):
                        yield pending[: i + 1]
                        pending = pending[i + 1:]
                        pos = 0
                    else:
                        pos = i + 1
        except UnicodeDecodeError:
            raise Reject("Not a SQLite database or a SQL script: the file is not valid UTF-8 text.")
    if _LEADING_JUNK.sub("", pending).strip():
        raise Reject("Not a valid SQL script: the last statement is not terminated with ';'.")


def build_sql(src: str, dst: str, max_bytes: int) -> dict:
    conn = sqlite3.connect(dst, timeout=2)
    count = 0
    try:
        _harden(conn, time.monotonic() + WALL_SECONDS)
        conn.set_authorizer(_authorizer(writable=True))
        conn.isolation_level = None  # the script drives its own BEGIN/COMMIT
        conn.execute("PRAGMA foreign_keys = OFF")
        for stmt in _statements(src):
            body = _LEADING_JUNK.sub("", stmt)
            if not body.strip():
                continue  # comment-only chunk
            keyword = re.match(r"[A-Za-z]+", body)
            keyword = keyword.group(0).upper() if keyword else ""
            if keyword in _BAD_SCRIPT_KEYWORDS or keyword not in _OK_SCRIPT_KEYWORDS:
                raise Reject(f"Statement not allowed in an imported script: {keyword or body[:20]!r}.")
            try:
                conn.execute(body)
            except sqlite3.Error as exc:
                text = str(exc).lower()
                if "disk i/o" in text or "disk is full" in text or "interrupted" in text:
                    raise Reject(f"Statement {count + 1} produces more data or takes longer than the import "
                                 "limits allow; the script was stopped.")
                raise Reject(f"SQL error in statement {count + 1}: {exc}")
            count += 1
        if count == 0:
            raise Reject("The file contains no SQL statements.")
        if conn.in_transaction:
            conn.execute("COMMIT")
        conn.set_authorizer(_authorizer(writable=False))
        row = conn.execute("PRAGMA quick_check(1)").fetchone()
        if not row or str(row[0]).lower() != "ok":
            raise Reject("The script produced an inconsistent database.")
        return {"kind": "sql", "statements": count, **_summarize(conn)}
    finally:
        conn.close()


def main(argv: list) -> int:
    try:
        mode, src, dst, max_bytes = argv[1], argv[2], argv[3], int(argv[4])
        _limits(max_bytes)
        if mode == "check-db":
            result = check_db(src, max_bytes)
        elif mode == "build-sql":
            result = build_sql(src, dst, max_bytes)
        else:
            raise Reject("Unknown mode.")
        _emit({"ok": True, **result})
        return 0
    except Reject as exc:
        _emit({"ok": False, "error": str(exc)})
    except MemoryError:
        _emit({"ok": False, "error": "The file needs too much memory to inspect."})
    except Exception as exc:  # never leak a traceback with paths to the client
        _emit({"ok": False, "error": f"Could not inspect the file ({type(exc).__name__})."})
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
