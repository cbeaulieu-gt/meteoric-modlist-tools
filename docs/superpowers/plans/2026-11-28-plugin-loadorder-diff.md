# Plugin Load-Order Diff Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `loadorder` report that shows where plugins were inserted, moved and removed between two lists, built from MO2's `loadorder.txt` captured as a sidecar next to each list's JSON.

**Architecture:** A pure module (`loadorder_diff.py`) parses sidecars, diffs two plugin orders (moved = outside the longest common subsequence) and attaches each plugin's owning mod via the existing `match_mods`. `generate_loadorder.py` renders one self-contained HTML file (views A merged / B side-by-side, client-side filters) and a CLI. The report then plugs into `regenerate.py`, the MO2 plugin (exporter, Generate Reports dialog, packaging) and `release_reports.py`.

**Tech Stack:** Python 3 standard library only, `unittest`, hand-written HTML/CSS/JS inside one string (same style as `generate_diff.py`), PyQt6 only in the plugin dialog.

**Spec:** [docs/superpowers/specs/2026-11-28-plugin-loadorder-diff-design.md](../specs/2026-11-28-plugin-loadorder-diff-design.md). Mockups: `.superpowers/brainstorm/*/content/diff-layout.html` (gitignored; local reference only).

## Global Constraints

- Standard library only; one self-contained HTML file per report (no external assets).
- Every name equality test uses `modlist_utils.name_key` (case-insensitive). A case-only plugin rename is not an insert + remove.
- Output naming is `<output>/<second>/<first>.loadorder.html` via `modlist_utils.resolve_output_path(..., "loadorder", "html")`.
- Sidecar names: `<list>.loadorder.txt` (required) and `<list>.plugins.txt` (optional), in the same folder as `<list>.json`, verbatim MO2 profile files.
- No change to the JSON export format.
- `exporter_core.py` and `report_runner.py` stay Qt-free; `mobase` imports stay lazy.
- Run unit tests from the repo root with `python -m unittest discover -s tools -t tools -p "<file>" -v` (tools) or `python -m unittest discover -s mo2-plugins/modlist_compare -t mo2-plugins -p "<file>" -v` (plugin; needs `python tools/package_plugin.py` first so `_vendor/` is populated).
- Work on branch `claude/plugin-ordering-comparison-a6c7b8` in this worktree; never commit to `main`. Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- `examples/reports/` must stay reproducible; only re-commit it deliberately (Task 11).

## Review Focus

Failure modes the spec implies; each has a test in the owning task.

1. Plugin or mod names containing `& < > " '` must be HTML-escaped everywhere, including data attributes (Task 4).
2. `loadorder.txt` with a BOM, CRLF, comment lines, blank lines, and the same plugin listed twice with different case (Task 1).
3. A plugin owned by no mod (base game / Creation Club), and one shipped by two mods (Task 3).
4. "Active only" when only one list has a `plugins.txt` (Task 5).
5. Identical lists (zero changes), a fully reversed list (everything but one plugin moved), and 5,000 plugins finishing in a few seconds (Task 2).

---

### Task 1: Sidecar helpers and parsers

**Files:**
- Modify: `tools/modlist_utils.py` (add near `resolve_output_path`)
- Create: `tools/loadorder_diff.py`
- Test: `tools/test_loadorder_diff.py` (create), `tools/test_modlist_utils.py` (extend)

**Interfaces:**
- Produces in `modlist_utils`:
  - `sidecar_path(json_path: str, kind: str) -> str`: `kind` is `"loadorder"` or `"plugins"`; replaces the `.json` extension (e.g. `lists/A 1.0.json` → `lists/A 1.0.loadorder.txt`); `ValueError` for another kind.
  - `read_text_lenient(path: str) -> str`: UTF-8 (BOM tolerated), falling back to cp1252.
  - `load_sidecar(json_path: str, kind: str) -> Optional[str]`: text, or `None` when the file does not exist.
- Produces in `loadorder_diff`:
  - `parse_loadorder(text: str) -> list[str]`: plugin filenames in file order; blank lines and `#` comments skipped; whitespace trimmed; later case-insensitive duplicates dropped (first spelling and position win).
  - `parse_active(text: str) -> set[str]`: `name_key` of every `plugins.txt` line that starts with `*`.

- [ ] **Step 1: Write failing tests**

