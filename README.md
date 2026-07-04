# MCP SQLite Server

[![Docker Hub](https://img.shields.io/docker/v/aparedero/mcp-sqlite-server?label=docker%20hub&logo=docker&sort=semver)](https://hub.docker.com/r/aparedero/mcp-sqlite-server)
[![Docker Pulls](https://img.shields.io/docker/pulls/aparedero/mcp-sqlite-server?logo=docker)](https://hub.docker.com/r/aparedero/mcp-sqlite-server)
[![Image Size](https://img.shields.io/docker/image-size/aparedero/mcp-sqlite-server/latest?logo=docker)](https://hub.docker.com/r/aparedero/mcp-sqlite-server)
[![Build](https://github.com/aparedero/sqlite-mcp-server/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/aparedero/sqlite-mcp-server/actions/workflows/docker-publish.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/aparedero/sqlite-mcp-server/blob/main/LICENSE)
[![GitHub](https://img.shields.io/badge/GitHub-%40aparedero-181717?logo=github)](https://github.com/aparedero/sqlite-mcp-server)

A small, self-contained **MCP (Model Context Protocol) server** that turns any
number of SQLite databases into live MCP endpoints — plus a password-protected
**admin panel** (web UI + JSON API) to view, edit, and **regenerate** the data
in one click.

```bash
docker pull aparedero/mcp-sqlite-server:latest
```

Built for teaching: spin it up in seconds, hand students a URL, and when someone
breaks their database just press **Regenerate**. No external database, no cloud
account required (a free tunnel is optional). The academic templates are the
default path, but **Import** also accepts a real SQLite file — see
[Importing real SQLite databases](#importing-real-sqlite-databases) — so the
same server works for exposing an actual database over MCP, not just class
demos.

- **Every SQLite file is its own MCP server** at `/mcp-<name>/mcp`. Ship the two
  built-in demos (`store`, `agenda`), create one database per student, or
  import a real `.db`/`.sqlite` file.
- **Admin panel** at `/admin`: browse tables, insert/edit/delete rows, run SQL,
  create/delete databases, and **Regenerate** any database from its template.
- **One-command reset** so a broken demo never stops the class.
- **One container, public in one flag**: the app and the ngrok/cloudflared tunnel
  ship together — set `TUNNEL=ngrok|cloudflare`, or stay local.
- **Public landing page** at `/` listing every MCP endpoint (toggle public/private),
  and an optional **per-MCP API key** so each server can be open or protected.
- **Deploy anywhere**: `docker run`, docker-compose, or Kubernetes (Helm).
- **Hardened image**: non-root, read-only root filesystem, no shell, all Linux
  capabilities dropped.

---

## Table of contents

- [Quick start](#quick-start)
- [The admin panel](#the-admin-panel)
- [Resetting a broken database](#resetting-a-broken-database)
- [One database per student](#one-database-per-student)
- [Importing real SQLite databases](#importing-real-sqlite-databases)
- [Connecting an MCP client](#connecting-an-mcp-client)
- [Going public: tunnels](#going-public-tunnels)
- [Kubernetes (Helm)](#kubernetes-helm)
- [Admin password](#admin-password)
- [Configuration reference](#configuration-reference)
- [Local development (no Docker)](#local-development-no-docker)
- [Security model](#security-model)
- [Publishing to Docker Hub](#publishing-to-docker-hub)

---

## Quick start

### Option A — `docker run` (simplest)

```bash
docker run -d --name mcp-sqlite \
  -p 127.0.0.1:8080:8080 \
  -e SEED_DEMO_DATA=true \
  -v mcp_data:/data \
  aparedero/mcp-sqlite-server:latest

# Find the auto-generated admin password:
docker logs mcp-sqlite | grep "Admin pass"
```

Open <http://localhost:8080/admin> (user `admin`). MCP endpoints:
`http://localhost:8080/mcp-store/mcp` and `http://localhost:8080/mcp-agenda/mcp`.

### Option B — docker-compose

```bash
cp .env.example .env        # optional: set ADMIN_PASSWORD, tunnel tokens, etc.
docker compose up -d        # local only
docker compose logs app | grep "Admin pass"
```

That's it. The admin panel is on <http://localhost:8080/admin> and the databases
are pre-seeded with demo data.

---

## The admin panel

`http://localhost:8080/admin` — protected by HTTP Basic auth (user `admin`).

The landing page is a **dashboard of active MCP servers**: status tiles for the
number of MCP servers, total tables and total records, plus a per-server table
showing each database's MCP endpoint, table count, record count and template.

| Area | What you can do |
|------|-----------------|
| **Dashboard** | See all active MCP servers at a glance: tables and records per database, and totals across the whole instance. Light / dark theme toggle. |
| **Databases** | List every database, its MCP endpoint, tables and row counts. Create a new one from a template. **Regenerate** or **Delete** any of them. |
| **Diagram** | **Explore relationships** as an entity-relationship diagram, rendered offline as an SVG from the schema's foreign keys (colored tables, PK/FK badges, arrows to referenced tables). |
| **Import** | Create a new MCP server from a `.sql` script (upload or paste) **or from a real `.db`/`.sqlite` file** — fully offline. |
| **Table view** | Browse rows (paginated), **insert**, **edit**, and **delete** rows through simple forms — no SQL needed. |
| **SQL console** | Run arbitrary SQL against a database (full access, including schema changes). |
| **API key** | Per database: set / generate / remove an API key that the MCP endpoint then requires. |
| **Tools** | Per database: choose which MCP tools its server registers (e.g. a read-only server). |
| **Landing** | Toggle the public home page at `/` public or private. |
| **Config button** | Next to every server: a **Config** button opens a modal to copy a ready client configuration. |
| **Logs** | Turn MCP request logging on/off and browse each server's `.log` file. |
| **Password** | Change the admin password. |

The interface has a **light and dark theme** (toggle in the header, remembered
per browser, defaults to your OS preference).

### Explore table relationships

Open a database → **Explore diagram** (or the *diagram* link on the dashboard).
The server interrogates the schema (`PRAGMA table_info` / `foreign_key_list`),
lays the tables out in dependency layers, and draws a themed **ER diagram as an
inline SVG** — no internet, no JavaScript charting library, nothing leaves the
container. Primary keys are shown in bold, foreign keys are colored, and each
arrow points to the referenced table. The same data is available as JSON at
`/admin/api/databases/{name}/schema`.

### Import a database

**Import** in the header → give a name and upload a file. Two kinds are accepted,
detected automatically from the file's contents (not its extension or name):

- **A `.sql` script** (or pasted SQL) — runs with foreign-key checks off so any
  dump order works. **Regenerate** later re-runs that exact script.
- **A real SQLite file** (`.db`, `.sqlite`, `.sqlite3` — any actual SQLite
  database, whatever its extension). It's integrity-checked, then copied in as
  a new MCP server with its existing schema and data untouched.

Either way this is a **one-way copy into the container**: the upload becomes an
independent file inside the data volume, and the server only ever reads and
writes that internal copy. The file you uploaded from your machine is never
opened again and nothing is ever written back to it — safe to import a working
copy of a real database without any risk to the original. See
[Importing real SQLite databases](#importing-real-sqlite-databases) below.

Import also refuses a name that's already taken, so two servers can never
collide under the same name.

### Copy a client configuration

Every server row — on the landing page, the dashboard, and a database's own
page — has a **Config** button. It opens a small modal where you:

1. Pick a **client**: Claude Code (`.mcp.json`) or Visual Studio Code (`mcp.json`).
2. Check the **MCP servers** to include (pre-checked to the one you clicked;
   *Select all* / *Select none* to adjust).

The modal then generates, live as you change the selection:

- The **configuration block** for the chosen client (copy button included).
- The equivalent **`claude mcp add --transport http …`** command(s), one per
  selected server, ready to paste into a terminal.

If a server requires an API key, the block includes an `Authorization: Bearer …`
header automatically. On the **admin** pages the real key is filled in (you're
already authenticated); on the **public landing page** it's a
`<YOUR_API_KEY>` placeholder — the real key is never sent to an unauthenticated
visitor. Everything runs client-side with no external requests; "Copy" uses the
clipboard API with a manual-selection fallback.

### The landing page (`/`)

A request to the root URL returns a page that briefly explains the available MCP
servers and shows each one's full URL (adapted to however you reached it — local
or tunnel), plus the **Config** button described above.

Make it **public or private**:

- **Deployment**: set `LANDING=public` or `LANDING=private` (env / compose /
  Helm `landing.mode`). When set, it's locked.
- **Admin panel**: if `LANDING` is unset, toggle it on the dashboard
  ("Landing page (/)"). Default is **public**.

Private means the page requires the admin login; the MCP endpoints themselves are
unaffected (their access is controlled per-server by the API key below).

> **Testing the toggle**: HTTP Basic Auth credentials are cached by the browser
> for the whole site once you've logged into the admin panel, so *your own*
> browser will keep getting into a "private" landing page too. To see what an
> anonymous visitor sees, use a private/incognito window.

### Which MCP tools are exposed, per server

Open a database → **Configure tools** to choose exactly which of the 8 generic
tools (`list_tables`, `describe_table`, `query`, `search_table` — read; `execute`,
`insert_row`, `update_rows`, `delete_rows` — write) that database's MCP server
registers. Unchecked tools don't just stay hidden from the list — they don't
exist for that server, so a client calling one gets a normal "unknown tool"
error. This is how you make a read-only MCP server for an exercise, for example.
Changing this reloads the server (same hot re-exec used elsewhere).

The **landing page** shows, per server, a collapsible **Tools** line with a pill
per enabled tool (green = read, amber = write) — so visitors can see each
server's capabilities before connecting.

Manage tools from the API too: `GET`/`POST /admin/api/databases/{name}/tools`
with `{"tools": ["list_tables", "query"]}`.

### MCP request logging

Logging is **on by default** so there's always something to look at. Turn it
on/off globally from **Logs** in the admin nav (or lock it with
`MCP_LOG_REQUESTS=true|false`). When on, every call to any database's MCP
endpoint appends one line to its own `<name>.log` file under `logs/` in the
data volume:

```
2026-07-03T11:23:15+00:00 172.21.0.1 POST /mcp-agenda/mcp rpc=tools/call:list_tables status=200 3.9ms
```

Timestamp, client IP, HTTP method/path, the JSON-RPC method (and tool name for
`tools/call`), response status, and duration. The **Logs** page lists every
server's log file with its size; click **View** to see the last 200 lines, or
**Clear log** to truncate it. Nothing about the request body beyond the
JSON-RPC method/tool name is persisted.

### Per-MCP API keys (optional, independent)

Each MCP server can require its own API key — or none. Open a database →
**API key · MCP access** → *Set key* (or *Generate*), or *Remove key* to make it
open again. Each database is independent: some can be open, others protected.

Clients then send the key as a header:

```
Authorization: Bearer <key>
# or
X-API-Key: <key>
```

In `.mcp.json`:

```json
{
  "mcpServers": {
    "mcp-store": {
      "type": "http",
      "url": "https://YOUR-PUBLIC-URL/mcp-store/mcp",
      "headers": { "Authorization": "Bearer <key>" }
    }
  }
}
```

Manage keys from the API too: `POST /admin/api/databases/{name}/apikey` with
`{"generate": true}`, `{"key": "…"}`, or `{"key": null}` to clear.

Everything is also available as a **JSON API** under `/admin/api` (see below).

---

## Resetting a broken database

A student mangled their data mid-class? Two ways to fix it instantly:

- **Admin panel** → **Regenerate** button next to the database. It wipes the file
  and reseeds it from its template. Live, no downtime.
- **API**:
  ```bash
  curl -u admin:PASSWORD -X POST http://localhost:8080/admin/api/databases/agenda/reset
  ```

"Regenerate" always restores a database to the template it was created from
(`store`, `contacts`, or `blank`), so the demo is back exactly as it started.

---

## One database per student

Give each student an isolated MCP server. Create them up front with an env var:

```bash
# docker-compose: in .env
MCP_DATABASES=alice,bob,carol,dave
MCP_STUDENT_TEMPLATE=contacts
```

or with the API at any time (this one is hot-applied — the new MCP endpoint
appears within ~1 second):

```bash
for s in alice bob carol; do
  curl -u admin:PASSWORD -X POST http://localhost:8080/admin/api/databases \
    -H 'Content-Type: application/json' \
    -d "{\"name\":\"$s\",\"template\":\"contacts\",\"seed\":true}"
done
```

Each student then points their MCP client at `…/mcp-alice/mcp`,
`…/mcp-bob/mcp`, and so on. Regenerate one student's database without touching
anyone else's.

### JSON API reference

All endpoints require the admin credentials (HTTP Basic).

| Method & path | Action |
|---------------|--------|
| `GET /admin/api/status` | Overview: MCP server count, total tables/records, per-server tables & records |
| `GET /admin/api/databases` | List databases with tables and row counts |
| `POST /admin/api/databases` | Create `{ "name", "template", "seed" }` |
| `DELETE /admin/api/databases/{name}` | Delete a database |
| `POST /admin/api/databases/{name}/reset` | Regenerate from template |
| `GET /admin/api/databases/{name}/tables` | List tables |
| `GET /admin/api/databases/{name}/tables/{table}?limit=&offset=` | Read rows |
| `GET /admin/api/databases/{name}/schema` | Tables, columns and foreign-key relationships (diagram data) |
| `POST /admin/api/databases/{name}/query` | Run `{ "sql": "…" }` |
| `POST /admin/api/databases/{name}/apikey` | Set/generate/clear the MCP API key |
| `GET /admin/api/databases/{name}/tools` | Enabled tools + the full catalog |
| `POST /admin/api/databases/{name}/tools` | Set enabled tools: `{ "tools": [...] }` |
| `POST /admin/import` | Import a `.sql` file, a real SQLite `.db` file, or pasted SQL (multipart: `name` + `file`, or `name` + `sql`) |

`GET /admin/api/status` and `/databases` include `auth_required` and `enabled_tools`
per server (never the API key itself).

**Templates** (pick one when creating a database; also what **Regenerate** restores):

| Template | Level | What it teaches |
|----------|-------|-----------------|
| `blank` | — | Empty database, build your own schema |
| `contacts` | — | Address book (contacts, groups, memberships) |
| `store` | — | Shop (customers, products, orders, order lines) |
| `tasks` | 1 | One table — basic `SELECT` / `INSERT` / `UPDATE` |
| `library` | 2 | Two tables + a foreign key — first `JOIN`s |
| `school` | 3 | A junction table with grades — `GROUP BY`, averages |
| `blog` | 4 | Five tables, many-to-many (posts, comments, tags) |
| `movies` | 5 | Multiple relationships (films, people, studios, cast) |

Levels 1→5 are designed as progressively harder SQL exercises. Every template
ships **~20+ rows per fact table** with deliberately repeated values (cities,
categories, grades, genres), some `NULL`s and near-duplicates, so `WHERE`,
`GROUP BY`, `JOIN` and aggregate exercises all have meaningful data.

---

## Importing real SQLite databases

This project is built for teaching — templates, per-student databases, one-click
Regenerate — but it isn't limited to demo data. **Import** also accepts a real
SQLite file, so it works just as well for exploring or exposing an actual
database over MCP: attach it to an existing app, hand it to an AI client for
analysis, or run ad-hoc SQL against it through the admin console.

Open **Import**, name the new server, and upload the file. It's detected as a
real SQLite database from its contents (the `SQLite format 3` header), not its
extension, so `.db`, `.sqlite`, `.sqlite3`, or any other name all work.

**How the file is handled — important:**

- The upload is checked (`PRAGMA quick_check`) and then **copied** into the
  container's data volume as a brand-new, independent `.db` file.
- The MCP server and the admin panel from then on only ever read and write
  **that internal copy** — never the file you uploaded it from.
- **Nothing is synced back.** Rows you insert, edit, or delete through the MCP
  tools or the admin panel change only the copy inside the container. The
  original file on your machine (or wherever it came from) is left exactly as
  it was and is never opened again.
- A second, untouched copy of the upload is kept internally so **Regenerate**
  can restore the database to the state it was imported in — the same
  semantics as the built-in templates.
- Deleting the database removes both the live copy and that pristine copy;
  nothing outside the container is ever affected.

In short: think of importing as "load a snapshot into the server," not
"mount my file." If you need the edited data back out, use the **SQL
console** or `POST /admin/api/databases/{name}/query` to read it, or copy the
`.db` file out of the data volume directly (e.g. `docker cp`).

Every database name is checked against the ones already on disk before it's
created — including while an import is in flight — so importing (or creating)
two servers under the same name is rejected outright instead of silently
colliding.

---

## Connecting an MCP client

Each database is a standard streamable-HTTP MCP server. Example `.mcp.json`
(Claude Code / Claude Desktop):

```json
{
  "mcpServers": {
    "mcp-store":  { "type": "http", "url": "https://YOUR-PUBLIC-URL/mcp-store/mcp" },
    "mcp-agenda": { "type": "http", "url": "https://YOUR-PUBLIC-URL/mcp-agenda/mcp" }
  }
}
```

Or via the CLI:

```bash
claude mcp add --transport http mcp-agenda https://YOUR-PUBLIC-URL/mcp-agenda/mcp
```

**Tools exposed by every database** (they work on any schema):
`list_tables`, `describe_table`, `query` (SELECT only), `search_table`,
`execute` (INSERT/UPDATE/DELETE), `insert_row`, `update_rows`, `delete_rows`.
Schema-changing statements (`DROP`, `CREATE`, `ALTER`, …) are blocked in the MCP
tools — use the admin SQL console for those.

---

## Going public: tunnels

The tunnel runs **inside the same container** — no second container, no sidecar.
Pick it with the `TUNNEL` env var; the ngrok and cloudflared binaries are already
bundled in the image. MCP clients then reach the server over HTTPS.

### ngrok

```bash
# .env
TUNNEL=ngrok
NGROK_AUTHTOKEN=xxxxxxxx                        # dashboard.ngrok.com
NGROK_DOMAIN=your-subdomain.ngrok-free.dev      # optional reserved static domain
```
```bash
docker compose up -d
docker compose logs app | grep "ngrok public URL"   # shows the URL if no domain set
```
Your endpoints are then `https://<your-domain>/mcp-<name>/mcp`.

### Cloudflare Tunnel

1. In the Cloudflare **Zero Trust** dashboard → **Networks → Tunnels**, create a
   tunnel and add a **public hostname** routed to `http://localhost:8080`.
2. In `.env`: `TUNNEL=cloudflare` and `TUNNEL_TOKEN=…`.
3. `docker compose up -d`

The tunnel exposes the whole app, so the admin panel is reachable through it too —
it stays protected by the admin password. Prefer local-only admin? Leave
`TUNNEL=none`, use `http://localhost:8080/admin`, and expose only what you choose.

> `docker run` users: add `-e TUNNEL=ngrok -e NGROK_AUTHTOKEN=…` (the container
> needs outbound network for the tunnel). DuckDNS isn't wired in — it's only
> dynamic DNS and still needs port-forwarding.

---

## Kubernetes (Helm)

```bash
helm install mcp ./helm/mcp-sqlite-server \
  --set image.repository=aparedero/mcp-sqlite-server \
  --set seed.demoData=true \
  --set 'databases={alice,bob,carol}'

# Auto-generated admin password:
kubectl logs deploy/mcp-mcp-sqlite-server | grep "Admin pass"

# Reach it:
kubectl port-forward svc/mcp-mcp-sqlite-server 8080:8080
```

Enable the in-container tunnel with
`--set tunnel.mode=cloudflare --set tunnel.cloudflareToken=…` (or
`--set tunnel.mode=ngrok --set tunnel.ngrokAuthtoken=…`).

Key values: `image.repository`, `admin.password`, `seed.demoData`, `databases`,
`studentTemplate`, `persistence.*`, `tunnel.*`, `ingress.*`. Keep
`replicaCount: 1` — SQLite writes to a single ReadWriteOnce volume.

---

## Admin password

Resolved in this order:

1. **`ADMIN_PASSWORD` environment variable** — if set, it always wins and is
   never written to disk.
2. **`admin_password.txt` in the data volume** — auto-generated on first boot,
   printed in the logs, and editable.

To change it:

- **Env var** (recommended for a fixed password): set `ADMIN_PASSWORD` and
  restart the container.
- **Admin panel** → **Password** (only when `ADMIN_PASSWORD` is not set).
- **Edit the file** on the host: the volume holds `admin_password.txt`; change
  it and restart. For example with a Docker named volume:
  ```bash
  docker run --rm -v mcp_data:/data busybox \
    sh -c 'echo "my-new-password" > /data/admin_password.txt'
  docker restart mcp-sqlite
  ```

The effective password is printed to the logs on every boot.

---

## Configuration reference

| Variable | Default | Purpose |
|----------|---------|---------|
| `LANDING` | *(admin-toggle)* | `public` or `private` home page at `/`; locks the toggle when set |
| `MCP_LOG_REQUESTS` | `true` | `true`/`false` — log MCP requests to `logs/<name>.log`; locks the admin toggle when set |
| `ADMIN_PASSWORD` | *(auto-generated)* | Fixed admin password; overrides the stored one |
| `MCP_ADMIN_USER` | `admin` | Admin username |
| `MCP_ADMIN_PATH` | `admin` | Path prefix for the admin panel |
| `SEED_DEMO_DATA` | `false`¹ | Fill default databases with demo rows on first boot |
| `MCP_DATABASES` | *(empty)* | Comma-separated extra databases to create on boot |
| `MCP_STUDENT_TEMPLATE` | `contacts` | Template used for `MCP_DATABASES` |
| `MCP_DATA_DIR` | `/data` | Where the `*.db` files live |
| `MCP_HOST` / `MCP_PORT` | `0.0.0.0` / `8080` | Bind address |
| `MCP_MAX_ROWS` | `200` | Row cap for MCP `query`/`search` results |
| `MCP_RELOAD_ON_CHANGE` | `true` in container | Re-exec to hot-apply new/removed databases |

¹ `SEED_DEMO_DATA` defaults to `true` in the provided docker-compose file.

---

## Local development (no Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py
```

The menu lets you start locally, start behind ngrok, or regenerate all
databases. Databases live in `./data`. Run the app module directly if you
prefer: `python -m app.server`.

---

## Security model

This is primarily a **teaching tool**. By default the MCP endpoints are
unauthenticated so students can connect with zero setup — but each one can be
locked behind its own **API key** (see above), independently. Treat any open
public URL as world-writable unless you've set a key. The protections in place:

- The **admin panel** requires a password (HTTP Basic over the tunnel's HTTPS).
- The container runs as a **non-root, shell-less** user with a **read-only root
  filesystem**, **all Linux capabilities dropped**, `no-new-privileges`, and CPU
  / memory / PID limits. The only writable path is the data volume.
- The host port is bound to **127.0.0.1**; the internet reaches the app only
  through the tunnel you opt into.
- MCP write tools block schema changes; only row-level writes are allowed.

**Importing a real database.** Because a real SQLite file becomes an isolated
copy inside the container (see
[Importing real SQLite databases](#importing-real-sqlite-databases)), importing
one never exposes or modifies the original file. Still, once imported, that
data is served like any other database here: protect it with a per-database
**API key**, keep the landing page private, and don't rely on this being a
hardened multi-tenant database server — it's a teaching tool that happens to
also accept real data, not a production database gateway. For genuinely
sensitive data, keep the MCP endpoint key-protected and the tunnel off (or
restricted) rather than exposing it publicly.

---

## Publishing to Docker Hub

```bash
docker build -t aparedero/mcp-sqlite-server:1.0.0 -t aparedero/mcp-sqlite-server:latest .
docker push aparedero/mcp-sqlite-server:1.0.0
docker push aparedero/mcp-sqlite-server:latest
```

Or let CI do it: the workflow in `.github/workflows/docker-publish.yml` builds a
multi-arch image and pushes on every push to `main`, every version tag
(`vX.Y.Z`), and every published GitHub Release. Set the repo secrets
`DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (and optionally the
`DOCKERHUB_IMAGE` variable) before the first run.

## License

MIT — see [LICENSE](https://github.com/aparedero/sqlite-mcp-server/blob/main/LICENSE).
