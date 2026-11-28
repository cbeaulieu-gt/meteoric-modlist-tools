"""Generate an HTML plugin load-order comparison between two modlists.

Composes ``loadorder_diff`` (diff -> owners) into a self-contained HTML
document with a summary, a merged view (A) and a side-by-side view (B).
"""

from html import escape
from typing import Optional

from loadorder_diff import align_side_by_side, attach_owners, diff_load_order
from modlist_utils import is_major_separator, major_display_name, name_key

STATUSES = ("inserted", "moved", "removed", "same")
STAT_LABELS = {"inserted": "Inserted", "moved": "Moved",
               "removed": "Removed", "same": "Unchanged"}

CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    background: #1a1a2e; color: #e0e0e0; font-size: 13px; line-height: 1.4;
    max-width: 1024px; margin: 0 auto 64px;
}
.header {
    position: sticky; top: 0; z-index: 50;
    background: #16213e; padding: 16px 24px; border-bottom: 2px solid #0f3460;
    box-shadow: 0 4px 12px rgba(0,0,0,0.45);
}
.header h1 { font-size: 20px; color: #e94560; margin-bottom: 8px; }
.header .lists { color: #a0a0b0; font-size: 13px; margin-bottom: 8px; }
.header .lists span { color: #e0e0e0; font-weight: 600; }
.summary { display: flex; gap: 16px; flex-wrap: wrap; margin-top: 8px; }
.summary .stat { padding: 4px 12px; border-radius: 4px; font-size: 12px; font-weight: 600; }
.stat-inserted { background: #1a3a2a; color: #4ade80; }
.stat-removed { background: #3a1a1a; color: #f87171; }
.stat-moved { background: #1a2a3a; color: #60a5fa; }
.stat-same { background: #25252f; color: #9ca3af; }

table.pl { width: 100%; border-collapse: collapse; }
table.pl td { padding: 2px 12px; vertical-align: top; border-bottom: 1px solid #252540; }
table.pl td.idx { width: 48px; color: #6b7a90; text-align: right; }
table.pl td.mod { color: #a0a0b0; }
table.pl .ver { color: #fb923c; font-size: 11px; margin-left: 6px; }
table.pl .anchor { color: #6b7a90; font-size: 11px; margin-left: 8px; }
table.pl .tag { font-size: 11px; font-weight: 600; margin-left: 8px; }
table.side td.cell { width: 50%; }
table.side td.cell:first-child { border-right: 2px solid #0f3460; }

tr.sec td, tr.sec th {
    background: #1e2a4a; padding: 8px 12px; font-weight: 800;
    font-size: 14px; color: #cbd5e1; text-align: center;
    border-bottom: 2px solid #0f3460;
}
/* Major separators (dash-wrapped names) render as a divider band, as in diff.html. */
tr.sec.major td {
    background: #141d3a; color: #8aa0c8; font-weight: 800; letter-spacing: 2px;
    font-size: 11px; text-transform: uppercase;
    border-top: 1px solid #24345a; border-bottom: 1px solid #24345a;
}

tr.st-same td, td.st-same { color: #9ca3af; }
tr.st-inserted td, td.st-inserted { background: #0a2a1a; }
tr.st-inserted .tag, td.st-inserted .tag { color: #4ade80; }
tr.st-removed td, td.st-removed { background: #2a0a0a; }
tr.st-removed .tag, td.st-removed .tag { color: #f87171; }
tr.st-removed .name, td.st-removed .name { text-decoration: line-through; color: #f87171; }
tr.st-moved td, td.st-moved { background: #0a1a2e; }
tr.st-moved .tag, td.st-moved .tag { color: #60a5fa; font-style: italic; }
td.empty { color: #444; }
[hidden] { display: none; }
"""


def _attrs(row):
    """The data-* attribute string shared by every plugin row/cell."""
    owner = row.owner
    mod = owner.mod or ""
    name = row.name
    ext = name.rsplit(".", 1)[1].lower() if "." in name else ""
    return {
        "status": row.status,
        "section": owner.section,
        "mod": mod,
        "type": ext,
        "text": ("%s %s" % (name, mod)).lower().strip(),
    }


def _attr_html(row, active, link=None):
    vals = _attrs(row)
    if active is None:
        vals["active"] = ""
    else:
        vals["active"] = "1" if row.key in active else "0"
    if link:
        vals["link"] = link
    return " ".join('data-%s="%s"' % (k, escape(v, quote=True))
                    for k, v in vals.items())


def _tag(row):
    if row.status == "inserted":
        return "+ INSERTED"
    if row.status == "moved":
        return "↕ MOVED #%d → #%d" % (row.old_index, row.new_index)
    if row.status == "removed":
        return "− REMOVED was #%d" % row.old_index
    return ""


def _anchor(row):
    parts = []
    if row.after:
        parts.append("after %s" % row.after)
    if row.before:
        parts.append("before %s" % row.before)
    return ", ".join(parts)


def _version_html(owner):
    ov, nv = owner.old_version, owner.new_version
    if ov and nv and ov != nv:
        return '<span class="ver">%s → %s</span>' % (
            escape(ov, quote=True), escape(nv, quote=True))
    return ""


def _change_html(row):
    """Change tag plus anchor text; empty for unchanged plugins."""
    if row.status == "same":
        return ""
    html = '<span class="tag">%s</span>' % escape(_tag(row), quote=True)
    anchor = _anchor(row)
    if anchor and row.status != "same":
        html += '<span class="anchor">%s</span>' % escape(anchor, quote=True)
    return html


def _band(section, colspan):
    major = is_major_separator(section)
    label = major_display_name(section) if major else section
    return '<tr class="sec%s"><td colspan="%d">%s</td></tr>' % (
        " major" if major else "", colspan, escape(label, quote=True))


def _link_id(row):
    return "mv-%d" % row.new_index if row.status == "moved" else None


def _render_view_a(rows, active):
    out = ['<table class="pl">']
    current = object()
    for row in rows:
        section = row.owner.section
        if name_key(section) != current:
            out.append(_band(section, 4))
            current = name_key(section)
        index = row.new_index if row.new_index is not None else row.old_index
        out.append(
            '<tr class="st-%s" %s><td class="idx">%d</td>'
            '<td class="plugin"><span class="name">%s</span>%s</td>'
            '<td class="mod">%s%s</td></tr>' % (
                row.status, _attr_html(row, active, _link_id(row)), index,
                escape(row.name, quote=True), _change_html(row),
                escape(row.owner.mod or "", quote=True),
                _version_html(row.owner)))
    out.append("</table>")
    return "\n".join(out)


def _cell(row, side, old_active, new_active):
    if row is None:
        return '<td class="cell empty"></td>'
    index = row.old_index if side == "left" else row.new_index
    active = old_active if side == "left" else new_active
    return (
        '<td class="cell st-%s" %s><span class="idx">%d</span> '
        '<span class="name">%s</span>%s <span class="mod">%s</span></td>' % (
            row.status, _attr_html(row, active, _link_id(row)), index,
            escape(row.name, quote=True), _change_html(row),
            escape(row.owner.mod or "", quote=True)))


def _render_view_b(rows, old_active, new_active):
    out = ['<table class="pl side">']
    for left, right in align_side_by_side(rows):
        out.append("<tr class=\"pair\">%s%s</tr>" % (
            _cell(left, "left", old_active, new_active),
            _cell(right, "right", old_active, new_active)))
    out.append("</table>")
    return "\n".join(out)


def generate(old_data: list, new_data: list, old_name: str, new_name: str,
             old_order: list, new_order: list,
             old_active: Optional[set] = None, new_active: Optional[set] = None,
             min_confidence: float = 0.80, progress=None, context: int = 2) -> str:
    """Render the load-order comparison as a full HTML document.

    ``old_active`` / ``new_active`` are sets of ``name_key`` plugin names (see
    ``parse_active``); ``None`` means activation is unknown. ``context`` is
    reserved for the context-collapsing UI added on top of this structure.
    """
    rows = diff_load_order(old_order, new_order)
    attach_owners(rows, old_data, new_data, min_confidence, progress)
    counts = {s: sum(1 for r in rows if r.status == s) for s in STATUSES}

    stats = "".join(
        '<div class="stat stat-%s">%s: <span data-count="%s">%d</span></div>' % (
            s, STAT_LABELS[s], s, counts[s])
        for s in STATUSES)
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">\n'
        "<title>Plugin load order: %(old)s vs %(new)s</title>\n"
        "<style>%(css)s</style></head>\n<body data-context=\"%(ctx)d\">\n"
        '<div class="header"><h1>Plugin load order</h1>\n'
        '<div class="lists"><span>%(old)s</span> → <span>%(new)s</span></div>\n'
        '<div class="summary">%(stats)s</div></div>\n'
        '<div id="view-a">\n%(a)s\n</div>\n'
        '<div id="view-b" hidden>\n%(b)s\n</div>\n'
        "</body></html>\n" % {
            "old": escape(old_name, quote=True),
            "new": escape(new_name, quote=True),
            "css": CSS, "ctx": context, "stats": stats,
            "a": _render_view_a(rows, new_active),
            "b": _render_view_b(rows, old_active, new_active),
        })
