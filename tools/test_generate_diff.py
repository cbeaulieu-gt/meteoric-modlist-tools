"""Tests for generate_diff HTML rendering: sticky header, filter, data-names."""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import generate_diff
from generate_diff import (
    ChangeType,
    DiffRow,
    SectionMatch,
    align_sections,
    classify_mod_changes,
    get_mods_by_section,
    match_sections,
    render_html,
)
from modlist_utils import load_modlist


def _summary(**over):
    s = {
        "added": 0, "removed": 0, "moved": 0, "updated": 0,
        "sections_added": 0, "sections_removed": 0, "sections_renamed": 0,
    }
    s.update(over)
    return s


class RenderTest(unittest.TestCase):
    def setUp(self):
        # One unchanged mod, plus a "renamed" mod whose left/right names differ,
        # so we can assert both names land in a single data-names attribute.
        self.rows = [
            DiffRow(
                left_mod={"modName": "Skyland AIO"},
                right_mod={"modName": "Skyland AIO"},
                change=ChangeType.UNCHANGED,
            ),
            DiffRow(
                left_mod={"modName": "Old Faces 3D"},
                right_mod={"modName": "New Faces Thing"},
                change=ChangeType.UNCHANGED,
            ),
        ]
        self.html = render_html(self.rows, "Old List", "New List", _summary())

    def test_doctype(self):
        self.assertTrue(self.html.startswith("<!DOCTYPE html>"))

    def test_header_is_sticky(self):
        match = re.search(r"\.header \{[^}]*\}", self.html)
        self.assertIsNotNone(match, "no .header CSS rule found")
        rule = match.group()
        self.assertIn("position: sticky", rule)
        self.assertIn("top: 0", rule)

    def test_filter_input_present(self):
        self.assertIn('id="filter-input"', self.html)
        self.assertIn('class="filter-input"', self.html)
        self.assertIn('type="search"', self.html)

    def test_filter_css_and_js(self):
        self.assertIn("tr.filter-hidden", self.html)
        self.assertIn("function filterMods", self.html)
        self.assertIn("'Escape'", self.html)

    def test_filter_clear_button(self):
        # The ✕ clear button sits inside the input's wrapper.
        self.assertIn('class="filter-wrap"', self.html)
        self.assertIn('id="filter-clear"', self.html)
        self.assertIn('aria-label="Clear filter"', self.html)
        # CSS: button styled + redundant native search clear suppressed.
        self.assertIn(".filter-clear", self.html)
        self.assertIn("-webkit-search-cancel-button", self.html)
        # JS: button is wired and the input is refocused after clearing.
        self.assertIn("filter-clear", self.html)
        self.assertIn("i.focus()", self.html)

    def test_rows_carry_data_names(self):
        self.assertIn('data-names="skyland aio"', self.html)

    def test_renamed_row_has_both_names_one_attr(self):
        # Either-name matching: both names in ONE attribute, newline-joined.
        self.assertIn('data-names="old faces 3d\nnew faces thing"', self.html)

    def test_section_filter_css_present(self):
        self.assertIn("tr.section-header.filter-empty", self.html)

    def test_section_visibility_js_present(self):
        self.assertIn("function applySectionVisibility", self.html)
        self.assertIn("function rowCounts", self.html)
        self.assertIn("function refilter", self.html)
        self.assertIn("applySectionVisibility(active)", self.html)

    def test_rowcounts_accounts_for_hide_unchanged(self):
        # An unchanged row suppressed by Hide unchanged must not keep its section
        # header alive while a filter is active.
        self.assertIn("hide-unchanged", self.html)
        self.assertIn("mod-unchanged", self.html)

    def test_toggle_unchanged_refilters(self):
        self.assertIn("refilter();", self.html)


