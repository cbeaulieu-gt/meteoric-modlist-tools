"""Tests for the load-order HTML report body (summary, view A, view B)."""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import generate_loadorder
from generate_loadorder import STATUSES, generate
from loadorder_diff import UNOWNED_SECTION

OLD_ORDER = ["A.esp", "B.esp", "C.esp", "D.esp", "E.esp", "F.esp", "Gone.esp"]
NEW_ORDER = ["A.esp", "New1.esp", "C.esp", "D.esp", "E.esp", "B.esp", "F.esp"]


def _mod(name, plugins, section="Gameplay", version="1.0"):
    return {"type": "mod", "modName": name, "separatorName": section,
            "plugins": plugins, "general": {"version": version}}


OLD_DATA = [
    {"type": "separator", "name": "Gameplay"},
    _mod("Mod A", ["A.esp", "B.esp"], version="1.0"),
    _mod("Mod C", ["C.esp", "D.esp", "E.esp", "F.esp"], section="---- Extras ----"),
    _mod("Mod Gone", ["Gone.esp"]),
]
NEW_DATA = [
    {"type": "separator", "name": "Gameplay"},
    _mod("Mod A", ["A.esp", "B.esp"], version="1.1"),
    _mod("Mod N", ["New1.esp"]),
    _mod("Mod C", ["C.esp", "D.esp", "E.esp", "F.esp"], section="---- Extras ----"),
]


def _render(old_order=OLD_ORDER, new_order=NEW_ORDER, **kw):
    return generate(OLD_DATA, NEW_DATA, "Old List", "New List",
                    old_order, new_order, **kw)


def _view(html_text, view_id):
    start = html_text.index('<div id="%s"' % view_id)
    m = re.search(r'<div id="view-[ab]"', html_text[start + 10:])
    end = start + 10 + m.start() if m else len(html_text)
    return html_text[start:end]


class RenderTests(unittest.TestCase):
    def test_summary_counts_match_diff(self):
        out = _render()
        self.assertIn("Old List", out)
        self.assertIn("New List", out)
        self.assertRegex(out, r'data-count="inserted">1<')
        self.assertRegex(out, r'data-count="moved">1<')
        self.assertRegex(out, r'data-count="removed">1<')
        self.assertRegex(out, r'data-count="same">5<')

    def test_view_a_rows_in_new_order_with_ghost_row(self):
        view = _view(_render(), "view-a")
        positions = [view.index(n) for n in
                     ["A.esp", "New1.esp", "C.esp", "D.esp", "E.esp", "B.esp",
                      "F.esp", "Gone.esp"]]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("REMOVED was #7", view)

    def test_moved_row_shows_old_and_new_index_and_anchor(self):
        view = _view(_render(), "view-a")
        self.assertIn("MOVED #2 → #6", view)
        self.assertIn("after E.esp, before F.esp", view)

    def test_inserted_tag_and_missing_anchor_side_omitted(self):
        view = _view(_render(), "view-a")
        self.assertIn("+ INSERTED", view)
        out = generate([], [], "o", "n", [], ["Only.esp"])
        self.assertNotIn("after", _view(out, "view-a").split("Only.esp")[1])

    def test_view_b_contains_moved_plugin_twice_with_same_link_id(self):
        view = _view(_render(), "view-b")
        links = re.findall(r'<td[^>]*data-status="moved"[^>]*data-link="([^"]+)"',
                           view)
        self.assertEqual(len(links), 2)
        self.assertEqual(links[0], links[1])
        self.assertEqual(view.count("B.esp"), 2)

    def test_view_b_hidden_and_view_a_visible(self):
        out = _render()
        self.assertRegex(out, r'<div id="view-b"[^>]* hidden')
        self.assertNotRegex(out, r'<div id="view-a"[^>]* hidden')

    def test_names_are_html_escaped(self):
        plugin = 'A&B <x>.esp'
        mod = 'M "q" & <i>'
        data = [_mod(mod, [plugin], section='Sec <s> "q"')]
        out = generate(data, data, "o", "n", [], [plugin], new_active={plugin.lower()})
        self.assertNotIn("<x>", out)
        self.assertNotIn("<i>", out)
        self.assertNotIn("<s>", out)
        self.assertIn("A&amp;B &lt;x&gt;.esp", out)
        self.assertIn("M &quot;q&quot; &amp; &lt;i&gt;", out)
        # No attribute value contains a raw quote that would break the tag.
        for tag in re.findall(r"<tr[^>]*>", out):
            self.assertEqual(tag.count('"') % 2, 0, tag)

    def test_data_attributes_present(self):
        out = _render(new_active={"new1.esp"}, old_active={"a.esp"})
        row = re.search(r'<tr[^>]*data-status="inserted"[^>]*>',
                        _view(out, "view-a")).group(0)
        self.assertIn('data-type="esp"', row)
        self.assertIn('data-active="1"', row)
        self.assertIn('data-mod="Mod N"', row)
        self.assertIn('data-section="Gameplay"', row)
        self.assertIn('data-section-key="gameplay"', row)
        self.assertIn('data-mod-key="mod n"', row)
        self.assertIn('data-text="new1.esp mod n"', row)

    def test_active_unknown_is_empty_and_inactive_is_zero(self):
        out = _render()
        self.assertIn('data-active=""', _view(out, "view-a"))
        out = _render(new_active={"a.esp"})
        self.assertIn('data-active="0"', _view(out, "view-a"))

    def test_identical_lists_render_zero_changes(self):
        out = generate(OLD_DATA, OLD_DATA, "o", "n", OLD_ORDER, OLD_ORDER)
        self.assertRegex(out, r'data-count="inserted">0<')
        self.assertRegex(out, r'data-count="moved">0<')
        self.assertRegex(out, r'data-count="removed">0<')
        self.assertRegex(out, r'data-count="same">7<')
        self.assertNotIn("INSERTED</", _view(out, "view-a"))

    def test_section_bands_and_major_separator(self):
        view = _view(_render(), "view-a")
        self.assertIn('class="sec"', view)
        self.assertIn("Gameplay", view)
        self.assertIn('class="sec major"', view)
        self.assertIn("Extras", view)
        self.assertNotIn(">---- Extras ----<", view)  # band text is decoration-free


