"""Explore table relationships and draw them as a self-contained SVG.

Everything runs offline inside the container: we interrogate the schema with
``PRAGMA table_info`` / ``PRAGMA foreign_key_list``, lay the tables out in
dependency layers, and emit an inline SVG. The SVG uses CSS custom properties
for its neutral colours, so it follows the page's light/dark theme, while each
table keeps a fixed accent colour from a rich categorical palette.
"""
from html import escape

from . import database

# Rich categorical palette — chosen to stay legible on light and dark surfaces.
PALETTE = [
    "#4f46e5", "#0d9488", "#d97706", "#e11d48", "#7c3aed", "#0891b2",
    "#16a34a", "#db2777", "#ea580c", "#2563eb", "#059669", "#9333ea",
]

# Geometry
COL_W, ROW_H, HEAD_H = 226, 25, 36
COL_GAP, V_GAP, PAD = 130, 34, 28


def schema_graph(path: str) -> dict:
    """Structured description of tables, columns and foreign-key relationships."""
    tables = database.list_tables(path)
    out_tables = {}
    edges = []
    with database.connect(path) as conn:
        for t in tables:
            cols = conn.execute(f'PRAGMA table_info("{t}")').fetchall()
            fks = conn.execute(f'PRAGMA foreign_key_list("{t}")').fetchall()
            fk_map = {}
            for fk in fks:
                fk_map[fk["from"]] = (fk["table"], fk["to"])
                edges.append({
                    "from_table": t, "from_column": fk["from"],
                    "to_table": fk["table"], "to_column": fk["to"],
                })
            out_tables[t] = [
                {"name": c["name"], "type": c["type"] or "", "pk": bool(c["pk"]),
                 "fk": c["name"] in fk_map}
                for c in cols
            ]
    return {"tables": out_tables, "edges": edges}


def _ranks(tables: list[str], edges: list[dict]) -> dict:
    """Layer index per table: 0 = references nothing, higher = references others."""
    refs = {t: set() for t in tables}
    for e in edges:
        if e["to_table"] in refs and e["to_table"] != e["from_table"]:
            refs[e["from_table"]].add(e["to_table"])
    rank: dict[str, int] = {}

    def resolve(t, stack):
        if t in rank:
            return rank[t]
        if t in stack:
            return 0
        stack = stack | {t}
        r = 0
        for ref in refs[t]:
            r = max(r, resolve(ref, stack) + 1)
        rank[t] = r
        return r

    for t in tables:
        resolve(t, set())
    return rank


def _layout(graph: dict):
    tables = list(graph["tables"].keys())
    rank = _ranks(tables, graph["edges"])
    columns: dict[int, list[str]] = {}
    for t in sorted(tables, key=lambda n: (rank[n], n)):
        columns.setdefault(rank[t], []).append(t)

    boxes = {}
    max_rank = max(rank.values()) if rank else 0
    col_heights = []
    for r in range(max_rank + 1):
        y = PAD
        for t in columns.get(r, []):
            h = HEAD_H + len(graph["tables"][t]) * ROW_H + 8
            boxes[t] = {
                "x": PAD + r * (COL_W + COL_GAP), "y": y, "w": COL_W, "h": h,
                "color": PALETTE[len(boxes) % len(PALETTE)],
                "cols": graph["tables"][t],
            }
            y += h + V_GAP
        col_heights.append(y)
    width = PAD + (max_rank + 1) * (COL_W + COL_GAP) - COL_GAP + PAD
    height = max(col_heights or [PAD]) + PAD
    return boxes, width, height


def _edge_path(sb, si, tb):
    """Bezier from source column row to the target table header."""
    sy = sb["y"] + HEAD_H + si * ROW_H + ROW_H / 2
    ty = tb["y"] + HEAD_H / 2
    if tb["x"] + tb["w"] / 2 <= sb["x"] + sb["w"] / 2:      # target on the left
        sx, tx, sdir = sb["x"], tb["x"] + tb["w"], -1
    else:                                                   # target on the right
        sx, tx, sdir = sb["x"] + sb["w"], tb["x"], 1
    k = max(45, abs(tx - sx) * 0.5)
    return f"M{sx:.0f},{sy:.0f} C{sx + sdir*k:.0f},{sy:.0f} {tx - sdir*k:.0f},{ty:.0f} {tx:.0f},{ty:.0f}", sx, sy