In `tools/test_modlist_utils.py`: `test_sidecar_path_replaces_json_extension`, `test_sidecar_path_rejects_unknown_kind`, `test_load_sidecar_missing_returns_none`, `test_read_text_lenient_handles_bom_and_cp1252` (write bytes `b"\xef\xbb\xbfCaf\xe9.esp"` and a plain cp1252 file in a temp dir; assert text has no BOM and decodes `é`).

In `tools/test_loadorder_diff.py` (class `ParseTests`): `test_parse_loadorder_skips_comments_blanks_and_trims` (`"# c\r\n\r\n Skyrim.esm \r\nUpdate.esm\r\n"` → `["Skyrim.esm", "Update.esm"]`), `test_parse_loadorder_drops_case_insensitive_duplicates` (`"A.esp\nB.esp\na.ESP\n"` → `["A.esp", "B.esp"]`), `test_parse_loadorder_empty_text` (`""` → `[]`), `test_parse_active_reads_star_lines_only` (`"*A.esp\nB.esp\n# x\n*C.ESP\n"` → `{"a.esp", "c.esp"}`).

- [ ] **Step 2: Run to verify failure**

Run: `python -m unittest discover -s tools -t tools -p "test_loadorder_diff.py" -v`
Expected: ImportError/FAIL (module does not exist).

- [ ] **Step 3: Implement the helpers and parsers**

Signatures as in Interfaces. `parse_active` also ignores `#` comments.

- [ ] **Step 4: Run to verify pass**

Run: `python -m unittest discover -s tools -t tools -p "test_loadorder_diff.py" -v` and `-p "test_modlist_utils.py"`
Expected: PASS.

- [ ] **Step 5: Commit** — `git add tools/modlist_utils.py tools/loadorder_diff.py tools/test_loadorder_diff.py tools/test_modlist_utils.py`; message `feat: loadorder sidecar helpers and parsers`.

---

### Task 2: Load-order diff algorithm

**Files:**
- Modify: `tools/loadorder_diff.py`
- Test: `tools/test_loadorder_diff.py`

**Interfaces:**
- Consumes: `modlist_utils.name_key`.
- Produces:
  ```python
  @dataclass
  class PluginRow:
      key: str                    # name_key(name)
      name: str                   # new list's spelling; old list's for removed
      status: str                 # "same" | "inserted" | "moved" | "removed"
      old_index: Optional[int]    # 1-based position in the old order, None if inserted
      new_index: Optional[int]    # 1-based position in the new order, None if removed
      after: Optional[str]        # nearest preceding status=="same" plugin (new order; old order for removed), display name
      before: Optional[str]       # nearest following status=="same" plugin, same rule
      owner: Optional["Owner"] = None   # filled by Task 3
  def diff_load_order(old: list[str], new: list[str]) -> list[PluginRow]
  def align_side_by_side(rows: list[PluginRow]) -> list[tuple[Optional[PluginRow], Optional[PluginRow]]]
  ```
- `diff_load_order` returns **merged rows in new order**; each removed row sits immediately after the new-order row of its nearest preceding old-order survivor (a plugin present in both lists), or at the top when it has none.
- `align_side_by_side` returns `(left, right)` pairs: stable (`same`) plugins share one pair; between consecutive stable plugins, old-only entries (removed, and moved at their old position) fill `left` and new-only entries (inserted, and moved at their new position) fill `right`, paired row by row; a moved plugin therefore appears twice, once per side.

- [ ] **Step 1: Write failing tests** (class `DiffTests`, plain lists of names)
  - `test_identical_lists_have_no_changes`: all rows `same`.
  - `test_insertion_does_not_mark_followers_moved`: old `[A,B,C,D]`, new `[A,X,B,C,D]` → only `X` is `inserted`, `after == "A"`, `before == "B"`, `new_index == 2`; `B,C,D` are `same`.
  - `test_single_move_is_one_moved_row`: old `[A,B,C,D,E]`, new `[A,C,D,B,E]` → only `B` is `moved`, `old_index == 2`, `new_index == 4`, `after == "D"`.
  - `test_removal_ghost_row_position`: old `[A,B,C]`, new `[A,C]` → rows `[A, B(removed, old_index 2, after "A", before "C"), C]`; a removal at the very top (old `[X,A]`, new `[A]`) puts the ghost first.
  - `test_case_only_rename_is_same`: old `["Foo.esp"]`, new `["FOO.esp"]` → one `same` row named `FOO.esp`.
  - `test_fully_reversed_list`: old `[A..F]`, new reversed → exactly 5 `moved` rows and 1 `same`.
  - `test_empty_sides`: old `[]` → all `inserted`; new `[]` → all `removed`.
  - `test_large_lists_are_fast`: 5,000 plugins with 50 moves, 50 inserts, 50 removals; `time.perf_counter` under 3 s.
  - `test_align_side_by_side_places_moved_on_both_sides`: using the move case above, `B` appears once on the left (old position) and once on the right (new position), and the stable plugins' pairs hold the same row on both sides.