class SectionBandTests(unittest.TestCase):
    def test_case_variant_sections_share_one_band_first_spelling(self):
        old = [_mod("Mod A", ["A.esp"], section="Core"),
               _mod("Mod Gone", ["Gone.esp"], section="CORE")]
        new = [_mod("Mod A", ["A.esp"], section="Core")]
        out = generate(old, new, "o", "n", ["A.esp", "Gone.esp"], ["A.esp"])
        view = _view(out, "view-a")
        self.assertEqual(len(re.findall(r'<tr class="sec', view)), 1)
        self.assertIn(">Core<", view)
        self.assertNotIn(">CORE<", view)

    def test_unowned_plugin_has_empty_mod_and_unowned_band(self):
        out = generate([], [], "o", "n", ["Skyrim.esm"], ["Skyrim.esm"])
        view = _view(out, "view-a")
        self.assertIn('data-mod=""', view)
        self.assertIn(">Base game / unowned<", view)


def _tag_of(out, element_id):
    return re.search(r'<[a-z]+[^>]*id="%s"[^>]*>' % element_id, out).group(0)


def _select_block(out, select_id):
    return re.search(r'<select[^>]*id="%s"[^>]*>(.*?)</select>' % select_id,
                     out, re.S).group(1)


def _options(out, select_id):
    return re.findall(r'<option value="([^"]*)"',
                      _select_block(out, select_id))


def _labels(out, select_id):
    return re.findall(r'<option value="[^"]*">([^<]*)</option>',
                      _select_block(out, select_id))


