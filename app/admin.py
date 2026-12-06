import asyncio
import json
import os
import time
from functools import wraps
from urllib.parse import urlencode

from starlette.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Route

import secrets
import string
import sqlite3

from . import auth, config, csrf, database, diagram, mcp_logging, registry, server as _server, settings, templates, tunnel, upload
from .tools_catalog import READ_TOOL_NAMES, TOOL_CATALOG, WRITE_TOOL_NAMES
from .web import SQLITE_LOGO, esc, layout, mcp_modal, public_page

_NO_CACHE = {"Cache-Control": "no-store, must-revalidate", "Pragma": "no-cache"}


def _html(html: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(html, status_code=status, headers=_NO_CACHE)


def _csrf_rejected(request):
    p = _prefix(request)
    body = ('<div class="card"><h2>403 &middot; Security check failed</h2>'
            '<p>Your form token was missing, expired, or invalid (this can happen if the page '
            'was open a long time, or across two different browsers). '
            '<a href="javascript:history.back()">Go back</a> and try again.</p></div>')
    return _html(layout("Forbidden", body, p), status=403)


def streams_body(fn):
    """Mark a handler that reads the raw request body itself and checks X-CSRF-Token."""
    fn.streams_body = True
    return fn


def guard(fn):
    @wraps(fn)
    async def wrapper(request):
        if tunnel.admin_local_only() and tunnel.via_internet(request.headers, request.scope.get("server")):
            return PlainTextResponse(
                "403 Forbidden: the admin panel is not available through the public tunnel. "
                "Open it locally (http://localhost:<port>/admin/) or set ADMIN_LOCAL_ONLY=false.",
                status_code=403, headers=_NO_CACHE)
        if not auth.is_authorized(request):
            return auth.unauthorized()
        if (request.method in ("POST", "PUT", "PATCH") and not getattr(fn, "streams_body", False)
                and csrf.is_form_request(request)):
            form = await request.form()
            if not csrf.verify(request, form.get(csrf.FIELD_NAME)):
                return _csrf_rejected(request)
        token, is_new = csrf.get_or_issue(request)
        request.scope["_csrf_token"] = token
        response = await fn(request)
        if is_new:
            csrf.attach_cookie(response, token)
        return response
    return wrapper


def _prefix(request) -> str:
    return request.scope["_admin_prefix"]


def _redirect(request, path: str, msg: str = "", err: bool = False):
    p = _prefix(request)
    q = {}
    if msg:
        q["msg"] = msg
    if err:
        q["err"] = "1"
    url = p + path + (("?" + urlencode(q)) if q else "")
    return RedirectResponse(url, status_code=303)


def _flash(request):
    return request.query_params.get("msg", ""), request.query_params.get("err") == "1"


def _public_base(request) -> str:
    h = request.headers
    proto = (h.get("x-forwarded-proto", "").split(",")[0].strip()
             or request.url.scheme)
    host = (h.get("x-forwarded-host", "").split(",")[0].strip()
            or h.get("host", "").strip()
            or request.url.netloc)
    return f"{proto}://{host}"


def _mcp_client_data(request, include_keys: bool) -> list:
    base = _public_base(request)
    out = []
    for d in registry.list_all():
        key = registry.api_key(d["name"]) if (include_keys and d["auth_required"]) else None
        out.append({
            "name": d["name"],
            "url": f"{base}{d['endpoint']}",
            "auth_required": d["auth_required"],
            "api_key": key,
        })
    return out


_DROPZONE_CSS = """
<style>
.dropzone { border:2px dashed var(--line); border-radius:14px; padding:28px 18px; text-align:center;
  background:var(--surface-2); cursor:pointer; transition:border-color .15s, background .15s; }
.dropzone:hover, .dropzone:focus-visible, .dropzone.over { border-color:var(--brand); background:var(--brand-soft); outline:none; }
.dropzone .dz-big { font-size:16px; font-weight:600; }
.dropzone .dz-sub { color:var(--muted); font-size:12.5px; margin-top:6px; }
.dz-bar { height:6px; border-radius:6px; background:var(--line-2); overflow:hidden; margin:12px 0 0; }
.dz-bar > i { display:block; height:100%; width:0; background:var(--brand); transition:width .1s; }
</style>"""


def _dropzone_card(request) -> str:
    p = _prefix(request)
    token = request.scope.get("_csrf_token", "")
    return f"""{_DROPZONE_CSS}
    <div class="card" id="dzCard" data-url="{p}/api/upload" data-csrf="{esc(token)}"
         data-max="{upload.max_bytes()}" data-admin="{p}">
      <h2>Upload a database &rarr; new MCP server</h2>
      <div class="dropzone" id="dz" tabindex="0" role="button"
           aria-label="Drop a SQLite file here or press Enter to choose one">
        <div class="dz-big">Drag &amp; drop a SQLite file here</div>
        <div class="dz-sub">or click to choose &middot; any file name or extension &middot; up to {config.MAX_UPLOAD_MB} MB</div>
        <input type="file" id="dzFile" hidden>
      </div>
      <div class="row" id="dzForm" hidden style="margin-top:14px">
        <div><label>Server name <span class="muted" id="dzInfo"></span></label>
          <input id="dzName" maxlength="31" autocomplete="off" placeholder="my-database"></div>
        <div class="shrink"><label>&nbsp;</label><button type="button" id="dzGo">Upload &amp; publish</button></div>
        <div class="shrink"><label>&nbsp;</label><button type="button" class="ghost" id="dzCancel">Cancel</button></div>
      </div>
      <div class="dz-bar" id="dzBar" hidden><i></i></div>
      <div class="flash" id="dzMsg" hidden style="margin-top:12px"></div>
      <p class="hint">The file is identified by its <b>content</b>, not its name: a real SQLite database or a
         SQL script. It is inspected inside an isolated, resource-limited process and nothing in it is run by
         the server; if it is not valid it is rejected and nothing is published. On success it becomes the
         endpoint <code>/mcp-&lt;name&gt;/mcp</code>. The file on your machine is never modified.</p>
    </div>
    <script>
    (function () {{
      var card = document.getElementById('dzCard'); if (!card) return;
      var $ = function (id) {{ return document.getElementById(id); }};
      var dz = $('dz'), input = $('dzFile'), form = $('dzForm'), nameEl = $('dzName'), info = $('dzInfo'),
          go = $('dzGo'), cancel = $('dzCancel'), bar = $('dzBar'), msg = $('dzMsg');
      var MAX = parseInt(card.dataset.max, 10), RE = /^[a-z0-9][a-z0-9_-]{{0,30}}$/, file = null, busy = false;
      function say(text, err) {{ msg.hidden = !text; msg.textContent = text || ''; msg.className = 'flash' + (err ? ' err' : ''); }}
      function fmt(n) {{ return n < 1048576 ? (n / 1024).toFixed(1) + ' KB' : (n / 1048576).toFixed(1) + ' MB'; }}
      function slug(fn) {{
        var b = fn.replace(/\\.[^.]*$/, '').toLowerCase().replace(/[^a-z0-9_-]+/g, '-')
                  .replace(/^[^a-z0-9]+/, '').replace(/[-_]+$/, '').slice(0, 31);
        return b || 'upload';
      }}
      function stage(f) {{
        if (!f || busy) return;
        file = f; nameEl.value = slug(f.name); info.textContent = '\u00b7 ' + f.name + ' (' + fmt(f.size) + ')';
        form.hidden = false; bar.hidden = true;
        say(f.size > MAX ? 'That file is ' + fmt(f.size) + ', over the ' + fmt(MAX) + ' limit.' : '', true);
        nameEl.focus(); nameEl.select();
      }}
      function reset() {{ file = null; input.value = ''; form.hidden = true; bar.hidden = true; say(''); }}
      dz.addEventListener('click', function () {{ if (!busy) input.click(); }});
      dz.addEventListener('keydown', function (e) {{ if ((e.key === 'Enter' || e.key === ' ') && !busy) {{ e.preventDefault(); input.click(); }} }});
      input.addEventListener('change', function () {{ stage(input.files[0]); }});
      ['dragenter', 'dragover'].forEach(function (t) {{ dz.addEventListener(t, function (e) {{ e.preventDefault(); dz.classList.add('over'); }}); }});
      ['dragleave', 'drop'].forEach(function (t) {{ dz.addEventListener(t, function (e) {{ e.preventDefault(); dz.classList.remove('over'); }}); }});
      dz.addEventListener('drop', function (e) {{ stage(e.dataTransfer.files[0]); }});
      ['dragover', 'drop'].forEach(function (t) {{ window.addEventListener(t, function (e) {{ e.preventDefault(); }}); }});
      cancel.addEventListener('click', reset);
      nameEl.addEventListener('keydown', function (e) {{ if (e.key === 'Enter') go.click(); }});
      function waitForServer(name, adminBase, note) {{
        var tries = 0;
        function done() {{ location.href = adminBase + '/?msg=' + encodeURIComponent(note); }}
        function retry() {{ if (++tries > 30) done(); else setTimeout(poll, 700); }}
        function poll() {{
          fetch('/healthz', {{cache: 'no-store'}}).then(function (r) {{ return r.json(); }}).then(function (j) {{
            if ((j.databases || []).indexOf(name) !== -1) done(); else retry();
          }}).catch(retry);
        }}
        setTimeout(poll, 900);
      }}
      go.addEventListener('click', function () {{
        if (!file || busy) return;
        var name = nameEl.value.trim();
        if (!RE.test(name)) {{ say('Use 1-31 lowercase letters, digits, - or _, starting with a letter or digit.', true); return; }}
        if (file.size > MAX) {{ say('That file is over the ' + fmt(MAX) + ' limit.', true); return; }}
        busy = true; go.disabled = true; bar.hidden = false; bar.firstElementChild.style.width = '0'; say('Uploading\u2026');
        var xhr = new XMLHttpRequest();
        xhr.open('PUT', card.dataset.url + '?name=' + encodeURIComponent(name));
        xhr.setRequestHeader('X-CSRF-Token', card.dataset.csrf);
        xhr.setRequestHeader('Content-Type', 'application/octet-stream');
        xhr.upload.onprogress = function (e) {{
          if (!e.lengthComputable) return;
          bar.firstElementChild.style.width = (100 * e.loaded / e.total) + '%';
          if (e.loaded === e.total) say('Checking the file in an isolated sandbox\u2026');
        }};
        xhr.onerror = function () {{ busy = false; go.disabled = false; say('Network error while uploading.', true); }};
        xhr.onload = function () {{
          var r = {{}}; try {{ r = JSON.parse(xhr.responseText); }} catch (e) {{}}
          if (xhr.status >= 200 && xhr.status < 300 && r.ok) {{
            var note = "Published '" + r.name + "' (" + r.kind + ', ' + r.tables.length + ' table' + (r.tables.length === 1 ? '' : 's') + ') at ' + r.endpoint + '.';
            say(note + (r.reloading ? ' Starting the endpoint\u2026' : ' Restart the server to expose it.'), false);
            if (r.reloading) waitForServer(r.name, card.dataset.admin, note);
            else location.href = card.dataset.admin + '/?msg=' + encodeURIComponent(note);
          }} else {{
            busy = false; go.disabled = false; bar.hidden = true;
            say(r.error || ('Upload failed (HTTP ' + xhr.status + ').'), true);
          }}
        }};
        xhr.send(file);
      }});
    }})();
    </script>"""


_ROW_COLORS = ["c-1", "c-2", "c-3", "c-4", "c-5", "c-6"]


def _tools_details(enabled_tool_names: list, color: str) -> str:
    pills = "".join(
        f'<span class="tool-pill {"write" if TOOL_CATALOG[t]["write"] else "read"}">{esc(t)}</span>'
        for t in enabled_tool_names
    ) or '<span class="muted">No tools enabled.</span>'
    return (f'<details class="srv-tools" style="--row-c:var(--{color})">'
            f'<summary>Tools ({len(enabled_tool_names)}/{len(TOOL_CATALOG)})</summary>'
            f'<div class="tool-pills">{pills}</div></details>')


async def landing(request):
    if not settings.landing_public() and not auth.is_authorized(request):
        return auth.unauthorized()
    mcp_data = _mcp_client_data(request, include_keys=False)
    dbs = registry.list_all()
    total_tables = sum(len(d["tables"]) for d in dbs)
    total_records = sum(sum(d["row_counts"].values()) for d in dbs)

    rows = ""
    for i, (s, d) in enumerate(zip(mcp_data, dbs)):
        lock = ('<span class="lock">API key</span>' if s["auth_required"]
                else '<span class="lock open">open</span>')
        color = _ROW_COLORS[i % len(_ROW_COLORS)]
        meta = f'{len(d["tables"])} tables · {sum(d["row_counts"].values())} rows'
        rows += (f'<div class="srv" style="--row-c:var(--{color})">'
                 f'<span class="dot2"></span><span class="name">{esc(s["name"])}</span>'
                 f'<span class="meta">{esc(meta)}</span>'
                 f'<span class="url">{esc(s["url"])}</span>{lock}'
                 f'<button class="ghost sm" type="button" '
                 f'onclick="mcpOpenModal(\'{esc(s["name"])}\')">Config</button></div>')
        rows += _tools_details(d["enabled_tools"], color)

    n = len(dbs)
    body = f"""
    <div class="hero">
      {SQLITE_LOGO}
      <p class="prompt"><span class="chevron">&gt;</span> {n} SQLite MCP server{'s' if n != 1 else ''}
         ready to connect<span class="cursor2"></span></p>
    </div>
    <div class="stats">
      <div class="stat"><b>{n}</b><span>MCP servers</span></div>
      <div class="stat"><b>{total_tables}</b><span>Tables total</span></div>
      <div class="stat"><b>{total_records}</b><span>Records total</span></div>
    </div>
    <div class="card">
      <h2>Available SQLite MCP servers</h2>
      {rows or '<p class="muted">No databases yet.</p>'}
      <p class="hint"><button class="ghost sm" type="button" onclick="mcpOpenModal(null)">
         Configure multiple servers at once</button></p>
    </div>"""
    body += mcp_modal(mcp_data)
    return _html(public_page("SQLite MCP Server", body, config.ADMIN_PATH))


@guard
async def dashboard(request):
    p = _prefix(request)
    dbs = registry.list_all()
    tpl_opts = "".join(
        f'<option value="{esc(t)}">{esc(t)} — {esc(templates.get_template(t)["description"])}</option>'
        for t in templates.template_names()
    )

    total_tables = sum(len(d["tables"]) for d in dbs)
    total_records = sum(sum(d["row_counts"].values()) for d in dbs)

    rows = ""
    for d in dbs:
        n_tables = len(d["tables"])
        n_records = sum(d["row_counts"].values())
        per_table = ", ".join(f"{t}: {n}" for t, n in d["row_counts"].items()) or "no tables"
        lock = ' <span class="lock" title="API key required">🔒</span>' if d["auth_required"] else ""
        rows += f"""<tr>
          <td><span class="dot">●</span> <a class="server" href="{p}/db/{esc(d['name'])}">{esc(d['name'])}</a>{lock}
              <a class="mini" href="{p}/db/{esc(d['name'])}/diagram">diagram</a></td>
          <td><span class="endpoint">{esc(d['endpoint'])}</span></td>
          <td class="num" title="{esc(per_table)}">{n_tables}</td>
          <td class="num">{n_records}</td>
          <td><span class="pill">{esc(d['template'])}</span></td>
          <td style="text-align:right; white-space:nowrap">
            <button class="ghost sm" type="button" title="Copy client configuration"
                    onclick="mcpOpenModal('{esc(d['name'])}')">Config</button>
            <form class="inline" method="post" action="{p}/db/{esc(d['name'])}/reset"
                  onsubmit="return confirm('Regenerate {esc(d['name'])} from its template? All current data is lost.')">
              {csrf.field(request)}<button class="ghost sm" title="Wipe and reseed from template">Regenerate</button>
            </form>
            <form class="inline" method="post" action="{p}/db/{esc(d['name'])}/delete"
                  onsubmit="return confirm('Delete database {esc(d['name'])} permanently?')">
              {csrf.field(request)}<button class="danger sm">Delete</button>
            </form>
          </td></tr>"""

    body = f"""
    <p class="eyebrow">Control panel · <b>{len(dbs)}</b> databases served as independent MCP endpoints</p>
    <div class="stats">
      <div class="stat"><b>{len(dbs)}</b><span>Active MCP servers</span></div>
      <div class="stat"><b>{total_tables}</b><span>Tables total</span></div>
      <div class="stat"><b>{total_records}</b><span>Records total</span></div>
    </div>
    {_dropzone_card(request)}
    <div class="card">
      <h2>MCP servers</h2>
      <table>
        <thead><tr>
          <th>Server</th><th>MCP endpoint</th><th class="num">Tables</th>
          <th class="num">Records</th><th>Template</th><th style="text-align:right">Actions</th>
        </tr></thead>
        <tbody>{rows or '<tr><td colspan="6" class="muted">No databases yet.</td></tr>'}</tbody>
      </table>
      <p class="hint">Each database is an independent MCP server. Hover a table count for per-table rows,
         or click a server to browse and edit its data. JSON status: <code>{p}/api/status</code></p>
    </div>
    <div class="card">
      <h2>New MCP server</h2>
      <form method="post" action="{p}/db/create" class="row">
        {csrf.field(request)}
        <div><label>Name</label><input name="name" placeholder="student01" required></div>
        <div><label>Template</label><select name="template">{tpl_opts}</select></div>
        <div class="shrink"><label>Demo data</label>
          <select name="seed"><option value="1">With demo rows</option><option value="0">Empty schema</option></select>
        </div>
        <div class="shrink"><label>&nbsp;</label><button type="submit">Create server</button></div>
      </form>
      <p class="hint">Templates run from level 1 (a single table) to level 5 (multiple relationships) for
         progressively harder SQL exercises. Create many at once via the API — one database per student.</p>
    </div>
    {_publish_card(request)}
    {_landing_card(request)}"""
    body += mcp_modal(_mcp_client_data(request, include_keys=True))
    msg, err = _flash(request)
    return _html(layout("Servers", body, p, msg, err))

_ENV_SNIPPETS = {
    "cloudflare-quick": "TUNNEL=cloudflare-quick      # no account, no token: random https://….trycloudflare.com URL",
    "pinggy": "TUNNEL=pinggy               # no account, no token: random https://….free.pinggy.net URL, lasts about an hour",
    "localhost-run": "TUNNEL=localhost-run       # no account, no token: random https://….lhr.life URL",
    "ngrok": "TUNNEL=ngrok\nNGROK_AUTHTOKEN=<your token>   # dashboard.ngrok.com\nNGROK_DOMAIN=<optional reserved domain>",
    "cloudflare": "TUNNEL=cloudflare\nTUNNEL_TOKEN=<tunnel token>      # Zero Trust > Networks > Tunnels\nPUBLIC_URL=https://<your-hostname>",
}


def _publish_card(request) -> str:
    p = _prefix(request)
    st = tunnel.status()
    dbs = registry.list_all()
    open_dbs = [d for d in dbs if not d["auth_required"]]
    url, mode = st["public_url"], st["mode"]

    if mode == "none" and not url:
        snippets = "".join(
            f'<p class="hint" style="margin-bottom:4px"><b>{esc(label)}</b></p><pre>{esc(_ENV_SNIPPETS[key])}</pre>'
            for key, label in (("cloudflare-quick", "Fastest: Cloudflare quick tunnel"),
                               ("pinggy", "Pinggy (alternative, no account)"),
                               ("localhost-run", "localhost.run (alternative, no account)"),
                               ("ngrok", "ngrok"), ("cloudflare", "Cloudflare named tunnel (your own domain)")))
        status_html = (f'<p class="hint" style="margin-top:0"><span class="pill">local only</span> '
                       f'Nothing is published yet. Set one of these in <code>.env</code> (or the container '
                       f'environment) and restart; the tunnel runs inside this same container:</p>{snippets}')
    elif not url:
        status_html = (f'<p class="hint" style="margin-top:0"><span class="pill">{esc(mode)}</span> '
                       'Tunnel configured but no public URL yet. It can take a few seconds to start; reload this '
                       'page. If it never appears, check the container logs and your token.</p>')
    else:
        lines = ""
        for d in dbs:
            ep = f"{url}{d['endpoint']}"
            key = registry.api_key(d["name"])
            cmd = f"claude mcp add --transport http mcp-{d['name']} {ep}"
            if key:
                cmd += f' --header "Authorization: Bearer {key}"'
            lock = ('<span class="lock">API key</span>' if key else '<span class="lock open">open</span>')
            lines += (f'<tr><td>{esc(d["name"])}</td><td><code>{esc(ep)}</code> {lock}</td>'
                      f'<td><code style="font-size:11px">{esc(cmd)}</code></td></tr>')
        status_html = (f'<p class="hint" style="margin-top:0"><span class="pill">{esc(mode)}</span> '
                       f'Public URL: <a href="{esc(url)}/healthz" target="_blank"><code>{esc(url)}</code></a></p>'
                       f'<table><thead><tr><th>Server</th><th>Public MCP endpoint</th><th>Claude Code command</th></tr></thead>'
                       f'<tbody>{lines or "<tr><td colspan=3 class=muted>No databases yet.</td></tr>"}</tbody></table>')

    warn = ""
    if open_dbs and (mode != "none" or url):
        names = ", ".join(esc(d["name"]) for d in open_dbs)
        warn = (f'<div class="flash err" style="margin-top:14px"><b>{len(open_dbs)} server(s) have no API key</b> '
                f'({names}). Anyone who learns the public URL can query them, and change them if write tools are on. '
                f'<form class="inline" method="post" action="{p}/tunnel/secure" style="margin-left:8px">'
                f'{csrf.field(request)}<button class="sm">Protect them with API keys</button></form></div>')
    elif open_dbs:
        warn = (f'<p class="hint">{len(open_dbs)} server(s) currently need no API key. Protect them before '
                f'publishing (open a database and set a key, or publish and use the button that appears).</p>')

    temp_note = ""
    if mode in tunnel.SSH_MODES or mode == "cloudflare-quick":
        temp_note = (" This is a <b>temporary</b> address: it changes whenever the tunnel reconnects or the "
                     "container restarts" + (", and Pinggy free tunnels close after about an hour" if mode == "pinggy" else "")
                     + ". Share it only for as long as you need it.")
    lock_note = ("The admin panel is <b>not reachable through the tunnel</b> (only from this machine)."
                 if st["admin_local_only"] else
                 "<b>The admin panel is reachable through the tunnel</b> because ADMIN_LOCAL_ONLY=false; "
                 "make sure ADMIN_PASSWORD is strong.")
    return f"""
    <div class="card">
      <h2>Publish on the internet</h2>
      {status_html}{warn}
      <p class="hint">{lock_note}{temp_note} Remote people connect with the endpoint above plus the API key
         (<code>Authorization: Bearer &lt;key&gt;</code> or <code>X-API-Key</code>).</p>
    </div>"""


@guard
async def tunnel_secure(request):
    n = 0
    for d in registry.list_all():
        if not d["auth_required"]:
            registry.set_api_key(d["name"], _gen_key())
            n += 1
    msg = (f"API keys generated for {n} server(s). Open Config to copy them." if n
           else "Every server already has an API key.")
    return _redirect(request, "/", msg)



def _landing_card(request) -> str:
    p = _prefix(request)
    public = settings.landing_public()
    locked = settings.landing_locked_by_env()
    state = "public" if public else "private"
    if locked:
        control = (f'<span class="pill">{state}</span> '
                   '<span class="muted">fixed by the LANDING environment variable</span>')
    else:
        target = "private" if public else "public"
        control = (f'<form class="inline" method="post" action="{p}/settings">'
                   f'{csrf.field(request)}'
                   f'<input type="hidden" name="landing" value="{target}">'
                   f'<button class="ghost sm">Make {target}</button></form>')
    return f"""
    <div class="card">
      <h2>Landing page (/)</h2>
      <p class="hint" style="margin-top:0">The home page lists the available MCP endpoints and their URLs.
         It is currently <b>{state}</b> {'(no login required)' if public else '(login required)'}.
         &nbsp;{control}
         &nbsp;<a class="pill" href="/" target="_blank">Preview</a></p>
      <p class="hint">To test the change as a visitor, use a <b>private/incognito window</b> — this browser
         already has your admin credentials cached for this site, so it will keep getting in either way.</p>
    </div>"""


@guard
async def db_view(request):
    p = _prefix(request)
    name = request.path_params["name"]
    if not registry.valid_name(name) or name not in registry.names():
        return _redirect(request, "/", "Database not found.", err=True)
    d = registry.info(name)
    tables = "".join(
        f'<li><a href="{p}/db/{esc(name)}/table/{esc(t)}">{esc(t)}</a> '
        f'<span class="muted">({d["row_counts"].get(t, 0)} rows)</span></li>'
        for t in d["tables"]
    ) or '<li class="muted">No tables.</li>'

    body = f"""
    <div class="card">
      <h2>Database: {esc(name)}</h2>
      <p>MCP endpoint: <code>{esc(d['endpoint'])}</code> · template
         <span class="pill">{esc(d['template'])}</span> · {d['size_bytes']} bytes</p>
      <ul>{tables}</ul>
      <a class="pill" href="{p}/db/{esc(name)}/diagram">Explore diagram</a>
      <a class="pill" href="{p}/db/{esc(name)}/sql">Open SQL console</a>
      <a class="pill" href="{p}/db/{esc(name)}/tools">Configure tools</a>
      <a class="pill" href="{p}/logs/{esc(name)}">View log</a>
      <a class="pill" href="{p}/db/{esc(name)}/export" title="Download the raw .db file">Export .db</a>
      <a class="pill" href="{p}/db/{esc(name)}/export.sql" title="Download a portable SQL dump">Export SQL dump</a>
      <button class="pill" type="button" style="cursor:pointer"
              onclick="mcpOpenModal('{esc(name)}')">Copy client config</button>
    </div>
    {_apikey_card(request, name)}"""
    body += mcp_modal(_mcp_client_data(request, include_keys=True))
    msg, err = _flash(request)
    return _html(layout(f"DB · {name}", body, p, msg, err))


def _apikey_card(request, name: str) -> str:
    p = _prefix(request)
    key = registry.api_key(name)
    if key:
        status = (f'Requires an API key. Current key: <code>{esc(key)}</code>')
        remove = (f'<form class="inline" method="post" action="{p}/db/{esc(name)}/apikey">'
                  f'{csrf.field(request)}'
                  f'<button class="danger" name="action" value="clear">Remove key (make open)</button></form>')
    else:
        status = "Open — no API key required to call this MCP endpoint."
        remove = ""
    return f"""
    <div class="card">
      <h2>API key · MCP access</h2>
      <p class="hint" style="margin-top:0">{status}</p>
      <form method="post" action="{p}/db/{esc(name)}/apikey" class="row">
        {csrf.field(request)}
        <div><label>Set a specific key</label>
          <input name="key" placeholder="paste a key, or leave blank + Generate"></div>
        <div class="shrink"><label>&nbsp;</label><button name="action" value="set">Set key</button></div>
        <div class="shrink"><label>&nbsp;</label><button class="ghost" name="action" value="generate">Generate</button></div>
      </form>
      {remove}
      <p class="hint">Clients authenticate with <code>Authorization: Bearer &lt;key&gt;</code>
         or <code>X-API-Key: &lt;key&gt;</code>. Leave open to use without a key.</p>
    </div>"""


@guard
async def tools_page(request):
    p = _prefix(request)
    name = request.path_params["name"]
    if name not in registry.names():
        return _redirect(request, "/", "Database not found.", err=True)

    if request.method == "POST":
        form = await request.form()
        selected = form.getlist("tool")
        try:
            registry.set_enabled_tools(name, selected)
            note = (" The MCP endpoint will refresh in a moment (server reloading)."
                    if _server.schedule_reload() else "")
            return _redirect(request, f"/db/{name}/tools", f"Tools updated.{note}")
        except Exception as e:
            return _redirect(request, f"/db/{name}/tools", f"Update failed: {e}", err=True)

    enabled = set(registry.enabled_tools(name))

    def _checkbox_group(tool_names):
        items = ""
        for t in tool_names:
            meta = TOOL_CATALOG[t]
            checked = "checked" if t in enabled else ""
            items += (f'<label><input type="checkbox" name="tool" value="{t}" {checked}>'
                       f'<code>{esc(t)}</code> — {esc(meta["desc"])}</label>')
        return items

    body = f"""
    <p class="eyebrow"><a href="{p}/db/{esc(name)}">{esc(name)}</a> · MCP tools ·
       <b>{len(enabled)}</b> of {len(TOOL_CATALOG)} enabled</p>
    <div class="card">
      <h2>Available tools</h2>
      <p class="hint" style="margin-top:0">Choose which tools this database's MCP server registers.
         Unchecked tools are not just hidden — they don't exist for this server; clients calling
         them get a normal "unknown tool" error. Changing this reloads the server.</p>
      <form method="post" action="{p}/db/{esc(name)}/tools">
        {csrf.field(request)}
        <label style="margin-top:4px">Read tools</label>
        <div class="checklist tools-list">{_checkbox_group(READ_TOOL_NAMES)}</div>
        <label>Write tools</label>
        <div class="checklist tools-list">{_checkbox_group(WRITE_TOOL_NAMES)}</div>
        <p><button type="submit">Save</button>
           <button class="ghost" type="button" onclick="document.querySelectorAll('input[name=tool]').forEach(c=>c.checked=true)">Select all</button>
           <button class="ghost" type="button" onclick="document.querySelectorAll('input[name=tool]').forEach(c=>c.checked=false)">Select none</button></p>
      </form>
    </div>"""
    msg, err = _flash(request)
    return _html(layout(f"Tools · {name}", body, p, msg, err))


@guard
async def logging_toggle(request):
    form = await request.form()
    want = (form.get("enabled") or "").strip() == "1"
    try:
        settings.set_logging_enabled(want)
        return _redirect(request, "/logs", f"MCP request logging is now {'on' if want else 'off'}.")
    except Exception as e:
        return _redirect(request, "/logs", str(e), err=True)


def _logging_toggle_control(request) -> str:
    p = _prefix(request)
    on = settings.logging_enabled()
    locked = settings.logging_locked_by_env()
    state = "on" if on else "off"
    if locked:
        control = (f'<span class="pill">{state}</span> '
                   '<span class="muted">fixed by the MCP_LOG_REQUESTS environment variable</span>')
    else:
        target = "0" if on else "1"
        control = (f'<form class="inline" method="post" action="{p}/logs/toggle">'
                   f'{csrf.field(request)}'
                   f'<input type="hidden" name="enabled" value="{target}">'
                   f'<button class="ghost sm">Turn {"off" if on else "on"}</button></form>')
    return f'<b>{state}</b> &nbsp;{control}'


@guard
async def logs_index(request):
    p = _prefix(request)
    logs = {l["name"]: l for l in mcp_logging.list_logs()}
    rows = ""
    for name in registry.names():
        l = logs.get(name)
        size = f'{l["size_bytes"]} bytes' if l else "no requests logged yet"
        rows += (f'<tr><td><a class="server" href="{p}/logs/{esc(name)}">{esc(name)}</a></td>'
                 f'<td class="muted">{esc(size)}</td>'
                 f'<td style="text-align:right"><a class="pill" href="{p}/logs/{esc(name)}">View</a></td></tr>')
    body = f"""
    <p class="eyebrow">MCP request logging</p>
    <div class="card">
      <h2>Logging</h2>
      <p class="hint" style="margin-top:0">When on, every call to a database's MCP endpoint appends one
         line — timestamp, client IP, method, and the JSON-RPC/tool called — to its own
         <code>&lt;name&gt;.log</code> file under <code>logs/</code> in the data volume.</p>
      <p>Status: {_logging_toggle_control(request)}</p>
    </div>
    <div class="card">
      <h2>Log files</h2>
      <table>
        <thead><tr><th>Server</th><th>Size</th><th style="text-align:right">Action</th></tr></thead>
        <tbody>{rows or '<tr><td colspan="3" class="muted">No databases yet.</td></tr>'}</tbody>
      </table>
    </div>"""
    msg, err = _flash(request)
    return _html(layout("Logs", body, p, msg, err))


@guard
async def log_view(request):
    p = _prefix(request)
    name = request.path_params["name"]
    if name not in registry.names():
        return _redirect(request, "/logs", "Database not found.", err=True)
    if request.method == "POST":
        mcp_logging.clear(name)
        return _redirect(request, f"/logs/{name}", "Log cleared.")
    content = mcp_logging.tail(name, 200)
    body = f"""
    <p class="eyebrow"><a href="{p}/logs">Logs</a> · {esc(name)}</p>
    <div class="card">
      <h2>{esc(name)}.log <span class="pill">last 200 lines</span></h2>
      <div class="log-view">{esc(content) if content else '(empty — no requests logged yet)'}</div>
      <form method="post" action="{p}/logs/{esc(name)}" style="margin-top:12px"
            onsubmit="return confirm('Clear this log file?')">
        {csrf.field(request)}<button class="danger sm">Clear log</button>
      </form>
    </div>"""
    return _html(layout(f"Log · {name}", body, p))


def _fetch_rows(path, table, limit, offset):
    cols = [c["name"] for c in database.table_columns(path, table)]
    with database.connect(path) as conn:
        total = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        try:
            cur = conn.execute(
                f'SELECT rowid AS __rowid, * FROM "{table}" LIMIT ? OFFSET ?', (limit, offset)
            )
            rows = [dict(r) for r in cur.fetchall()]
            has_rowid = True
        except Exception:
            cur = conn.execute(f'SELECT * FROM "{table}" LIMIT ? OFFSET ?', (limit, offset))
            rows = [dict(r) for r in cur.fetchall()]
            has_rowid = False
    return cols, rows, total, has_rowid


@guard
async def table_view(request):
    p = _prefix(request)
    name, table = request.path_params["name"], request.path_params["table"]
    if name not in registry.names() or table not in database.list_tables(registry.db_path(name)):
        return _redirect(request, f"/db/{name}", "Table not found.", err=True)
    path = registry.db_path(name)
    limit = 50
    offset = max(0, int(request.query_params.get("offset", "0") or 0))
    cols, rows, total, has_rowid = _fetch_rows(path, table, limit, offset)

    head = "".join(f"<th>{esc(c)}</th>" for c in cols) + ("<th>Edit / Delete</th>" if has_rowid else "")
    body_rows = ""
    for r in rows:
        rid = r.get("__rowid")
        cells = "".join(f"<td>{esc(r.get(c))}</td>" for c in cols)
        actions = ""
        if has_rowid:
            actions = f"""<td>
              <a href="{p}/db/{esc(name)}/table/{esc(table)}/edit/{esc(rid)}">edit</a> ·
              <form class="inline" method="post"
                    action="{p}/db/{esc(name)}/table/{esc(table)}/delete"
                    onsubmit="return confirm('Delete this row?')">
                {csrf.field(request)}
                <input type="hidden" name="rowid" value="{esc(rid)}">
                <button class="danger" style="padding:2px 8px">×</button>
              </form></td>"""
        body_rows += f"<tr>{cells}{actions}</tr>"

    insert_fields = "".join(
        f'<div><label>{esc(c)}</label><input name="{esc(c)}"></div>' for c in cols
    )
    pager = ""
    if offset > 0:
        pager += f'<a href="{p}/db/{esc(name)}/table/{esc(table)}?offset={max(0, offset-limit)}">◀ prev</a> '
    if offset + limit < total:
        pager += f'<a href="{p}/db/{esc(name)}/table/{esc(table)}?offset={offset+limit}">next ▶</a>'

    body = f"""
    <div class="card">
      <h2><a href="{p}/db/{esc(name)}">{esc(name)}</a> · {esc(table)}
          <span class="pill">{total} rows</span></h2>
      <table><thead><tr>{head}</tr></thead><tbody>{body_rows or f'<tr><td colspan="{len(cols)+1}" class="muted">No rows.</td></tr>'}</tbody></table>
      <p>{pager}</p>
    </div>
    <div class="card">
      <h2>Insert row</h2>
      <form method="post" action="{p}/db/{esc(name)}/table/{esc(table)}/insert" class="row">
        {csrf.field(request)}
        {insert_fields}<div><button type="submit">Insert</button></div>
      </form>
      <p class="muted">Leave a field blank to store NULL / let it default.</p>
    </div>"""
    msg, err = _flash(request)
    return _html(layout(f"{name}·{table}", body, p, msg, err))


@guard
async def row_edit_form(request):
    p = _prefix(request)
    name, table, rid = request.path_params["name"], request.path_params["table"], request.path_params["rowid"]
    if name not in registry.names() or table not in database.list_tables(registry.db_path(name)):
        return _redirect(request, f"/db/{name}", "Table not found.", err=True)
    path = registry.db_path(name)
    cols = [c["name"] for c in database.table_columns(path, table)]
    with database.connect(path) as conn:
        row = conn.execute(f'SELECT * FROM "{table}" WHERE rowid = ?', (rid,)).fetchone()
    if row is None:
        return _redirect(request, f"/db/{name}/table/{table}", "Row not found.", err=True)
    row = dict(row)
    fields = "".join(
        f'<div><label>{esc(c)}</label><input name="{esc(c)}" value="{esc(row.get(c))}"></div>'
        for c in cols
    )
    body = f"""
    <div class="card">
      <h2>Edit row #{esc(rid)} in {esc(table)}</h2>
      <form method="post" action="{p}/db/{esc(name)}/table/{esc(table)}/update" class="row">
        {csrf.field(request)}
        <input type="hidden" name="rowid" value="{esc(rid)}">
        {fields}<div><button type="submit">Save</button></div>
      </form>
      <p><a href="{p}/db/{esc(name)}/table/{esc(table)}">Cancel</a></p>
    </div>"""
    return _html(layout("Edit row", body, p))


@guard
async def row_insert(request):
    name, table = request.path_params["name"], request.path_params["table"]
    if name not in registry.names() or table not in database.list_tables(registry.db_path(name)):
        return _redirect(request, f"/db/{name}", "Table not found.", err=True)
    form = await request.form()
    data = {k: (v if v != "" else None) for k, v in form.items() if k != csrf.FIELD_NAME}
    path = registry.db_path(name)
    try:
        cols = ", ".join(f'"{k}"' for k in data)
        ph = ", ".join("?" * len(data))
        with database.connect(path) as conn:
            conn.execute(f'INSERT INTO "{table}" ({cols}) VALUES ({ph})', list(data.values()))
            conn.commit()
        return _redirect(request, f"/db/{name}/table/{table}", "Row inserted.")
    except Exception as e:
        return _redirect(request, f"/db/{name}/table/{table}", f"Insert failed: {e}", err=True)


@guard
async def row_update(request):
    name, table = request.path_params["name"], request.path_params["table"]
    if name not in registry.names() or table not in database.list_tables(registry.db_path(name)):
        return _redirect(request, f"/db/{name}", "Table not found.", err=True)
    form = await request.form()
    rid = form.get("rowid")
    data = {k: (v if v != "" else None) for k, v in form.items() if k not in ("rowid", csrf.FIELD_NAME)}
    path = registry.db_path(name)
    try:
        set_clause = ", ".join(f'"{k}" = ?' for k in data)
        with database.connect(path) as conn:
            conn.execute(f'UPDATE "{table}" SET {set_clause} WHERE rowid = ?',
                         list(data.values()) + [rid])
            conn.commit()
        return _redirect(request, f"/db/{name}/table/{table}", "Row updated.")
    except Exception as e:
        return _redirect(request, f"/db/{name}/table/{table}", f"Update failed: {e}", err=True)


@guard
async def row_delete(request):
    name, table = request.path_params["name"], request.path_params["table"]
    if name not in registry.names() or table not in database.list_tables(registry.db_path(name)):
        return _redirect(request, f"/db/{name}", "Table not found.", err=True)
    form = await request.form()
    rid = form.get("rowid")
    path = registry.db_path(name)
    try:
        with database.connect(path) as conn:
            conn.execute(f'DELETE FROM "{table}" WHERE rowid = ?', (rid,))
            conn.commit()
        return _redirect(request, f"/db/{name}/table/{table}", "Row deleted.")
    except Exception as e:
        return _redirect(request, f"/db/{name}/table/{table}", f"Delete failed: {e}", err=True)


def _reload_note() -> str:
    return (" The MCP endpoint will be live in a moment (server reloading)."
            if _server.schedule_reload() else
            " Restart the server to expose its MCP endpoint.")


@guard
async def db_create(request):
    form = await request.form()
    name = (form.get("name") or "").strip()
    template = form.get("template") or templates.DEFAULT_TEMPLATE
    with_seed = (form.get("seed", "1") == "1")
    try:
        registry.create(name, template=template, with_seed=with_seed)
        return _redirect(request, "/", f"Created '{name}'.{_reload_note()}")
    except Exception as e:
        return _redirect(request, "/", f"Create failed: {e}", err=True)


@guard
async def db_reset(request):
    name = request.path_params["name"]
    with_seed = registry.info(name)["template"] != "blank"
    try:
        registry.reset(name, with_seed=with_seed)
        return _redirect(request, "/", f"Regenerated '{name}' from template.")
    except Exception as e:
        return _redirect(request, "/", f"Regenerate failed: {e}", err=True)


@guard
async def db_delete(request):
    name = request.path_params["name"]
    try:
        registry.delete(name)
        return _redirect(request, "/", f"Deleted '{name}'.{_reload_note()}")
    except Exception as e:
        return _redirect(request, "/", f"Delete failed: {e}", err=True)


def _gen_key() -> str:
    return "mcp_" + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(28))


