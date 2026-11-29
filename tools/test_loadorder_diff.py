"""Unit tests for loadorder_diff."""

import os
import random
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from loadorder_diff import (
    NO_SECTION,
    UNOWNED_SECTION,
    PluginRow,
    attach_owners,
    align_side_by_side,
    diff_load_order,
    parse_active,
    parse_loadorder,
)


class ParseTests(unittest.TestCase):
    def test_parse_loadorder_skips_comments_blanks_and_trims(self):
        text = "# c\r\n\r\n Skyrim.esm \r\nUpdate.esm\r\n"
        self.assertEqual(parse_loadorder(text), ["Skyrim.esm", "Update.esm"])

    def test_parse_loadorder_drops_case_insensitive_duplicates(self):
        self.assertEqual(parse_loadorder("A.esp\nB.esp\na.ESP\n"), ["A.esp", "B.esp"])

    def test_parse_loadorder_empty_text(self):
        self.assertEqual(parse_loadorder(""), [])

    def test_parse_active_reads_star_lines_only(self):
        self.assertEqual(parse_active("*A.esp\nB.esp\n# x\n*C.ESP\n"), {"a.esp", "c.esp"})


def _by_name(rows):
    return {r.name: r for r in rows}


class DiffTests(unittest.TestCase):
    def test_identical_lists_have_no_changes(self):
        rows = diff_load_order(["A", "B", "C"], ["A", "B", "C"])
        self.assertEqual([r.status for r in rows], ["same"] * 3)

    def test_insertion_does_not_mark_followers_moved(self):
        rows = diff_load_order(list("ABCD"), list("AXBCD"))
        by = _by_name(rows)
        self.assertEqual(by["X"].status, "inserted")
        self.assertEqual(by["X"].after, "A")
        self.assertEqual(by["X"].before, "B")
        self.assertEqual(by["X"].new_index, 2)
        for n in "ABCD":
            self.assertEqual(by[n].status, "same")

    def test_single_move_is_one_moved_row(self):
        rows = diff_load_order(list("ABCDE"), list("ACDBE"))
        moved = [r for r in rows if r.status != "same"]
        self.assertEqual(len(moved), 1)
        b = moved[0]
        self.assertEqual((b.name, b.status), ("B", "moved"))
        self.assertEqual((b.old_index, b.new_index), (2, 4))
        self.assertEqual(b.after, "D")

    def test_removal_ghost_row_position(self):
        rows = diff_load_order(list("ABC"), list("AC"))
        self.assertEqual([r.name for r in rows], ["A", "B", "C"])
        b = rows[1]
        self.assertEqual(b.status, "removed")
        self.assertEqual((b.old_index, b.new_index), (2, None))
        self.assertEqual((b.after, b.before), ("A", "C"))
        top = diff_load_order(["X", "A"], ["A"])
        self.assertEqual([(r.name, r.status) for r in top],
                         [("X", "removed"), ("A", "same")])

    def test_ghost_follows_stable_survivor_not_moved_one(self):
        # B moved; E (removed, old #3) sits after A, the last *stable* plugin
        # before it, so both views of the pair agree with its anchors.
        rows = diff_load_order(list("ABECD"), list("ACDB"))
        self.assertEqual([r.name for r in rows], ["A", "E", "C", "D", "B"])
        e = _by_name(rows)["E"]
        self.assertEqual((e.status, e.after, e.before), ("removed", "A", "C"))
        pairs = align_side_by_side(rows)
        left = [l.name for l, _ in pairs if l is not None]
        self.assertEqual(left, list("ABECD"))
        # E has no right-side partner and is rendered before the stable C.
        idx_e = next(i for i, (l, _) in enumerate(pairs) if l is not None and l.name == "E")
        self.assertIsNone(pairs[idx_e][1])
        self.assertEqual(pairs[idx_e + 1][0].name, "C")

    def test_consecutive_removed_rows_keep_old_order_and_anchors(self):
        rows = diff_load_order(list("AXYZB"), list("AB"))
        self.assertEqual([(r.name, r.status) for r in rows],
                         [("A", "same"), ("X", "removed"), ("Y", "removed"),
                          ("Z", "removed"), ("B", "same")])
        for r in rows[1:4]:
            self.assertEqual((r.after, r.before), ("A", "B"))

    def test_duplicate_input_names_are_deduplicated(self):
        rows = diff_load_order(["a.esp", "A.ESP", "B.esp"], ["A.esp", "b.ESP", "a.esp"])
        self.assertEqual([(r.name, r.status) for r in rows],
                         [("A.esp", "same"), ("b.ESP", "same")])

    def test_case_only_rename_is_same(self):
        rows = diff_load_order(["Foo.esp"], ["FOO.esp"])
        self.assertEqual([(r.name, r.status) for r in rows],
                         [("FOO.esp", "same")])

    def test_fully_reversed_list(self):
        old = list("ABCDEF")
        rows = diff_load_order(old, old[::-1])
        statuses = [r.status for r in rows]
        self.assertEqual(statuses.count("moved"), 5)
        self.assertEqual(statuses.count("same"), 1)

    def test_empty_sides(self):
        self.assertEqual([r.status for r in diff_load_order([], ["A", "B"])],
                         ["inserted"] * 2)
        self.assertEqual([r.status for r in diff_load_order(["A", "B"], [])],
                         ["removed"] * 2)

    def test_large_lists_are_fast(self):
        rng = random.Random(1)
        old = [f"p{i}.esp" for i in range(5000)]
        new = list(old)
        for _ in range(50):
            i = rng.randrange(len(new))
            new.insert(rng.randrange(len(new)), new.pop(i))
        for k in range(50):
            new.insert(rng.randrange(len(new)), f"ins{k}.esp")
        for _ in range(50):
            del new[rng.randrange(len(new))]
        start = time.perf_counter()
        rows = diff_load_order(old, new)
        align_side_by_side(rows)
        self.assertLess(time.perf_counter() - start, 3.0)

    def test_align_side_by_side_places_moved_on_both_sides(self):
        rows = diff_load_order(list("ABCDE"), list("ACDBE"))
        pairs = align_side_by_side(rows)
        left = [l for l, _ in pairs if l is not None and l.name == "B"]
        right = [r for _, r in pairs if r is not None and r.name == "B"]
        self.assertEqual(len(left), 1)
        self.assertEqual(len(right), 1)
        for l, r in pairs:
            if l is not None and l.status == "same":
                self.assertIs(l, r)
        # B sits left between A and C (old position), right between D and E.
        names_left = [l.name for l, _ in pairs if l is not None]
        names_right = [r.name for _, r in pairs if r is not None]
        self.assertEqual(names_left, ["A", "B", "C", "D", "E"])
        self.assertEqual(names_right, ["A", "C", "D", "B", "E"])


