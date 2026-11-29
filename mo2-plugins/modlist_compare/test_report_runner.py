"""Tests for report_runner (vendors the tool modules first, no Qt/mobase)."""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(os.path.dirname(_PLUGIN_DIR))
sys.path.insert(0, os.path.dirname(_PLUGIN_DIR))   # mo2-plugins/
sys.path.insert(0, os.path.join(_REPO_ROOT, "tools"))

import package_plugin

package_plugin.vendor()  # report_runner needs a populated _vendor/

from modlist_compare import report_runner

EXAMPLES_LISTS = os.path.join(_REPO_ROOT, "examples", "lists")
OLD_LIST = os.path.join(EXAMPLES_LISTS, "Example List 1.0.json")
NEW_LIST = os.path.join(EXAMPLES_LISTS, "Example List 1.1.json")


def _side(path):
    """Load a JSON-only side: the example's sidecars are deliberately left
    behind by copying the JSON into a temp dir first."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = shutil.copy(path, tmp)
        return report_runner.load_side_from_file(copy)


# A rendered coverage row looks like:
#   <div class="mod-row mod-ignored" data-names="sky idles">
# The class list is the state-dependent part; "mod-ignored" also appears in the
# report's inlined CSS/JS, so tests must key on this markup, not on the bare word.
_ROW_RE = re.compile(r'<div class="mod-row ([^"]*)"[^>]*data-names="([^"]*)"')


def _row_classes(html, mod_name):
    """Class list of the rendered coverage row for mod_name (None if absent)."""
    for classes, names in _ROW_RE.findall(html):
        if mod_name.lower() in names.lower().split("\n"):
            return classes.split()
    return None


class TestLoadSideFromFile(unittest.TestCase):
    def test_loads_name_and_data(self):
        side = _side(OLD_LIST)
        self.assertEqual(side.name, "Example List 1.0")
        self.assertFalse(side.from_profile)
        self.assertTrue(isinstance(side.data, list) and side.data)

    def test_rejects_non_list_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "bad.json")
            with open(bad, "w", encoding="utf-8") as f:
                json.dump({"not": "a modlist"}, f)
            with self.assertRaises(ValueError):
                report_runner.load_side_from_file(bad)


class TestRunReports(unittest.TestCase):
    def test_writes_all_three_reports_with_cli_naming(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(
                _side(NEW_LIST), _side(OLD_LIST),
                ["coverage", "diff", "changelog"], tmp, save_exports=False,
            )
            self.assertEqual(result.errors, [])
            rel = sorted(os.path.relpath(p, tmp) for p in result.written)
            self.assertEqual(rel, [
                os.path.join("Example List 1.0", "Example List 1.1.changelog.md"),
                os.path.join("Example List 1.0", "Example List 1.1.coverage.html"),
                os.path.join("Example List 1.0", "Example List 1.1.diff.html"),
            ])
            # inside the temp dir's lifetime: the files still exist here
            for p in result.written:
                self.assertTrue(os.path.getsize(p) > 0)

    def _coverage_html(self, ignored_names=None):
        """Render coverage (1.1 vs 1.0) with an optional per-target ignore file."""
        with tempfile.TemporaryDirectory() as tmp:
            if ignored_names is not None:
                target_dir = os.path.join(tmp, "Example List 1.0")
                os.makedirs(target_dir)
                with open(os.path.join(target_dir, ".coverage-ignore.txt"), "w",
                          encoding="utf-8") as f:
                    f.write("\n".join(ignored_names) + "\n")
            result = report_runner.run_reports(
                _side(NEW_LIST), _side(OLD_LIST), ["coverage"], tmp,
                save_exports=False,
            )
            self.assertEqual(result.errors, [])
            with open(result.written[0], encoding="utf-8") as f:
                return f.read()

    def test_coverage_ignores_nothing_without_an_ignore_file(self):
        # Baseline: Sky Idles is source-only, so it renders as an Add, not Ignored.
        classes = _row_classes(self._coverage_html(), "Sky Idles")
        self.assertIsNotNone(classes, "Sky Idles row missing from coverage report")
        self.assertNotIn("mod-ignored", classes)

    def test_coverage_reads_ignore_file(self):
        html = self._coverage_html(["Sky Idles"])
        # State-dependent: the ignored mod's own row must carry the class.
        self.assertEqual(_row_classes(html, "Sky Idles"), ["mod-ignored"])
        # And only that mod — a blanket class change would fail here.
        self.assertNotIn("mod-ignored", _row_classes(html, "Timing is Everything"))

    def test_saves_live_export(self):
        live = _side(NEW_LIST)
        live.from_profile = True
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(
                live, _side(OLD_LIST), ["changelog"], tmp, save_exports=True,
            )
            saved = os.path.join(tmp, "Example List 1.1.json")
            self.assertIn(saved, result.written)
            round_trip = report_runner.load_side_from_file(saved)
            # Live sides only: the file-loaded side must NOT be re-exported.
            not_saved = os.path.join(tmp, "Example List 1.0.json")
            self.assertNotIn(not_saved, result.written)
            self.assertFalse(os.path.exists(not_saved))
            self.assertEqual(len(result.written), 2)  # changelog + one export
        self.assertEqual(round_trip.data, live.data)
        self.assertEqual(result.errors, [])

    def test_saves_live_export_into_a_not_yet_created_dest_dir(self):
        # Only the report writes create dest_dir; when every report fails, the
        # live export must still land (dest_dir created by the export branch).
        live = _side(NEW_LIST)
        live.from_profile = True
        boom = mock.Mock(side_effect=RuntimeError("boom"))
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "fresh")  # deliberately does not exist yet
            with mock.patch.object(report_runner.generate_changelog, "generate", boom):
                result = report_runner.run_reports(
                    live, _side(OLD_LIST), ["changelog"], dest, save_exports=True,
                )
            saved = os.path.join(dest, "Example List 1.1.json")
            self.assertEqual(result.written, [saved])
            self.assertTrue(os.path.getsize(saved) > 0)
            self.assertEqual(result.errors, ["changelog: boom"])

    def test_generator_failure_is_collected_and_later_reports_still_run(self):
        # A real generator blows up on the FIRST requested type; the second must
        # still be produced, proving the loop continues past a failure.
        boom = mock.Mock(side_effect=RuntimeError("boom"))
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(report_runner.generate_coverage, "generate", boom):
                result = report_runner.run_reports(
                    _side(NEW_LIST), _side(OLD_LIST), ["coverage", "diff"], tmp,
                    save_exports=False,
                )
            self.assertTrue(boom.called)
            self.assertEqual(result.errors, ["coverage: boom"])
            self.assertEqual(len(result.written), 1)
            self.assertTrue(result.written[0].endswith(".diff.html"))
            self.assertTrue(os.path.getsize(result.written[0]) > 0)
            # The failed report left no partial file behind.
            self.assertFalse(os.path.exists(os.path.join(
                tmp, "Example List 1.0", "Example List 1.1.coverage.html")))

    def test_unknown_report_type_is_collected_not_fatal(self):
        # Bad type first, so a following good type proves loop continuation.
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(
                _side(NEW_LIST), _side(OLD_LIST), ["nonsense", "diff"], tmp,
                save_exports=False,
            )
            self.assertEqual(len(result.written), 1)
            self.assertTrue(result.written[0].endswith(".diff.html"))
        self.assertEqual(len(result.errors), 1)
        self.assertIn("nonsense", result.errors[0])


class RunReportsProgressTest(unittest.TestCase):
    def test_progress_monotonic_labeled_and_complete(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(
                _side(OLD_LIST), _side(NEW_LIST), ["coverage", "changelog"], tmp,
                save_exports=False,
                progress=lambda fraction, message: calls.append((fraction, message)),
            )
        self.assertEqual(result.errors, [])
        self.assertFalse(result.cancelled)
        fractions = [f for f, _m in calls]
        self.assertEqual(fractions, sorted(fractions))
        self.assertEqual(fractions[-1], 1.0)
        messages = {m for _f, m in calls}
        self.assertIn("Generating coverage… (1 of 2)", messages)
        self.assertIn("Generating changelog… (2 of 2)", messages)

    def test_cancel_keeps_earlier_reports_skips_rest_and_exports(self):
        def cancel_on_changelog(fraction, message):
            if "changelog" in message:
                raise report_runner.Cancelled()
        live = report_runner.ListSide(
            name="Live Profile", data=_side(OLD_LIST).data, from_profile=True,
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(
                live, _side(NEW_LIST), ["coverage", "changelog"], tmp,
                save_exports=True, progress=cancel_on_changelog,
            )
            self.assertTrue(result.cancelled)
            self.assertEqual(result.errors, [])
            self.assertEqual(len(result.written), 1)
            self.assertTrue(result.written[0].endswith("Live Profile.coverage.html"))
            self.assertFalse(
                os.path.exists(os.path.join(tmp, "Live Profile.json"))
            )


class TestCancelEveryReportType(unittest.TestCase):
    def test_cancel_on_second_call_discards_report(self):
        for rtype in ("coverage", "diff", "changelog"):
            with self.subTest(rtype=rtype):
                calls = []

                def cancel_on_second_call(fraction, message):
                    calls.append(fraction)
                    if len(calls) == 2:
                        raise report_runner.Cancelled()

                with tempfile.TemporaryDirectory() as tmp:
                    result = report_runner.run_reports(
                        _side(NEW_LIST), _side(OLD_LIST), [rtype], tmp,
                        save_exports=False, progress=cancel_on_second_call,
                    )
                    self.assertTrue(result.cancelled)
                    self.assertEqual(result.written, [])
                    self.assertEqual(result.errors, [])
                    leftovers = [
                        n for _r, _d, files in os.walk(tmp) for n in files
                    ]
                    self.assertEqual(leftovers, [])

    def test_post_generation_checkpoint_is_the_last_call(self):
        # With a single report the final call must be the 1.0 checkpoint
        # that follows generation, for every type.
        for rtype in ("coverage", "diff", "changelog"):
            with self.subTest(rtype=rtype):
                calls = []
                with tempfile.TemporaryDirectory() as tmp:
                    report_runner.run_reports(
                        _side(NEW_LIST), _side(OLD_LIST), [rtype], tmp,
                        save_exports=False,
                        progress=lambda f, m: calls.append(f),
                    )
                self.assertEqual(calls[-1], 1.0)
                self.assertEqual(calls, sorted(calls))


class TestRebase(unittest.TestCase):
    def test_rebase_writes_cli_named_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(
                _side(NEW_LIST), _side(OLD_LIST), ["rebase"], tmp,
                save_exports=False, base=_side(OLD_LIST),
            )
            self.assertEqual(result.errors, [])
            self.assertEqual(result.written, [os.path.join(
                tmp, "Example List 1.0",
                "Example List 1.1 (from Example List 1.0).rebase.html")])
            self.assertTrue(os.path.getsize(result.written[0]) > 0)

    def test_cancel_after_rebase_generates_discards_report_and_exports(self):
        # Base mode reports no sub-progress, so the only post-generation
        # cancellation point is the checkpoint after generate() returns.
        calls = []

        def cancel_on_second_call(fraction, message):
            calls.append((fraction, message))
            if len(calls) == 2:
                raise report_runner.Cancelled()

        live = report_runner.ListSide(
            name="Live Profile", data=_side(NEW_LIST).data, from_profile=True,
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(
                live, _side(OLD_LIST), ["rebase"], tmp,
                save_exports=True, base=_side(OLD_LIST),
                progress=cancel_on_second_call,
            )
            self.assertGreaterEqual(len(calls), 2)
            self.assertTrue(result.cancelled)
            self.assertEqual(result.written, [])
            self.assertEqual(result.errors, [])
            leftovers = [
                name for _root, _dirs, files in os.walk(tmp) for name in files
            ]
            self.assertEqual(leftovers, [])

    def test_rebase_without_base_is_an_error_and_other_reports_still_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(
                _side(NEW_LIST), _side(OLD_LIST), ["rebase", "changelog"], tmp,
                save_exports=False, base=None,
            )
            self.assertEqual(
                result.errors, ["rebase: a previous-base list is required"])
            self.assertEqual(len(result.written), 1)
            self.assertTrue(result.written[0].endswith(".changelog.md"))

    def _rebase_html(self, ignored_names=None):
        """Render rebase (1.1 vs 1.0, base 1.0) with an optional ignore file."""
        with tempfile.TemporaryDirectory() as tmp:
            if ignored_names is not None:
                target_dir = os.path.join(tmp, "Example List 1.0")
                os.makedirs(target_dir)
                with open(os.path.join(target_dir, ".coverage-ignore.txt"), "w",
                          encoding="utf-8") as f:
                    f.write("\n".join(ignored_names) + "\n")
            result = report_runner.run_reports(
                _side(NEW_LIST), _side(OLD_LIST), ["rebase"], tmp,
                save_exports=False, base=_side(OLD_LIST),
            )
            self.assertEqual(result.errors, [])
            with open(result.written[0], encoding="utf-8") as f:
                return f.read()

    def test_rebase_reads_ignore_file(self):
        baseline = _row_classes(self._rebase_html(), "Sky Idles")
        self.assertIsNotNone(baseline, "Sky Idles row missing from rebase report")
        self.assertNotIn("mod-ignored", baseline)
        html = self._rebase_html(["Sky Idles"])
        self.assertEqual(_row_classes(html, "Sky Idles"), ["mod-ignored"])
        self.assertNotIn("mod-ignored", _row_classes(html, "Dear Diary Dark Mode"))

    def test_save_exports_writes_every_profile_side(self):
        data = _side(OLD_LIST).data
        a = report_runner.ListSide("Base", data, from_profile=True)
        b = report_runner.ListSide("Custom", data, from_profile=True)
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(
                a, b, [], tmp, save_exports=True)
            self.assertEqual(result.errors, [])
            for name in ("Base.json", "Custom.json"):
                self.assertTrue(os.path.exists(os.path.join(tmp, name)))


class TestValidateRun(unittest.TestCase):
    def test_same_name_on_both_sides(self):
        msg = report_runner.validate_run(
            report_runner.ListSide("Same", []),
            report_runner.ListSide("same", []), ["diff"])
        self.assertIn("same name", msg)

    def test_rebase_requires_a_base(self):
        msg = report_runner.validate_run(
            report_runner.ListSide("A", []),
            report_runner.ListSide("B", []), ["rebase"], base=None)
        self.assertIn("previous base", msg)

    def _rebase_save(self, base_name, profile_name, save_exports,
                     profile_side=1):
        base = report_runner.ListSide(base_name, [])
        profile = report_runner.ListSide(profile_name, [], from_profile=True)
        other = report_runner.ListSide("Other", [])
        sides = (profile, other) if profile_side == 1 else (other, profile)
        return report_runner.validate_run(
            *sides, ["rebase"], base=base, save_exports=save_exports)

    def test_rebase_refused_when_export_would_overwrite_base(self):
        for side in (1, 2):
            msg = self._rebase_save("Nord", "Nord", True, profile_side=side)
            self.assertIn("previous base", msg)
            self.assertIn("Save profile exports", msg)

    def test_rebase_name_clash_is_case_insensitive(self):
        msg = self._rebase_save("nord", "NORD", True)
        self.assertIn("previous base", msg)

    def test_rebase_name_clash_allowed_when_not_saving_exports(self):
        self.assertIsNone(self._rebase_save("Nord", "Nord", False))

    def test_rebase_allowed_when_names_differ(self):
        self.assertIsNone(self._rebase_save("Nord Old", "Nord", True))

    def test_name_clash_ignored_without_rebase(self):
        base = report_runner.ListSide("Nord", [])
        profile = report_runner.ListSide("Nord", [], from_profile=True)
        self.assertIsNone(report_runner.validate_run(
            profile, report_runner.ListSide("Other", []), ["diff"],
            base=base, save_exports=True))

    def test_valid_run_is_none(self):
        self.assertIsNone(report_runner.validate_run(
            report_runner.ListSide("A", []),
            report_runner.ListSide("B", []), ["diff"]))


class TestFilterEnabled(unittest.TestCase):
    @staticmethod
    def _items():
        return [
            {"type": "separator", "modName": "Sep", "order": 0, "active": True},
            {"modName": "On", "order": 1, "active": True},
            {"modName": "Off", "order": 2, "active": False},
            {"modName": "NoKey", "order": 3},
            {"type": "separator", "modName": "Sep2", "order": 4, "active": True},
            {"modName": "Off2", "order": 5, "active": False},
            {"modName": "Last", "order": 6, "active": True},
        ]

    def test_drops_only_explicitly_inactive(self):
        out = report_runner.filter_enabled(self._items())
        self.assertEqual(
            [i["modName"] for i in out],
            ["Sep", "On", "NoKey", "Sep2", "Last"],
        )

    def test_keeps_separator_even_if_marked_inactive(self):
        data = [{"type": "separator", "modName": "S", "order": 0, "active": False}]
        self.assertEqual(len(report_runner.filter_enabled(data)), 1)

    def test_missing_or_non_false_active_kept(self):
        data = [
            {"modName": "a", "order": 0},
            {"modName": "b", "order": 1, "active": None},
            {"modName": "c", "order": 2, "active": 0},
        ]
        self.assertEqual(len(report_runner.filter_enabled(data)), 3)

    def test_input_not_mutated(self):
        data = self._items()
        snapshot = json.loads(json.dumps(data))
        out = report_runner.filter_enabled(data)
        self.assertEqual(data, snapshot)
        self.assertIsNot(out, data)
        for item in out:
            self.assertFalse(any(item is orig for orig in data))

    def test_order_renumbered_contiguously(self):
        out = report_runner.filter_enabled(self._items())
        self.assertEqual([i["order"] for i in out], list(range(len(out))))

    def test_empty(self):
        self.assertEqual(report_runner.filter_enabled([]), [])


def _lo_side(name, loadorder, plugins_txt=None, from_profile=False):
    data = _side(OLD_LIST).data
    return report_runner.ListSide(
        name, data, from_profile=from_profile,
        loadorder=loadorder, plugins_txt=plugins_txt)


class TestLoadOrderReport(unittest.TestCase):
    def test_loadorder_report_written_with_expected_name(self):
        old = _lo_side("Old", "A.esp\nB.esp\n", "*A.esp\n*B.esp\n")
        new = _lo_side("New", "B.esp\nA.esp\n")
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(
                old, new, ["loadorder"], tmp, save_exports=False)
            self.assertEqual(result.errors, [])
            self.assertEqual(
                [os.path.relpath(p, tmp) for p in result.written],
                [os.path.join("New", "Old.loadorder.html")])
            self.assertTrue(os.path.getsize(result.written[0]) > 0)

    def test_empty_plugins_txt_means_empty_active_set_not_unknown(self):
        old = _lo_side("Old", "A.esp\n", "")
        new = _lo_side("New", "A.esp\n", "")
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(
                old, new, ["loadorder"], tmp, save_exports=False)
            self.assertEqual(result.errors, [])
            with open(result.written[0], encoding="utf-8") as f:
                html = f.read()
        # Known (empty) activation keeps the Active-only filter enabled and
        # marks every plugin inactive.
        self.assertNotIn('id="f-active" disabled', html)
        self.assertIn('data-active="0"', html)

    def test_loadorder_without_data_reports_error_and_others_still_run(self):
        old = _lo_side("Old", "A.esp\n")
        new = _lo_side("New", None)
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(
                old, new, ["loadorder", "changelog"], tmp, save_exports=False)
            self.assertEqual(len(result.errors), 1)
            self.assertIn("New: no load order data", result.errors[0])
            self.assertTrue(result.errors[0].startswith("loadorder:"))
            self.assertEqual(len(result.written), 1)
            self.assertTrue(result.written[0].endswith(".changelog.md"))

    def test_load_side_from_file_reads_sidecars(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "L 1.0.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(_side(OLD_LIST).data, f)
            with open(os.path.join(tmp, "L 1.0.loadorder.txt"), "w",
                      encoding="utf-8", newline="") as f:
                f.write("A.esp\nB.esp\n")
            with open(os.path.join(tmp, "L 1.0.plugins.txt"), "w",
                      encoding="utf-8", newline="") as f:
                f.write("*A.esp\n")
            side = report_runner.load_side_from_file(path)
            self.assertEqual(side.loadorder, "A.esp\nB.esp\n")
            self.assertEqual(side.plugins_txt, "*A.esp\n")
        bare = _side(OLD_LIST)
        self.assertIsNone(bare.loadorder)
        self.assertIsNone(bare.plugins_txt)
        # The committed example ships a loadorder sidecar but no plugins.txt.
        example = report_runner.load_side_from_file(OLD_LIST)
        self.assertEqual(example.loadorder.splitlines()[:2], ["Skyrim.esm", "Update.esm"])
        self.assertIsNone(example.plugins_txt)

    def test_unreadable_sidecar_keeps_json_side_and_other_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("Old", "New"):
                with open(os.path.join(tmp, name + ".json"), "w",
                          encoding="utf-8") as f:
                    json.dump(_side(OLD_LIST).data, f)
                with open(os.path.join(tmp, name + ".loadorder.txt"), "w",
                          encoding="utf-8", newline="") as f:
                    f.write("A.esp\n")
            real = report_runner.modlist_utils.read_text_lenient

            def flaky(path):
                if "New.loadorder" in path:
                    raise PermissionError("locked")
                return real(path)

            with mock.patch.object(
                    report_runner.modlist_utils, "read_text_lenient", flaky):
                old = report_runner.load_side_from_file(
                    os.path.join(tmp, "Old.json"))
                new = report_runner.load_side_from_file(
                    os.path.join(tmp, "New.json"))
            self.assertEqual(old.loadorder, "A.esp\n")
            self.assertIsNone(old.loadorder_error)
            self.assertIsNone(new.loadorder)
            self.assertIn("locked", new.loadorder_error)
            self.assertTrue(new.data)
            out = os.path.join(tmp, "out")
            result = report_runner.run_reports(
                old, new, ["loadorder", "changelog"], out, save_exports=False)
            self.assertEqual(len(result.errors), 1)
            self.assertTrue(result.errors[0].startswith("loadorder:"))
            self.assertIn("New: could not read load order:", result.errors[0])
            self.assertIn("locked", result.errors[0])
            self.assertEqual(len(result.written), 1)
            self.assertTrue(result.written[0].endswith(".changelog.md"))

    def test_save_exports_writes_sidecars_for_profile_sides(self):
        a = _lo_side("Base", "A.esp\r\nB.esp\r\n", "*A.esp\r\n",
                     from_profile=True)
        b = _lo_side("Custom", "A.esp\n", None, from_profile=True)
        c = _lo_side("FileSide", "Z.esp\n", None, from_profile=False)
        with tempfile.TemporaryDirectory() as tmp:
            result = report_runner.run_reports(a, b, [], tmp, save_exports=True)
            self.assertEqual(result.errors, [])
            base_lo = os.path.join(tmp, "Base.loadorder.txt")
            self.assertIn(base_lo, result.written)
            self.assertIn(os.path.join(tmp, "Base.plugins.txt"), result.written)
            self.assertIn(os.path.join(tmp, "Custom.loadorder.txt"), result.written)
            self.assertFalse(os.path.exists(os.path.join(tmp, "Custom.plugins.txt")))
            with open(base_lo, "rb") as f:
                self.assertEqual(f.read(), b"A.esp\r\nB.esp\r\n")
            result = report_runner.run_reports(c, b, [], tmp, save_exports=True)
            self.assertFalse(os.path.exists(os.path.join(tmp, "FileSide.loadorder.txt")))


if __name__ == "__main__":
    unittest.main()