@guard
async def settings_toggle(request):
    form = await request.form()
    want = (form.get("landing") or "").strip().lower()
    try:
        settings.set_landing_public(want == "public")
        return _redirect(request, "/", f"Landing page is now {want}.")
    except Exception as e:
        return _redirect(request, "/", str(e), err=True)


@guard
async def db_apikey(request):
    name = request.path_params["name"]
    if name not in registry.names():
        return _redirect(request, "/", "Database not found.", err=True)
    form = await request.form()
    action = form.get("action")
    try:
        if action == "clear":
            registry.set_api_key(name, None)
            return _redirect(request, f"/db/{name}", "API key removed — endpoint is open.")
        key = (form.get("key") or "").strip()
        if action == "generate" or not key:
            key = _gen_key()
        registry.set_api_key(name, key)
        return _redirect(request, f"/db/{name}", "API key set.")
    except Exception as e:
        return _redirect(request, f"/db/{name}", str(e), err=True)


@guard
async def api_apikey(request):
    name = request.path_params["name"]
    if name not in registry.names():
        return JSONResponse({"error": "not found"}, status_code=404)
    body = await _json(request)
    if body.get("generate"):
        key = _gen_key()
    else:
        key = body.get("key") or None
    registry.set_api_key(name, key)
    return JSONResponse({"name": name, "auth_required": bool(key), "api_key": key})


