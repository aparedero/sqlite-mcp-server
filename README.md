# SQLite MCP Server

[![Docker Hub](https://img.shields.io/docker/v/paredero/sqlite-mcp-server?label=docker%20hub&logo=docker&sort=semver)](https://hub.docker.com/r/paredero/sqlite-mcp-server)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/aparedero/sqlite-mcp-server/blob/main/LICENSE)
[![GitHub](https://img.shields.io/badge/GitHub-%40aparedero-181717?logo=github)](https://github.com/aparedero/sqlite-mcp-server)

![Admin panel — available MCP servers](docs/screenshot.png)

A small, self-contained **MCP (Model Context Protocol) server** that turns any
number of SQLite databases into live MCP endpoints, plus a password-protected
**admin panel** (web UI + JSON API) to browse, edit, import, and regenerate
the data.

- Every SQLite file is its own MCP server at `/mcp-<name>/mcp`.
- Built on the **MCP Python SDK 2.x** (Streamable HTTP, stateless).
- Admin panel at `/admin`: create databases from a template, **drag & drop any
  SQLite file (or SQL script) to publish it as a new MCP endpoint**, browse and
  edit rows, run SQL, regenerate with one click, and export/back up any
  database as a `.db` file or a portable `.sql` dump.
- Uploads are identified by their **content, never their extension**, and are
  inspected in an isolated, resource-limited process before anything is
  published (see [Uploading a database](#uploading-a-database)).
- Publish to the internet in one setting: three tunnels that need no account
  (Cloudflare quick, Pinggy, localhost.run), plus ngrok and named Cloudflare
  tunnels, with the admin panel kept off the public URL by default.
- SQL console with a live table/column sidebar (click to insert a query),
  execution time, `EXPLAIN QUERY PLAN`, and a multi-statement script mode.
- Interactive schema diagram — click any table to jump straight to its rows.
- Imported files are copied into the container, the original file on your
  machine is never modified.
- One container, public in one flag: an ngrok or Cloudflare tunnel runs
  inside the same image, no extra services needed.
- Hardened image: non-root, read-only root filesystem, no shell, all Linux
  capabilities dropped.
- Admin panel forms are protected against CSRF (double-submit cookie), and
  a changed admin password must be 8+ characters with at least one symbol.
- Runs with `docker run`, docker-compose, or Kubernetes (Helm).

## Quick start

### docker run

```bash
docker run -d --name mcp-sqlite \
  -p 127.0.0.1:8080:8080 \
  -e SEED_DEMO_DATA=true \
  -v mcp_data:/data \
  paredero/sqlite-mcp-server:latest

# Find the auto-generated admin password:
docker logs mcp-sqlite | grep "Admin pass"
```

Open <http://localhost:8080/admin> (user `admin`). MCP endpoints:
`http://localhost:8080/mcp-store/mcp` and `http://localhost:8080/mcp-agenda/mcp`.

### docker-compose

```bash
cp .env.example .env        # optional: set ADMIN_PASSWORD, tunnel tokens, etc.
docker compose up -d
docker compose logs app | grep "Admin pass"
```

Same admin panel and endpoints as above, plus whatever you set in `.env`.

## Uploading a database

Open the admin panel and drag a file onto the **Upload a database** box on the
home page (or click it to browse). Name the server, press **Upload & publish**, and
it is live at `/mcp-<name>/mcp` a few seconds later. The same box is on
`/admin/import`, which also keeps a classic no-JavaScript form and a paste-SQL box.

What is accepted, by content (the file name or extension can be anything, even none):

| Content | How it is checked | Result |
|---------|-------------------|--------|
| A real SQLite database | Header and structure validated, then opened **read-only and immutable** with `trusted_schema` off, extension loading off, and an authorizer that only allows `SELECT` plus a few harmless pragmas; `PRAGMA quick_check` must pass | The file itself becomes the database |
| A SQL script (UTF-8 text) | Replayed statement by statement into a **scratch database** with `ATTACH`, `DETACH`, `VACUUM`, `REINDEX`, `ANALYZE`, virtual tables and extension functions refused | The scratch database becomes the served database |
| Anything else (binary data, shell scripts, HTML, corrupt or truncated databases) | Rejected | Nothing is published |

Safety measures around that check:

- The upload is streamed to a private staging file inside the data volume with a hard
  size cap (`MCP_MAX_UPLOAD_MB`, default 50), so it cannot exhaust memory or `/tmp`.
- The server process never opens or runs the content. A separate `python -I` process does,
  with an empty environment, a throwaway directory, CPU, memory, file-size and open-file
  limits, and a wall-clock timeout. A crash or hang there cannot affect the server.
- Databases that contain virtual tables (for example FTS) are refused.
- The upload endpoint needs the admin login and an `X-CSRF-Token` header, and the admin
  panel is not reachable through a public tunnel unless you opt in (below).
- The file on your machine is never modified; the container keeps an independent copy that
  **Regenerate** restores.

## Remote access: publish on the internet

The tunnel runs **inside the same container**, no sidecar, no second image.
Pick it with `TUNNEL` in `.env`, then `docker compose up -d`. The admin panel's
**Publish on the internet** card then shows the public URL, every public endpoint with a
ready-to-paste `claude mcp add` command, and a one-click **Protect them with API keys**
button for servers that are still open.

```bash
# No account, no token, random temporary URL. Pick one:
TUNNEL=cloudflare-quick   # https://<words>.trycloudflare.com
TUNNEL=pinggy             # https://<id>.free.pinggy.net, free tunnels close after about an hour
TUNNEL=localhost-run      # https://<id>.lhr.life
```

`pinggy` and `localhost-run` use a built-in SSH client (no `ssh` binary in the image) and are a
good fallback when a network blocks `trycloudflare.com`. If the provider drops the connection
the tunnel reconnects by itself and the URL changes; the panel always shows the current one.

```bash
# ngrok
TUNNEL=ngrok
NGROK_AUTHTOKEN=xxxxxxxx                    # dashboard.ngrok.com
NGROK_DOMAIN=your-subdomain.ngrok-free.dev  # optional reserved static domain
```

```bash
# Cloudflare Tunnel: create a tunnel in the Zero Trust dashboard first
# (Networks > Tunnels), route its public hostname to http://localhost:8080
TUNNEL=cloudflare
TUNNEL_TOKEN=xxxxxxxx
```

Check `docker compose logs app` (look for `public URL`) or the admin panel for the public
URL. For a named Cloudflare tunnel also set `PUBLIC_URL=https://<your-hostname>` so the panel
can show it. Your endpoints are then `https://<public-url>/mcp-<name>/mcp`.
Leave `TUNNEL=none` (the default) to stay local-only.

**Before sharing a URL**

- Give each server an API key (admin panel, or the one-click button). Clients then send
  `Authorization: Bearer <key>` or `X-API-Key: <key>`. Keys are per database.
- While a tunnel is active the admin panel answers **403 to anything that arrives through the
  tunnel** and stays available at `http://localhost:8080/admin`. Set `ADMIN_LOCAL_ONLY=false`
  only if you really want to administer remotely, and then set a strong `ADMIN_PASSWORD`.
- Tunnel trust: with `pinggy` and `localhost-run` the provider can read the traffic that passes
  through it (they terminate TLS), and their SSH host keys are not pinned. Treat them as
  convenient, short-lived links, not as a secure channel for sensitive data.
- Quick tunnel URLs change on every restart of the tunnel; use ngrok with a reserved domain or a
  named Cloudflare tunnel for a stable address.

## Kubernetes (Helm)

```bash
helm install mcp ./helm/sqlite-mcp-server \
  --set image.repository=paredero/sqlite-mcp-server \
  --set seed.demoData=true

kubectl logs deploy/mcp-sqlite-mcp-server | grep "Admin pass"
kubectl port-forward svc/mcp-sqlite-mcp-server 8080:8080
```

Enable the tunnel with `--set tunnel.mode=cloudflare --set tunnel.cloudflareToken=…`
or `--set tunnel.mode=ngrok --set tunnel.ngrokAuthtoken=…`. Keep
`replicaCount: 1`, SQLite writes to a single ReadWriteOnce volume.

## Key configuration

| Variable | Default | Purpose |
|----------|---------|---------|
| `ADMIN_PASSWORD` | auto-generated | Fixed admin password; otherwise printed in the logs on boot |
| `SEED_DEMO_DATA` | `true` in compose | Pre-fill the default databases (`store`, `agenda`) with demo rows |
| `TUNNEL` | `none` | `none` \| `cloudflare-quick` \| `pinggy` \| `localhost-run` \| `ngrok` \| `cloudflare` |
| `PUBLIC_URL` | empty | Public base URL, needed only for a named Cloudflare tunnel |
| `ADMIN_LOCAL_ONLY` | `true` with a tunnel, else `false` | Refuse `/admin` for traffic that arrives through a tunnel or proxy |
| `MCP_MAX_UPLOAD_MB` | `50` | Largest file the upload box accepts |
| `LANDING` | public | `public` or `private` home page at `/` |

See `.env.example` for the full list of tunnel and admin options.

## Upgrading from 1.x

2.0.0 moves to the MCP Python SDK 2.x (`mcp>=2,<3`). Existing data volumes work unchanged:
databases keep serving, and **Regenerate** on a database imported with 1.x now replays its
script inside the sandbox. Clients need no change; the endpoints are the same. If you run the
code outside Docker, install `requirements.txt` again (the 1.x SDK is not compatible).

## Development

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v   # sandbox, upload and tunnel tests
```

## License

MIT, see [LICENSE](https://github.com/aparedero/sqlite-mcp-server/blob/main/LICENSE).
