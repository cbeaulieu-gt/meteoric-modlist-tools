"""Generate an HTML plugin load-order comparison between two modlists.

Composes ``loadorder_diff`` (diff -> owners) into a self-contained HTML
document with a summary, a merged view (A) and a side-by-side view (B).
"""

import argparse
import os
import sys
from html import escape
from typing import Optional

from loadorder_diff import (align_side_by_side, attach_owners, diff_load_order,
                            parse_active, parse_loadorder)
from modlist_utils import (is_major_separator, load_modlist, load_sidecar,
                           major_display_name, name_key, resolve_output_path,
                           sidecar_path)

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

.summary button.stat { border: 0; cursor: pointer; font-family: inherit; }
.summary button.stat.off { opacity: 0.35; text-decoration: line-through; }
.controls { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; margin-top: 10px; font-size: 12px; }
.controls label { color: #a0a0b0; display: flex; align-items: center; gap: 4px; }
.controls select, .controls input[type=search], .controls button {
    background: #0f1a30; color: #e0e0e0; border: 1px solid #0f3460;
    border-radius: 4px; padding: 3px 6px; font-family: inherit; font-size: 12px;
}
.controls button { cursor: pointer; }
.controls button[aria-pressed="true"] { background: #0f3460; }
.controls input:disabled { cursor: not-allowed; }
.controls .views { display: flex; gap: 0; }
td.dim { opacity: 0.25; }
tr.fold td {
    text-align: center; color: #6b7a90; font-size: 11px;
    background: #181830; border-bottom: 1px solid #252540;
}
tr.fold button {
    width: 100%; background: none; border: 0; color: inherit;
    font: inherit; cursor: pointer; padding: 0;
}
tr.fold button:hover, tr.fold button:focus-visible { color: #cbd5e1; }
"""

SCRIPT = """
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var chips = {};
  var lc = function (s) { return (s || '').toLowerCase(); };

  // A cell/row passes when its status chip is on and every filter agrees.
  function passes(c) {
    var d = c.dataset, f;
    if (!chips[d.status]) return false;
    // Section/mod compare canonical name_key values (casefolded server-side).
    f = $('f-section').value; if (f && d.sectionKey !== f) return false;
    f = $('f-mod').value; if (f && d.modKey !== f) return false;
    f = $('f-type').value; if (f && d.type !== f) return false;
    if ($('f-active').checked && d.active !== '1') return false;
    f = lc($('f-search').value.trim());
    return !f || d.text.indexOf(f) !== -1;
  }

  // Show a section band only while at least one of its plugin rows is shown.
  function syncBands(root) {
    var band = null, any = false;
    root.querySelectorAll('tr.sec, tr[data-status]').forEach(function (r) {
      if (r.classList.contains('sec')) {
        if (band) band.hidden = !any;
        band = r; any = false;
      } else {
        any = any || !r.hidden;
      }
    });
    if (band) band.hidden = !any;
  }

  function applyView(root) {
    var ctx = +$('f-context').value, run = [], i, d;
    root.querySelectorAll('tr.fold').forEach(function (r) { r.remove(); });
    // A unit is a plugin row (view A) or a pair row (view B), in view order.
    var units = [].slice.call(root.querySelectorAll('tr.pair, tr[data-status]'))
      .map(function (el) {
        var cells = el.classList.contains('pair')
          ? [].slice.call(el.querySelectorAll('td[data-status]')) : [el];
        return { el: el, cells: cells, shown: false,
          changed: cells.some(function (c) {
            return c.dataset.status !== 'same' && passes(c); }) };
      });
    // dist[k] = rows between unit k and the nearest shown changed unit.
    var dist = units.map(function () { return Infinity; });
    for (i = 0, d = Infinity; i < units.length; i++) {
      d = units[i].changed ? 0 : d + 1; dist[i] = d;
    }
    for (i = units.length - 1, d = Infinity; i >= 0; i--) {
      d = units[i].changed ? 0 : d + 1; dist[i] = Math.min(dist[i], d);
    }
    // FILTER-MODE: with a search/section/mod/type/active filter set, or with
    // no change chip on, unchanged cells show iff they pass the filters (no
    // context window around changes); otherwise they show as context.
    var plain = !!($('f-section').value || $('f-mod').value || $('f-type').value ||
        $('f-active').checked || $('f-search').value.trim() ||
        !(chips.inserted || chips.moved || chips.removed));
    units.forEach(function (u, k) {
      u.cells.forEach(function (c) {
        var vis = c.dataset.status === 'same'
          ? chips.same && (plain ? passes(c) : dist[k] <= ctx) : passes(c);
        c.classList.toggle('dim', !vis);
        u.shown = u.shown || vis;
      });
      u.el.hidden = !u.shown;
    });
    syncBands(root);

    function flush() {
      if (!run.length) return;
      var members = run, tr = document.createElement('tr'),
          td = document.createElement('td'), btn = document.createElement('button'),
          first = members[0].el,
          allSame = members.every(function (u) {
            return u.cells.every(function (c) { return c.dataset.status === 'same'; }); });
      run = [];
      td.colSpan = first.cells.length;
      btn.type = 'button';
      btn.textContent = '\\u2026 ' + members.length + ' ' +
        (allSame ? 'unchanged' : 'hidden') + ' plugin' +
        (members.length === 1 ? '' : 's') + ' \\u2026';
      function expand() {
        members.forEach(function (u) {
          u.el.hidden = false;
          u.cells.forEach(function (c) { c.classList.remove('dim'); });
        });
        tr.remove();
        syncBands(root);
      }
      btn.addEventListener('click', expand);
      td.appendChild(btn);
      tr.className = 'fold';
      tr.appendChild(td);
      first.parentNode.insertBefore(tr, first);
    }
    units.forEach(function (u) { if (u.shown) flush(); else run.push(u); });
    flush();
  }

  function applyFilters() {
    applyView($('view-a'));
    applyView($('view-b'));
  }

  function showView(v) {
    $('view-a').hidden = v !== 'a';
    $('view-b').hidden = v !== 'b';
    $('btn-view-a').setAttribute('aria-pressed', v === 'a');
    $('btn-view-b').setAttribute('aria-pressed', v === 'b');
  }

  document.querySelectorAll('[data-chip]').forEach(function (b) {
    chips[b.dataset.chip] = true;
    b.addEventListener('click', function () {
      var on = chips[b.dataset.chip] = !chips[b.dataset.chip];
      b.setAttribute('aria-pressed', on);
      b.classList.toggle('off', !on);
      applyFilters();
    });
  });
  ['f-section', 'f-mod', 'f-type', 'f-active', 'f-context'].forEach(function (id) {
    $(id).addEventListener('change', applyFilters);
  });
  $('f-search').addEventListener('input', applyFilters);
  $('btn-view-a').addEventListener('click', function () { showView('a'); });
  $('btn-view-b').addEventListener('click', function () { showView('b'); });
  applyFilters();
})();
"""

ACTIVE_UNAVAILABLE = ("Unavailable: plugins.txt (activation data) is missing "
                      "from one or both lists.")
MAX_CONTEXT = 10


def _attrs(row):
    """The data-* attribute string shared by every plugin row/cell."""
    owner = row.owner
    mod = owner.mod or ""
    name = row.name
    ext = name_key(name.rsplit(".", 1)[1]) if "." in name else ""
    return {
        "status": row.status,
        "section": owner.section,
        "section-key": name_key(owner.section),
        "mod": mod,
        "mod-key": name_key(mod),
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


def _render_view_a(rows, old_active, new_active):
    out = ['<table class="pl">']
    current = object()
    for row in rows:
        section = row.owner.section
        if name_key(section) != current:
            out.append(_band(section, 4))
            current = name_key(section)
        index = row.new_index if row.new_index is not None else row.old_index
        # A removed (ghost) row only exists in the old list, so its activation
        # state comes from there.
        active = old_active if row.status == "removed" else new_active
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
        '<span class="name">%s</span>%s <span class="mod">%s</span>%s</td>' % (
            row.status, _attr_html(row, active, _link_id(row)), index,
            escape(row.name, quote=True), _change_html(row),
            escape(row.owner.mod or "", quote=True),
            _version_html(row.owner)))


def _render_view_b(rows, old_active, new_active):
    out = ['<table class="pl side">']
    for left, right in align_side_by_side(rows):
        out.append("<tr class=\"pair\">%s%s</tr>" % (
            _cell(left, "left", old_active, new_active),
            _cell(right, "right", old_active, new_active)))
    out.append("</table>")
    return "\n".join(out)


def _option_values(values):
    """Distinct ``(name_key, first spelling)`` pairs, sorted by key."""
    first = {}
    for value in values:
        first.setdefault(name_key(value), value)
    return [(k, first[k]) for k in sorted(first)]


def _select(element_id, label, values):
    """A labelled filter ``<select>`` with a leading empty "All" option.

    Option values are the canonical ``name_key`` (what the rows' ``data-*-key``
    attributes carry); labels keep the first-seen display spelling.
    """
    options = "".join(
        '<option value="%s">%s</option>' % (escape(k, quote=True), escape(v, quote=True))
        for k, v in values)
    return '<label>%s <select id="%s"><option value="">All</option>%s</select></label>' % (
        label, element_id, options)


def generate(old_data: list, new_data: list, old_name: str, new_name: str,
             old_order: list, new_order: list,
             old_active: Optional[set] = None, new_active: Optional[set] = None,
             min_confidence: float = 0.80, progress=None, context: int = 2) -> str:
    """Render the load-order comparison as a full HTML document.

    ``old_active`` / ``new_active`` are sets of ``name_key`` plugin names (see
    ``parse_active``); ``None`` means activation is unknown, which disables
    the "Active only" filter. ``context`` (clamped to 0-10) is the initial
    number of unchanged plugins kept around each shown change.
    """
    rows = diff_load_order(old_order, new_order)
    attach_owners(rows, old_data, new_data, min_confidence, progress)
    counts = {s: sum(1 for r in rows if r.status == s) for s in STATUSES}
    context = max(0, min(MAX_CONTEXT, context))

    stats = "".join(
        '<button type="button" class="stat stat-%s" data-chip="%s" '
        'aria-pressed="true">%s: <span data-count="%s">%d</span></button>' % (
            s, s, STAT_LABELS[s], s, counts[s])
        for s in STATUSES)
    active_attrs = (
        "" if old_active is not None and new_active is not None
        else ' disabled title="%s"' % escape(ACTIVE_UNAVAILABLE, quote=True))
    controls = (
        '<div class="controls">'
        '<span class="views">'
        '<button type="button" id="btn-view-a" aria-pressed="true">Merged</button>'
        '<button type="button" id="btn-view-b" aria-pressed="false">Side by side</button>'
        "</span>"
        + _select("f-section", "Section", _option_values(
            r.owner.section for r in rows))
        + _select("f-mod", "Mod", _option_values(
            r.owner.mod for r in rows if r.owner.mod))
        + _select("f-type", "Type", _option_values(
            _attrs(r)["type"] for r in rows))
        + '<label><input type="checkbox" id="f-active"%s> Active only</label>'
        % active_attrs
        + '<label>Context <select id="f-context">%s</select></label>'
        % "".join('<option value="%d"%s>%d</option>' % (
            n, " selected" if n == context else "", n)
            for n in range(MAX_CONTEXT + 1))
        + '<input type="search" id="f-search" placeholder="Search plugin or mod">'
        "</div>")
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">\n'
        "<title>Plugin load order: %(old)s vs %(new)s</title>\n"
        "<style>%(css)s</style></head>\n<body data-context=\"%(ctx)d\">\n"
        '<div class="header"><h1>Plugin load order</h1>\n'
        '<div class="lists"><span>%(old)s</span> → <span>%(new)s</span></div>\n'
        '<div class="summary">%(stats)s</div>\n%(controls)s</div>\n'
        '<div id="view-a">\n%(a)s\n</div>\n'
        '<div id="view-b" hidden>\n%(b)s\n</div>\n'
        "<script>%(script)s</script>\n"
        "</body></html>\n" % {
            "old": escape(old_name, quote=True),
            "new": escape(new_name, quote=True),
            "css": CSS, "ctx": context, "stats": stats, "controls": controls,
            "script": SCRIPT,
            "a": _render_view_a(rows, old_active, new_active),
            "b": _render_view_b(rows, old_active, new_active),
        })


def main():
    parser = argparse.ArgumentParser(
        description="Generate an HTML plugin load-order comparison between two "
                    "JSON modlist exports. Each list needs a <list>.loadorder.txt "
                    "next to it; <list>.plugins.txt is optional (enables the "
                    "Active-only filter)."
    )
    parser.add_argument("old_list", help="Path to old/base modlist JSON file")
    parser.add_argument("new_list", help="Path to new/updated modlist JSON file")
    parser.add_argument(
        "-o", "--output",
        help="Output HTML file, or a directory to auto-name the report inside it "
             "(<dir>/<new_list>/<old_list>.loadorder.html). Default: stdout.",
    )
    parser.add_argument(
        "--min-confidence", type=float, default=0.80,
        help="Minimum confidence for fuzzy name matching (default: 0.80)",
    )
    parser.add_argument(
        "--context", type=int, default=2,
        help="Unchanged plugins kept around each change (default: 2)",
    )
    args = parser.parse_args()

    orders, actives = [], []
    for path in (args.old_list, args.new_list):
        order_text = load_sidecar(path, "loadorder")
        if order_text is None:
            print("Error: missing load-order file: %s"
                  % sidecar_path(path, "loadorder"), file=sys.stderr)
            sys.exit(1)
        orders.append(parse_loadorder(order_text))
        plugins_text = load_sidecar(path, "plugins")
        actives.append(parse_active(plugins_text)
                       if plugins_text is not None else None)

    old_data = load_modlist(args.old_list)
    new_data = load_modlist(args.new_list)
    old_name = os.path.splitext(os.path.basename(args.old_list))[0]
    new_name = os.path.splitext(os.path.basename(args.new_list))[0]

    html_output = generate(
        old_data, new_data, old_name, new_name, orders[0], orders[1],
        old_active=actives[0], new_active=actives[1],
        min_confidence=args.min_confidence, context=args.context,
    )

    out_path = resolve_output_path(
        args.output, args.old_list, args.new_list, "loadorder", "html")
    if out_path:
        with open(out_path, "w", encoding="utf-8", newline="") as f:
            f.write(html_output)
        print(f"Load-order report written to {out_path}", file=sys.stderr)
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print(html_output)


if __name__ == "__main__":
    main()