class FilterControlsTest(unittest.TestCase):
    """Change-type chips and exclusion filters (mods / groups / categories)."""

    def setUp(self):
        sec = DiffRow(is_section=True, section_match=SectionMatch(
            "Custom Animations", "Custom Animations", ChangeType.UNCHANGED))
        both = DiffRow(
            left_mod={"modName": "Walk", "general": {"category": '"1,2,"'}},
            right_mod={"modName": "Walk", "general": {"category": '"1,2,"'}},
            change=ChangeType.MOVED | ChangeType.UPDATED,
            old_version="1", new_version="2")
        gone = DiffRow(left_mod={"modName": "Gone", "general": {"category": ""}},
                       change=ChangeType.REMOVED)
        same = DiffRow(left_mod={"modName": "Same"}, right_mod={"modName": "Same"})
        self.html = render_html([sec, both, gone, same], "Old", "New", _summary())

    def test_type_chips(self):
        for t in ("added", "removed", "moved", "updated"):
            self.assertRegex(self.html, rf'type-chip[^>]*data-type="{t}"')

    def test_row_types(self):
        self.assertIn('data-types="moved updated"', self.html)
        self.assertIn('data-types="removed"', self.html)
        self.assertNotRegex(self.html, r'class="mod-unchanged"[^>]*data-types')

    def test_row_group_and_category(self):
        self.assertIn('data-sec="custom animations"', self.html)
        self.assertIn('data-cat="1 2"', self.html)
        self.assertIn('data-cat="none"', self.html)

    def test_exclusion_controls(self):
        self.assertIn('id="ex-mods"', self.html)
        self.assertIn('id="ex-groups"', self.html)
        self.assertIn('<input type="checkbox" value="custom animations" checked>', self.html)
        self.assertIn('<input type="checkbox" value="2" checked>', self.html)
        self.assertIn('<input type="checkbox" value="none" checked>', self.html)

    def test_category_names(self):
        sec = DiffRow(is_section=True, section_match=SectionMatch("S", "S", ChangeType.UNCHANGED))
        row = DiffRow(left_mod={"modName": "Walk", "general": {"category": '"5,"'}},
                      right_mod={"modName": "Walk", "general": {"category": '"5,"'}})
        names = {"5": "Animations"}
        html_ = render_html([sec, row], "Old", "New", _summary(), names)
        self.assertIn('<input type="checkbox" value="5" checked> Animations</label>', html_)
        self.assertIn('id="ex-cats"', html_)
        self.assertIn('data-catn="animations"', html_)
        plain = render_html([sec, row], "Old", "New", _summary())
        self.assertNotIn('id="ex-cats"', plain)
        self.assertNotIn("data-catn", plain)
        self.assertIn('<input type="checkbox" value="5" checked> 5</label>', plain)

    def test_no_dropdown_without_data(self):
        self.assertNotIn('class="ex-list"', render_html([], "Old", "New", _summary()))

    def test_dropdowns_have_bulk_buttons_and_are_exclusive(self):
        n = self.html.count('<details class="ex ')
        self.assertGreater(n, 0)
        self.assertEqual(self.html.count('data-all="1">Check all</button>'), n)
        self.assertEqual(self.html.count('data-all="0">Uncheck all</button>'), n)
        self.assertIn("closeDds", self.html)
        self.assertIn("input:not(:checked)", self.html)

    def test_filter_js(self):
        self.assertIn("dataset.types", self.html)
        self.assertIn("csv('ex-mods')", self.html)

    def test_decorated_and_plain_group_stay_distinct(self):
        rows = []
        for name in ("---------- CORE ----------", "CORE"):
            rows.append(DiffRow(is_section=True, section_match=SectionMatch(
                name, name, ChangeType.UNCHANGED)))
            rows.append(DiffRow(left_mod={"modName": name}, right_mod={"modName": name}))
        html_ = render_html(rows, "Old", "New", _summary())
        values = re.findall(r'<input type="checkbox" value="([^"]*)" checked> ', html_)
        self.assertEqual(values[:2], ["---------- core ----------", "core"])
        self.assertIn('data-sec="---------- core ----------"', html_)
        self.assertIn('data-sec="core"', html_)

    def test_group_text_matches_display_label_not_identity_key(self):
        sec = DiffRow(is_section=True, section_match=SectionMatch(
            "Straße", "Straße", ChangeType.UNCHANGED))
        row = DiffRow(left_mod={"modName": "A"}, right_mod={"modName": "A"})
        html_ = render_html([sec, row], "Old", "New", _summary())
        self.assertIn('data-sec="strasse"', html_)  # identity key is casefolded
        self.assertIn('data-secl="straße"', html_)  # text match uses .lower()
        self.assertIn("hits(row.dataset.secl||'',xg)", html_)

    def test_hide_unchanged_counts_as_active_filter(self):
        self.assertRegex(
            self.html,
            r"var active=[^;]*document\.body\.classList\.contains\('hide-unchanged'\)")

    def test_moved_and_updated_mod_keeps_updated_on_both_rows(self):
        old_mod = {"modName": "Walk", "separatorName": "Old Sec",
                   "general": {"version": "1.0"}}
        new_mod = {"modName": "Walk", "separatorName": "New Sec",
                   "general": {"version": "2.0"}}
        (_o, _n, change, ov, nv), = classify_mod_changes(
            [(old_mod, new_mod)], {"old sec": "other"})
        self.assertEqual(change, ChangeType.MOVED | ChangeType.UPDATED)
        lookup = {id(old_mod): (new_mod, change, ov, nv),
                  ("rev", id(new_mod)): (old_mod, change, ov, nv)}
        out_rows = generate_diff.align_mods_in_section([old_mod], [], lookup)
        in_rows = generate_diff.align_mods_in_section([], [new_mod], lookup)
        html_ = render_html(out_rows + in_rows, "Old", "New", _summary())
        self.assertEqual(html_.count('data-types="moved updated"'), 2)
        # Outgoing row still renders as a plain move.
        self.assertIn('class="mod-moved" data-names', html_)