@guard
async def api_tools(request):
    name = request.path_params["name"]
    if name not in registry.names():
        return JSONResponse({"error": "not found"}, status_code=404)
    if request.method == "GET":
        return JSONResponse({"enabled_tools": registry.enabled_tools(name), "all_tools": list(TOOL_CATALOG)})
    body = await _json(request)
    tools = body.get("tools")
    if not isinstance(tools, list):
        return JSONResponse({"error": "'tools' must be a list of tool names"}, status_code=400)
    registry.set_enabled_tools(name, tools)
    return JSONResponse({"name": name, "enabled_tools": registry.enabled_tools(name),
                          "reloading": _server.schedule_reload()})


def _sql_sidebar(path: str) -> str:
    items = ""
    for t in database.list_tables(path):
        cols = database.table_columns(path, t)
        pills = "".join(
            f'<span class="tool-pill {"write" if c["pk"] else "read"}">{esc(c["name"])} '
            f'<span class="muted">{esc(c["type"] or "any")}</span></span>'
            for c in cols
        )
        select_sql = f'SELECT * FROM "{t}" LIMIT 100;'
        describe_sql = f'PRAGMA table_info("{t}");'
        items += (
            f'<details><summary><code>{esc(t)}</code> '
            f'<span class="muted">({len(cols)} cols)</span></summary>'
            f'<div class="tool-pills">{pills}</div>'
            f'<p class="hint">'
            f'<button type="button" class="ghost sm" data-sql="{esc(select_sql)}">SELECT *</button> '
            f'<button type="button" class="ghost sm" data-sql="{esc(describe_sql)}">Columns</button>'
            f'</p></details>'
        )
    return items or '<p class="muted">No tables yet — use Import or Create above.</p>'