class FilterBarTests(unittest.TestCase):
    def test_filter_controls_present(self):
        out = _render()
        for element_id in ["btn-view-a", "btn-view-b", "f-section", "f-mod",
                           "f-type", "f-active", "f-context", "f-search"]:
            self.assertEqual(out.count('id="%s"' % element_id), 1, element_id)
        for chip in STATUSES:
            self.assertEqual(out.count('data-chip="%s"' % chip), 1, chip)
        self.assertRegex(out, r"<script>")

    def test_chips_on_by_default_with_unfiltered_counts(self):
        out = _render()
        chip = re.search(r'<button[^>]*data-chip="moved"[^>]*>.*?</button>',
                         out, re.S).group(0)
        self.assertIn('aria-pressed="true"', chip)
        self.assertRegex(chip, r'data-count="moved">1<')

    def test_active_filter_disabled_when_one_side_lacks_plugins_txt(self):
        for kw in [{}, {"old_active": {"a.esp"}}, {"new_active": {"a.esp"}}]:
            tag = _tag_of(_render(**kw), "f-active")
            self.assertIn(" disabled", tag, kw)
            self.assertIn("title=", tag, kw)

    def test_active_filter_enabled_when_both_have_it(self):
        tag = _tag_of(_render(old_active={"a.esp"}, new_active={"a.esp"}),
                      "f-active")
        self.assertNotIn("disabled", tag)

    def test_filter_options_cover_sections_mods_types(self):
        data = [_mod("zeta", ["Z.esl"], section="core"),
                _mod("Alpha", ["A.esp"], section="Core"),
                _mod("beta", ["B.esm"], section="Gameplay")]
        out = generate(data, data, "o", "n", [],
                       ["Z.esl", "A.esp", "B.esm", "Skyrim.esm"])
        self.assertEqual(_options(out, "f-type"), ["", "esl", "esm", "esp"])
        # Case-variant sections collapse to one option: the value is the
        # canonical name_key, the label the first spelling seen; sorted by key,
        # with the unowned section listed.
        self.assertEqual(_options(out, "f-section"),
                         [""] + sorted([UNOWNED_SECTION.casefold(), "core",
                                        "gameplay"]))
        self.assertEqual(_labels(out, "f-section"),
                         ["All"] + [dict((v.casefold(), v) for v in
                                         [UNOWNED_SECTION, "core", "Gameplay"])[k]
                                    for k in sorted([UNOWNED_SECTION.casefold(),
                                                     "core", "gameplay"])])
        self.assertEqual(_options(out, "f-mod"),
                         ["", "alpha", "beta", "zeta"])
        self.assertEqual(_labels(out, "f-mod"),
                         ["All", "Alpha", "beta", "zeta"])

    def test_casefold_equal_names_share_one_option_and_matching_keys(self):
        # 'STRASSE'.lower() != 'Straße'.lower(), but they are name_key-equal.
        data = [_mod("MOD", ["A.esp"], section="STRASSE"),
                _mod("mod", ["B.esp"], section="Straße")]
        out = generate(data, data, "o", "n", [], ["A.esp", "B.esp"])
        self.assertEqual(_options(out, "f-section"), ["", "strasse"])
        self.assertEqual(_labels(out, "f-section"), ["All", "STRASSE"])
        self.assertEqual(_options(out, "f-mod"), ["", "mod"])
        view = _view(out, "view-a")
        self.assertEqual(view.count('data-section-key="strasse"'), 2)
        self.assertEqual(view.count('data-mod-key="mod"'), 2)
        # Display spelling stays on data-section; JS never lowercases sections.
        self.assertIn('data-section="STRASSE"', view)
        script = generate_loadorder.SCRIPT
        self.assertIn("d.sectionKey !== f", script)
        self.assertIn("d.modKey !== f", script)
        self.assertNotIn("d.section)", script)

    def test_filter_option_values_are_escaped(self):
        data = [_mod('M "q" <i>', ["A.esp"], section='S <s>')]
        out = generate(data, data, "o", "n", [], ["A.esp"])
        self.assertNotIn("<i>", out)
        self.assertNotIn("<s>", out)
        # Value is the casefolded key, label the display spelling; both escaped.
        self.assertIn('value="m &quot;q&quot; &lt;i&gt;">M &quot;q&quot; &lt;i&gt;<', out)

    def test_context_default_rendered(self):
        out = _render(context=5)
        self.assertIn('<option value="5" selected>', out)
        self.assertEqual(out.count(" selected"), 1)
        self.assertEqual(_options(out, "f-context"),
                         [str(i) for i in range(11)])

    def test_context_clamped_to_control_range(self):
        self.assertIn('<option value="10" selected>', _render(context=99))
        self.assertIn('<option value="0" selected>', _render(context=-3))

    def test_script_has_filter_mode_branch_for_unchanged_rows(self):
        # Marker for the rule: with a filter set or no change chip on, unchanged
        # cells follow passes() instead of the context-distance rule.
        script = generate_loadorder.SCRIPT
        self.assertIn("FILTER-MODE", script)
        self.assertIn("chips.same && (plain ? passes(c) : dist[k] <= ctx)", script)

    def test_script_fold_rows_use_a_native_button(self):
        script = generate_loadorder.SCRIPT
        self.assertIn("createElement('button')", script)
        self.assertIn("btn.type = 'button'", script)
        self.assertIn("btn.addEventListener('click', expand)", script)
        self.assertNotIn("innerHTML", script)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_script_is_syntactically_valid_javascript(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "script.js")
            with open(path, "w", encoding="utf-8") as f:
                f.write(generate_loadorder.SCRIPT)
            proc = subprocess.run(["node", "--check", path],
                                  capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_script_is_self_contained(self):
        out = _render()
        self.assertNotIn("src=", out)
        self.assertNotIn('href="http', out)
        self.assertNotIn("http://", out)
        self.assertNotIn("https://", out)


class VersionBadgeTests(unittest.TestCase):
    def test_view_b_cells_show_version_change_badge(self):
        out = _render()
        view = _view(out, "view-b")
        self.assertIn('<span class="ver">1.0 → 1.1</span>', view)
        # Mod A (1.0 -> 1.1) owns A.esp and B.esp (B appears on both sides).
        self.assertGreaterEqual(view.count('class="ver"'), 3)
        cells = [c for c in view.split("</td>") if "New1.esp" in c]
        self.assertEqual(len(cells), 1)
        self.assertNotIn('class="ver"', cells[0])


class ActiveAttributeTests(unittest.TestCase):
    def test_removed_row_in_view_a_uses_old_active(self):
        out = _render(old_active={"gone.esp"}, new_active=set())
        view = _view(out, "view-a")
        removed = re.search(r'<tr[^>]*data-status="removed"[^>]*>', view).group(0)
        self.assertIn('data-active="1"', removed)
        other = re.search(r'<tr[^>]*data-status="same"[^>]*>', view).group(0)
        self.assertIn('data-active="0"', other)

    def test_non_removed_rows_use_new_active(self):
        out = _render(old_active={"a.esp"}, new_active=set())
        row = re.search(r'<tr[^>]*data-status="same"[^>]*>',
                        _view(out, "view-a")).group(0)
        self.assertIn('data-active="0"', row)

    def test_view_b_cells_use_their_own_side(self):
        out = _render(old_active={"b.esp"}, new_active=set())
        cells = re.findall(r'<td[^>]*data-status="moved"[^>]*>',
                           _view(out, "view-b"))
        self.assertEqual(len(cells), 2)
        self.assertIn('data-active="1"', cells[0])   # left = old list
        self.assertIn('data-active="0"', cells[1])   # right = new list


class CliTests(unittest.TestCase):
    """main() end-to-end, on a temp dir of JSON lists plus sidecars."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        self.old = os.path.join(self.dir, "Old 1.0.json")
        self.new = os.path.join(self.dir, "New 1.1.json")
        self.out = os.path.join(self.dir, "out") + os.sep
        for path, data, order in ((self.old, OLD_DATA, OLD_ORDER),
                                  (self.new, NEW_DATA, NEW_ORDER)):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            self._write(path, ".loadorder.txt", "\n".join(order) + "\n")

    @staticmethod
    def _write(json_path, suffix, text):
        with open(os.path.splitext(json_path)[0] + suffix, "w",
                  encoding="utf-8") as f:
            f.write(text)

    def _run(self, *extra):
        argv = ["generate_loadorder.py", self.old, self.new, "-o", self.out,
                *extra]
        err = io.StringIO()
        with mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stderr(err):
            try:
                generate_loadorder.main()
                code = 0
            except SystemExit as e:
                code = e.code
        return code, err.getvalue()

    def _report(self):
        return os.path.join(self.out, "New 1.1", "Old 1.0.loadorder.html")

    def test_cli_writes_report_to_directory_with_expected_name(self):
        code, _ = self._run()
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isfile(self._report()))
        with open(self._report(), encoding="utf-8") as f:
            self.assertIn("New1.esp", f.read())

    def test_cli_missing_sidecar_exits_nonzero_and_names_file(self):
        os.remove(os.path.splitext(self.new)[0] + ".loadorder.txt")
        code, err = self._run()
        self.assertEqual(code, 1)
        self.assertIn("New 1.1.loadorder.txt", err)
        self.assertFalse(os.path.exists(self.out))

    def test_cli_missing_old_sidecar_exits_nonzero_and_names_file(self):
        os.remove(os.path.splitext(self.old)[0] + ".loadorder.txt")
        code, err = self._run()
        self.assertEqual(code, 1)
        self.assertIn("Old 1.0.loadorder.txt", err)
        self.assertFalse(os.path.exists(self.out))

    def test_cli_works_without_plugins_txt(self):
        code, _ = self._run()
        self.assertEqual(code, 0)
        with open(self._report(), encoding="utf-8") as f:
            self.assertIn('id="f-active" disabled', f.read())

    def test_cli_reads_plugins_txt_when_present(self):
        self._write(self.new, ".plugins.txt", "*A.esp\nNew1.esp\n")
        code, _ = self._run()
        self.assertEqual(code, 0)
        with open(self._report(), encoding="utf-8") as f:
            self.assertIn("data-active", f.read())


if __name__ == "__main__":
    unittest.main()