- [ ] **Step 2: Run to verify failure** — Expected: FAIL (`diff_load_order` undefined).

- [ ] **Step 3: Implement** `PluginRow`, `diff_load_order`, `align_side_by_side` in `tools/loadorder_diff.py`. Stable set = longest increasing subsequence of old-ranks taken in new order (patience sort, `O(n log n)`, `bisect`); the other common plugins are `moved`. Anchors are the nearest `same` neighbours in the row's own order.

- [ ] **Step 4: Run to verify pass** — `python -m unittest discover -s tools -t tools -p "test_loadorder_diff.py" -v` → PASS.

- [ ] **Step 5: Commit** — `feat: plugin load-order diff algorithm`.

---

### Task 3: Plugin ownership and sections

**Files:**
- Modify: `tools/loadorder_diff.py`
- Test: `tools/test_loadorder_diff.py`

**Interfaces:**
- Consumes: `PluginRow`; `modlist_utils.extract_mods`, `match_mods`, `get_version`, `name_key`, `plugin_set`.
- Produces:
  ```python
  UNOWNED_SECTION = "Base game / unowned"
  @dataclass
  class Owner:
      mod: Optional[str]            # display name in the row's list; None => unowned
      section: str                  # separator name (display spelling) or UNOWNED_SECTION
      old_version: Optional[str]
      new_version: Optional[str]
  def attach_owners(rows: list[PluginRow], old_data: list, new_data: list,
                    min_confidence: float = 0.80, progress=None) -> None
  ```
  Mutates `row.owner`. Owner lookup: plugin `name_key` → mod whose `plugins` contains it; for removed rows use the old list, otherwise the new list (fall back to the old list when the new list has no owner). A filename shipped by two mods is owned by the **later** one in export order (MO2 conflict winner; verify direction against `FORMAT_SPECIFICATION.md` § exporter ordering, and record the finding in the docstring). Versions come from `get_version`; `old_version`/`new_version` are set only when `match_mods` pairs the mod across lists, so a renamed mod keeps its identity. `section` is the mod's `separatorName` field.

- [ ] **Step 1: Write failing tests** (fixtures: small lists of `{"type":"mod","modName":..., "plugins":[...], "separator":..., "general":{"version":...}}` dicts, copying the shape from `examples/lists/*.json`)
  - `test_owner_from_new_list_with_version_change` (mod `Patches` v1 → v2 owns inserted `Patch B.esp`; `owner.old_version`/`new_version` set).
  - `test_removed_plugin_owner_from_old_list`.
  - `test_unowned_plugin_goes_to_base_game_section` (`Skyrim.esm` in no mod → `owner.mod is None`, `owner.section == UNOWNED_SECTION`).
  - `test_duplicate_plugin_owned_by_later_mod`.
  - `test_renamed_mod_keeps_owner_identity` (mod renamed between lists but same Nexus id / plugin set; versions still populated).
  - `test_case_insensitive_plugin_lookup` (`LostGrimoire.esp` in a mod, row key `lostgrimoire.esp`).

- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement `Owner`, `UNOWNED_SECTION`, `attach_owners`.**
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: attach owning mod and section to load-order rows`.

---

### Task 4: HTML report body (summary, view A, view B)

**Files:**
- Create: `tools/generate_loadorder.py`
- Test: `tools/test_generate_loadorder.py` (create)

**Interfaces:**
- Consumes: `loadorder_diff` (`diff_load_order`, `attach_owners`, `align_side_by_side`, `PluginRow`, `UNOWNED_SECTION`, `parse_loadorder`, `parse_active`).
- Produces:
  ```python
  def generate(old_data: list, new_data: list, old_name: str, new_name: str,
               old_order: list[str], new_order: list[str],
               old_active: Optional[set[str]] = None, new_active: Optional[set[str]] = None,
               min_confidence: float = 0.80, progress=None, context: int = 2) -> str
  ```
  Returns the full HTML document. Structure contract (Tasks 5–6 and tests rely on it):
  - Summary block with counts of inserted / moved / removed / unchanged plugins and both list names.
  - `<div id="view-a">`: `<table class="pl">` with one `<tr>` per merged row, in order, section bands (`<tr class="sec">`) when the section changes.
  - `<div id="view-b" hidden>`: the `align_side_by_side` pairs as a two-column table; moved rows carry a shared `data-link` id on both sides.
  - Every plugin `<tr>` has: `data-status`, `data-section`, `data-mod`, `data-type` (extension without dot, lowercase), `data-active` (`"1"`, `"0"` or `""` when unknown), `data-text` (lowercase plugin + mod). All attribute values and cell text go through `html.escape(..., quote=True)`.
  - Change tags exactly as in the approved mockup: `+ INSERTED`, `↕ MOVED #<old> → #<new>`, `− REMOVED was #<old>`, with the anchor text `after <X>, before <Y>` (omit a missing side).
  - Section bands reuse `is_major_separator` / `major_display_name` for dash-wrapped names.

- [ ] **Step 1: Write failing tests** (class `RenderTests`, using a tiny in-test list pair)
  - `test_summary_counts_match_diff`.
  - `test_view_a_rows_in_new_order_with_ghost_row` (assert plugin order in the HTML and the `REMOVED was #7` text).
  - `test_moved_row_shows_old_and_new_index_and_anchor`.
  - `test_view_b_contains_moved_plugin_twice_with_same_link_id`.
  - `test_names_are_html_escaped` (plugin `A&B <x>.esp`, mod `M "q" & <i>` → no raw `<x>` / unescaped quote in output, including data attributes).
  - `test_data_attributes_present` (`data-status="inserted"`, `data-type="esp"`, `data-active="1"` when `new_active` has the plugin).
  - `test_identical_lists_render_zero_changes`.