@guard
async def sql_console(request):
    p = _prefix(request)
    name = request.path_params["name"]
    if name not in registry.names():
        return _redirect(request, "/", "Database not found.", err=True)
    path = registry.db_path(name)
    sql = ""
    explain = as_script = False
    result_html = ""
    if request.method == "POST":
        form = await request.form()
        sql = (form.get("sql") or "").strip()
        explain = form.get("explain") == "1"
        as_script = form.get("as_script") == "1"
        run_sql = f"EXPLAIN QUERY PLAN {sql}" if (explain and not as_script) else sql
        started = time.perf_counter()
        try:
            with database.connect(path) as conn:
                if as_script:
                    conn.executescript(run_sql)
                    conn.commit()
                    ms = (time.perf_counter() - started) * 1000
                    result_html = f'<div class="flash">OK — script executed in {ms:.1f} ms.</div>'
                else:
                    cur = conn.execute(run_sql)
                    if cur.description:
                        cols = [c[0] for c in cur.description]
                        rows = cur.fetchmany(500)
                        ms = (time.perf_counter() - started) * 1000
                        head = "".join(f"<th>{esc(c)}</th>" for c in cols)
                        trs = "".join(
                            "<tr>" + "".join(f"<td>{esc(v)}</td>" for v in r) + "</tr>" for r in rows
                        )
                        more = " (showing first 500)" if len(rows) == 500 else ""
                        result_html = (
                            f'<p class="hint" style="margin-top:0">{len(rows)} row(s){more} · {ms:.1f} ms</p>'
                            f'<table><thead><tr>{head}</tr></thead><tbody>{trs}</tbody></table>'
                        )
                    else:
                        conn.commit()
                        ms = (time.perf_counter() - started) * 1000
                        result_html = f'<div class="flash">OK — {cur.rowcount} row(s) affected in {ms:.1f} ms.</div>'
        except Exception as e:
            result_html = f'<div class="flash err">{esc(e)}</div>'

    body = f"""
    <div class="row" style="align-items:flex-start; flex-wrap:nowrap">
      <div class="card" style="flex:0 0 260px; max-height:none">
        <h2>Tables</h2>
        <div id="sqlTables">{_sql_sidebar(path)}</div>
      </div>
      <div class="card" style="flex:1; min-width:320px">
        <h2>SQL console · <a href="{p}/db/{esc(name)}">{esc(name)}</a></h2>
        <form method="post" action="{p}/db/{esc(name)}/sql">
          {csrf.field(request)}
          <textarea id="sqlBox" name="sql" placeholder="SELECT * FROM ...">{esc(sql)}</textarea>
          <p class="row" style="align-items:center; margin:10px 0">
            <label style="display:inline-flex; align-items:center; gap:6px; width:auto;
                          text-transform:none; font-family:var(--sans); font-size:13px; color:var(--ink)">
              <input type="checkbox" name="explain" value="1" style="width:auto" {"checked" if explain else ""}>
              Explain query plan</label>
            <label style="display:inline-flex; align-items:center; gap:6px; width:auto;
                          text-transform:none; font-family:var(--sans); font-size:13px; color:var(--ink)">
              <input type="checkbox" name="as_script" value="1" style="width:auto" {"checked" if as_script else ""}>
              Run as script (multiple <code>;</code>-separated statements)</label>
          </p>
          <p><button type="submit">Run</button>
             <span class="muted">Full SQL access, including schema changes. Careful.</span></p>
        </form>
        {result_html}
      </div>
    </div>
    <script>
    document.querySelectorAll('#sqlTables [data-sql]').forEach(function(btn) {{
      btn.addEventListener('click', function() {{ document.getElementById('sqlBox').value = btn.dataset.sql; }});
    }});
    </script>"""
    return _html(layout(f"SQL · {name}", body, p))


