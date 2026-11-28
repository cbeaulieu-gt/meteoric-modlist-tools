"""Unit tests for loadorder_diff."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from loadorder_diff import parse_active, parse_loadorder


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


if __name__ == "__main__":
    unittest.main()
