"""Plugin load-order comparison helpers (sidecar parsing)."""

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