@guard
async def db_export(request):
    name = request.path_params["name"]
    if name not in registry.names():
        return _redirect(request, "/", "Database not found.", err=True)
    return FileResponse(
        registry.db_path(name), media_type="application/vnd.sqlite3",
        filename=f"{name}.db", headers=_NO_CACHE,
    )


@guard
async def db_export_sql(request):
    name = request.path_params["name"]
    if name not in registry.names():
        return _redirect(request, "/", "Database not found.", err=True)
    with sqlite3.connect(registry.db_path(name)) as conn:
        dump = "\n".join(conn.iterdump())
    headers = {**_NO_CACHE, "Content-Disposition": f'attachment; filename="{name}.sql"'}
    return PlainTextResponse(dump, headers=headers)


@guard
async def diagram_page(request):
    p = _prefix(request)
    name = request.path_params["name"]
    if name not in registry.names():
        return _redirect(request, "/", "Database not found.", err=True)
    g = diagram.schema_graph(registry.db_path(name))
    svg = diagram.render_svg(registry.db_path(name), link_prefix=f"{p}/db/{name}/table/")
    body = f"""
    <p class="eyebrow"><a href="{p}/db/{esc(name)}">{esc(name)}</a> · schema map ·
       <b>{len(g['tables'])}</b> tables · <b>{len(g['edges'])}</b> relationships</p>
    <div class="card">
      <div class="erd-legend">
        <span><b>bold</b> primary key</span>
        <span><b class="k-fk">colored</b> foreign key</span>
        <span>the arrow points to the referenced table</span>
        <span>click a table to browse its rows</span>
        <a class="pill" href="{p}/api/databases/{esc(name)}/schema" target="_blank">schema JSON</a>
      </div>
      <div class="erd-scroll">{svg}</div>
    </div>"""
    return _html(layout(f"Diagram · {name}", body, p))


