import json

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from . import config, database, registry
from .tools_catalog import ALL_TOOL_NAMES

# MCP SDK 2.x: these settings are passed to streamable_http_app(), not to the constructor.
# host header check off, we're behind arbitrary tunnel domains; api key handles access
_OPEN_TRANSPORT_SECURITY = TransportSecuritySettings(enable_dns_rebinding_protection=False)


def build_http_app(mcp: MCPServer):
    """Streamable-HTTP ASGI app for one database (stateless, mounted under /mcp-<name>)."""
    return mcp.streamable_http_app(stateless_http=True, transport_security=_OPEN_TRANSPORT_SECURITY)


def build_mcp(name: str, enabled_tools=None) -> MCPServer:
    enabled = set(ALL_TOOL_NAMES) if enabled_tools is None else set(enabled_tools)
    path = registry.db_path(name)
    mcp = MCPServer(f"mcp-{name}", website_url=config.REPO_URL, version=config.VERSION)

    def conn():
        return database.connect(path)

    if "list_tables" in enabled:
        @mcp.tool()
        def list_tables() -> str:
            return json.dumps(database.list_tables(path))

    if "describe_table" in enabled:
        @mcp.tool()
        def describe_table(table_name: str) -> str:
            cols = database.table_columns(path, table_name)
            if not cols:
                return f"Table '{table_name}' not found."
            return json.dumps(cols)

    if "query" in enabled:
        @mcp.tool()
        def query(sql: str) -> str:
            if database.first_keyword(sql) != "SELECT":
                return "Error: only SELECT queries are allowed. Use execute() for INSERT/UPDATE/DELETE."
            rows = database.run_select(path, sql, limit=config.MAX_ROWS)
            return json.dumps(rows, default=str)

    if "search_table" in enabled:
        @mcp.tool()
        def search_table(table_name: str, term: str) -> str:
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

    if "execute" in enabled:
        @mcp.tool()
        def execute(sql: str) -> str:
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
            if not where or not where.strip():
                return "Error: a where clause is required to avoid full-table deletes."
            sql = f'DELETE FROM "{table}" WHERE {where}'
            with conn() as c:
                cur = c.execute(sql)
                c.commit()
            return json.dumps({"rows_affected": cur.rowcount})

    return mcp
