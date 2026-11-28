"""Plugin load-order comparison helpers (sidecar parsing)."""

from bisect import bisect_left
from dataclasses import dataclass
from itertools import zip_longest
from typing import Optional

from modlist_utils import name_key


def parse_loadorder(text):
    """Plugin filenames in file order from a loadorder.txt.

    Blank lines and ``#`` comments are skipped, whitespace is trimmed, and
    later case-insensitive duplicates are dropped (first spelling and
    position win).
    """
    seen = set()
    result = []
    for line in text.splitlines():
        name = line.strip()
        if not name or name.startswith("#"):
            continue
        key = name_key(name)
        if key in seen:
            continue
        seen.add(key)
        result.append(name)
    return result


def parse_active(text):
    """name_key of every plugins.txt line marked active with a leading ``*``."""
    active = set()
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("*") and len(line) > 1:
            active.add(name_key(line[1:]))
    return active


@dataclass
class PluginRow:
    """One plugin in a load-order diff.

    ``status`` is ``same`` | ``inserted`` | ``moved`` | ``removed``. Indices
    are 1-based. ``after`` / ``before`` name the nearest preceding/following
    ``same`` plugin in the row's own order (old order for removed rows).
    ``owner`` is attached later (Task 3).
    """

    key: str
    name: str
    status: str
    old_index: Optional[int]
    new_index: Optional[int]
    after: Optional[str]
    before: Optional[str]
    owner: Optional["Owner"] = None  # noqa: F821 - defined in a later task


def _longest_increasing(seq):
    """Indices into ``seq`` of one longest strictly increasing subsequence."""
    tails = []  # tails[k] = index in seq of the smallest tail of length k+1
    tail_vals = []  # seq[tails[k]], kept sorted for bisect
    prev = [None] * len(seq)
    for i, v in enumerate(seq):
        lo = bisect_left(tail_vals, v)
        prev[i] = tails[lo - 1] if lo else None
        if lo == len(tails):
            tails.append(i)
            tail_vals.append(v)
        else:
            tails[lo] = i
            tail_vals[lo] = v
    out = []
    i = tails[-1] if tails else None
    while i is not None:
        out.append(i)
        i = prev[i]
    out.reverse()
    return out


def _dedupe(names):
    seen = set()
    out = []
    for n in names:
        k = name_key(n)
        if k not in seen:
            seen.add(k)
            out.append(n)
    return out


def _fill_anchors(rows):
    """Set ``after``/``before`` from the nearest ``same`` rows in ``rows``."""
    last = None
    for r in rows:
        r.after = last
        if r.status == "same":
            last = r.name
    nxt = None
    for r in reversed(rows):
        r.before = nxt
        if r.status == "same":
            nxt = r.name


def diff_load_order(old, new):
    """Diff two plugin load orders into merged rows in new order.

    Stable plugins are a longest increasing subsequence of old-ranks taken in
    new order; other common plugins are ``moved``. Removed plugins sit right
    after the new-order row of their nearest preceding old-order survivor
    (a plugin in both lists), or at the top when there is none.
    """
    old = _dedupe(old)
    new = _dedupe(new)
    old_rank = {name_key(n): i for i, n in enumerate(old)}
    new_keys = {name_key(n) for n in new}

    common = [i for i, n in enumerate(new) if name_key(n) in old_rank]
    ranks = [old_rank[name_key(new[i])] for i in common]
    stable = {common[j] for j in _longest_increasing(ranks)}

    new_rows = []
    for i, n in enumerate(new):
        k = name_key(n)
        if k not in old_rank:
            status, oi = "inserted", None
        else:
            status, oi = ("same" if i in stable else "moved"), old_rank[k] + 1
        new_rows.append(PluginRow(k, n, status, oi, i + 1, None, None))
    _fill_anchors(new_rows)

    removed_rows = []  # old order
    ghosts = {}  # survivor key -> removed rows following it
    top = []
    last_survivor = None
    for i, n in enumerate(old):
        k = name_key(n)
        if k in new_keys:
            last_survivor = k
            continue
        row = PluginRow(k, n, "removed", i + 1, None, None, None)
        removed_rows.append(row)
        (ghosts.setdefault(last_survivor, []) if last_survivor else top).append(row)

    # Anchors for removed rows: nearest `same` plugins in old order.
    same_keys = {r.key for r in new_rows if r.status == "same"}
    display = {r.key: r.name for r in new_rows}
    last = None
    old_order = []
    for n in old:
        k = name_key(n)
        if k in same_keys:
            last = display[k]
            old_order.append(None)
        else:
            old_order.append(last)
    nxt = None
    after_for = {}
    for i in range(len(old) - 1, -1, -1):
        k = name_key(old[i])
        if k in same_keys:
            nxt = display[k]
        else:
            after_for[k] = (old_order[i], nxt)
    for r in removed_rows:
        r.after, r.before = after_for[r.key]

    merged = list(top)
    for r in new_rows:
        merged.append(r)
        merged.extend(ghosts.get(r.key, ()))
    return merged


def align_side_by_side(rows):
    """Pair rows into ``(left, right)`` tuples for a two-column view.

    ``same`` plugins share one pair; between consecutive ``same`` plugins the
    old-only entries (removed, moved at old position) fill ``left`` and the
    new-only entries (inserted, moved at new position) fill ``right``.
    """
    left_seq = sorted((r for r in rows if r.old_index is not None),
                      key=lambda r: r.old_index)
    right_seq = sorted((r for r in rows if r.new_index is not None),
                       key=lambda r: r.new_index)

    def segments(seq):
        segs, cur = [], []
        for r in seq:
            if r.status == "same":
                segs.append((cur, r))
                cur = []
            else:
                cur.append(r)
        segs.append((cur, None))
        return segs

    pairs = []
    for (lseg, anchor), (rseg, _) in zip(segments(left_seq), segments(right_seq)):
        pairs.extend(zip_longest(lseg, rseg))
        if anchor is not None:
            pairs.append((anchor, anchor))
    return pairs
