# Plugin load-order diff — design

Status: draft, awaiting approval. Date: 2026-11-28.

## Intent

The toolkit diffs **mod** order (`generate_diff.py`) but not **plugin** load order, which is what
actually decides conflict winners in the game. When a mod is updated, added or removed, its
plugins can appear, disappear or shift position, and nothing tells the user how the order
changed. This adds a report that answers, per plugin:

- where a new plugin was **inserted**,
- where a plugin was **moved**,
- where a plugin was **removed**,

each anchored to its neighbours and tied to the mod that owns the plugin, so a load-order
change can be traced to the mod update that caused it.

Source of truth: MO2's own `loadorder.txt` from the profile. Nothing here is specific to any one
modlist; the Nordic Souls `loadorder/v<ver>/` folder is just one consumer's way of archiving
those same files.

## Goals

- A new report type, `loadorder`, comparing two lists' plugin order.
- Sidecar capture: the MO2 plugin exports each list's `loadorder.txt` (and `plugins.txt`, when
  present) next to the list's JSON, verbatim.
- Two view modes in one self-contained HTML file, switchable in the page:
  **A** merged list in the new order (removed plugins as ghost rows), **B** old | new side by side.
- Filters: change type (inserted / moved / removed / unchanged, with counts), section, mod,
  plugin type (`.esm` / `.esp` / `.esl`), active only, context rows, text search. Unchanged runs
  fold to "… N unchanged plugins …" keeping N context rows around each change.
- Fits the existing pipeline: CLI generator, `resolve_output_path` naming, `regenerate.py`,
  the plugin's Generate Reports dialog, `release_reports.py`.
- Works on any pair of lists that have sidecars, including old releases once someone drops in
  that release's `loadorder.txt`.

## Non-goals

- Sorting, LOOT integration, conflict/override analysis, master-dependency checks.
- Reading binary plugin headers. Plugin type is by file extension only.
- A plugins tab inside `diff.html` (possible later; deliberately not coupled now).
- Multi-release timelines; this compares exactly two lists, like the other reports.
- Any change to the JSON export format.

## Anti-goals (failure even if it "works")

- Flagging every plugin after an insertion as "moved" because its index shifted.
- Any Nordic-Souls-specific assumption (paths, folder names, version scheme).
- Breaking existing consumers of the JSON format or existing report output.

## Constraints

- Standard library only (repo rule). Report is a single self-contained HTML file.
- Every name equality test is case-insensitive via `modlist_utils.name_key` (CLAUDE.md § Name Case);
  a case-only change to a plugin filename is not an insert plus a remove.
- `exporter_core.py` / `report_runner.py` stay Qt-free and unit-testable outside MO2; `mobase`
  imports stay lazy. New generator exposes a pure `generate(...) -> str` like its siblings.
- Output naming stays `<output>/<second>/<first>.<type>.<ext>` (here type `loadorder`, ext `html`),
  because `regenerate.py` parses it back.
- `examples/` smoke test must stay a no-op unless `examples/reports/` is re-committed deliberately.

## Approaches considered

| | Approach | Outcome |
|---|---|---|
| 1 | Sidecar `loadorder.txt` next to the JSON | **Chosen.** Raw MO2 data, no format change, any `loadorder.txt` works. |
| 2 | Embed a `loadOrder` array in the JSON | Rejected: breaks the flat-list format every generator parses; not the raw MO2 file. |
| X | New standalone report type | **Chosen.** Matches one-generator-per-report; reuses naming, regenerate, plugin dialog, release action. |
| Y | "Plugins" tab inside `diff.html` | Rejected for now: `diff.html` is already the heaviest report; couples two features' build and test. |

Layout alternatives (shown as mockups): A merged list, B side by side, C grouped by owning mod.
User chose **A and B as switchable views**; C is not built.

## Design

### Data capture

