import json
from html import escape

from . import config

_CSS = """
:root {
  --paper:#e9ecf2; --surface:#ffffff; --surface-2:#f4f6fb;
  --ink:#12141c; --muted:#697086; --line:#dde1ea; --line-2:#eef0f5;
  --brand:#4f46e5; --brand-ink:#ffffff; --brand-soft:#ecedfe;
  --ok:#10b981; --danger:#e11d48; --danger-soft:#fdeaef;
  --c-1:#4f46e5; --c-2:#0d9488; --c-3:#d97706; --c-4:#e11d48; --c-5:#7c3aed; --c-6:#0891b2;
  --shadow:0 1px 2px rgba(18,20,28,.05),0 6px 20px rgba(18,20,28,.06);
}
[data-theme="dark"] {
  --paper:#0e1220; --surface:#161c2b; --surface-2:#1d2436;
  --ink:#e8ecf6; --muted:#9aa4bd; --line:#2a3346; --line-2:#222b3c;
  --brand:#818cf8; --brand-ink:#0b1020; --brand-soft:#242b52;
  --ok:#34d399; --danger:#fb7185; --danger-soft:#3a1522;
  --c-1:#818cf8; --c-2:#2dd4bf; --c-3:#fbbf24; --c-4:#fb7185; --c-5:#a78bfa; --c-6:#22d3ee;
  --shadow:0 1px 2px rgba(0,0,0,.3),0 8px 24px rgba(0,0,0,.35);
}
* { box-sizing:border-box; }
html { -webkit-text-size-adjust:100%; }
body { margin:0; background:var(--paper); color:var(--ink); font:15px/1.55 var(--sans, system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif);
       letter-spacing:-0.006em; }
:root { --sans:system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
        --mono:"JetBrains Mono","SF Mono",ui-monospace,Menlo,Consolas,"Liberation Mono",monospace; }

header { position:sticky; top:0; z-index:10; display:flex; align-items:center; gap:22px;
         padding:0 24px; height:58px; background:color-mix(in srgb, var(--surface) 82%, transparent);
         backdrop-filter:blur(10px); border-bottom:1px solid var(--line); }
.brand { font-family:var(--mono); font-weight:700; font-size:16px; letter-spacing:-0.02em;
         color:var(--ink); text-decoration:none; display:flex; align-items:center; }
.brand .sep { color:var(--brand); }
.brand .cursor { display:inline-block; width:8px; height:1.05em; margin-left:3px;
                 background:var(--brand); transform:translateY(2px); animation:blink 1.1s steps(1) infinite; }
nav { display:flex; gap:4px; }
nav a { font-family:var(--mono); font-size:12.5px; color:var(--muted); text-decoration:none;
        padding:6px 11px; border-radius:7px; }
nav a:hover { color:var(--ink); background:var(--surface-2); }
.grow { flex:1; }
.online { font-family:var(--mono); font-size:12px; color:var(--muted); text-decoration:none; }
.online .dot { color:var(--ok); }

main { max-width:1080px; margin:0 auto; padding:30px 24px 64px; }

h2 { font-family:var(--mono); font-size:12px; font-weight:600; text-transform:uppercase;
     letter-spacing:0.08em; color:var(--muted); margin:0 0 14px; }
.eyebrow { font-family:var(--mono); font-size:12px; color:var(--muted); text-transform:uppercase;
           letter-spacing:0.09em; margin:0 0 18px; }
.eyebrow b { color:var(--ink); }

.stats { display:grid; grid-template-columns:repeat(3,1fr); gap:16px; margin:0 0 22px; }
.stat { background:var(--surface); border:1px solid var(--line); border-radius:14px;
        padding:18px 20px 16px; box-shadow:var(--shadow); position:relative; overflow:hidden; }
.stat::before { content:""; position:absolute; left:0; top:0; height:3px; width:52px; background:var(--c-1); }
.stat:nth-child(2)::before { background:var(--c-2); }
.stat:nth-child(3)::before { background:var(--c-3); }
.stat b { display:block; font-family:var(--mono); font-size:34px; font-weight:700;
          font-variant-numeric:tabular-nums; letter-spacing:-0.03em; }
.stat span { font-family:var(--mono); color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:0.07em; }

.card { background:var(--surface); border:1px solid var(--line); border-radius:14px;
        padding:20px 22px; margin:0 0 18px; box-shadow:var(--shadow); }

table { border-collapse:collapse; width:100%; font-size:13.5px; }
thead th { font-family:var(--mono); font-size:11px; font-weight:600; text-transform:uppercase;
           letter-spacing:0.05em; color:var(--muted); text-align:left; padding:0 12px 9px; border-bottom:1px solid var(--line); }
tbody td { padding:11px 12px; border-bottom:1px solid var(--line-2); vertical-align:middle;
           max-width:360px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
tbody tr:last-child td { border-bottom:0; }
tbody tr:hover td { background:var(--surface-2); }
td.num, th.num { text-align:right; font-family:var(--mono); font-variant-numeric:tabular-nums; }
.server { font-family:var(--mono); font-weight:600; color:var(--ink); text-decoration:none; }
.server:hover { color:var(--brand); }
.mini { font-family:var(--mono); font-size:11px; color:var(--muted); text-decoration:none; margin-left:8px; }
.mini:hover { color:var(--brand); }
.endpoint { font-family:var(--mono); font-size:12px; color:var(--muted); background:var(--surface-2);
            border:1px solid var(--line); border-radius:6px; padding:2px 8px; }

a { color:var(--brand); }
input,select,textarea { font:14px/1.4 var(--sans); color:var(--ink); background:var(--surface);
        border:1px solid var(--line); border-radius:9px; padding:9px 11px; width:100%; }
select { -webkit-appearance:none; appearance:none; }
textarea { min-height:130px; font-family:var(--mono); font-size:13px; resize:vertical; }
input:focus,select:focus,textarea:focus { outline:none; border-color:var(--brand); box-shadow:0 0 0 3px var(--brand-soft); }
input[type=file] { padding:7px; }
label { display:block; font-family:var(--mono); font-size:11px; text-transform:uppercase; letter-spacing:0.05em; color:var(--muted); margin:0 0 5px; }
button { font:600 13.5px var(--sans); color:var(--brand-ink); background:var(--brand); border:0;
         border-radius:9px; padding:9px 16px; cursor:pointer; transition:filter .12s ease; }
button:hover { filter:brightness(1.08); }
button:focus-visible { outline:2px solid var(--brand); outline-offset:2px; }
button.ghost { background:var(--surface); color:var(--ink); border:1px solid var(--line); }
button.ghost:hover { background:var(--surface-2); filter:none; }
button.danger { background:var(--surface); color:var(--danger); border:1px solid var(--line); }
button.danger:hover { background:var(--danger-soft); filter:none; }
button.sm { padding:5px 10px; font-size:12px; border-radius:7px; }
.row { display:flex; gap:12px; flex-wrap:wrap; align-items:flex-end; }
.row > div { flex:1; min-width:150px; }
.row > div.shrink { flex:0 0 auto; }
form.inline { display:inline; }

.pill { display:inline-block; font-family:var(--mono); font-size:11px; color:var(--muted);
        background:var(--surface-2); border:1px solid var(--line); border-radius:999px; padding:3px 10px; text-decoration:none; }
a.pill:hover { border-color:var(--brand); color:var(--brand); }
.dot { color:var(--ok); font-size:10px; }
.muted { color:var(--muted); }
.hint { color:var(--muted); font-size:12.5px; margin:12px 0 0; }
code { font-family:var(--mono); font-size:.92em; background:var(--surface-2); border:1px solid var(--line); border-radius:5px; padding:1px 6px; }
.flash { font-size:13.5px; border:1px solid var(--line); border-left:3px solid var(--ok); background:var(--surface);
         border-radius:9px; padding:11px 15px; margin:0 0 20px; box-shadow:var(--shadow); }
.flash.err { border-left-color:var(--danger); }

/* landing */
.hero { padding:10px 0 6px; }
.hero-logo { display:flex; justify-content:center; margin:8px 0 22px; }
.hero-logo .logo-card { display:inline-flex; background:#fff; border-radius:16px; padding:18px 28px;
                         box-shadow:var(--shadow); }
.hero-logo img { display:block; width:min(260px, 70vw); height:auto; }
.prompt { font-family:var(--mono); font-size:clamp(24px,3.4vw,38px); font-weight:700;
          letter-spacing:-0.02em; margin:10px 0 16px; display:flex; align-items:baseline; gap:14px;
          background:linear-gradient(100deg, var(--ink) 55%, var(--brand) 100%);
          -webkit-background-clip:text; background-clip:text; color:transparent; }
.prompt .chevron { color:var(--brand); -webkit-text-fill-color:var(--brand); }
.prompt .cursor2 { display:inline-block; width:0.42em; height:0.85em; background:var(--brand);
                    animation:blink 1.1s steps(1) infinite; vertical-align:-0.08em; margin-left:2px; }
.lead { font-size:16px; color:var(--muted); max-width:62ch; margin:0 0 24px; }
.lead b { color:var(--ink); }
.srv { display:flex; align-items:center; gap:12px; padding:15px 4px; border-bottom:1px solid var(--line-2);
       border-left:3px solid var(--row-c, var(--line)); padding-left:13px; border-radius:0 8px 8px 0;
       transition:background-color .12s ease; }
.srv:hover { background:var(--surface-2); }
.srv:last-child { border-bottom:0; }
.srv .dot2 { width:8px; height:8px; border-radius:50%; background:var(--row-c, var(--muted)); flex:0 0 auto; }
.srv .name { font-family:var(--mono); font-weight:700; min-width:120px; }
.srv .meta { font-family:var(--mono); font-size:11px; color:var(--muted); white-space:nowrap; }
.srv .url { font-family:var(--mono); font-size:12.5px; color:var(--muted); background:var(--surface-2);
            border:1px solid var(--line); border-radius:6px; padding:3px 9px; flex:1; overflow:auto; }
.srv .desc { color:var(--muted); font-size:12.5px; flex:1; }
.lock { font-size:11px; color:var(--c-3); font-family:var(--mono); border:1px solid var(--line);
        border-radius:999px; padding:2px 8px; white-space:nowrap; }
.lock.open { color:var(--ok); }
.srv-tools { border-left:3px solid var(--row-c, var(--line)); padding:0 4px 12px 13px; margin-top:-6px; }
.srv-tools summary { cursor:pointer; font-family:var(--mono); font-size:11.5px; color:var(--muted);
                      padding:4px 0; user-select:none; }
.tool-pills { display:flex; flex-wrap:wrap; gap:6px; padding:2px 0 6px; }
.tool-pill { font-family:var(--mono); font-size:10.5px; border-radius:999px; padding:2px 9px; border:1px solid var(--line); }
.tool-pill.read { color:var(--ok); background:color-mix(in srgb, var(--ok) 12%, transparent);
                   border-color:color-mix(in srgb, var(--ok) 35%, var(--line)); }
.tool-pill.write { color:var(--c-3); background:color-mix(in srgb, var(--c-3) 14%, transparent);
                    border-color:color-mix(in srgb, var(--c-3) 35%, var(--line)); }
pre { background:var(--surface-2); border:1px solid var(--line); border-radius:10px; padding:14px 16px;
      overflow:auto; font-family:var(--mono); font-size:12.5px; }

/* client-config modal */
.modal-backdrop { display:none; position:fixed; inset:0; background:rgba(10,12,20,.55);
                   backdrop-filter:blur(2px); z-index:50; align-items:center; justify-content:center; padding:20px; }
.modal-backdrop.open { display:flex; }
.modal { background:var(--surface); border:1px solid var(--line); border-radius:14px; box-shadow:var(--shadow);
         max-width:640px; width:100%; max-height:88vh; overflow:auto; padding:22px 24px; }
.modal-head { display:flex; align-items:center; justify-content:space-between; margin-bottom:14px; }
.modal-head h3 { margin:0; font-family:var(--mono); font-size:14px; text-transform:uppercase; letter-spacing:0.06em; }
.modal .close { background:transparent; border:0; color:var(--muted); font-size:22px; line-height:1; cursor:pointer; padding:2px 6px; }
.modal .close:hover { color:var(--ink); }
.modal-actions { display:flex; gap:8px; margin:8px 0 12px; }
.checklist { display:flex; flex-direction:column; gap:7px; max-height:170px; overflow:auto;
             border:1px solid var(--line); border-radius:9px; padding:11px 13px; margin:6px 0 16px; background:var(--surface-2); }
.checklist label { display:flex; align-items:center; gap:9px; font-family:var(--mono); font-size:12.5px;
                    text-transform:none; color:var(--ink); letter-spacing:0; margin:0; cursor:pointer; }
.checklist input[type=checkbox] { width:auto; margin:0; }
.tools-list { max-height:none; }
.tools-list label { align-items:flex-start; font-family:var(--sans); font-size:13px; }
.tools-list label input { margin-top:3px; }
.tools-list label code { font-family:var(--mono); color:var(--ink); }

/* logs */
.log-view { background:var(--surface-2); border:1px solid var(--line); border-radius:10px;
            padding:14px 16px; overflow:auto; max-height:60vh; font-family:var(--mono); font-size:12px;
            white-space:pre-wrap; word-break:break-all; color:var(--ink); }
.copybox { position:relative; margin-bottom:16px; }
.copybox pre { margin:0; padding-right:76px; max-height:220px; }
.copybox button { position:absolute; top:9px; right:9px; }

/* schema diagram */
.erd-legend { display:flex; flex-wrap:wrap; gap:18px; align-items:center; font-size:12.5px; color:var(--muted); margin-bottom:14px; }
.erd-legend .k-fk { color:var(--c-5); }
.erd-scroll { overflow:auto; border-radius:10px; }
svg.erd { display:block; }
svg.erd text { paint-order:stroke; }
svg.erd .tbl-link { cursor:pointer; }
svg.erd .tbl-link:hover .erd-card { stroke:var(--brand); stroke-width:1.6; }

@keyframes blink { 50% { opacity:0; } }
@media (max-width:720px) { .stats { grid-template-columns:1fr; } header { gap:12px; padding:0 14px; } main { padding:22px 14px 48px; } }
@media (prefers-reduced-motion:reduce) { .brand .cursor { animation:none; } * { transition:none !important; } }
"""