class NexusLinkTest(unittest.TestCase):
    """Changed mods link to their Nexus page; unchanged mods stay plain."""

    def _render(self, rows):
        return render_html(rows, "Old", "New", _summary())

    def test_added_mod_is_linked(self):
        html_out = self._render([
            DiffRow(right_mod={"modName": "New Mod", "id": 12345},
                    change=ChangeType.ADDED),
        ])
        self.assertIn(
            '<a href="https://www.nexusmods.com/skyrimspecialedition/mods/12345"'
            ' target="_blank" rel="noopener">New Mod</a>',
            html_out,
        )

    def test_removed_mod_is_linked(self):
        html_out = self._render([
            DiffRow(left_mod={"modName": "Gone Mod", "id": 777},
                    change=ChangeType.REMOVED),
        ])
        self.assertIn(
            'href="https://www.nexusmods.com/skyrimspecialedition/mods/777"',
            html_out,
        )

    def test_updated_mod_links_both_sides(self):
        html_out = self._render([
            DiffRow(left_mod={"modName": "SkyUI", "id": 12604},
                    right_mod={"modName": "SkyUI", "id": 12604},
                    change=ChangeType.UPDATED,
                    old_version="1.5", new_version="1.6"),
        ])
        # Both cells reference the same page id → the link appears twice.
        self.assertEqual(
            html_out.count(
                'href="https://www.nexusmods.com/skyrimspecialedition/mods/12604"'
            ),
            2,
        )

    def test_unchanged_mod_is_not_linked(self):
        html_out = self._render([
            DiffRow(left_mod={"modName": "Static Mod", "id": 55555},
                    right_mod={"modName": "Static Mod", "id": 55555},
                    change=ChangeType.UNCHANGED),
        ])
        self.assertNotIn("nexusmods.com", html_out)

    def test_changed_mod_without_id_is_not_linked(self):
        html_out = self._render([
            DiffRow(right_mod={"modName": "No Page Mod"},  # no numeric id
                    change=ChangeType.ADDED),
        ])
        self.assertNotIn("<a href", html_out)
        self.assertIn("No Page Mod", html_out)

    def test_link_css_present(self):
        html_out = self._render([])
        self.assertIn(".diff-table a", html_out)
        self.assertIn("color: inherit", html_out)


def _tbody(html_out):
    """Just the rendered rows — the CSS/JS boilerplate mentions every class name,
    so 'not in' assertions have to look at the table, not the whole document."""
    return html_out.split("<tbody>", 1)[1].split("</tbody>", 1)[0]


def _section_row(old_name, new_name, change=ChangeType.UNCHANGED):
    return DiffRow(
        is_section=True,
        section_match=SectionMatch(old_name, new_name, change),
        change=change,
    )


class MajorSeparatorRenderTest(unittest.TestCase):
    """Dash-wrapped separators render as a coverage-style divider band."""

    def _render(self, rows):
        return render_html(rows, "Old List", "New List", _summary())

    def test_unchanged_major_is_one_full_width_band(self):
        html_out = self._render([
            _section_row("---------- BASE ----------", "---------- BASE ----------"),
        ])
        self.assertIn('class="section-header section-major"', html_out)
        self.assertIn('<td colspan="2">BASE</td>', html_out)
        # Decoration is stripped, not escaped through.
        self.assertNotIn("---------- BASE ----------", _tbody(html_out))

    def test_changed_major_keeps_both_columns(self):
        html_out = self._render([
            _section_row(None, "--- NEW BAND ---", ChangeType.ADDED),
        ])
        self.assertIn("section-major section-added", html_out)
        self.assertIn("<td>NEW BAND</td>", html_out)
        self.assertNotIn('colspan="2"', _tbody(html_out))

    def test_ordinary_section_is_not_a_band(self):
        body = _tbody(self._render([_section_row("Core Fixes", "Core Fixes")]))
        self.assertNotIn("section-major", body)
        self.assertIn("<td>Core Fixes</td>", body)

    def test_recapitalized_section_is_not_reported_as_renamed(self):
        body = _tbody(self._render([_section_row("Core Fixes", "CORE FIXES")]))
        self.assertNotIn("section-renamed", body)
        # Each side keeps its own list's spelling.
        self.assertIn("<td>Core Fixes</td>", body)
        self.assertIn("<td>CORE FIXES</td>", body)

    def test_band_css_matches_coverage_style(self):
        html_out = self._render([])
        match = re.search(r"tr\.section-major td \{[^}]*\}", html_out)
        self.assertIsNotNone(match, "no tr.section-major CSS rule found")
        rule = match.group()
        self.assertIn("text-align: center", rule)
        self.assertIn("text-transform: uppercase", rule)
        self.assertIn("font-weight: 800", rule)
        self.assertIn("letter-spacing: 2px", rule)

    def test_section_headers_are_centered_and_bold(self):
        html_out = self._render([])
        match = re.search(r"tr\.section-header td \{[^}]*\}", html_out)
        self.assertIsNotNone(match, "no tr.section-header CSS rule found")
        rule = match.group()
        self.assertIn("text-align: center", rule)
        self.assertIn("font-weight: 800", rule)
        self.assertIn("color: #cbd5e1", rule)

    def test_band_visibility_js_scans_forward(self):
        # A band survives filtering while any section below it does.
        html_out = self._render([])
        self.assertIn("section-major", html_out)
        self.assertIn("nextElementSibling", html_out)