def render_svg(path: str) -> str:
    graph = schema_graph(path)
    if not graph["tables"]:
        return '<p class="muted">This database has no tables yet.</p>'
    boxes, width, height = _layout(graph)

    parts = [
        f'<svg viewBox="0 0 {width:.0f} {height:.0f}" width="100%" '
        f'style="min-width:{min(width,1400):.0f}px" xmlns="http://www.w3.org/2000/svg" class="erd">',
        '<defs>'
        '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
        'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker>'
        '<marker id="dot" viewBox="0 0 8 8" refX="4" refY="4" markerWidth="6" markerHeight="6">'
        '<circle cx="4" cy="4" r="3" fill="context-stroke"/></marker>'
        '</defs>',
    ]

    # edges first (under the cards)
    for e in graph["edges"]:
        sb, tb = boxes.get(e["from_table"]), boxes.get(e["to_table"])
        if not sb or not tb:
            continue
        si = next((i for i, c in enumerate(sb["cols"]) if c["name"] == e["from_column"]), 0)
        if e["from_table"] == e["to_table"]:            # self reference: little loop
            x = sb["x"] + sb["w"]
            y = sb["y"] + HEAD_H + si * ROW_H + ROW_H / 2
            parts.append(f'<path d="M{x:.0f},{y:.0f} C{x+60:.0f},{y-24:.0f} {x+60:.0f},{y+24:.0f} {x:.0f},{y:.0f}" '
                         f'fill="none" stroke="{sb["color"]}" stroke-width="1.6" opacity="0.75" marker-end="url(#arrow)"/>')
            continue
        d, _, _ = _edge_path(sb, si, tb)
        parts.append(f'<path d="{d}" fill="none" stroke="{sb["color"]}" stroke-width="1.6" '
                     f'opacity="0.8" marker-start="url(#dot)" marker-end="url(#arrow)"/>')

    # table cards
    for name, b in boxes.items():
        x, y, w, h, color = b["x"], b["y"], b["w"], b["h"], b["color"]
        parts.append(f'<g class="tbl">')
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h:.0f}" rx="12" '
                     f'fill="var(--surface)" stroke="var(--line)" stroke-width="1" class="erd-card"/>')
        parts.append(f'<path d="M{x},{y+12} a12,12 0 0 1 12,-12 h{w-24} a12,12 0 0 1 12,12 v{HEAD_H-12} h{-w} z" '
                     f'fill="{color}"/>')
        parts.append(f'<text x="{x+13}" y="{y+HEAD_H/2+5:.0f}" fill="#fff" font-weight="700" '
                     f'font-size="13" font-family="ui-monospace,Menlo,monospace">{escape(name)}</text>')
        parts.append(f'<text x="{x+w-11}" y="{y+HEAD_H/2+5:.0f}" fill="rgba(255,255,255,.85)" '
                     f'font-size="10.5" text-anchor="end" font-family="ui-monospace,Menlo,monospace">'
                     f'{len(b["cols"])} cols</text>')
        for i, c in enumerate(b["cols"]):
            ry = y + HEAD_H + i * ROW_H
            if i % 2:
                parts.append(f'<rect x="{x+1}" y="{ry}" width="{w-2}" height="{ROW_H}" fill="var(--surface-2)" opacity="0.6"/>')
            weight = "700" if c["pk"] else "400"
            fill = color if c["fk"] else "var(--ink)"
            badge = ""
            if c["pk"]:
                badge = f'<text x="{x+w-11}" y="{ry+ROW_H/2+4:.0f}" text-anchor="end" font-size="9.5" ' \
                        f'fill="var(--muted)" font-family="ui-monospace,Menlo,monospace">PK</text>'
            elif c["fk"]:
                badge = f'<text x="{x+w-11}" y="{ry+ROW_H/2+4:.0f}" text-anchor="end" font-size="9.5" ' \
                        f'fill="{color}" font-family="ui-monospace,Menlo,monospace">FK</text>'
            else:
                badge = f'<text x="{x+w-11}" y="{ry+ROW_H/2+4:.0f}" text-anchor="end" font-size="9.5" ' \
                        f'fill="var(--muted)" font-family="ui-monospace,Menlo,monospace">{escape((c["type"] or "").split("(")[0][:8])}</text>'
            parts.append(f'<text x="{x+13}" y="{ry+ROW_H/2+4:.0f}" font-size="12" fill="{fill}" '
                         f'font-weight="{weight}" font-family="ui-monospace,Menlo,monospace">{escape(c["name"][:20])}</text>')
            parts.append(badge)
        parts.append('</g>')

    parts.append('</svg>')
    return "".join(parts)