_REPO_PILL = (f'<a class="pill" href="{config.REPO_URL}" target="_blank" rel="noopener noreferrer">'
              f'&#9733; GitHub · @{config.AUTHOR}</a>')
_VERSION_PILL = f'<span class="pill">v{config.VERSION}</span>'

SQLITE_LOGO = """
<div class="hero-logo">
  <span class="logo-card"><img src="/assets/sqlite-logo.png" alt="SQLite" width="440" height="208"></span>
</div>
"""

_FAVICON = (
    "data:image/svg+xml,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E"
    "%3Cpath d='M14 22 V72 C14 79.7 30 86 50 86 C70 86 86 79.7 86 72 V22' fill='%237c3aed'/%3E"
    "%3Cpath d='M14 22 V48 C14 55.7 30 62 50 62 C70 62 86 55.7 86 48 V22' fill='%230d9488'/%3E"
    "%3Cellipse cx='50' cy='22' rx='36' ry='14' fill='%234f46e5'/%3E"
    "%3C/svg%3E"
)


def layout(title: str, body: str, prefix: str, flash: str = "", is_error: bool = False) -> str:
    flash_html = ""
    if flash:
        cls = "flash err" if is_error else "flash"
        flash_html = f'<div class="{cls}">{escape(flash)}</div>'
    return f"""<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · SQLite MCP Server</title>
<link rel="icon" type="image/svg+xml" href="{_FAVICON}">
<script>(function(){{try{{var t=localStorage.getItem('mcp-theme');if(!t)t=window.matchMedia&&matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';document.documentElement.setAttribute('data-theme',t);}}catch(e){{}}}})();</script>
<style>{_CSS}</style></head>
<body>
<header>
  <a class="brand" href="{prefix}/">mcp<span class="sep">://</span>sqlite<span class="cursor"></span></a>
  <nav>
    <a href="{prefix}/">Servers</a>
    <a href="{prefix}/import">Import</a>
    <a href="{prefix}/logs">Logs</a>
    <a href="{prefix}/password">Password</a>
    <a href="/" target="_blank">Home ↗</a>
  </nav>
  <span class="grow"></span>
  {_VERSION_PILL}
  {_REPO_PILL}
  <button id="themeBtn" class="ghost sm" onclick="mcpToggle()">Theme</button>
  <a class="online" href="/healthz" target="_blank"><span class="dot">●</span> online</a>
</header>
<main>{flash_html}{body}</main>
<script>
function mcpLabel(){{var b=document.getElementById('themeBtn');if(b)b.textContent=document.documentElement.getAttribute('data-theme')==='dark'?'\\u2600 Light':'\\u263e Dark';}}
function mcpToggle(){{var h=document.documentElement;var t=h.getAttribute('data-theme')==='dark'?'light':'dark';h.setAttribute('data-theme',t);try{{localStorage.setItem('mcp-theme',t);}}catch(e){{}}mcpLabel();}}
mcpLabel();
</script>
</body></html>"""


