"""Safe intake of untrusted uploaded files.

The server process never parses or executes the uploaded content itself:

1. The body is streamed to a private staging file (mode 0600, inside the data volume, not
   /tmp) with a hard size cap, so a huge upload cannot exhaust memory or tmpfs.
2. The kind of file is decided from its *bytes* (SQLite magic header, otherwise text), never
   from its name or extension, which can be anything.
3. The inspection runs in a separate, resource-limited ``python -I`` process
   (``sandbox_worker.py``) with an empty environment, a throwaway working directory and a
   wall-clock timeout. A crash, hang or exploit attempt there cannot touch the server.
4. Only after the worker reports success is the validated file installed as a database.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from . import config

SQLITE_MAGIC = b"SQLite format 3\x00"
WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sandbox_worker.py")
TIMEOUT_SECONDS = 40
_STALE_AFTER = 3600


class UploadError(ValueError):
    """The upload was refused; the message is safe to show to the user."""


class TooLarge(UploadError):
    pass


def max_bytes() -> int:
    return config.MAX_UPLOAD_MB * 1024 * 1024


def staging_dir() -> str:
    path = os.path.join(config.DATA_DIR, ".uploads")
    os.makedirs(path, mode=0o700, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def cleanup_stale() -> None:
    """Remove leftovers from interrupted uploads (called on boot)."""
    root = staging_dir()
    cutoff = time.time() - _STALE_AFTER
    for entry in os.listdir(root):
        p = os.path.join(root, entry)
        try:
            if os.path.getmtime(p) < cutoff:
                shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
        except OSError:
            pass


def too_large() -> TooLarge:
    return TooLarge(f"The file is larger than the {config.MAX_UPLOAD_MB} MB upload limit "
                    f"(set MCP_MAX_UPLOAD_MB to change it).")


async def save_stream(chunks) -> str:
    """Stream an async iterator of bytes into a private staging file; returns its path."""
    fd, path = tempfile.mkstemp(dir=staging_dir(), suffix=".upload")
    written = 0
    try:
        with os.fdopen(fd, "wb") as fh:
            async for chunk in chunks:
                written += len(chunk)
                if written > max_bytes():
                    raise too_large()
                fh.write(chunk)
        if written == 0:
            raise UploadError("The file is empty.")
        return path
    except BaseException:
        _remove(path)
        raise


def save_fileobj(src) -> str:
    """Copy a file-like object (e.g. a multipart upload) into a private staging file."""
    fd, path = tempfile.mkstemp(dir=staging_dir(), suffix=".upload")
    written = 0
    try:
        with os.fdopen(fd, "wb") as fh:
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes():
                    raise too_large()
                fh.write(chunk)
        if written == 0:
            raise UploadError("The file is empty.")
        return path
    except BaseException:
        _remove(path)
        raise


def save_text(text: str) -> str:
    data = text.encode("utf-8")
    if len(data) > max_bytes():
        raise too_large()
    fd, path = tempfile.mkstemp(dir=staging_dir(), suffix=".upload")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return path


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def remove_db_files(path: str) -> None:
    for suffix in ("", "-journal", "-wal", "-shm"):
        _remove(path + suffix)


def sniff(path: str) -> str:
    """Classify by content only: 'sqlite' (binary database) or 'sql' (text script)."""
    with open(path, "rb") as fh:
        head = fh.read(len(SQLITE_MAGIC))
    return "sqlite" if head == SQLITE_MAGIC else "sql"


def _clean_env() -> dict:
    env = {"PYTHONIOENCODING": "utf-8"}
    if os.name == "nt":  # Python cannot start on Windows without these (local development only)
        env.update({k: v for k, v in os.environ.items() if k in ("SYSTEMROOT", "TEMP", "TMP")})
    return env


def run_worker(mode: str, src: str, dst: str = "") -> dict:
    """Run the isolated inspector and return its JSON verdict (raises UploadError on refusal)."""
    workdir = tempfile.mkdtemp(dir=staging_dir())
    try:
        cmd = [sys.executable, "-I", WORKER, mode, os.path.abspath(src),
               os.path.abspath(dst) if dst else os.devnull, str(max_bytes())]
        try:
            proc = subprocess.run(
                cmd, cwd=workdir, env=_clean_env(), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=TIMEOUT_SECONDS,
                close_fds=True, start_new_session=(os.name == "posix"),
            )
        except subprocess.TimeoutExpired:
            raise UploadError("Inspecting the file took too long and was cancelled.")
        out = proc.stdout[-65536:].decode("utf-8", "replace").strip().splitlines()
        try:
            verdict = json.loads(out[-1]) if out else {}
        except json.JSONDecodeError:
            verdict = {}
        if not verdict.get("ok"):
            raise UploadError(verdict.get("error") or "The file could not be inspected safely.")
        return verdict
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def validate_to_database(staged: str) -> tuple[str, dict, str]:
    """Inspect a staged upload. Returns (kind, summary, path_of_validated_database).

    For a binary SQLite file the staged file itself is the database (it was only opened
    read-only inside the sandbox). For a SQL script the database is the scratch file that the
    sandbox built, so what gets served is exactly what the sandbox produced.
    """
    kind = sniff(staged)
    if kind == "sqlite":
        return kind, run_worker("check-db", staged), staged
    built = staged + ".built"
    try:
        summary = run_worker("build-sql", staged, built)
    except BaseException:
        remove_db_files(built)
        raise
    return kind, summary, built
