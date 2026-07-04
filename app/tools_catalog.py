"""Catalog of the generic MCP tools every database can expose.

Kept dependency-free (no imports from registry/mcp_tools) so both can import
it without a circular import: mcp_tools.py uses it to conditionally register
tools, registry.py uses it to validate/store which are enabled per database.
"""

TOOL_CATALOG = {
    "list_tables": {
        "label": "list_tables",
        "desc": "List all tables in the database.",
        "write": False,
    },
    "describe_table": {
        "label": "describe_table",
        "desc": "Show a table's columns, types and primary keys.",
        "write": False,
    },
    "query": {
        "label": "query",
        "desc": "Run a read-only SELECT query (rows capped).",
        "write": False,
    },
    "search_table": {
        "label": "search_table",
        "desc": "Case-insensitive search across a table's text columns.",
        "write": False,
    },
    "execute": {
        "label": "execute",
        "desc": "Run one INSERT, UPDATE or DELETE statement.",
        "write": True,
    },
    "insert_row": {
        "label": "insert_row",
        "desc": "Insert a row without writing SQL.",
        "write": True,
    },
    "update_rows": {
        "label": "update_rows",
        "desc": "Update rows matching a WHERE clause.",
        "write": True,
    },
    "delete_rows": {
        "label": "delete_rows",
        "desc": "Delete rows matching a WHERE clause.",
        "write": True,
    },
}

ALL_TOOL_NAMES = list(TOOL_CATALOG.keys())
READ_TOOL_NAMES = [t for t, meta in TOOL_CATALOG.items() if not meta["write"]]
WRITE_TOOL_NAMES = [t for t, meta in TOOL_CATALOG.items() if meta["write"]]