def public_page(title: str, body: str, admin_path: str) -> str:
    return f"""<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title>
<link rel="icon" type="image/svg+xml" href="{_FAVICON}">
<script>(function(){{try{{var t=localStorage.getItem('mcp-theme');if(!t)t=window.matchMedia&&matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';document.documentElement.setAttribute('data-theme',t);}}catch(e){{}}}})();</script>
<style>{_CSS}</style></head>
<body>
<header>
  <span class="brand">mcp<span class="sep">://</span>sqlite<span class="cursor"></span></span>
  <span class="grow"></span>
  {_VERSION_PILL}
  {_REPO_PILL}
  <button id="themeBtn" class="ghost sm" onclick="mcpToggle()">Theme</button>
  <a class="online" href="{admin_path}/">Admin →</a>
</header>
<main>{body}</main>
<script>
function mcpLabel(){{var b=document.getElementById('themeBtn');if(b)b.textContent=document.documentElement.getAttribute('data-theme')==='dark'?'\\u2600 Light':'\\u263e Dark';}}
function mcpToggle(){{var h=document.documentElement;var t=h.getAttribute('data-theme')==='dark'?'light':'dark';h.setAttribute('data-theme',t);try{{localStorage.setItem('mcp-theme',t);}}catch(e){{}}mcpLabel();}}
mcpLabel();
</script>
</body></html>"""