@guard
@streams_body
async def api_upload(request):
    """PUT /api/upload?name=<name>: raw file body streamed to the sandboxed importer."""
    if not csrf.verify(request, request.headers.get("x-csrf-token")):
        return JSONResponse({"ok": False, "error": "Security token missing or expired; reload the page."},
                            status_code=403)
    name = (request.query_params.get("name") or "").strip()
    if not registry.valid_name(name):
        return JSONResponse({"ok": False, "error": "Invalid name. Use 1-31 lowercase letters, digits, '-' "
                             "or '_', starting with a letter or digit."}, status_code=400)
    if name in registry.names():
        return JSONResponse({"ok": False, "error": f"Database '{name}' already exists."}, status_code=409)
    try:
        declared = int(request.headers.get("content-length", "0"))
    except ValueError:
        declared = 0
    if declared > upload.max_bytes():
        return JSONResponse({"ok": False, "error": str(upload.too_large())}, status_code=413)
    staged = None
    try:
        staged = await upload.save_stream(request.stream())
        result = await asyncio.to_thread(registry.import_upload, name, staged)
    except upload.TooLarge as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=413)
    except FileExistsError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=409)
    except ValueError as e:  # UploadError is a ValueError
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    finally:
        if staged and os.path.exists(staged):
            os.remove(staged)
    return JSONResponse({"ok": True, "name": name, "endpoint": f"/mcp-{name}/mcp",
                         "reloading": _server.schedule_reload(), **result}, status_code=201)


