"""Report pipeline for the Generate Reports dialog. No Qt, no mobase.

Resolves nothing itself: callers hand in two ListSide objects (already loaded)
plus options; this module runs the vendored generators and writes files using
the same naming convention as the CLI tools.
"""
import json
import os
from dataclasses import dataclass, field
from typing import Optional

from ._vendor import (
    coverage_ignore,
    generate_changelog,
    generate_coverage,
    generate_diff,
    generate_loadorder,
    loadorder_diff,
    modlist_utils,
)

REPORT_TYPES = ("coverage", "diff", "changelog", "rebase", "loadorder")
_EXTENSIONS = {
    "coverage": "html", "diff": "html", "changelog": "md", "rebase": "html",
    "loadorder": "html",
}


class Cancelled(Exception):
    """Raised by a progress callback to abort generation at a checkpoint."""


@dataclass
class ListSide:
    """One side of a comparison: a display name plus loaded modlist data."""
    name: str
    data: list
    from_profile: bool = False  # built from an MO2 profile (exported on demand)
    loadorder: Optional[str] = None    # raw loadorder.txt text, if available
    plugins_txt: Optional[str] = None  # raw plugins.txt text, if available
    loadorder_error: Optional[str] = None  # why a sidecar could not be read


@dataclass
class RunResult:
    written: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    cancelled: bool = False


def load_side_from_file(path):
    """Load an exported modlist JSON into a ListSide (name = filename stem)."""
    data = modlist_utils.load_modlist(path)
    if not isinstance(data, list):
        raise ValueError("not a modlist export (expected a JSON array)")
    name = os.path.splitext(os.path.basename(path))[0]
    side = ListSide(name=name, data=data, from_profile=False)
    # An unreadable sidecar must not reject the JSON side: only the Load order
    # report needs it, so remember the error for that report to raise.
    try:
        side.loadorder = modlist_utils.load_sidecar(path, "loadorder")
        side.plugins_txt = modlist_utils.load_sidecar(path, "plugins")
    except OSError as e:
        side.loadorder = side.plugins_txt = None
        side.loadorder_error = str(e)
    return side


def filter_enabled(data):
    """Return a copy of an export without mods explicitly marked disabled.

    All MO2 profiles share one mods/ folder, so every profile's export lists
    every installed mod, disabled where that profile does not use it. Items
    with ``active`` exactly False are dropped; separators and items with no
    ``active`` key (missing means enabled) are kept. Kept items are copied and
    their ``order`` renumbered 0..n-1; the input is not mutated.
    """
    kept = [
        dict(item) for item in data
        if item.get("type") == "separator" or item.get("active") is not False
    ]
    for index, item in enumerate(kept):
        item["order"] = index
    return kept


