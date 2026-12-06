"""Security tests for the upload validator. Run: python -m unittest discover -s tests -v

They exercise the real isolated worker (a separate ``python -I`` process) with hostile and
malformed inputs and assert that nothing outside the scratch area is touched.
"""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_DATA = tempfile.mkdtemp(prefix="mcp-test-")
os.environ["MCP_DATA_DIR"] = _DATA
os.environ["MCP_MAX_UPLOAD_MB"] = "5"

from app import registry, upload  # noqa: E402


def read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def exec_sql(path, sql):
    conn = sqlite3.connect(path)
    try:
        conn.execute(sql)
        conn.commit()
    finally:
        conn.close()


def scalar(path, sql):
    conn = sqlite3.connect(path)
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()


def make_db(path, sql):
    conn = sqlite3.connect(path)
    conn.executescript(sql)
    conn.commit()
    conn.close()
    return path


class UploadSandboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mcp-up-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def staged(self, data: bytes, name="whatever.bin") -> str:
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    # --- classification is by content, never by name ---------------------------------
    def test_sqlite_with_misleading_extension_is_accepted(self):
        src = make_db(os.path.join(self.tmp, "photo.jpg"), "CREATE TABLE t(a); INSERT INTO t VALUES (1);")
        kind, summary, path = upload.validate_to_database(src)
        self.assertEqual(kind, "sqlite")
        self.assertEqual(summary["tables"], ["t"])
        self.assertEqual(path, src)

    def test_several_statements_on_one_line_and_semicolons_in_strings(self):
        src = self.staged(b"CREATE TABLE a(x TEXT); INSERT INTO a VALUES ('a;b'); INSERT INTO a VALUES ('c');"
                          b"\nCREATE TRIGGER t AFTER INSERT ON a BEGIN UPDATE a SET x = x || '!'; END;\n")
        kind, summary, built = upload.validate_to_database(src)
        self.assertEqual((kind, summary["triggers"]), ("sql", 1))
        self.assertEqual(scalar(built, "SELECT count(*) FROM a"), 2)

    def test_sql_script_without_extension_is_accepted(self):
        src = self.staged(b"CREATE TABLE a(x INTEGER);\nINSERT INTO a VALUES (7);\n", "no_extension")
        kind, summary, built = upload.validate_to_database(src)
        self.assertEqual(kind, "sql")
        self.assertEqual(summary["tables"], ["a"])
        self.assertEqual(scalar(built, "SELECT x FROM a"), 7)

    def test_sql_with_utf8_bom_and_comments(self):
        src = self.staged("﻿-- dump\n/* c */ CREATE TABLE ñ(a);\n".encode("utf-8"))
        self.assertEqual(upload.validate_to_database(src)[0], "sql")

    # --- things that are not databases or SQL ----------------------------------------
    def test_rejects_binary_garbage(self):
        for blob in (os.urandom(4096), b"MZ\x90\x00" + b"\x00" * 600, b"PK\x03\x04" + b"\x00" * 200, b"\x89PNG\r\n\x1a\n" + b"\x00" * 99):
            with self.assertRaises(upload.UploadError):
                upload.validate_to_database(self.staged(blob))

    def test_rejects_plain_text_that_is_not_sql(self):
        for text in (b"hello world, this is not sql\n", b"<html><script>alert(1)</script></html>", b"#!/bin/sh\nrm -rf /\n"):
            with self.assertRaises(upload.UploadError):
                upload.validate_to_database(self.staged(text))

    def test_rejects_unterminated_script_and_invalid_utf8(self):
        with self.assertRaises(upload.UploadError):
            upload.validate_to_database(self.staged(b"CREATE TABLE a(x)"))
        with self.assertRaises(upload.UploadError):
            upload.validate_to_database(self.staged(b"CREATE TABLE a(x); -- \xff\xfe\n"))

    def test_rejects_empty_and_header_only_files(self):
        with self.assertRaises(upload.UploadError):
            upload.validate_to_database(self.staged(b""))
        with self.assertRaises(upload.UploadError):
            upload.validate_to_database(self.staged(b"SQLite format 3\x00" + b"\x00" * 84))

    def test_rejects_corrupted_database(self):
        src = make_db(os.path.join(self.tmp, "ok.db"), "CREATE TABLE t(a); " + "INSERT INTO t VALUES (hex(randomblob(500)));" * 200)
        data = bytearray(read_bytes(src))
        for i in range(2048, len(data) - 1, 97):  # scribble over the b-tree pages, keep the header intact
            data[i] = (data[i] + 1) & 0xFF
        with self.assertRaises(upload.UploadError):
            upload.validate_to_database(self.staged(bytes(data)))

    def test_rejects_truncated_database(self):
        src = make_db(os.path.join(self.tmp, "t.db"), "CREATE TABLE t(a); " + "INSERT INTO t VALUES (hex(randomblob(500)));" * 200)
        data = read_bytes(src)
        with self.assertRaises(upload.UploadError):
            upload.validate_to_database(self.staged(data[: len(data) // 3]))

    # --- hostile SQL scripts: nothing may escape the scratch database ----------------
    def test_script_cannot_attach_or_create_files_outside(self):
        target = os.path.join(self.tmp, "pwned.db").replace("\\", "/")
        for sql in (f"ATTACH DATABASE '{target}' AS x; CREATE TABLE x.t(a);",
                    f"CREATE TABLE a(b); VACUUM INTO '{target}';",
                    f"CREATE TABLE a(b); vacuum main INTO '{target}';",
                    "SELECT load_extension('/lib/x86_64-linux-gnu/libc.so.6');",
                    "CREATE TABLE a(b); SELECT writefile('/tmp/x', 'y');",
                    "CREATE VIRTUAL TABLE v USING fts5(a);",
                    "PRAGMA journal_mode = OFF;",
                    "PRAGMA writable_schema = ON; CREATE TABLE a(b);",
                    "ANALYZE; REINDEX;"):
            with self.subTest(sql=sql):
                with self.assertRaises(upload.UploadError):
                    upload.validate_to_database(self.staged(sql.encode()))
                self.assertFalse(os.path.exists(target), "script escaped the sandbox")

    def test_runaway_script_is_stopped(self):
        sql = ("CREATE TABLE a(x);\n"
               "WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM c) INSERT INTO a SELECT n FROM c;\n")
        with self.assertRaises(upload.UploadError) as ctx:
            upload.validate_to_database(self.staged(sql.encode()))
        self.assertNotIn("disk I/O", str(ctx.exception))
        leftovers = [f for f in os.listdir(upload.staging_dir()) if "built" in f]
        self.assertEqual(leftovers, [], "rejected scratch databases must be cleaned up")

    def test_memory_bomb_is_refused(self):
        for sql in ("CREATE TABLE a(x); INSERT INTO a VALUES (zeroblob(2000000000));",
                    "CREATE TABLE a(x); INSERT INTO a SELECT replace(hex(zeroblob(1000000)), '0', hex(zeroblob(1000000)));"):
            with self.assertRaises(upload.UploadError):
                upload.validate_to_database(self.staged(sql.encode()))

    def test_database_with_virtual_table_is_rejected(self):
        src = make_db(os.path.join(self.tmp, "v.db"), "CREATE VIRTUAL TABLE docs USING fts5(body);")
        with self.assertRaises(upload.UploadError):
            upload.validate_to_database(src)

    def test_database_with_malicious_trigger_and_view_is_not_executed_by_validation(self):
        marker = os.path.join(self.tmp, "marker.txt").replace("\\", "/")
        src = make_db(os.path.join(self.tmp, "evil.db"),
                      "CREATE TABLE t(a); CREATE TABLE log(m);"
                      "CREATE TRIGGER tr AFTER INSERT ON t BEGIN INSERT INTO log VALUES ('fired'); END;"
                      "CREATE VIEW v AS SELECT load_extension('x') AS y;"
                      "INSERT INTO t VALUES (1);")
        before = read_bytes(src)
        kind, summary, _ = upload.validate_to_database(src)
        self.assertEqual((summary["triggers"], summary["views"]), (1, 1))
        self.assertEqual(read_bytes(src), before, "validation must not modify the upload")
        self.assertFalse(os.path.exists(marker))
        self.assertFalse(os.path.exists(src + "-wal") or os.path.exists(src + "-journal"))

    # --- size cap ----------------------------------------------------------------------
    def test_stream_over_limit_is_refused_and_cleaned_up(self):
        import asyncio

        async def chunks():
            for _ in range(7):
                yield b"x" * (1024 * 1024)

        before = set(os.listdir(upload.staging_dir()))
        with self.assertRaises(upload.TooLarge):
            asyncio.run(upload.save_stream(chunks()))
        self.assertEqual(set(os.listdir(upload.staging_dir())), before)

    # --- end to end through the registry ---------------------------------------------
    def test_import_publishes_only_validated_files(self):
        good = make_db(os.path.join(self.tmp, "g.sqlite3"), "CREATE TABLE people(id INTEGER PRIMARY KEY, n TEXT); INSERT INTO people(n) VALUES ('a');")
        info = registry.import_upload("good", good)
        self.assertEqual(info["kind"], "sqlite")
        self.assertIn("good", registry.names())
        self.assertEqual(registry.info("good")["row_counts"], {"people": 1})
        exec_sql(registry.db_path("good"), "DELETE FROM people")  # regenerate restores the pristine copy
        registry.reset("good")
        self.assertEqual(registry.info("good")["row_counts"], {"people": 1})

        with self.assertRaises(upload.UploadError):
            registry.import_upload("bad", self.staged(os.urandom(2048)))
        self.assertNotIn("bad", registry.names())
        with self.assertRaises(FileExistsError):
            registry.import_upload("good", self.staged(b"CREATE TABLE z(a);"))

    def test_sql_import_regenerates_from_snapshot(self):
        registry.import_upload("scripted", self.staged(b"CREATE TABLE s(a); INSERT INTO s VALUES (1),(2);"))
        exec_sql(registry.db_path("scripted"), "DELETE FROM s")
        registry.reset("scripted")
        self.assertEqual(registry.info("scripted")["row_counts"], {"s": 2})


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        shutil.rmtree(_DATA, ignore_errors=True)