@guard
async def import_page(request):
    p = _prefix(request)
    if request.method == "POST":
        # No-JavaScript fallback: same sandboxed pipeline as the drag & drop uploader.
        form = await request.form()
        name = (form.get("name") or "").strip()
        up = form.get("file")
        staged = None
        try:
            if up is not None and hasattr(up, "read") and getattr(up, "filename", ""):
                staged = upload.save_fileobj(up.file)
            elif (form.get("sql") or "").strip():
                staged = upload.save_text(form.get("sql"))
            else:
                raise upload.UploadError("Choose a file or paste some SQL.")
            registry.import_upload(name, staged)
            return _redirect(request, "/", f"Imported '{name}' as a new MCP server.{_reload_note()}")
        except Exception as e:
            return _redirect(request, "/import", f"Import failed: {e}", err=True)
        finally:
            if staged and os.path.exists(staged):
                os.remove(staged)

    body = f"""
    <p class="eyebrow">Import a <b>SQLite database</b> or a <b>SQL script</b> as a new MCP server &mdash; runs fully offline</p>
    {_dropzone_card(request)}
    <div class="card">
      <h2>Or use the classic form (no JavaScript needed)</h2>
      <form method="post" action="{p}/import" enctype="multipart/form-data">
        {csrf.field(request)}
        <div class="row">
          <div><label>New database name</label><input name="name" placeholder="imported01" required></div>
          <div class="shrink"><label>File</label><input type="file" name="file"></div>
        </div>
        <label style="margin-top:14px">&hellip;or paste SQL directly</label>
        <textarea name="sql" placeholder="CREATE TABLE ...;&#10;INSERT INTO ... ;"></textarea>
        <p><button type="submit">Import</button></p>
      </form>
      <p class="hint">Whatever the extension, the content decides: a binary SQLite file is integrity-checked
         read-only; a SQL script is replayed into a scratch database with <code>ATTACH</code>, <code>VACUUM</code>,
         virtual tables and extension functions blocked. Both checks run in an isolated process, and the result
         is an <b>independent copy</b>; <b>Regenerate</b> restores this same copy. Files over ~30 MB
         should use the drag &amp; drop box above (it streams straight to disk).</p>
    </div>"""
    msg, err = _flash(request)
    return _html(layout("Import", body, p, msg, err))