def _mod(name, plugins, section="---- A ----", version="1.0", mod_id=None):
    return {"type": "mod", "modName": name, "plugins": plugins,
            "separatorName": section, "id": mod_id,
            "general": {"version": version}}


def _row(name, status):
    return PluginRow(name.lower(), name, status, None, None, None, None)


class OwnerTests(unittest.TestCase):
    def test_owner_from_new_list_with_version_change(self):
        old = [_mod("Patches", ["Patch A.esp"], version="1.0", mod_id=7)]
        new = [_mod("Patches", ["Patch A.esp", "Patch B.esp"], version="2.0", mod_id=7)]
        rows = [_row("Patch B.esp", "inserted")]
        attach_owners(rows, old, new)
        o = rows[0].owner
        self.assertEqual((o.mod, o.section), ("Patches", "---- A ----"))
        self.assertEqual((o.old_version, o.new_version), ("1.0", "2.0"))

    def test_removed_plugin_owner_from_old_list(self):
        old = [_mod("Gone", ["Gone.esp"], section="---- OLD ----")]
        new = [_mod("Other", ["Other.esp"])]
        rows = [_row("Gone.esp", "removed")]
        attach_owners(rows, old, new)
        self.assertEqual(rows[0].owner.mod, "Gone")
        self.assertEqual(rows[0].owner.section, "---- OLD ----")
        self.assertIsNone(rows[0].owner.old_version)
        self.assertIsNone(rows[0].owner.new_version)

    def test_unmatched_new_only_owner_has_no_versions(self):
        new = [_mod("Fresh", ["Fresh.esp"], version="3.0")]
        rows = [_row("Fresh.esp", "inserted")]
        attach_owners(rows, [], new)
        self.assertEqual(rows[0].owner.mod, "Fresh")
        self.assertIsNone(rows[0].owner.old_version)
        self.assertIsNone(rows[0].owner.new_version)

    def test_unowned_plugin_goes_to_base_game_section(self):
        rows = [_row("Skyrim.esm", "same")]
        attach_owners(rows, [_mod("X", ["x.esp"])], [_mod("X", ["x.esp"])])
        self.assertIsNone(rows[0].owner.mod)
        self.assertEqual(rows[0].owner.section, UNOWNED_SECTION)

    def test_owned_mod_without_separator_gets_no_section_label(self):
        mod = _mod("Loose", ["Loose.esp"], section=None)
        rows = [_row("Loose.esp", "same")]
        attach_owners(rows, [mod], [mod])
        self.assertEqual(rows[0].owner.mod, "Loose")
        self.assertEqual(rows[0].owner.section, NO_SECTION)
        self.assertNotEqual(NO_SECTION, UNOWNED_SECTION)

    def test_duplicate_plugin_owned_by_later_mod(self):
        mods = [_mod("Low", ["Shared.esp"]), _mod("High", ["Shared.esp"])]
        rows = [_row("Shared.esp", "same")]
        attach_owners(rows, mods, mods)
        self.assertEqual(rows[0].owner.mod, "High")

    def test_enabled_mod_beats_later_disabled_alternative(self):
        def mods(ver):
            return [
                _mod("Enabled", ["Shared.esp"], section="---- A ----", version=ver, mod_id=1),
                dict(_mod("Disabled", ["Shared.esp"], section="---- B ----",
                          version="9.9", mod_id=2), active=False),
            ]
        rows = [_row("Shared.esp", "same")]
        attach_owners(rows, mods("1.0"), mods("2.0"))
        o = rows[0].owner
        self.assertEqual((o.mod, o.section), ("Enabled", "---- A ----"))
        self.assertEqual((o.old_version, o.new_version), ("1.0", "2.0"))

    def test_enabled_later_mod_beats_disabled_earlier_mod(self):
        mods = [dict(_mod("Off", ["Shared.esp"]), active=False),
                dict(_mod("On", ["Shared.esp"]), active=True)]
        rows = [_row("Shared.esp", "same")]
        attach_owners(rows, mods, mods)
        self.assertEqual(rows[0].owner.mod, "On")

    def test_all_inactive_owners_fall_back_to_last(self):
        mods = [dict(_mod("Off1", ["Shared.esp"]), active=False),
                dict(_mod("Off2", ["Shared.esp"]), active=False)]
        rows = [_row("Shared.esp", "removed")]
        attach_owners(rows, mods, [])
        self.assertEqual(rows[0].owner.mod, "Off2")

    def test_missing_active_key_counts_as_active(self):
        mods = [_mod("Low", ["Shared.esp"]),
                dict(_mod("Mid", ["Shared.esp"]), active=False),
                _mod("High", ["Shared.esp"])]
        rows = [_row("Shared.esp", "same")]
        attach_owners(rows, mods, mods)
        self.assertEqual(rows[0].owner.mod, "High")

    def test_renamed_mod_keeps_owner_identity(self):
        old = [_mod("Old Name", ["Thing.esp"], version="1.0", mod_id=99)]
        new = [_mod("New Name", ["Thing.esp"], version="1.1", mod_id=99)]
        rows = [_row("Thing.esp", "same")]
        attach_owners(rows, old, new)
        o = rows[0].owner
        self.assertEqual(o.mod, "New Name")
        self.assertEqual((o.old_version, o.new_version), ("1.0", "1.1"))

    def test_case_insensitive_plugin_lookup(self):
        mods = [_mod("Grim", ["LostGrimoire.esp"])]
        rows = [_row("lostgrimoire.esp", "same")]
        attach_owners(rows, mods, mods)
        self.assertEqual(rows[0].owner.mod, "Grim")


if __name__ == "__main__":
    unittest.main()