_MCP_MODAL_TEMPLATE = """
<div class="modal-backdrop" id="mcpModal" onclick="if(event.target===this) mcpCloseModal()">
  <div class="modal" role="dialog" aria-modal="true" aria-label="Connect a client">
    <div class="modal-head">
      <h3>Connect a client</h3>
      <button class="close" type="button" onclick="mcpCloseModal()" aria-label="Close">&times;</button>
    </div>
    <label>Client</label>
    <select id="mcpClientSelect" onchange="mcpRender()">
      <option value="claude">Claude Code — .mcp.json</option>
      <option value="vscode">Visual Studio Code — mcp.json</option>
    </select>
    <label style="margin-top:14px">MCP servers</label>
    <div class="modal-actions">
      <button class="ghost sm" type="button" onclick="mcpSelectAll(true)">Select all</button>
      <button class="ghost sm" type="button" onclick="mcpSelectAll(false)">Select none</button>
    </div>
    <div class="checklist" id="mcpChecklist"></div>
    <label>Configuration block</label>
    <div class="copybox">
      <pre id="mcpConfigOut"></pre>
      <button class="ghost sm" type="button" onclick="mcpCopy('mcpConfigOut', this)">Copy</button>
    </div>
    <label>Add via CLI</label>
    <div class="copybox">
      <pre id="mcpCliOut"></pre>
      <button class="ghost sm" type="button" onclick="mcpCopy('mcpCliOut', this)">Copy</button>
    </div>
    <p class="hint" id="mcpKeyNote" style="display:none">
      🔒 servers need an API key — replace <code>&lt;YOUR_API_KEY&gt;</code> with the real key
      (visible to the admin on that database's page).</p>
  </div>
</div>
<script>
const MCP_SERVERS = __SERVERS_JSON__;

function mcpOpenModal(preselect){
  var list = document.getElementById('mcpChecklist');
  list.innerHTML = MCP_SERVERS.map(function(s){
    var checked = (preselect === null || s.name === preselect) ? 'checked' : '';
    var lock = s.auth_required ? ' \\ud83d\\udd12' : '';
    return '<label><input type="checkbox" value="' + s.name + '" ' + checked +
           ' onchange="mcpRender()">' + s.name + lock + '</label>';
  }).join('');
  document.getElementById('mcpModal').classList.add('open');
  mcpRender();
}
function mcpCloseModal(){ document.getElementById('mcpModal').classList.remove('open'); }
function mcpSelectAll(v){
  document.querySelectorAll('#mcpChecklist input[type=checkbox]').forEach(function(cb){ cb.checked = v; });
  mcpRender();
}
function mcpSelected(){
  var checked = Array.from(document.querySelectorAll('#mcpChecklist input[type=checkbox]:checked'))
    .map(function(cb){ return cb.value; });
  return MCP_SERVERS.filter(function(s){ return checked.indexOf(s.name) !== -1; });
}
function mcpKeyFor(s){ return s.api_key || '<YOUR_API_KEY>'; }
function mcpRender(){
  var client = document.getElementById('mcpClientSelect').value;
  var sel = mcpSelected();
  var servers = {};
  sel.forEach(function(s){
    var entry = {type: 'http', url: s.url};
    if (s.auth_required) entry.headers = {Authorization: 'Bearer ' + mcpKeyFor(s)};
    servers['mcp-' + s.name] = entry;
  });
  var configObj = (client === 'vscode') ? {servers: servers} : {mcpServers: servers};
  document.getElementById('mcpConfigOut').textContent = JSON.stringify(configObj, null, 2);
  document.getElementById('mcpCliOut').textContent = sel.map(function(s){
    var cmd = 'claude mcp add --transport http mcp-' + s.name + ' ' + s.url;
    if (s.auth_required) cmd += ' --header "Authorization: Bearer ' + mcpKeyFor(s) + '"';
    return cmd;
  }).join('\\n') || '# select at least one server';
  document.getElementById('mcpKeyNote').style.display =
    sel.some(function(s){ return s.auth_required && !s.api_key; }) ? 'block' : 'none';
}
function mcpCopy(id, btn){
  var text = document.getElementById(id).textContent;
  var done = function(){
    var old = btn.textContent; btn.textContent = 'Copied!';
    setTimeout(function(){ btn.textContent = old; }, 1200);
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done).catch(function(){ mcpFallbackCopy(text); done(); });
  } else { mcpFallbackCopy(text); done(); }
}
function mcpFallbackCopy(text){
  var ta = document.createElement('textarea');
  ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.appendChild(ta); ta.focus(); ta.select();
  try { document.execCommand('copy'); } catch (e) {}
  document.body.removeChild(ta);
}
document.addEventListener('keydown', function(e){ if (e.key === 'Escape') mcpCloseModal(); });
</script>
"""


def mcp_modal(servers: list) -> str:
    servers_json = json.dumps(servers).replace("</", "<\\/")
    return _MCP_MODAL_TEMPLATE.replace("__SERVERS_JSON__", servers_json)


def esc(v) -> str:
    return escape("" if v is None else str(v))