class CaseInsensitiveSectionTest(unittest.TestCase):
    """MO2 can't hold both 'Core' and 'CORE', so neither can our comparisons."""

    def test_recapitalized_section_matches_in_phase_one(self):
        matched, added, removed = match_sections(["Core"], ["CORE"], [])
        self.assertEqual(matched, [("Core", "CORE")])
        self.assertEqual(added, [])
        self.assertEqual(removed, [])

    def test_genuinely_new_section_still_reads_as_added(self):
        matched, added, removed = match_sections(["Core"], ["Core", "Extras"], [])
        self.assertEqual(added, ["Extras"])
        self.assertEqual(removed, [])

    def test_recapitalized_section_is_unchanged_not_moved(self):
        aligned = align_sections(["Core"], ["CORE"], [("Core", "CORE")], [], [])
        self.assertEqual(len(aligned), 1)
        self.assertEqual(aligned[0].change, ChangeType.UNCHANGED)

    def test_mods_group_under_one_section_regardless_of_case(self):
        data = [
            {"type": "mod", "modName": "A", "separatorName": "Core"},
            {"type": "mod", "modName": "B", "separatorName": "CORE"},
        ]
        sections = get_mods_by_section(data)
        self.assertEqual(list(sections), ["core"])
        self.assertEqual(len(sections["core"]), 2)

    def test_recapitalized_section_is_not_a_move(self):
        old_mod = {"modName": "A", "separatorName": "Core", "version": "1.0"}
        new_mod = {"modName": "A", "separatorName": "CORE", "version": "1.0"}
        (_o, _n, change, _ov, _nv), = classify_mod_changes(
            [(old_mod, new_mod)], {"core": "core"})
        self.assertEqual(change, ChangeType.UNCHANGED)


EXAMPLES_LISTS = os.path.join(os.path.dirname(__file__), "..", "examples", "lists")
EXAMPLES_REPORTS = os.path.join(os.path.dirname(__file__), "..", "examples", "reports")


class TestGenerateEntryPoint(unittest.TestCase):
    def test_generate_matches_committed_report(self):
        old = load_modlist(os.path.join(EXAMPLES_LISTS, "Example List 1.0.json"))
        new = load_modlist(os.path.join(EXAMPLES_LISTS, "Example List 1.1.json"))
        html = generate_diff.generate(old, new, "Example List 1.0", "Example List 1.1")
        committed = os.path.join(
            EXAMPLES_REPORTS, "Example List 1.1", "Example List 1.0.diff.html"
        )
        with open(committed, "r", encoding="utf-8", newline="") as f:
            self.assertEqual(html, f.read())


_PROGRESS_LISTS = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), os.pardir, "examples", "lists"
)


class GenerateProgressTest(unittest.TestCase):
    def _load(self, name):
        from modlist_utils import load_modlist
        return load_modlist(os.path.join(_PROGRESS_LISTS, name))

    def test_generate_forwards_progress(self):
        calls = []
        old = self._load("Example List 1.0.json")
        new = self._load("Example List 1.1.json")
        generate_diff.generate(
            old, new, "Old", "New", progress=lambda d, t: calls.append((d, t))
        )
        self.assertTrue(calls)
        done, total = calls[-1]
        self.assertGreater(total, 0)
        self.assertEqual(done, total)


if __name__ == "__main__":
    unittest.main()
