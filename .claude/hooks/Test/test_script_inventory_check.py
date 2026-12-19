# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-07

"""
Offline suite for scripts/docs/script_inventory_check.py, the check behind rule R23: every test and
verifier of the repository is listed in the script inventory, and a listed path still exists
(Issue #129).

Measured 2026-12-07: the inventory (once `.claude/rules/testing.md`) grew to 449k chars because
every test needed a hand-written line, and nothing checked that the lines were complete or true.
Every fixture here is fictitious (R34) and built in a temporary directory (R21).

Proves: a test or verifier absent from the inventory is reported, a listed path that does not exist
is reported once, placeholders and directories are not, skipped folders are ignored, a folder whose
name starts with a `skip_dir_prefixes` entry (every `.venv*` environment, Issue #134) is not entered
while one that only contains the prefix is still walked, a folder whose path is a `skip_paths` entry
(the git-ignored `docs/superpowers`) is skipped while the same name elsewhere is not, a missing or
malformed skip list (names, prefixes or paths) is refused, a missing inventory is a refusal, a missing configuration key is named, the exit codes and
the JSON report.
Does not prove: the completeness of the real inventory, which running the script on the repository
shows.
"""

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "docs" / "script_inventory_check.py"


def load_module():
    """
    --------------------------------------------------------------------------
    Purpose:
        Import script_inventory_check.py by file path, since scripts/docs is not a package.

    Inputs:
        None

    Outputs:
        module: the loaded module.
    --------------------------------------------------------------------------
    """
    spec = importlib.util.spec_from_file_location("script_inventory_check_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


MODULE = load_module()


def config_data(**overrides):
    """
    --------------------------------------------------------------------------
    Purpose:
        A complete fixture configuration in the {value, provenance} shape (R4).

    Inputs:
        overrides (dict): key -> replacement value (not an entry).

    Outputs:
        dict: the configuration as written in the JSON file.
    --------------------------------------------------------------------------
    """
    values = {
        "inventory": "docs/inventory.md",
        "test_globs": ["Test/test_*.py", "verify-*.ps1"],
        "skip_dirs": [".git", ".worktrees", "node_modules"],
        "skip_dir_prefixes": [".venv"],
        "skip_paths": [],
        "listed_path_roots": [".claude", "scripts"],
        "ignore_paths": [],
    }
    values.update(overrides)
    return {key: {"value": value, "provenance": "fixture, 2026-12-07"} for key, value in values.items()}


class Fixture:
    """A throwaway clone with an inventory file and a configuration file."""

    def __init__(self, testcase):
        """
        ----------------------------------------------------------------------
        Purpose:
            Create the temporary clone and register its cleanup.

        Inputs:
            testcase (unittest.TestCase): the owner of the cleanup.

        Outputs:
            None
        ----------------------------------------------------------------------
        """
        tmp = tempfile.TemporaryDirectory()
        testcase.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "clone"
        self.root.mkdir()
        self.config_path = Path(tmp.name) / "check.json"

    def write(self, rel, text=""):
        """
        ----------------------------------------------------------------------
        Purpose:
            Write a file in the clone, creating parents.

        Inputs:
            rel (str): relative path.
            text (str): content.

        Outputs:
            Path: the file.
        ----------------------------------------------------------------------
        """
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def config(self, **overrides):
        """
        ----------------------------------------------------------------------
        Purpose:
            Write the fixture configuration and return its loaded form.

        Inputs:
            overrides (dict): see config_data.

        Outputs:
            dict: the plain configuration.
        ----------------------------------------------------------------------
        """
        self.config_path.write_text(json.dumps(config_data(**overrides)), encoding="utf-8")
        return MODULE.load_config(self.config_path)


class Missing(unittest.TestCase):
    """Tests and verifiers the inventory does not list."""

    def test_an_unlisted_test_is_named_and_a_listed_one_is_not(self):
        fx = Fixture(self)
        fx.write(".claude/skills/s/scripts/Test/test_one.py")
        fx.write(".claude/skills/s/scripts/Test/test_two.py")
        fx.write("docs/inventory.md", "python .claude/skills/s/scripts/Test/test_one.py  # proves one\n")
        result = MODULE.check(fx.root, fx.config())
        self.assertEqual(result["missing"], [".claude/skills/s/scripts/Test/test_two.py"])
        self.assertFalse(result["ok"])

    def test_a_verifier_is_expected_too(self):
        fx = Fixture(self)
        fx.write("scripts/test/verify-thing.ps1")
        fx.write("docs/inventory.md", "nothing here\n")
        result = MODULE.check(fx.root, fx.config())
        self.assertEqual(result["missing"], ["scripts/test/verify-thing.ps1"])

    def test_a_name_that_only_contains_a_listed_name_is_not_listed(self):
        fx = Fixture(self)
        fx.write("a/Test/test_cv_build_api.py")
        fx.write("docs/inventory.md", "test_cv_build.py is listed, the longer one is not\n")
        result = MODULE.check(fx.root, fx.config())
        self.assertEqual(result["missing"], ["a/Test/test_cv_build_api.py"])

    def test_a_test_under_a_skipped_folder_is_ignored(self):
        fx = Fixture(self)
        fx.write(".worktrees/other/Test/test_hidden.py")
        fx.write("node_modules/p/Test/test_dep.py")
        fx.write("docs/inventory.md", "empty\n")
        result = MODULE.check(fx.root, fx.config())
        self.assertEqual(result["missing"], [])
        self.assertTrue(result["ok"])

    def test_a_file_that_is_not_a_test_name_is_ignored(self):
        fx = Fixture(self)
        fx.write("a/Test/helper.py")
        fx.write("docs/inventory.md", "empty\n")
        self.assertEqual(MODULE.check(fx.root, fx.config())["missing"], [])


class SkippedPrefixes(unittest.TestCase):
    """Folders skipped by the start of their name (Issue #134): every `.venv*` environment.

    Measured 2026-12-16: the main checkout held `.venv-litellm`, absent from `skip_dirs`, and the
    walk reported the library tests inside it as missing from the inventory.
    """

    def test_a_test_under_a_folder_starting_with_a_prefix_is_ignored(self):
        fx = Fixture(self)
        fx.write(".venv-extra/Lib/site-packages/p/Test/test_lib.py")
        fx.write("docs/inventory.md", "empty\n")
        self.assertEqual(MODULE.check(fx.root, fx.config())["missing"], [])

    def test_the_same_test_under_an_ordinary_folder_is_reported(self):
        fx = Fixture(self)
        fx.write("extra/Lib/site-packages/p/Test/test_lib.py")
        fx.write("docs/inventory.md", "empty\n")
        result = MODULE.check(fx.root, fx.config())
        self.assertEqual(result["missing"], ["extra/Lib/site-packages/p/Test/test_lib.py"])

    def test_a_folder_that_only_contains_the_prefix_is_still_walked(self):
        fx = Fixture(self)
        fx.write("my.venv-notes/Test/test_mine.py")
        fx.write("docs/inventory.md", "empty\n")
        self.assertEqual(MODULE.check(fx.root, fx.config())["missing"], ["my.venv-notes/Test/test_mine.py"])

    def test_a_skipped_folder_is_not_entered(self):
        fx = Fixture(self)
        fx.write(".venv-extra/deep/Test/test_lib.py")
        fx.write("kept/Test/test_kept.py")
        config = fx.config()
        visited = []
        real_walk = os.walk

        def recording_walk(top, *args, **kwargs):
            for entry in real_walk(top, *args, **kwargs):
                visited.append(Path(entry[0]).relative_to(fx.root).as_posix())
                yield entry

        with mock.patch.object(MODULE.os, "walk", recording_walk):
            MODULE.expected_files(fx.root, config)
        self.assertIn("kept", visited)
        self.assertEqual([v for v in visited if v.startswith(".venv")], [], visited)

    def test_a_configuration_without_the_prefix_key_is_refused_naming_key_and_file(self):
        fx = Fixture(self)
        data = config_data()
        del data["skip_dir_prefixes"]
        fx.config_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(MODULE.ConfigError) as ctx:
            MODULE.load_config(fx.config_path)
        self.assertIn("skip_dir_prefixes", str(ctx.exception))
        self.assertIn(fx.config_path.name, str(ctx.exception))

    def test_a_prefix_list_that_could_skip_the_whole_clone_is_refused(self):
        # A bare string would become one prefix per character ("." skips .claude), and an empty
        # prefix matches every folder: either one turns the check into a silent pass.
        for bad in (".venv", [""], [".venv", 3]):
            with self.subTest(value=bad):
                fx = Fixture(self)
                fx.config_path.write_text(json.dumps(config_data(skip_dir_prefixes=bad)), encoding="utf-8")
                with self.assertRaises(MODULE.ConfigError) as ctx:
                    MODULE.load_config(fx.config_path)
                self.assertIn("skip_dir_prefixes", str(ctx.exception))


class SkippedPaths(unittest.TestCase):
    """Folders skipped by their path from the clone root (Issue #134): the git-ignored plan folder.

    Measured 2026-12-17: the main checkout held parked source with a Test folder under
    `docs/superpowers/todo/`, which git ignores, and the walk reported its tests as missing.
    """

    def test_a_test_under_a_skipped_path_is_ignored(self):
        fx = Fixture(self)
        fx.write("docs/superpowers/todo/parked/Test/test_parked.py")
        fx.write("docs/superpowers/done/old/Test/test_old.py")
        fx.write("docs/inventory.md", "empty\n")
        self.assertEqual(MODULE.check(fx.root, fx.config(skip_paths=["docs/superpowers"]))["missing"], [])

    def test_a_sibling_folder_and_the_same_name_elsewhere_are_still_walked(self):
        fx = Fixture(self)
        fx.write("docs/other/Test/test_real.py")
        fx.write("a/docs/superpowers/Test/test_deep.py")
        fx.write("docs/inventory.md", "empty\n")
        result = MODULE.check(fx.root, fx.config(skip_paths=["docs/superpowers"]))
        self.assertEqual(result["missing"], ["a/docs/superpowers/Test/test_deep.py", "docs/other/Test/test_real.py"])

    def test_a_configuration_without_the_path_key_is_refused_naming_it(self):
        fx = Fixture(self)
        data = config_data()
        del data["skip_paths"]
        fx.config_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(MODULE.ConfigError) as ctx:
            MODULE.load_config(fx.config_path)
        self.assertIn("skip_paths", str(ctx.exception))

    def test_a_path_list_that_could_skip_the_whole_clone_is_refused(self):
        # A path that only matches after normalization would look right and skip nothing, or skip
        # the root ("/" strips to the empty path): only a plain relative posix path is accepted.
        for bad in ("docs/superpowers", [""], ["docs", None], ["/"], ["./docs/superpowers"],
                    ["docs//superpowers"], ["docs\\superpowers"], ["docs/superpowers/"], ["../outside"]):
            with self.subTest(value=bad):
                fx = Fixture(self)
                fx.config_path.write_text(json.dumps(config_data(skip_paths=bad)), encoding="utf-8")
                with self.assertRaises(MODULE.ConfigError) as ctx:
                    MODULE.load_config(fx.config_path)
                self.assertIn("skip_paths", str(ctx.exception))

    def test_a_skip_dirs_value_that_is_not_a_list_of_names_is_refused(self):
        # set(".claude") is one name per character: folders a, c, d, e, l, u would vanish silently.
        for bad in (".claude", [""], [".git", 1]):
            with self.subTest(value=bad):
                fx = Fixture(self)
                fx.config_path.write_text(json.dumps(config_data(skip_dirs=bad)), encoding="utf-8")
                with self.assertRaises(MODULE.ConfigError) as ctx:
                    MODULE.load_config(fx.config_path)
                self.assertIn("skip_dirs", str(ctx.exception))


class Stale(unittest.TestCase):
    """Listed paths that no longer exist."""

    def test_a_listed_path_that_does_not_exist_is_stale_once_per_path(self):
        fx = Fixture(self)
        fx.write("docs/inventory.md", "see `scripts/gone.py` and again scripts/gone.py in a block\n")
        result = MODULE.check(fx.root, fx.config())
        self.assertEqual([item["path"] for item in result["stale"]], ["scripts/gone.py"])
        self.assertEqual(result["stale"][0]["line"], 1)

    def test_a_listed_path_that_exists_is_not_stale(self):
        fx = Fixture(self)
        fx.write("scripts/here.py")
        fx.write("docs/inventory.md", "`scripts/here.py` and .\\scripts\\here.py\n")
        self.assertEqual(MODULE.check(fx.root, fx.config())["stale"], [])

    def test_placeholders_and_directories_are_not_checked(self):
        fx = Fixture(self)
        fx.write("docs/inventory.md", "`scripts/<name>.py` `scripts/*.py` `scripts/dir/` `.claude/skills/{x}/a.py`\n")
        self.assertEqual(MODULE.check(fx.root, fx.config())["stale"], [])

    def test_a_path_named_in_ignore_paths_is_not_stale_and_another_still_is(self):
        fx = Fixture(self)
        fx.write("docs/inventory.md", "`.claude/local.json` is machine-local, `.claude/other.json` is a real gap\n")
        config = fx.config(ignore_paths=[".claude/local.json"])
        result = MODULE.check(fx.root, config)
        self.assertEqual([item["path"] for item in result["stale"]], [".claude/other.json"])

    def test_a_path_that_only_ends_with_a_root_name_is_not_a_candidate(self):
        fx = Fixture(self)
        fx.write("docs/inventory.md", "see skills/aider-setup/scripts/x.py for the kit\n")
        self.assertEqual(MODULE.check(fx.root, fx.config())["stale"], [])


class Configuration(unittest.TestCase):
    """Refusals, exit codes and the JSON report."""

    def run_cli(self, fx, *args):
        """
        ----------------------------------------------------------------------
        Purpose:
            Run main() on the fixture and capture stdout.

        Inputs:
            fx (Fixture): the fixture.
            args (tuple): extra arguments.

        Outputs:
            tuple: (exit code, stdout text).
        ----------------------------------------------------------------------
        """
        out = io.StringIO()
        with redirect_stdout(out):
            code = MODULE.main(["--root", str(fx.root), "--config", str(fx.config_path), *args])
        return code, out.getvalue()

    def test_a_missing_inventory_file_is_a_refusal_naming_the_path(self):
        fx = Fixture(self)
        fx.config()
        code, _ = self.run_cli(fx, "--check")
        self.assertEqual(code, 2)
        with self.assertRaises(MODULE.ConfigError) as ctx:
            MODULE.check(fx.root, fx.config())
        self.assertIn("docs/inventory.md", str(ctx.exception).replace("\\", "/"))

    def test_a_missing_key_and_a_missing_provenance_are_named(self):
        fx = Fixture(self)
        data = config_data()
        del data["skip_dirs"]
        fx.config_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(MODULE.ConfigError) as ctx:
            MODULE.load_config(fx.config_path)
        self.assertIn("skip_dirs", str(ctx.exception))
        data = config_data()
        del data["inventory"]["provenance"]
        fx.config_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(MODULE.ConfigError) as ctx:
            MODULE.load_config(fx.config_path)
        self.assertIn("provenance", str(ctx.exception))

    def test_the_shipped_configuration_loads(self):
        config = MODULE.load_config(REPO / "scripts" / "docs" / "script-inventory-check.json")
        self.assertTrue(config["inventory"].endswith("script-inventory.md"))

    def test_exit_codes_clean_findings_and_json_keys(self):
        fx = Fixture(self)
        fx.config()
        fx.write("docs/inventory.md", "empty\n")
        self.assertEqual(self.run_cli(fx, "--check")[0], 0)
        fx.write("a/Test/test_new.py")
        code, text = self.run_cli(fx, "--check", "--json")
        self.assertEqual(code, 1)
        data = json.loads(text)
        for key in ("ok", "missing", "stale"):
            self.assertIn(key, data)


class RealRepository(unittest.TestCase):
    """R23 is enforced here: the real repository's inventory is complete and true (review finding, 2026-12-10)."""

    def test_the_inventory_of_this_repository_is_complete_and_true(self):
        done = subprocess.run(
            [sys.executable, str(SCRIPT), "--check", "--root", str(REPO)],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(done.returncode, 0, done.stdout[-1500:] + done.stderr[-500:])


if __name__ == "__main__":
    unittest.main()
