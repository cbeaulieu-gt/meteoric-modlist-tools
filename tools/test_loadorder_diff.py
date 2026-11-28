"""Unit tests for loadorder_diff."""

import os
import random
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from loadorder_diff import (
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


if __name__ == "__main__":
    unittest.main()