- Exporter writes `<list>.loadorder.txt` (verbatim copy of the profile's `loadorder.txt`) and,
  when the profile has one, `<list>.plugins.txt` (verbatim `plugins.txt`), alongside
  `<list>.json` in the same folder. Works for the live profile and for non-active profiles
  (`exporter_core.profile_dir()` already resolves the folder).
- A profile with no `loadorder.txt` produces JSON only; no error.
- `plugins.txt` is optional and only feeds the "Active only" filter: `loadorder.txt` lists every
  plugin in order whether enabled or not, `plugins.txt` marks the enabled ones with `*`.
  Without it on both sides, "Active only" is disabled in the UI with a tooltip saying why.
- Parsing: skip blank lines and `#` comments; trim whitespace; one plugin filename per line;
  read as UTF-8 (with BOM tolerance) falling back to cp1252.

### Ownership (plugin → mod → section)

- Owner of a plugin = the mod whose `plugins` array contains it (case-insensitive). Plugins in no
  mod's array (e.g. `Skyrim.esm`, Creation Club) belong to a synthetic "Base game / unowned" group.
- Mods are matched across the two lists with the existing waterfall in `modlist_utils`, so a
  renamed or merged mod keeps its identity and the report can say "from mod X (v1.2 → v1.3)".
- Section = the separator section of the owning mod in the list the row comes from
  (new list for inserted/moved/unchanged, old list for removed).

### Diff algorithm

- Plugin identity: `name_key(filename)`.
- Inserted: in new only. Removed: in old only.
- Moved: in both, and not part of the longest common subsequence of the two orders. LCS
  (equivalently longest increasing subsequence of old-ranks taken in new order) gives the minimal
  set of plugins that must have jumped; everything else is a pure index shift and stays
  "unchanged".
- Anchors: each change records the nearest surviving plugin before and after it
  (new-list neighbours for inserted/moved; old-list neighbours for removed). A moved plugin also
  records old and new index.
- A plugin file rename is a removal plus an insertion in v1; both rows show the same owning mod
  so the pairing is visible.

### Report (`generate_loadorder.py`)

- `generate(first_data, second_data, first_lo, second_lo, first_name, second_name,
  first_plugins=None, second_plugins=None, min_confidence=...) -> str`; CLI mirrors the sibling
  generators' argument style and finds sidecars from the JSON paths. Exact signature is the
  builder's call.
- Summary header with counts and both list names; view toggle A/B; filter bar as above.
- View A: one table in new order; row = index, plugin, owning mod, change tag
  (`+ INSERTED`, `↕ MOVED #old → #new`, `− REMOVED was #old`), anchor text
  ("after X, before Y"). Section bands like `diff.html`'s major-separator bands.
- View B: old column and new column aligned on shared plugins, gaps where a side has no
  counterpart, a marker linking moved plugins across columns.
- Filters act on both views. Colours and layout follow `generate_diff.py`'s existing HTML
  conventions; mockups live in `.superpowers/brainstorm/` for reference.
- Missing sidecar for either list: the CLI exits non-zero with a message naming the missing file.

### Pipeline integration

- `modlist_utils.resolve_output_path` unchanged; type label `loadorder`.
- `regenerate.py`: add `loadorder` to `TYPE_SPECS`; sidecars resolved from `lists_dir`.
  A report whose sidecars are missing is skipped with a warning, like a missing source list.
- Plugin (`report_runner.py`, `dialog.py`, `package_plugin.py`): new `loadorder` report type and
  checkbox; vendor `generate_loadorder.py`. Profile sides read `loadorder.txt` straight from the
  profile folder; file sides read sidecars. "Save profile exports" also writes sidecars.
  A side with no load-order data fails only that report (existing per-report error handling).
- `release_reports.py` / `action.yml`: generate `changelog/v<ver>/loadorder.html` when both
  releases have sidecars; otherwise skip it with a log line. Add a link line to the
  `CHANGELOG.md` skeleton only when the file was generated. The hand-maintained `loadorder/`
  folder convention is untouched.

### Docs

README (report list, sidecar naming, view/filters), `FORMAT_SPECIFICATION.md` (sidecar section),
plugin README (new checkbox, sidecar export), CLAUDE.md (tool list, naming note).

### Tests

- Algorithm: insertion shifts indices without producing moves; single move detected as one move;
  removal; case-only rename; plugin owned by a merged mod; unowned plugins; empty/identical lists;
  large list performance (thousands of plugins).
- Parsing: comments, blanks, BOM, cp1252 fallback, `plugins.txt` `*` handling.
- Exporter: sidecar written for live and non-active profile; absent file tolerated.
- `regenerate` parse-back of `*.loadorder.html`; `report_runner` per-report failure.
- `examples/`: add sidecar fixtures and a committed `loadorder` report, re-committed deliberately,
  so the smoke test still diffs clean.

## Calls I made (change any of these)

1. Sidecar naming `<list>.loadorder.txt` / `<list>.plugins.txt`.
2. `plugins.txt` is optional and only drives "Active only".
3. Renamed plugin files read as remove + insert (linked by owner), not as a rename.
4. Default context rows = 2.
5. Plugin type by extension only.
6. If two mods both ship the same plugin filename, the owner is the one that wins the file
   conflict, which should be the later one in export order. Builder to verify against MO2's
   priority direction.
7. `release_reports` skips the loadorder report quietly when sidecars are absent instead of failing.

## Left to the builder

- Exact function signatures, module layout of the HTML/JS, CSS details.
- Whether the LCS is computed with patience-style LIS or DP; must be fast for ~3,000 plugins.
- Whether `loadorder.txt` ever lists plugins in a form needing normalisation beyond trim
  (verify against a real MO2 profile before locking the parser).
- Mod-level "v1.2 → v1.3" annotation wording.
