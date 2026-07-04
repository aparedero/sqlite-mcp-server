#!/usr/bin/env python3
"""Local (non-Docker) launcher for the MCP SQLite server.

Runs the same app as the container, optionally behind an ngrok tunnel, and
prints ready-to-paste MCP client configuration. For Cloudflare or Kubernetes
see the README; those paths use Docker / Helm.

    python manage.py
"""
import json
import os
import sys

# Local data lives next to this file; keep structural reloads off so an
# in-process ngrok tunnel is not dropped when databases are added.
os.environ.setdefault("MCP_DATA_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))
os.environ["MCP_RELOAD_ON_CHANGE"] = "false"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import auth, config, registry  # noqa: E402

DIVIDER = "=" * 62


def print_config(base_url: str | None) -> None:
    dbs = registry.names()
    print(f"\n{DIVIDER}")
    print("  MCP CLIENT CONFIGURATION")
    print(DIVIDER)
    if base_url:
        servers = {f"mcp-{n}": {"type": "http", "url": f"{base_url}/mcp-{n}/mcp"} for n in dbs}
        print("\n  Add to .mcp.json in your project root:\n")
        print(json.dumps({"mcpServers": servers}, indent=2))
    else:
        print("\n  Local endpoints:")
        for n in dbs:
            print(f"    mcp-{n}: http://127.0.0.1:{config.PORT}/mcp-{n}/mcp")
    print(f"\n  Admin panel: {base_url or f'http://127.0.0.1:{config.PORT}'}{config.ADMIN_PATH}/")
    print(f"  Admin user : {config.ADMIN_USER}")
    print(f"  Admin pass : {auth.current_password()}")
    print(f"{DIVIDER}\n")


def open_ngrok() -> str:
    try:
        from pyngrok import ngrok
    except ImportError:
        print("  pyngrok is required for the ngrok option: pip install pyngrok")
        sys.exit(1)
    token = os.environ.get("NGROK_AUTHTOKEN", "")
    if token:
        ngrok.set_auth_token(token)
    kwargs = {"host_header": f"localhost:{config.PORT}"}
    domain = os.environ.get("NGROK_DOMAIN", "")
    if domain:
        kwargs["domain"] = domain
    return ngrok.connect(config.PORT, "http", **kwargs).public_url


def serve(base_url: str | None) -> None:
    from app import server
    print_config(base_url)
    print("  Press Ctrl+C to stop.\n")
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            from pyngrok import ngrok
            ngrok.kill()
        except Exception:
            pass
        print("\n  Stopped.\n")


def reset_all() -> None:
    for name in registry.names():
        with_seed = registry.info(name)["template"] != "blank"
        registry.reset(name, with_seed=with_seed)
        print(f"  regenerated {name}")
    print("  Done.\n")


def menu() -> None:
    while True:
        print(f"\n{DIVIDER}")
        print(f"  MCP SQLite Server v{config.VERSION} — local launcher")
        print(f"  {config.REPO_URL} (@{config.AUTHOR})")
        print(DIVIDER)
        print("  1. Start (local only)")
        print("  2. Start (public via ngrok)")
        print("  3. Regenerate all databases from their templates")
        print("  4. Exit")
        print(DIVIDER)
        choice = input("  Choose [1-4]: ").strip()
        if choice == "1":
            registry.ensure_defaults()
            serve(None)
        elif choice == "2":
            registry.ensure_defaults()
            print("  Opening ngrok tunnel...")
            serve(open_ngrok())
        elif choice == "3":
            registry.ensure_defaults()
            reset_all()
        elif choice == "4":
            print("\n  Bye!\n")
            return
        else:
            print("\n  Invalid option.\n")


if __name__ == "__main__":
    menu()
