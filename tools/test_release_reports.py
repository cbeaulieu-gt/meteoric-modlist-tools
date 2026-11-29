"""Tests for release_reports.py — the per-release report + CHANGELOG stub tool."""

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import generate_changelog
import generate_coverage
import generate_diff
import release_reports as rr

EXAMPLES = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), os.pardir, "examples", "lists"
)
EX_OLD = os.path.join(EXAMPLES, "Example List 1.0.json")
EX_NEW = os.path.join(EXAMPLES, "Example List 1.1.json")

GEN_CHANGELOG = """# Modlist Changelog

### Summary

- **Added:** 41 mods
- **Removed:** 20 mods
- **Updated:** 69 mods

## Added Mods
"""

EXISTING = """![Banner](x.png)

## Contents

- [Version 1.6.0](#version-160)
- [Version 1.5.0](#version-150)

## Version 1.6.0

**This update is probably not save-safe.**

### Summary
- **Added:** 41 mods

## Version 1.5.0

Old stuff
"""

ENTRY_170 = """## Version 1.7.0

**This update is <!-- TODO: save-safe / probably not save-safe / not save-safe -->.**

<!-- TODO: write highlights (### Category / - bullet sections) -->

### Summary
- **Added:** 3 mods
- **Removed:** 2 mods
- **Updated:** 1 mods

### Detailed Reports
- [Full changelog](changelog/v1.7.0/changelog.md) — complete added/removed/updated mod lists
- [Diff report](https://x.github.io/r/changelog/v1.7.0/diff.html) — full modlist diff
- [Coverage report](https://x.github.io/r/changelog/v1.7.0/coverage.html) — coverage details
"""

COUNTS_170 = {"Added": 3, "Removed": 2, "Updated": 1}


def _touch(directory, name, content=""):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    return path


def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _read(path):
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read()


class VersionTests(unittest.TestCase):
    def test_trailing_token_wins_over_earlier_tokens(self):
        self.assertEqual(
            rr.parse_version("NORDIC SOULS v3.2.0 - PBR Edition 1.6.0.json"),
            ((1, 6, 0), "1.6.0"),
        )

    def test_plain_forms(self):
        self.assertEqual(rr.parse_version("Meteoric 0.1.0.json"), ((0, 1, 0), "0.1.0"))
        self.assertEqual(rr.parse_version("v2.0.2.json"), ((2, 0, 2), "2.0.2"))
        self.assertEqual(rr.parse_version("2.0.2.json"), ((2, 0, 2), "2.0.2"))
        self.assertEqual(rr.parse_version("my-list_1.10.json"), ((1, 10), "1.10"))

    def test_no_token_or_wrong_extension(self):
        self.assertIsNone(rr.parse_version("My List.json"))
        self.assertIsNone(rr.parse_version("notes 1.0.txt"))
        self.assertIsNone(rr.parse_version("1.0.json.bak"))

    def test_extension_is_case_insensitive(self):
        self.assertEqual(rr.parse_version("List 1.0.JSON"), ((1, 0), "1.0"))


class PairTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_pairs_two_newest_numerically(self):
        _touch(self.dir, "Foo 1.9.0.json")
        _touch(self.dir, "Foo 1.10.0.json")
        _touch(self.dir, "Foo 1.2.0.json")
        old, new, label = rr.find_pair(self.dir)
        self.assertEqual(os.path.basename(old), "Foo 1.9.0.json")
        self.assertEqual(os.path.basename(new), "Foo 1.10.0.json")
        self.assertEqual(label, "1.10.0")

    def test_base_name_may_change_between_releases(self):
        _touch(self.dir, "NORDIC SOULS v3.1.1 - PBR Edition 1.5.0.json")
        _touch(self.dir, "NORDIC SOULS v3.2.0 - PBR Edition 1.6.0.json")
        old, new, label = rr.find_pair(self.dir)
        self.assertIn("1.5.0", os.path.basename(old))
        self.assertIn("1.6.0", os.path.basename(new))
        self.assertEqual(label, "1.6.0")

    def test_unversioned_files_are_ignored(self):
        _touch(self.dir, "Foo 1.0.json")
        _touch(self.dir, "Foo 1.1.json")
        _touch(self.dir, "README.json")
        _touch(self.dir, "Foo 9.9.txt")
        _, new, _ = rr.find_pair(self.dir)
        self.assertEqual(os.path.basename(new), "Foo 1.1.json")

    def test_fewer_than_two_versioned_files(self):
        self.assertIsNone(rr.find_pair(self.dir))
        _touch(self.dir, "Foo 1.0.json")
        _touch(self.dir, "Unversioned.json")
        self.assertIsNone(rr.find_pair(self.dir))

    def test_duplicate_newest_version_is_an_error(self):
        _touch(self.dir, "Foo 1.5.0.json")
        _touch(self.dir, "Foo 1.6.0.json")
        _touch(self.dir, "Foo v1.6.0.json")
        with self.assertRaises(ValueError) as caught:
            rr.find_pair(self.dir)
        message = str(caught.exception)
        self.assertIn("1.6.0", message)
        self.assertIn("Foo 1.6.0.json", message)
        self.assertIn("Foo v1.6.0.json", message)

    def test_duplicate_older_version_still_pairs(self):
        _touch(self.dir, "Foo 1.5.0.json")
        _touch(self.dir, "Foo v1.5.0.json")
        _touch(self.dir, "Foo 1.6.0.json")
        old, new, label = rr.find_pair(self.dir)
        self.assertIn(os.path.basename(old), ("Foo 1.5.0.json", "Foo v1.5.0.json"))
        self.assertEqual(os.path.basename(new), "Foo 1.6.0.json")
        self.assertEqual(label, "1.6.0")


class GenerateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "changelog", "v1.1")
        self.texts = rr.generate_reports(EX_OLD, EX_NEW, self.out)

    def tearDown(self):
        self.tmp.cleanup()

    def test_writes_exactly_the_fixed_names_when_sidecars_exist(self):
        names = ["changelog.md", "coverage.html", "diff.html", "loadorder.html"]
        self.assertEqual(sorted(os.listdir(self.out)), names)
        self.assertEqual(set(self.texts), set(names))

    def test_writes_exactly_the_three_fixed_names_without_sidecars(self):
        with tempfile.TemporaryDirectory() as src:
            old = shutil.copy(EX_OLD, src)
            new = shutil.copy(EX_NEW, src)
            out = os.path.join(src, "out")
            texts = rr.generate_reports(old, new, out)
            names = ["changelog.md", "coverage.html", "diff.html"]
            self.assertEqual(sorted(os.listdir(out)), names)
            self.assertEqual(set(texts), set(names))

    def test_content_matches_the_generators(self):
        old, new = _load(EX_OLD), _load(EX_NEW)
        expected = {
            "changelog.md": generate_changelog.generate(old, new),
            "diff.html": generate_diff.generate(
                old, new, "Example List 1.0", "Example List 1.1"),
            "coverage.html": generate_coverage.generate(
                old, new, "Example List 1.0", "Example List 1.1"),
        }
        for name, text in expected.items():
            with self.subTest(report=name):
                self.assertEqual(self.texts[name], text)
                self.assertEqual(_read(os.path.join(self.out, name)), text)


class LoadorderReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lists = os.path.join(self.tmp.name, "lists")
        os.makedirs(self.lists)
        self.old = shutil.copy(EX_OLD, self.lists)
        self.new = shutil.copy(EX_NEW, self.lists)
        self.out = os.path.join(self.tmp.name, "changelog", "v1.1")

    def tearDown(self):
        self.tmp.cleanup()

    def _sidecar(self, json_path, text="Skyrim.esm\nUpdate.esm\n"):
        path = os.path.splitext(json_path)[0] + ".loadorder.txt"
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def test_loadorder_report_written_when_both_sidecars_exist(self):
        self._sidecar(self.old)
        self._sidecar(self.new, "Skyrim.esm\nUpdate.esm\nNew.esp\n")
        texts = rr.generate_reports(self.old, self.new, self.out)
        self.assertIn("loadorder.html", texts)
        self.assertEqual(
            sorted(os.listdir(self.out)),
            ["changelog.md", "coverage.html", "diff.html", "loadorder.html"])
        self.assertEqual(_read(os.path.join(self.out, "loadorder.html")),
                         texts["loadorder.html"])
        self.assertIn("New.esp", texts["loadorder.html"])

    def _generate_capturing(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            texts = rr.generate_reports(self.old, self.new, self.out)
        return texts, buf.getvalue()

    def test_loadorder_skipped_when_a_sidecar_is_missing_others_unchanged(self):
        self._sidecar(self.old)
        texts, out = self._generate_capturing()
        self.assertEqual(set(texts), {"changelog.md", "coverage.html", "diff.html"})
        self.assertEqual(
            sorted(os.listdir(self.out)),
            ["changelog.md", "coverage.html", "diff.html"])
        self.assertIn("Skipping loadorder.html: no load order for Example List 1.1",
                      out)

    def test_loadorder_skipped_when_the_old_sidecar_is_missing(self):
        self._sidecar(self.new)
        texts, out = self._generate_capturing()
        self.assertNotIn("loadorder.html", texts)
        self.assertNotIn("loadorder.html", os.listdir(self.out))
        self.assertIn("Skipping loadorder.html: no load order for Example List 1.0",
                      out)

    def test_loadorder_failure_does_not_abort_required_reports(self):
        self._sidecar(self.old)
        self._sidecar(self.new)
        with mock.patch.object(rr.generate_loadorder, "generate",
                               side_effect=RuntimeError("boom")):
            texts, out = self._generate_capturing()
        self.assertEqual(set(texts), {"changelog.md", "coverage.html", "diff.html"})
        self.assertEqual(
            sorted(os.listdir(self.out)),
            ["changelog.md", "coverage.html", "diff.html"])
        self.assertIn("Skipping loadorder.html: boom", out)

    def test_stale_loadorder_report_removed_when_not_generated(self):
        os.makedirs(self.out)
        stale = os.path.join(self.out, "loadorder.html")
        with open(stale, "w", encoding="utf-8") as f:
            f.write("stale")
        self._generate_capturing()  # no sidecars -> report skipped
        self.assertFalse(os.path.exists(stale))

    def test_loadorder_write_failure_is_non_fatal(self):
        self._sidecar(self.old)
        self._sidecar(self.new)
        real_write = rr._write

        def write(path, text):
            if path.endswith("loadorder.html"):
                raise PermissionError("locked")
            real_write(path, text)

        with mock.patch.object(rr, "_write", write):
            texts, out = self._generate_capturing()
        self.assertNotIn("loadorder.html", texts)
        self.assertEqual(set(texts), {"changelog.md", "coverage.html", "diff.html"})
        self.assertEqual(
            sorted(os.listdir(self.out)),
            ["changelog.md", "coverage.html", "diff.html"])
        self.assertIn("Skipping loadorder.html: locked", out)

    def test_stale_loadorder_removal_failure_is_non_fatal(self):
        os.makedirs(self.out)
        stale = os.path.join(self.out, "loadorder.html")
        with open(stale, "w", encoding="utf-8") as f:
            f.write("stale")
        real_remove = os.remove

        def remove(path, *a, **kw):
            if path.endswith("loadorder.html"):
                raise PermissionError("locked")
            real_remove(path, *a, **kw)

        with mock.patch.object(rr.os, "remove", remove):
            texts, out = self._generate_capturing()
        self.assertEqual(set(texts), {"changelog.md", "coverage.html", "diff.html"})
        for name in ("changelog.md", "coverage.html", "diff.html"):
            self.assertTrue(os.path.getsize(os.path.join(self.out, name)) > 0)
        self.assertIn("Skipping loadorder.html: locked", out)

    def test_render_entry_links_loadorder_report_only_when_generated(self):
        line = ("- [Load order diff](https://x.github.io/r/changelog/v1.7.0/"
                "loadorder.html) — plugin load-order changes")
        without = rr.render_entry("1.7.0", COUNTS_170, "https://x.github.io/r/", False)
        self.assertNotIn("loadorder.html", without)
        with_report = rr.render_entry(
            "1.7.0", COUNTS_170, "https://x.github.io/r/", False,
            has_loadorder_report=True)
        self.assertIn(line + "\n", with_report)
        both = rr.render_entry("1.7.0", COUNTS_170, "https://x.github.io/r/", True,
                               has_loadorder_report=True).split("\n")
        self.assertEqual(both.index(line) + 1,
                         next(i for i, l in enumerate(both)
                              if l.startswith("- [Load order](")))


class ChangelogTests(unittest.TestCase):
    def test_parse_counts(self):
        self.assertEqual(rr.parse_counts(GEN_CHANGELOG),
                         {"Added": 41, "Removed": 20, "Updated": 69})

    def test_parse_counts_requires_all_three(self):
        with self.assertRaises(ValueError):
            rr.parse_counts("- **Added:** 1 mods\n- **Removed:** 1 mods\n")

    def test_render_entry_with_pages_url(self):
        self.assertEqual(
            rr.render_entry("1.7.0", COUNTS_170, "https://x.github.io/r/", False),
            ENTRY_170,
        )

    def test_render_entry_adds_trailing_slash_to_pages_url(self):
        self.assertEqual(
            rr.render_entry("1.7.0", COUNTS_170, "https://x.github.io/r", False),
            ENTRY_170,
        )

    def test_render_entry_relative_links_without_pages_url(self):
        text = rr.render_entry("1.7.0", COUNTS_170, "", False)
        self.assertIn("[Diff report](changelog/v1.7.0/diff.html)", text)
        self.assertIn("[Coverage report](changelog/v1.7.0/coverage.html)", text)
        self.assertNotIn("http", text)

    def test_render_entry_load_order_line(self):
        text = rr.render_entry("1.7.0", COUNTS_170, "", True)
        self.assertTrue(text.endswith(
            "- [Load order](loadorder/v1.7.0/) — load order, modlist, plugin groups, and plugins files\n"))

    def test_insert_into_existing_changelog(self):
        out = rr.insert_entry(EXISTING, "1.7.0", ENTRY_170)
        self.assertEqual(out, """![Banner](x.png)

## Contents

- [Version 1.7.0](#version-170)
- [Version 1.6.0](#version-160)
- [Version 1.5.0](#version-150)

""" + ENTRY_170 + """
## Version 1.6.0

**This update is probably not save-safe.**

### Summary
- **Added:** 41 mods

## Version 1.5.0

Old stuff
""")

    def test_insert_is_noop_when_section_exists(self):
        self.assertIsNone(rr.insert_entry(EXISTING, "1.6.0", "## Version 1.6.0\n"))

    def test_insert_into_empty_file(self):
        self.assertEqual(
            rr.insert_entry("", "1.7.0", ENTRY_170),
            "## Contents\n\n- [Version 1.7.0](#version-170)\n\n" + ENTRY_170,
        )

    def test_insert_when_no_contents_list(self):
        out = rr.insert_entry("# Changelog\n\n## Version 1.6.0\n\nx\n", "1.7.0", ENTRY_170)
        self.assertEqual(
            out,
            "## Contents\n\n- [Version 1.7.0](#version-170)\n\n" + ENTRY_170
            + "\n# Changelog\n\n## Version 1.6.0\n\nx\n",
        )

    def test_drop_loadorder_link_removes_only_the_generated_bullet(self):
        bullet = ("- [Load order diff](https://x/changelog/v1.1/loadorder.html)"
                  " — plugin load-order changes")
        text = ("## Contents\n\n- [Version 1.1](#version-11)\n\n"
                "## Version 1.1\n\nHand note\n"
                "- [Load order diff](notes.md) — my own words\n"
                "### Detailed Reports\n- [Diff report](d.html)\n"
                + bullet + "\n- [Load order](loadorder/v1.1/) — folder\n\n"
                "## Version 1.0\n\n"
                "- [Load order diff](changelog/v1.0/loadorder.html)"
                " — plugin load-order changes\n")
        out = rr.drop_loadorder_link(text, "1.1")
        self.assertEqual(out, text.replace(bullet + "\n", "", 1))
        self.assertIn("- [Load order diff](notes.md) — my own words", out)
        self.assertIn("changelog/v1.0/loadorder.html", out)  # other version kept

    def test_drop_loadorder_link_without_bullet_is_unchanged(self):
        text = "## Version 1.1\n\n- [Diff report](d.html)\n"
        self.assertEqual(rr.drop_loadorder_link(text, "1.1"), text)

    def test_anchor_drops_dots(self):
        self.assertEqual(rr.anchor("1.10.2"), "version-1102")


class MainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        lists = os.path.join(self.repo, "lists")
        os.makedirs(lists)
        shutil.copy(EX_OLD, lists)
        shutil.copy(EX_NEW, lists)
        self.gh_out = os.path.join(self.repo, "gh_output.txt")
        os.environ["GITHUB_OUTPUT"] = self.gh_out

    def tearDown(self):
        os.environ.pop("GITHUB_OUTPUT", None)
        self.tmp.cleanup()

    def _run(self, *extra):
        return rr.main(["--repo", self.repo, "--pages-url", "https://x/", *extra])

    def _gh_output(self):
        return _read(self.gh_out)

    def test_first_run_generates_everything(self):
        self.assertEqual(self._run(), 0)
        out = os.path.join(self.repo, "changelog", "v1.1")
        self.assertEqual(sorted(os.listdir(out)), ["changelog.md", "coverage.html", "diff.html"])
        changelog = _read(os.path.join(self.repo, "CHANGELOG.md"))
        self.assertIn("## Version 1.1\n", changelog)
        self.assertIn("- [Version 1.1](#version-11)", changelog)
        self.assertIn("https://x/changelog/v1.1/diff.html", changelog)
        self.assertNotIn("Load order", changelog)
        self.assertEqual(self._gh_output(), "version=1.1\n")

    def test_second_run_is_a_noop(self):
        self._run()
        before = _read(os.path.join(self.repo, "CHANGELOG.md"))
        self.assertEqual(self._run(), 0)
        self.assertEqual(_read(os.path.join(self.repo, "CHANGELOG.md")), before)
        self.assertEqual(self._gh_output(), "version=1.1\nversion=\n")

    def test_force_regenerates_reports_but_not_the_entry(self):
        self._run()
        report = os.path.join(self.repo, "changelog", "v1.1", "diff.html")
        _touch(os.path.join(self.repo, "changelog", "v1.1"), "diff.html", "stale")
        before = _read(os.path.join(self.repo, "CHANGELOG.md"))
        self.assertEqual(self._run("--force"), 0)
        self.assertNotEqual(_read(report), "stale")
        self.assertEqual(_read(os.path.join(self.repo, "CHANGELOG.md")), before)
        self.assertEqual(self._gh_output(), "version=1.1\nversion=1.1\n")

    def _seed_entry_with_report(self, with_bullet=True):
        entry = rr.render_entry("1.1", {"Added": 1, "Removed": 0, "Updated": 0},
                                "https://x/", False,
                                has_loadorder_report=with_bullet)
        path = os.path.join(self.repo, "CHANGELOG.md")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write("## Contents\n\n- [Version 1.1](#version-11)\n\n" + entry)
        out = os.path.join(self.repo, "changelog", "v1.1")
        os.makedirs(out)
        _touch(out, "loadorder.html", "old report")
        return path, out

    def test_force_without_report_drops_dead_loadorder_link(self):
        path, out = self._seed_entry_with_report()
        before = _read(path)
        self.assertEqual(self._run("--force"), 0)
        after = _read(path)
        self.assertFalse(os.path.exists(os.path.join(out, "loadorder.html")))
        self.assertNotIn("loadorder.html", after)
        self.assertEqual(after, before.replace(
            "- [Load order diff](https://x/changelog/v1.1/loadorder.html)"
            " — plugin load-order changes\n", ""))

    def test_force_without_report_and_without_bullet_changes_nothing(self):
        path, _ = self._seed_entry_with_report(with_bullet=False)
        before = _read(path)
        self.assertEqual(self._run("--force"), 0)
        self.assertEqual(_read(path), before)

    def test_force_with_report_keeps_the_bullet(self):
        path, _ = self._seed_entry_with_report()
        for src in (EX_OLD, EX_NEW):
            shutil.copy(os.path.splitext(src)[0] + ".loadorder.txt",
                        os.path.join(self.repo, "lists"))
        before = _read(path)
        self.assertEqual(self._run("--force"), 0)
        self.assertEqual(_read(path), before)

    def test_crlf_changelog_drops_dead_link_keeping_terminator(self):
        path, _ = self._seed_entry_with_report()
        with open(path, "r", encoding="utf-8", newline="") as f:
            lf = f.read()
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(lf.replace("\n", "\r\n"))
        self.assertEqual(self._run("--force"), 0)
        after = _read(path)
        self.assertEqual(after.count("\n"), after.count("\r\n"))
        self.assertNotIn("loadorder.html", after)

    def test_single_list_is_a_noop(self):
        os.remove(os.path.join(self.repo, "lists", "Example List 1.0.json"))
        self.assertEqual(self._run(), 0)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "changelog")))
        self.assertFalse(os.path.exists(os.path.join(self.repo, "CHANGELOG.md")))
        self.assertEqual(self._gh_output(), "version=\n")

    def test_load_order_line_when_folder_exists(self):
        os.makedirs(os.path.join(self.repo, "loadorder", "v1.1"))
        self._run()
        self.assertIn("[Load order](loadorder/v1.1/)", _read(os.path.join(self.repo, "CHANGELOG.md")))

    def test_crlf_changelog_keeps_its_terminator(self):
        path = os.path.join(self.repo, "CHANGELOG.md")
        seeded = ["## Contents", "", "- [Version 1.0](#version-10)", "",
                  "## Version 1.0", "", "Old stuff", ""]
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write("\r\n".join(seeded))

        self.assertEqual(self._run(), 0)

        after = _read(path)
        self.assertEqual(after.count("\n"), after.count("\r\n"))  # no bare LF left
        self.assertIn("## Version 1.1\r\n", after)
        self.assertIn("- [Version 1.1](#version-11)\r\n", after)
        # Seeded lines survive byte-for-byte and in order: lines were only added.
        rest = after.split("\r\n")
        for line in seeded:
            self.assertIn(line, rest)
            rest = rest[rest.index(line) + 1:]

    def test_custom_lists_and_changelog_paths(self):
        os.rename(os.path.join(self.repo, "lists"), os.path.join(self.repo, "exports"))
        rc = rr.main(["--repo", self.repo, "--lists", "exports", "--changelog-file", "HISTORY.md"])
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.exists(os.path.join(self.repo, "HISTORY.md")))
        self.assertIn("[Diff report](changelog/v1.1/diff.html)",
                      _read(os.path.join(self.repo, "HISTORY.md")))


if __name__ == "__main__":
    unittest.main()
