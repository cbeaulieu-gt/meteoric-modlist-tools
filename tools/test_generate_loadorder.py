"""Tests for the load-order HTML report body (summary, view A, view B)."""

import re
import unittest

from generate_loadorder import generate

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


if __name__ == "__main__":
    unittest.main()
