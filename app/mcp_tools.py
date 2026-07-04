"""Build a FastMCP server exposing generic SQLite tools for one database."""
import json

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from . import config, database, registry
from .tools_catalog import ALL_TOOL_NAMES

# The MCP SDK's DNS-rebinding guard defaults to only allowing Host headers of
# 127.0.0.1/localhost — sensible for a purely local dev server, but this
# server is designed to be reached through a public tunnel domain (ngrok/
# Cloudflare) or a student's own hostname, which the SDK has no way to know
# in advance. Access control here is handled by our own optional per-database
# API key (see registry.api_key), so the SDK's Host/Origin check is disabled
# rather than trying to guess every valid public hostname up front.
_OPEN_TRANSPORT_SECURITY = TransportSecuritySettings(enable_dns_rebinding_protection=False)


def build_mcp(name: str, enabled_tools=None) -> FastMCP:
    """Return a FastMCP instance whose tools operate on the '<name>' database.

    `enabled_tools` restricts which of the catalog tools are actually
    registered (and therefore visible to MCP clients); defaults to all of
    them. See tools_catalog.py for the full list.
    """
    enabled = set(ALL_TOOL_NAMES) if enabled_tools is None else set(enabled_tools)
    path = registry.db_path(name)
    mcp = FastMCP(f"mcp-{name}", website_url=config.REPO_URL, stateless_http=True,
                  transport_security=_OPEN_TRANSPORT_SECURITY)

    def conn():
        return database.connect(path)

    # ── read ────────────────────────────────────────────────
    if "list_tables" in enabled:
        @mcp.tool()
        def list_tables() -> str:
            """List all tables in this database."""
            return json.dumps(database.list_tables(path))

    if "describe_table" in enabled:
        @mcp.tool()
        def describe_table(table_name: str) -> str:
            """Return the schema (columns, types, primary keys) of a table."""
            cols = database.table_columns(path, table_name)
            if not cols:
                return f"Table '{table_name}' not found."
            return json.dumps(cols)

    if "query" in enabled:
        @mcp.tool()
        def query(sql: str) -> str:
            """Run a read-only SELECT query and return rows as JSON (capped).

            Only SELECT is allowed here; use execute() for writes.
            """
            if database.first_keyword(sql) != "SELECT":
                return "Error: only SELECT queries are allowed. Use execute() for INSERT/UPDATE/DELETE."
            rows = database.run_select(path, sql, limit=config.MAX_ROWS)
            return json.dumps(rows, default=str)

    if "search_table" in enabled:
        @mcp.tool()
        def search_table(table_name: str, term: str) -> str:
            """Case-insensitive partial search over all text columns of a table."""
            cols = database.table_columns(path, table_name)
            if not cols:
                return f"Table '{table_name}' not found."
            text_cols = [c["name"] for c in cols if (c["type"] or "").upper() in ("TEXT", "")]
            if not text_cols:
                return json.dumps([])
            where = " OR ".join(f'"{c}" LIKE ?' for c in text_cols)
            sql = f'SELECT * FROM "{table_name}" WHERE {where}'
            params = [f"%{term}%"] * len(text_cols)
            rows = database.run_select(path, sql, params, limit=config.MAX_ROWS)
            return json.dumps(rows, default=str)

    # ── write ───────────────────────────────────────────────
    if "execute" in enabled:
        @mcp.tool()
        def execute(sql: str) -> str:
            """Run one INSERT, UPDATE or DELETE. Schema changes are blocked.

            Returns the number of affected rows.
            """
            kw = database.first_keyword(sql)
            if kw in database.BLOCKED_KEYWORDS:
                return f"Error: {kw} statements are not allowed."
            if kw not in database.WRITE_KEYWORDS:
                return "Error: only INSERT, UPDATE or DELETE are allowed. Use query() for SELECT."
            with conn() as c:
                cur = c.execute(sql)
                c.commit()
            return json.dumps({"rows_affected": cur.rowcount})

    if "insert_row" in enabled:
        @mcp.tool()
        def insert_row(table: str, data: dict) -> str:
            """Insert one row. 'data' maps column names to values."""
            if not data:
                return "Error: data must not be empty."
            cols = ", ".join(f'"{k}"' for k in data)
            placeholders = ", ".join("?" * len(data))
            sql = f'INSERT INTO "{table}" ({cols}) VALUES ({placeholders})'
            with conn() as c:
                cur = c.execute(sql, list(data.values()))
                c.commit()
            return json.dumps({"inserted_id": cur.lastrowid})

    if "update_rows" in enabled:
        @mcp.tool()
        def update_rows(table: str, values: dict, where: str) -> str:
            """Update rows matching a WHERE clause (given without the 'WHERE' keyword)."""
            if not values:
                return "Error: values must not be empty."
            if not where or not where.strip():
                return "Error: a where clause is required to avoid full-table updates."
            set_clause = ", ".join(f'"{k}" = ?' for k in values)
            sql = f'UPDATE "{table}" SET {set_clause} WHERE {where}'
            with conn() as c:
                cur = c.execute(sql, list(values.values()))
                c.commit()
            return json.dumps({"rows_affected": cur.rowcount})

    if "delete_rows" in enabled:
        @mcp.tool()
        def delete_rows(table: str, where: str) -> str:
            """Delete rows matching a WHERE clause (given without the 'WHERE' keyword)."""
            if not where or not where.strip():
                return "Error: a where clause is required to avoid full-table deletes."
            sql = f'DELETE FROM "{table}" WHERE {where}'
            with conn() as c:
                cur = c.execute(sql)
                c.commit()
            return json.dumps({"rows_affected": cur.rowcount})

    return mcp
