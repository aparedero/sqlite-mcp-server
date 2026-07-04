"""MCP SQLite Server — a teaching-oriented, multi-database MCP server.

Each SQLite file under the data directory is exposed as its own MCP
endpoint (``/mcp-<name>/mcp``) and is manageable through a small
password-protected admin panel (web UI + JSON API).
"""

__version__ = "1.0.0"