def run_reports(list1, list2, report_types, dest_dir, save_exports=True,
                min_confidence=0.80, progress=None, base=None, categories=None):
    """Generate the selected reports from two sides into dest_dir.

    Naming matches the CLI: <dest>/<list2.name>/<list1.name>.<type>.<ext>.
    The rebase report (coverage in base-update mode) uses list1 as source,
    list2 as target and base as the previous base list; it is named
    <list1.name> (from <base.name>).rebase.html and reports no sub-progress.
    A progress checkpoint follows every report's generation (before it is
    written), so Cancel is honoured for every report type.
    Coverage and rebase read <dest>/<list2.name>/.coverage-ignore.txt like a static run.
    Per-report failures land in RunResult.errors; the rest still run.

    progress, when given, is called as progress(fraction, message): fraction
    spans 0.0-1.0 across all selected reports (equal slice per report, since
    each reruns the same matching), message reads "Generating <type>… (i of n)".
    A callback that raises Cancelled aborts the run: the in-progress report
    writes nothing, earlier reports stay, save_exports is skipped, and the
    returned RunResult has cancelled=True.

    The loadorder report needs loadorder text on both sides; with save_exports,
    profile sides also get their loadorder/plugins sidecars written next to the
    JSON export.

    categories: optional {id: name} map (MO2 categories.dat) for the diff's
    category filter.
    """
    result = RunResult()
    # resolve_output_path derives names from paths; hand it synthetic filenames
    # so plugin and CLI naming can never drift.
    first = list1.name + ".json"
    second = list2.name + ".json"
    dest = dest_dir if dest_dir.endswith(("/", "\\")) else dest_dir + os.sep
    count = len(report_types)

    for i, rtype in enumerate(report_types):
        message = f"Generating {rtype}… ({i + 1} of {count})"

        def sub_progress(done, total, _i=i, _message=message):
            if progress is not None and total:
                progress((_i + done / total) / count, _message)

        try:
            # Inside the try: this checkpoint is also a cancellation point.
            if progress is not None:
                progress(i / count, message)
            if rtype == "coverage":
                ignore = coverage_ignore.load_ignore(
                    coverage_ignore.resolve_ignore_path(dest, second)
                )
                text = generate_coverage.generate(
                    list1.data, list2.data, list1.name, list2.name,
                    min_confidence=min_confidence, ignore=ignore,
                    progress=sub_progress,
                )
            elif rtype == "rebase":
                if base is None:
                    raise ValueError("a previous-base list is required")
                ignore = coverage_ignore.load_ignore(
                    coverage_ignore.resolve_ignore_path(dest, second)
                )
                text = generate_coverage.generate(
                    list1.data, list2.data, list1.name, list2.name,
                    min_confidence=min_confidence, ignore=ignore,
                    base_data=base.data, base_name=base.name,
                )
            elif rtype == "diff":
                text = generate_diff.generate(
                    list1.data, list2.data, list1.name, list2.name,
                    min_confidence=min_confidence, progress=sub_progress,
                    categories=categories,
                )
            elif rtype == "changelog":
                text = generate_changelog.generate(
                    list1.data, list2.data, min_confidence=min_confidence,
                    progress=sub_progress,
                )
            elif rtype == "loadorder":
                for side in (list1, list2):
                    if side.loadorder_error:
                        raise ValueError(
                            f"{side.name}: could not read load order: "
                            f"{side.loadorder_error}")
                    if side.loadorder is None:
                        raise ValueError(f"{side.name}: no load order data")
                active = [
                    loadorder_diff.parse_active(side.plugins_txt)
                    if side.plugins_txt is not None else None
                    for side in (list1, list2)
                ]
                text = generate_loadorder.generate(
                    list1.data, list2.data, list1.name, list2.name,
                    loadorder_diff.parse_loadorder(list1.loadorder),
                    loadorder_diff.parse_loadorder(list2.loadorder),
                    active[0], active[1],
                    min_confidence=min_confidence, progress=sub_progress,
                )
            else:
                raise ValueError(f"unknown report type: {rtype}")
            # Post-generation cancel checkpoint for every report type, before
            # anything is written (base mode has no sub-progress at all).
            if progress is not None:
                progress((i + 1) / count, message)
            out_path = modlist_utils.resolve_output_path(
                dest, first, second, rtype, _EXTENSIONS[rtype],
                first_name=(f"{list1.name} (from {base.name})"
                            if rtype == "rebase" else None),
            )
            with open(out_path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            result.written.append(out_path)
        except Cancelled:
            result.cancelled = True
            break
        except Exception as e:
            result.errors.append(f"{rtype}: {e}")

    if save_exports and not result.cancelled:
        for side in (list1, list2):
            if not side.from_profile:
                continue
            try:
                # Only resolve_output_path creates dest_dir, and it may not have
                # run (no reports selected, or every one failed).
                os.makedirs(dest_dir, exist_ok=True)
                path = os.path.join(dest_dir, side.name + ".json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(side.data, f, indent=2, ensure_ascii=False)
                result.written.append(path)
            except Exception as e:
                result.errors.append(f"export {side.name}: {e}")
                continue
            for kind, text in (("loadorder", side.loadorder),
                               ("plugins", side.plugins_txt)):
                if text is None:
                    continue
                try:
                    sidecar = modlist_utils.sidecar_path(path, kind)
                    with open(sidecar, "w", encoding="utf-8", newline="") as f:
                        f.write(text)
                    result.written.append(sidecar)
                except Exception as e:
                    result.errors.append(f"export {side.name} {kind}: {e}")
    return result


def validate_run(list1, list2, report_types, base=None, save_exports=False):
    """Return an error message if the run cannot proceed, else None.

    save_exports mirrors run_reports: with it on, a profile side named like the
    previous base would be re-exported over the base snapshot.
    """
    if modlist_utils.name_key(list1.name) == modlist_utils.name_key(list2.name):
        return (
            "Both lists have the same name; their reports would overwrite "
            "each other. Rename one of them."
        )
    if "rebase" in report_types and base is None:
        return "The Rebase report needs a previous base list."
    if "rebase" in report_types and save_exports and base is not None:
        base_key = modlist_utils.name_key(base.name)
        for side in (list1, list2):
            if side.from_profile and modlist_utils.name_key(side.name) == base_key:
                return (
                    f"The previous base \"{base.name}\" has the same name as "
                    f"profile \"{side.name}\". \"Save profile exports as JSON\" "
                    "would overwrite the previous base file with the new state "
                    "and the worklist would come out empty. Untick the export "
                    "option, or rename or move the previous base file."
                )
    return None
