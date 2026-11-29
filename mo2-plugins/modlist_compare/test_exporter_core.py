"""Tests for exporter_core's pure helpers (no mobase/PyQt6 required)."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modlist_compare import exporter_core


class TestFindCategoryNames(unittest.TestCase):
    class _Org:
        def __init__(self, base):
            self._base = base

        def basePath(self):
            return self._base

    def test_reads_categories_dat(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "categories.dat"), "w", encoding="utf-8") as f:
                f.write("1|Animations|2|0\n")
            self.assertEqual(exporter_core.find_category_names(self._Org(d)),
                             {"1": "Animations"})

    def test_missing_file_or_api_error_is_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(exporter_core.find_category_names(self._Org(d)), {})
        self.assertEqual(exporter_core.find_category_names(object()), {})


class TestTagHelpers(unittest.TestCase):
    def test_strip_tags(self):
        self.assertEqual(exporter_core.strip_tags("[NoDelete] Awesome Mod"), "Awesome Mod")
        self.assertEqual(
            exporter_core.strip_tags("[A] [B] Mod Name"), "Mod Name"
        )
        self.assertEqual(exporter_core.strip_tags("Plain Mod"), "Plain Mod")

    def test_extract_tags(self):
        self.assertEqual(exporter_core.extract_tags("[A] [B] Mod"), ["A", "B"])
        self.assertEqual(exporter_core.extract_tags("Plain"), [])


class TestSanitizeFilename(unittest.TestCase):
    def test_unsafe_chars_replaced(self):
        self.assertEqual(exporter_core.sanitize_filename('My<List>: v1?'), "My_List__ v1_")

    def test_empty_falls_back(self):
        self.assertEqual(exporter_core.sanitize_filename(""), "modlist_export")


class TestReadMetaIni(unittest.TestCase):
    def test_reads_general_and_installed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "meta.ini"), "w", encoding="utf-8") as f:
                f.write(
                    "[General]\nmodid=123\nversion=1.2\nnewestVersion=1.3\n"
                    "category=4\ninstallationFile=Mod-1-2.7z\n"
                    "[installedFiles]\nsize=1\n1\\modid=123\n1\\fileid=456\n"
                )
            general, installed = exporter_core.read_meta_ini(tmp)
        self.assertEqual(general["modid"], "123")
        self.assertEqual(general["version"], "1.2")
        self.assertEqual(installed["size"], 1)
        self.assertEqual(installed["files"][0], {"modid": "123", "fileid": "456"})

    def test_percent_in_values_is_read_literally(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "meta.ini"), "w", encoding="utf-8") as f:
                f.write("[General]\nmodid=77\ninstallationFile=100% Texture.7z\n")
            general, _installed = exporter_core.read_meta_ini(tmp)
        self.assertEqual(general["modid"], "77")
        self.assertEqual(general["installationFile"], "100% Texture.7z")

    def test_missing_meta_ini(self):
        with tempfile.TemporaryDirectory() as tmp:
            general, installed = exporter_core.read_meta_ini(tmp)
        self.assertEqual(general, {})
        self.assertEqual(installed, {})


class TestGetPluginFiles(unittest.TestCase):
    def test_finds_and_sorts_plugins(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("b.esp", "a.ESM", "readme.txt", "c.esl"):
                open(os.path.join(tmp, name), "w").close()
            self.assertEqual(
                exporter_core.get_plugin_files(tmp), ["a.ESM", "b.esp", "c.esl"]
            )

    def test_missing_dir(self):
        self.assertEqual(exporter_core.get_plugin_files("Z:\\does\\not\\exist"), [])


class TestParseModlistTxt(unittest.TestCase):
    def test_skips_header_blanks_unmanaged_and_reads_state(self):
        text = "# header\r\n+Mod A\r\n-Mod B\r\n*DLC\r\n\r\n+Sep_separator\r\n+Ünïcode\r\n"
        self.assertEqual(
            exporter_core.parse_modlist_txt(text),
            [("Mod A", True), ("Mod B", False), ("Sep_separator", True), ("Ünïcode", True)],
        )


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


class TestExportProfileFromFiles(unittest.TestCase):
    def _make(self, tmp, modlist_text, folders):
        mods = os.path.join(tmp, "mods")
        prof = os.path.join(tmp, "profiles", "P")
        os.makedirs(mods)
        os.makedirs(prof)
        for name in folders:
            os.makedirs(os.path.join(mods, name))
        _write(os.path.join(prof, "modlist.txt"), modlist_text)
        return prof, mods

    def test_order_separator_flags_and_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(
                tmp, "+Mod A\n-Mod B\n+Sep_separator\n", ["Mod A", "Sep_separator"]
            )
            _write(os.path.join(mods, "Mod A", "meta.ini"), "[General]\nmodid=5\n")
            _write(os.path.join(mods, "Mod A", "a.esp"), "")
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["type"], "separator")
        self.assertEqual(items[0]["separatorName"], "Sep")
        self.assertEqual(items[0]["order"], 0)
        self.assertEqual(items[1]["type"], "mod")
        self.assertEqual(items[1]["id"], 5)
        self.assertEqual(items[1]["separatorName"], "Sep")
        self.assertEqual(items[1]["plugins"], ["a.esp"])
        self.assertIs(items[1]["active"], True)
        self.assertEqual(items[1]["order"], 1)

    def test_percent_in_meta_ini_keeps_the_modid(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(tmp, "+Mod A\n", ["Mod A"])
            _write(
                os.path.join(mods, "Mod A", "meta.ini"),
                "[General]\nmodid=77\ninstallationFile=100% Texture.7z\n",
            )
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual(items[0]["id"], 77)

    def test_separator_suffix_is_case_sensitive_like_the_live_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(
                tmp, "+Tools_SEPARATOR\n+X_separator\n",
                ["Tools_SEPARATOR", "X_separator"],
            )
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual([i["type"] for i in items], ["separator", "mod"])
        self.assertEqual(items[0]["separatorName"], "X")
        self.assertEqual(items[1]["modName"], "Tools_SEPARATOR")

    def test_mod_without_modid_uses_clean_name_as_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(tmp, "-[Tag] Plain\n", ["[Tag] Plain"])
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual(items[0]["id"], "Plain")
        self.assertEqual(items[0]["tags"], ["Tag"])
        self.assertIs(items[0]["active"], False)

    def test_empty_profile_returns_empty_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(tmp, "# This file was automatically generated\n", [])
            self.assertEqual(exporter_core.export_profile_from_files(prof, mods), [])

    def test_utf8_bom_does_not_drop_the_first_entry(self):
        # MO2 writes modlist.txt without a BOM, but editors add one; the first
        # line in the file is the lowest-priority (last-exported) entry.
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(tmp, "", ["Mod A", "Mod B"])
            with open(os.path.join(prof, "modlist.txt"), "wb") as f:
                f.write("﻿+Mod A\n+Mod B\n".encode("utf-8"))
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual([i["modName"] for i in items], ["Mod B", "Mod A"])

    def test_unlisted_folders_are_appended_disabled_sorted_casefold(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(
                tmp, "+Mod A\n", ["Mod A", "zebra", "Apple", "beta"]
            )
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual(
            [i["modName"] for i in items], ["Mod A", "Apple", "beta", "zebra"]
        )
        self.assertIs(items[0]["active"], True)
        self.assertTrue(all(i["active"] is False for i in items[1:]))

    def test_listed_disabled_mod_is_not_duplicated(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(tmp, "-Mod A\n", ["Mod A"])
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual([i["modName"] for i in items], ["Mod A"])

    def test_listed_name_matches_folder_case_insensitively(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "Probe"))
            if not os.path.isdir(os.path.join(tmp, "probe")):
                self.skipTest("case-sensitive filesystem")
            prof, mods = self._make(tmp, "+mod a\n", ["Mod A", "Zed"])
            items = exporter_core.export_profile_from_files(prof, mods)
        names = [i["modName"].casefold() for i in items]
        self.assertEqual(names.count("mod a"), 1)
        self.assertEqual(names[-1], "zed")

    def test_listed_mod_plus_unlisted_folder_has_no_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(tmp, "+Mod A\n", ["Mod A", "Zed"])
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual([i["modName"] for i in items], ["Mod A", "Zed"])

    def test_unlisted_backup_folders_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(
                tmp, "+Mod A\n",
                ["Mod A", "My Mod_backup1", "Other backup", "Thing_backup"],
            )
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual([i["modName"] for i in items], ["Mod A"])

    def test_backup_rule_is_case_sensitive_and_anchored(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(
                tmp, "+Mod A\n", ["Mod A", "My Mod Backup1", "backup tools"]
            )
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual(
            [i["modName"] for i in items],
            ["Mod A", "backup tools", "My Mod Backup1"],
        )

    def test_listed_backup_named_entry_is_still_exported(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(tmp, "+Mod_backup2\n", ["Mod_backup2"])
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual([i["modName"] for i in items], ["Mod_backup2"])
        self.assertIs(items[0]["active"], True)

    def test_dot_folders_and_plain_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(tmp, "+Mod A\n", ["Mod A", ".hidden"])
            _write(os.path.join(mods, "stray.txt"), "x")
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual([i["modName"] for i in items], ["Mod A"])

    def test_unlisted_separator_and_contiguous_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof, mods = self._make(
                tmp, "+Mod A\n", ["Mod A", "beta", "Z_separator", "zed"]
            )
            items = exporter_core.export_profile_from_files(prof, mods)
        self.assertEqual([i["order"] for i in items], list(range(len(items))))
        self.assertEqual(
            [(i["type"], i["displayName"]) for i in items],
            [("mod", "Mod A"), ("mod", "beta"),
             ("separator", "Z_separator"), ("mod", "zed")],
        )
        self.assertEqual(items[1]["separatorName"], "Unsectioned")
        self.assertEqual(items[3]["separatorName"], "Z")
        self.assertIs(items[3]["active"], False)


class _FakeMod:
    def __init__(self, path, nexus_id, separator):
        self._path, self._id, self._sep = path, nexus_id, separator

    def isSeparator(self):
        return self._sep

    def nexusId(self):
        return self._id

    def absolutePath(self):
        return self._path


class _FakeModList:
    def __init__(self, names, states):
        self._names, self._states = names, states

    def allModsByProfilePriority(self):
        return list(self._names)

    def state(self, name):
        return self._states[name]


class _FakeLiveOrg:
    """Reads one synthetic mods folder the way MO2 would for the live profile."""

    def __init__(self, mods_path, top_to_bottom, enabled):
        states = {n: (2 if enabled[n] else 0) for n in top_to_bottom}
        self._modlist = _FakeModList(top_to_bottom, states)
        self._mods = {}
        for name in top_to_bottom:
            path = os.path.join(mods_path, name)
            nexus_id = exporter_core._modid_from_meta(path)
            self._mods[name] = _FakeMod(
                path, nexus_id, name.endswith("_separator"))

    def modList(self):
        return self._modlist

    def getMod(self, name):
        return self._mods.get(name)


class TestLiveFileParity(unittest.TestCase):
    """export_modlist (live) and export_profile_from_files agree on one folder."""

    def test_same_items_for_the_same_synthetic_profile(self):
        from unittest import mock
        import types
        stub = types.SimpleNamespace(
            ModState=types.SimpleNamespace(ACTIVE=2))
        top_to_bottom = [
            "Core_separator", "[Fix] Alpha Mod", "Beta Mod",
            "Extras_separator", "Gamma Mod",
        ]
        enabled = {
            "Core_separator": True, "[Fix] Alpha Mod": True,
            "Beta Mod": False, "Extras_separator": True, "Gamma Mod": True,
        }
        with tempfile.TemporaryDirectory() as tmp:
            mods = os.path.join(tmp, "mods")
            prof = os.path.join(tmp, "profiles", "P")
            os.makedirs(prof)
            for name in top_to_bottom:
                os.makedirs(os.path.join(mods, name))
            _write(os.path.join(mods, "[Fix] Alpha Mod", "meta.ini"),
                   "[General]\nmodid=77\nversion=1.0\n"
                   "installationFile=Alpha-77.7z\n"
                   "[installedFiles]\nsize=1\n1\\modid=77\n1\\fileid=9\n")
            _write(os.path.join(mods, "[Fix] Alpha Mod", "alpha.esp"), "")
            _write(os.path.join(mods, "Gamma Mod", "gamma.esl"), "")
            # modlist.txt lists highest priority FIRST (reverse of top-to-bottom).
            lines = [("+" if enabled[n] else "-") + n
                     for n in reversed(top_to_bottom)]
            _write(os.path.join(prof, "modlist.txt"), "\n".join(lines) + "\n")

            org = _FakeLiveOrg(mods, top_to_bottom, enabled)
            with mock.patch.dict(sys.modules, {"mobase": stub}):
                live = exporter_core.export_modlist(org)
            from_files = exporter_core.export_profile_from_files(prof, mods)

        self.assertEqual(live, from_files)
        # Guard against a vacuous pass.
        self.assertEqual(len(live), 5)
        self.assertEqual(live[1]["id"], 77)
        self.assertIs(live[2]["active"], False)


class _Prof:
    def __init__(self, path):
        self._p = path

    def absolutePath(self):
        return self._p


class _FullOrg:
    def __init__(self, path):
        self._path = path

    def profileNames(self):
        return ["Active", "Other"]

    def profileName(self):
        return "Active"

    def getProfile(self, name):
        return _Prof(self._path)


class _BareOrg:
    def __init__(self, profile_path):
        self._pp = profile_path

    def profileName(self):
        return "Active"

    def profilePath(self):
        return self._pp

    def modsPath(self):
        return "unused"


class TestProfileListing(unittest.TestCase):
    def test_full_api(self):
        org = _FullOrg("X:/p/Active")
        self.assertEqual(exporter_core.list_profiles(org), ["Active", "Other"])
        self.assertEqual(exporter_core.active_profile_name(org), "Active")
        self.assertEqual(exporter_core.profile_dir(org, "Active"), "X:/p/Active")

    def test_fallback_scans_profiles_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "profiles")
            for name in ("Active", "Other"):
                os.makedirs(os.path.join(root, name))
                _write(os.path.join(root, name, "modlist.txt"), "")
            os.makedirs(os.path.join(root, "Stray"))
            org = _BareOrg(os.path.join(root, "Active"))
            self.assertEqual(exporter_core.list_profiles(org), ["Active", "Other"])
            self.assertEqual(
                exporter_core.profile_dir(org, "Other"), os.path.join(root, "Other")
            )

    def test_export_profile_active_uses_live_export(self):
        from unittest import mock
        org = _BareOrg("whatever")
        with mock.patch.object(exporter_core, "export_modlist", return_value=["live"]) as m:
            self.assertEqual(exporter_core.export_profile(org, "active"), ["live"])
        m.assert_called_once_with(org)


class TestExportLoadorderSidecars(unittest.TestCase):
    def _profile(self, tmp, loadorder=b"*A.esp\r\n*B.esp\r\n", plugins=b"A.esp\r\n"):
        prof = os.path.join(tmp, "profile")
        os.makedirs(prof)
        if loadorder is not None:
            with open(os.path.join(prof, "loadorder.txt"), "wb") as f:
                f.write(loadorder)
        if plugins is not None:
            with open(os.path.join(prof, "plugins.txt"), "wb") as f:
                f.write(plugins)
        return prof

    def _read(self, path):
        with open(path, "rb") as f:
            return f.read()

    def test_sidecars_copied_verbatim(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof = self._profile(tmp)
            json_path = os.path.join(tmp, "out", "List.json")
            os.makedirs(os.path.dirname(json_path))
            written = exporter_core.export_loadorder_sidecars(prof, json_path)
            lo = os.path.join(tmp, "out", "List.loadorder.txt")
            pl = os.path.join(tmp, "out", "List.plugins.txt")
            self.assertEqual(written, [lo, pl])
            self.assertEqual(self._read(lo), b"*A.esp\r\n*B.esp\r\n")
            self.assertEqual(self._read(pl), b"A.esp\r\n")

    def test_plugins_txt_optional(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof = self._profile(tmp, plugins=None)
            json_path = os.path.join(tmp, "List.json")
            written = exporter_core.export_loadorder_sidecars(prof, json_path)
            self.assertEqual(written, [os.path.join(tmp, "List.loadorder.txt")])
            self.assertFalse(os.path.exists(os.path.join(tmp, "List.plugins.txt")))

    def test_missing_loadorder_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof = self._profile(tmp, loadorder=None)
            json_path = os.path.join(tmp, "List.json")
            self.assertEqual(
                exporter_core.export_loadorder_sidecars(prof, json_path), []
            )
            self.assertEqual(sorted(os.listdir(tmp)), ["profile"])

    def test_existing_sidecars_untouched_when_profile_lacks_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof = self._profile(tmp, loadorder=None, plugins=None)
            json_path = os.path.join(tmp, "List.json")
            lo = os.path.join(tmp, "List.loadorder.txt")
            pl = os.path.join(tmp, "List.plugins.txt")
            for path, data in ((lo, b"old order\n"), (pl, b"*old\n")):
                with open(path, "wb") as f:
                    f.write(data)
            self.assertEqual(
                exporter_core.export_loadorder_sidecars(prof, json_path), []
            )
            self.assertEqual(self._read(lo), b"old order\n")
            self.assertEqual(self._read(pl), b"*old\n")

    def test_stale_plugins_sidecar_kept_when_only_plugins_txt_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof = self._profile(tmp, plugins=None)
            json_path = os.path.join(tmp, "List.json")
            pl = os.path.join(tmp, "List.plugins.txt")
            with open(pl, "wb") as f:
                f.write(b"*stale\n")
            written = exporter_core.export_loadorder_sidecars(prof, json_path)
            self.assertEqual(written, [os.path.join(tmp, "List.loadorder.txt")])
            self.assertEqual(self._read(pl), b"*stale\n")

    def test_existing_sidecars_overwritten_when_sources_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof = self._profile(tmp)
            json_path = os.path.join(tmp, "List.json")
            lo = os.path.join(tmp, "List.loadorder.txt")
            pl = os.path.join(tmp, "List.plugins.txt")
            for path in (lo, pl):
                with open(path, "wb") as f:
                    f.write(b"old\n")
            exporter_core.export_loadorder_sidecars(prof, json_path)
            self.assertEqual(self._read(lo), b"*A.esp\r\n*B.esp\r\n")
            self.assertEqual(self._read(pl), b"A.esp\r\n")

    def test_failure_collected_and_earlier_copies_kept(self):
        import shutil
        real_copy = shutil.copyfile

        def flaky(src, dest, *a, **kw):
            if dest.endswith(".plugins.txt"):
                raise PermissionError("locked")
            return real_copy(src, dest, *a, **kw)

        with tempfile.TemporaryDirectory() as tmp:
            prof = self._profile(tmp)
            json_path = os.path.join(tmp, "List.json")
            errors = []
            with mock.patch("shutil.copyfile", flaky):
                written = exporter_core.export_loadorder_sidecars(
                    prof, json_path, errors=errors)
            self.assertEqual(written, [os.path.join(tmp, "List.loadorder.txt")])
            self.assertEqual(len(errors), 1)
            self.assertIn("locked", errors[0])

    def test_failure_raises_without_errors_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof = self._profile(tmp)
            json_path = os.path.join(tmp, "missing-dir", "List.json")
            with self.assertRaises(OSError):
                exporter_core.export_loadorder_sidecars(prof, json_path)

    def test_sidecar_names_follow_json_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof = self._profile(tmp)
            x = os.path.join(tmp, "X")
            os.makedirs(x)
            written = exporter_core.export_loadorder_sidecars(
                prof, os.path.join(x, "My List.json")
            )
            self.assertEqual(
                [os.path.basename(p) for p in written],
                ["My List.loadorder.txt", "My List.plugins.txt"],
            )


if __name__ == "__main__":
    unittest.main()