@guard
async def password_page(request):
    p = _prefix(request)
    msg = err = None
    if request.method == "POST":
        form = await request.form()
        try:
            auth.set_password((form.get("password") or "").strip())
            msg = "Password updated. Your browser may keep using the old one until you reopen it."
        except Exception as e:
            msg, err = str(e), True
    env_note = ("<p class=\"muted\">The password is currently fixed by the "
                "<code>ADMIN_PASSWORD</code> environment variable and cannot be changed here.</p>"
                if auth.password_is_from_env() else "")
    body = f"""
    <div class="card">
      <h2>Change admin password</h2>
      {env_note}
      <form method="post" action="{p}/password" class="row">
        {csrf.field(request)}
        <div><label>New password</label>
          <input type="password" name="password" minlength="8" required
                 title="At least 8 characters, including at least one symbol">
        </div>
        <div><button type="submit">Update</button></div>
      </form>
      <p class="hint" style="margin-top:0">At least 8 characters and at least one symbol
         (e.g. <code>! @ # $ % - _</code>).</p>
      <p class="muted">Username is <code>{esc(request.scope['_admin_user'])}</code>. The password is also
         stored in <code>admin_password.txt</code> in the data volume and printed to the container logs on boot.</p>
    </div>"""
    return _html(layout("Password", body, p, msg or "", bool(err)))


@guard
async def api_status(request):
    dbs = registry.list_all()
    servers = [
        {
            "name": d["name"],
            "endpoint": d["endpoint"],
            "template": d["template"],
            "tables": len(d["tables"]),
            "records": sum(d["row_counts"].values()),
            "row_counts": d["row_counts"],
            "auth_required": d["auth_required"],
            "enabled_tools": d["enabled_tools"],
        }
        for d in dbs
    ]
    return JSONResponse({
        "mcp_servers": len(servers),
        "tunnel": tunnel.status(),
        "total_tables": sum(s["tables"] for s in servers),
        "total_records": sum(s["records"] for s in servers),
        "servers": servers,
    })


@guard
async def api_databases(request):
    if request.method == "GET":
        return JSONResponse(registry.list_all())
    body = await _json(request)
    try:
        registry.create(body["name"], template=body.get("template", templates.DEFAULT_TEMPLATE),
                         with_seed=bool(body.get("seed", True)))
        reloading = _server.schedule_reload()
        return JSONResponse({"created": body["name"], "reloading": reloading}, status_code=201)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@guard
async def api_reset(request):
    name = request.path_params["name"]
    try:
        with_seed = registry.info(name)["template"] != "blank"
        registry.reset(name, with_seed=with_seed)
        return JSONResponse({"regenerated": name})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@guard
async def api_delete(request):
    name = request.path_params["name"]
    try:
        registry.delete(name)
        return JSONResponse({"deleted": name, "reloading": _server.schedule_reload()})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@guard
async def api_tables(request):
    name = request.path_params["name"]
    if name not in registry.names():
        return JSONResponse({"error": "not found"}, status_code=404)
    return JSONResponse({"tables": database.list_tables(registry.db_path(name))})


@guard
async def api_schema(request):
    name = request.path_params["name"]
    if name not in registry.names():
        return JSONResponse({"error": "not found"}, status_code=404)
    return JSONResponse(diagram.schema_graph(registry.db_path(name)))


@guard
async def api_rows(request):
    name, table = request.path_params["name"], request.path_params["table"]
    limit = min(500, int(request.query_params.get("limit", "100") or 100))
    offset = int(request.query_params.get("offset", "0") or 0)
    try:
        rows = database.run_select(
            registry.db_path(name),
            f'SELECT * FROM "{table}" LIMIT ? OFFSET ?', (limit, offset),
        )
        return JSONResponse(json.loads(json.dumps(rows, default=str)))
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@guard
async def api_query(request):
    name = request.path_params["name"]
    body = await _json(request)
    try:
        with database.connect(registry.db_path(name)) as conn:
            cur = conn.execute(body["sql"])
            if cur.description:
                cols = [c[0] for c in cur.description]
                rows = [dict(zip(cols, r)) for r in cur.fetchmany(500)]
                return JSONResponse(json.loads(json.dumps(rows, default=str)))
            conn.commit()
            return JSONResponse({"rows_affected": cur.rowcount})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


async def _json(request) -> dict:
    try:
        return await request.json()
    except Exception:
        return {}


def build_routes(prefix: str):
    from . import config

    def scoped(handler):
        async def inner(request):
            request.scope["_admin_prefix"] = prefix
            request.scope["_admin_user"] = config.ADMIN_USER
            return await handler(request)
        return inner

    defs = [
        (f"{prefix}/", dashboard, ["GET"]),
        (f"{prefix}/db/create", db_create, ["POST"]),
        (f"{prefix}/import", import_page, ["GET", "POST"]),
        (f"{prefix}/api/upload", api_upload, ["PUT", "POST"]),
        (f"{prefix}/settings", settings_toggle, ["POST"]),
        (f"{prefix}/tunnel/secure", tunnel_secure, ["POST"]),
        (f"{prefix}/db/{{name}}", db_view, ["GET"]),
        (f"{prefix}/db/{{name}}/diagram", diagram_page, ["GET"]),
        (f"{prefix}/db/{{name}}/apikey", db_apikey, ["POST"]),
        (f"{prefix}/db/{{name}}/tools", tools_page, ["GET", "POST"]),
        (f"{prefix}/db/{{name}}/reset", db_reset, ["POST"]),
        (f"{prefix}/db/{{name}}/delete", db_delete, ["POST"]),
        (f"{prefix}/db/{{name}}/sql", sql_console, ["GET", "POST"]),
        (f"{prefix}/db/{{name}}/export", db_export, ["GET"]),
        (f"{prefix}/db/{{name}}/export.sql", db_export_sql, ["GET"]),
        (f"{prefix}/logs", logs_index, ["GET"]),
        (f"{prefix}/logs/toggle", logging_toggle, ["POST"]),
        (f"{prefix}/logs/{{name}}", log_view, ["GET", "POST"]),
        (f"{prefix}/db/{{name}}/table/{{table}}", table_view, ["GET"]),
        (f"{prefix}/db/{{name}}/table/{{table}}/insert", row_insert, ["POST"]),
        (f"{prefix}/db/{{name}}/table/{{table}}/update", row_update, ["POST"]),
        (f"{prefix}/db/{{name}}/table/{{table}}/delete", row_delete, ["POST"]),
        (f"{prefix}/db/{{name}}/table/{{table}}/edit/{{rowid}}", row_edit_form, ["GET"]),
        (f"{prefix}/password", password_page, ["GET", "POST"]),
        (f"{prefix}/api/status", api_status, ["GET"]),
        (f"{prefix}/api/databases", api_databases, ["GET", "POST"]),
        (f"{prefix}/api/databases/{{name}}/reset", api_reset, ["POST"]),
        (f"{prefix}/api/databases/{{name}}", api_delete, ["DELETE"]),
        (f"{prefix}/api/databases/{{name}}/tables", api_tables, ["GET"]),
        (f"{prefix}/api/databases/{{name}}/schema", api_schema, ["GET"]),
        (f"{prefix}/api/databases/{{name}}/apikey", api_apikey, ["POST"]),
        (f"{prefix}/api/databases/{{name}}/tools", api_tools, ["GET", "POST"]),
        (f"{prefix}/api/databases/{{name}}/tables/{{table}}", api_rows, ["GET"]),
        (f"{prefix}/api/databases/{{name}}/query", api_query, ["POST"]),
    ]
    routes = []
    for path, handler, methods in defs:
        routes.append(Route(path, scoped(handler), methods=methods))
    return routes