- [ ] **Step 2: Run to verify failure** — `python -m unittest discover -s tools -t tools -p "test_generate_loadorder.py" -v` → FAIL.
- [ ] **Step 3: Implement `generate`** by composing diff → owners → render. Reuse `generate_diff`'s CSS conventions (read its `render_html` for colours) but do not import from `generate_diff`; copy only the needed style rules into this module's template.
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: loadorder report HTML body`.

---

### Task 5: Filter bar and view toggle (client-side)

**Files:**
- Modify: `tools/generate_loadorder.py`
- Test: `tools/test_generate_loadorder.py`

**Interfaces:**
- Consumes: Task 4's data attributes and `#view-a` / `#view-b`.
- Produces in the HTML (no Python API change; `generate(... context=2)` sets the control's initial value):
  - View toggle buttons (`id="btn-view-a"`, `id="btn-view-b"`); only one view shown.
  - Change-type chips with counts (`data-chip="inserted|moved|removed|same"`), all on by default; unchanged rows are folded by the context rule below.
  - Selects `id="f-section"`, `id="f-mod"`, `id="f-type"` (values built server-side from the data, sorted case-insensitively, plus an "All" option), checkbox `id="f-active"`, number/select `id="f-context"` (0–10, initial `context`), text input `id="f-search"`.
  - `#f-active` is rendered `disabled` with a `title` explaining why when **either** list has no active data (`old_active is None or new_active is None`).
  - JS `applyFilters()`: a row is a *match* when its status chip is on and section/mod/type/active/search all pass. Changed rows (inserted/moved/removed) that match are shown; `same` rows are shown only when within `context` rows (in current view order) of a shown changed row; maximal runs of hidden rows collapse into one fold row reading `… N unchanged plugins …`; clicking a fold row expands it. Counts on the chips are static (unfiltered totals).

- [ ] **Step 1: Write failing tests**
  - `test_filter_controls_present` (all ids above appear once).
  - `test_active_filter_disabled_when_one_side_lacks_plugins_txt` and `test_active_filter_enabled_when_both_have_it`.
  - `test_filter_options_cover_sections_mods_types` (e.g. an `esl` plugin yields an `esl` option; `UNOWNED_SECTION` listed).
  - `test_context_default_rendered` (`context=5` → `value="5"` selected).
  - `test_script_is_self_contained` (no `src=` / `href="http` in output).

- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement** controls and the inline script.
- [ ] **Step 4: Run unit tests to verify pass, then check behaviour in a browser:** after Task 6, generate a report from `examples/` and, in the in-app browser, confirm: toggling A/B switches views; unticking "Moved" hides moved rows; typing a plugin name leaves only matching changed rows plus context; "Active only" is disabled for the example (no `plugins.txt`). Record the result in the PR description.
- [ ] **Step 5: Commit** — `feat: loadorder report filters and view toggle`.

---

### Task 6: CLI

**Files:**
- Modify: `tools/generate_loadorder.py`
- Test: `tools/test_generate_loadorder.py`

**Interfaces:**
- Consumes: `modlist_utils.load_modlist`, `load_sidecar`, `sidecar_path`, `resolve_output_path`.
- Produces: `main()` mirroring `generate_diff.main`: positionals `old_list new_list` (JSON paths), `-o/--output`, `--min-confidence` (default 0.80), `--context` (default 2). Sidecars are found next to each JSON. Missing `<list>.loadorder.txt` → message naming the missing file on stderr and exit code 1, nothing written. Missing `plugins.txt` is fine (`None`). Output via `resolve_output_path(args.output, args.old_list, args.new_list, "loadorder", "html")`, stdout when no `-o`.

- [ ] **Step 1: Write failing tests** (run `main()` with patched `sys.argv` in a temp dir): `test_cli_writes_report_to_directory_with_expected_name` (`<out>/<new>/<old>.loadorder.html` exists), `test_cli_missing_sidecar_exits_nonzero_and_names_file`, `test_cli_works_without_plugins_txt`.
- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement `main()`** (`if __name__ == "__main__": main()`); read `plugins.txt` through `parse_active` when present.
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: generate_loadorder CLI`.

---

### Task 7: `regenerate.py` support

**Files:**
- Modify: `tools/regenerate.py` (`TYPE_SPECS`, `_parse_report`)
- Test: `tools/test_regenerate.py`

**Interfaces:**
- Consumes: Task 6 CLI (`generate_loadorder.py SOURCE.json TARGET.json -o <dir>/`; no `build_cmd` change).
- Produces: `TYPE_SPECS["loadorder"] = ("generate_loadorder.py", "html")`. In `_parse_report`, a `loadorder` report whose source or target `.loadorder.txt` sidecar is missing returns `(None, "Skipping '<entry>': load order not found (<path>)")`. Other report types are unaffected.

- [ ] **Step 1: Write failing tests** following the existing `test_regenerate.py` patterns: `test_loadorder_report_is_parsed_into_job`, `test_loadorder_report_skipped_when_sidecar_missing`, `test_loadorder_wrong_extension_skipped`.
- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement.** The target-side sidecar check belongs where the target JSON is resolved for each caller (follow how the missing-target skip is done in `plan_related` and the own-folder path); `_parse_report` itself only checks the source sidecar.
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: regenerate understands loadorder reports`.

---

### Task 8: Exporter writes sidecars

**Files:**
- Modify: `mo2-plugins/modlist_compare/exporter_core.py`, `mo2-plugins/modlist_compare/plugin_tools.py`
- Test: `mo2-plugins/modlist_compare/test_exporter_core.py`

**Interfaces:**
- Consumes: `modlist_utils.sidecar_path` (import it **inside** the function from `._vendor` so module import stays light).
- Produces in `exporter_core`:
  - `export_loadorder_sidecars(profile_folder: str, json_path: str) -> list[str]`: copies `loadorder.txt` and, if present, `plugins.txt` from `profile_folder` to `sidecar_path(json_path, "loadorder"/"plugins")` verbatim (bytes copy); returns the written paths; a profile without `loadorder.txt` writes nothing and returns `[]`; never raises for missing files.
- `ExportModlistTool.display` calls it after the JSON is written, with `self._organizer.profilePath()`, and appends the sidecar names to the success message when any were written.

- [ ] **Step 1: Write failing tests**: `test_sidecars_copied_verbatim` (bytes identical, including CRLF), `test_plugins_txt_optional`, `test_missing_loadorder_writes_nothing`, `test_sidecar_names_follow_json_name` (`X/My List.json` → `X/My List.loadorder.txt`).
- [ ] **Step 2: Run to verify failure** (after `python tools/package_plugin.py`).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify pass** — `python -m unittest discover -s mo2-plugins/modlist_compare -t mo2-plugins -p "test_exporter_core.py" -v`.
- [ ] **Step 5: Commit** — `feat: exporter writes loadorder sidecars`.

---

### Task 9: Plugin report pipeline, dialog and packaging

**Files:**
- Modify: `mo2-plugins/modlist_compare/report_runner.py`, `dialog.py`, `plugin_tools.py` (version), `tools/package_plugin.py`
- Test: `mo2-plugins/modlist_compare/test_report_runner.py`, `tools/test_package_plugin.py`

**Interfaces:**
- Consumes: `generate_loadorder.generate`, `loadorder_diff.parse_loadorder/parse_active`, `exporter_core.export_loadorder_sidecars`.
- Produces:
  - `ListSide` gains `loadorder: Optional[str] = None` and `plugins_txt: Optional[str] = None` (raw text).
  - `load_side_from_file(path)` fills them from `load_sidecar(path, ...)`.
  - `REPORT_TYPES = ("coverage", "diff", "changelog", "rebase", "loadorder")`; `_EXTENSIONS["loadorder"] = "html"`.
  - `run_reports`: `rtype == "loadorder"` raises `ValueError("<side name>: no load order data")` when either side's `loadorder` is `None` (recorded per-report in `result.errors`; other reports still run), else calls `generate_loadorder.generate(list1.data, list2.data, list1.name, list2.name, parse_loadorder(list1.loadorder), parse_loadorder(list2.loadorder), old_active, new_active, min_confidence=..., progress=sub_progress)` with `old_active = parse_active(text) if text else None`.
  - Dialog `_resolve_side`: for profile sides fill `loadorder` / `plugins_txt` by reading `loadorder.txt` / `plugins.txt` from `exporter_core.profile_dir(organizer, name)` (missing → `None`); add a `Load order` checkbox with tooltip "Plugin inserted/moved/removed changes between the two lists (needs loadorder.txt for both)."
  - With "Save profile exports as JSON" on, the saved export also writes the sidecars via `export_loadorder_sidecars` (profile sides only; add the written paths to `result.written`).
  - `VENDORED_MODULES` gains `"loadorder_diff.py"` and `"generate_loadorder.py"`; bump the plugin's minor version in the `VersionInfo(...)` call in `plugin_tools.py`.

- [ ] **Step 1: Write failing tests**: `test_loadorder_report_written_with_expected_name` (uses `examples` sidecars from Task 11; until then build sides inline with `loadorder="A.esp\nB.esp\n"`), `test_loadorder_without_data_reports_error_and_others_still_run`, `test_load_side_from_file_reads_sidecars`, `test_save_exports_writes_sidecars_for_profile_sides` (use a temp profile folder via the helper from Task 8), plus in `test_package_plugin.py` `test_vendors_loadorder_modules`.
- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement.** The dialog change is UI wiring only; verify it by reading it against the existing `rebase` checkbox pattern and by the packaged-plugin import check in Step 4 (no MO2 available here).
- [ ] **Step 4: Run to verify pass** — `python tools/package_plugin.py`, then both plugin test discovery commands and `python -m unittest discover -s tools -t tools -p "test_package_plugin.py" -v`.
- [ ] **Step 5: Commit** — `feat: loadorder report in plugin dialog and packaging`.

---

### Task 10: Release action

**Files:**
- Modify: `tools/release_reports.py`; README section for the action if it lists the written files
- Test: `tools/test_release_reports.py`

**Interfaces:**
- Consumes: `generate_loadorder.generate`, `load_sidecar`, `parse_loadorder`, `parse_active`.
- Produces:
  - `generate_reports(...)` additionally writes and returns `"loadorder.html"` **only when both lists have a `.loadorder.txt` sidecar**; otherwise prints `Skipping loadorder.html: no load order for <name>` and omits it. The existing three reports are unchanged.
  - `render_entry(version, counts, pages_url, has_loadorder, has_loadorder_report=False)`: when true, adds `- [Load order diff]({base}{folder}/loadorder.html) — plugin load-order changes` after the coverage line, before the hand-maintained `Load order` folder line.
  - `main` passes `has_loadorder_report=("loadorder.html" in texts)`.

- [ ] **Step 1: Write failing tests**: `test_loadorder_report_written_when_both_sidecars_exist`, `test_loadorder_skipped_when_a_sidecar_is_missing_others_unchanged`, `test_render_entry_links_loadorder_report_only_when_generated`, and the existing `render_entry` tests still pass with the new default.
- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement.** Check `action.yml` for any explicit file list it stages or uploads and add `loadorder.html` there if so (read `action.yml` first).
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: release action writes loadorder.html when sidecars exist`.

---

### Task 11: Examples, smoke test, docs

**Files:**
- Create: `examples/lists/Example List 1.0.loadorder.txt`, `examples/lists/Example List 1.1.loadorder.txt`, `examples/reports/Example List 1.1/Example List 1.0.loadorder.html` (generated)
- Modify: `tools/test_examples.py`, `README.md`, `mo2-plugins/modlist_compare/FORMAT_SPECIFICATION.md`, `mo2-plugins/modlist_compare/README.md`, `CLAUDE.md`

- [ ] **Step 1: Write the fixtures.** Read `examples/lists/*.json`; build the two `loadorder.txt` files from those mods' real `plugins` arrays (base masters first), so the pair contains at least one inserted plugin (from a mod that gained a plugin or is new), one moved plugin, and one removed plugin (from a removed mod), and so every plugin is owned by an example mod except `Skyrim.esm` and `Update.esm`.
- [ ] **Step 2: Write failing tests in `tools/test_examples.py`:** `test_loadorder_example_has_insert_move_and_remove` (parse the sidecars, run `diff_load_order`, assert one of each status and the expected plugin names), `test_loadorder_example_owners_resolve` (no row other than the two masters is unowned).
- [ ] **Step 3: Run to verify failure/pass sequence** — fails until fixtures exist, then passes.
- [ ] **Step 4: Generate the committed report and keep the smoke test a no-op:**
  `python tools/generate_loadorder.py "examples/lists/Example List 1.0.json" "examples/lists/Example List 1.1.json" -o examples/reports/`
  then `python tools/regenerate.py "Example List 1.1" --lists examples/lists --output examples/reports` and `git diff --exit-code examples/reports` → exit 0 (the new report is re-committed deliberately in this task; every other file unchanged).
- [ ] **Step 5: Update docs:** README (new report type, sidecar naming and how to get `loadorder.txt`, views, filters, "moved" definition, `regenerate`/release-action behaviour, missing-sidecar behaviour); `FORMAT_SPECIFICATION.md` (new "Load order sidecars" section); plugin README (Load order checkbox, sidecar export); `CLAUDE.md` (tool list entry, naming note, test command gains `test_loadorder_diff test_generate_loadorder`).
- [ ] **Step 6: Full verification** — run the whole `tools` suite from CLAUDE.md § Testing (with the two new modules added) and the plugin suite after `python tools/package_plugin.py`; all PASS.
- [ ] **Step 7: Commit** — `docs: loadorder report examples and documentation`.

---

## Self-review

- **Spec coverage:** sidecar capture (T8, T9), diff rule and anchors (T2), ownership/sections/versions (T3), views A/B + filters + context + fold (T4–T5), CLI/naming/missing sidecar (T6), regenerate (T7), plugin dialog/packaging (T9), release action (T10), docs/tests/examples (T11), non-active profile capture (T9 dialog reads the profile folder directly).
- **Types:** `PluginRow` / `Owner` / `UNOWNED_SECTION` defined in T2/T3 and used unchanged in T4–T6, T9; `generate(...)` signature in T4 is the one T6, T9, T10 call; `sidecar_path` / `load_sidecar` from T1 are the ones T6–T10 consume.
- **Open verification items for the executor** (from the spec's "left to the builder"): confirm the real `loadorder.txt` / `plugins.txt` line format against an actual MO2 profile before locking `parse_loadorder` / `parse_active` (Task 1 tests encode the documented format; adjust both if a real file differs), and confirm the file-conflict winner direction for Task 3.
