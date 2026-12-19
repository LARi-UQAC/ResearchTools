# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-07

"""
Offline suite for scripts/docs/instruction_budget.py, the checker of the instruction files that Claude
Code loads at session start (Issue #129).

Measured 2026-12-07: 13 files add up to 725.9k bytes against the 150k combined limit, and no check
existed. Every fixture here is fictitious (R34) and built in a temporary directory (R21); the real
repository is measured by running the script, not by this suite.

Proves: the loaded set per scope (a `paths:` rule left out, ancestors and a global file only in the
live scope, a second checkout of the same repository not counted twice), the total and per-file
ceilings at their boundary in both directions, repeated paragraphs, one definition per rule id,
the named configuration errors, the exit codes and the JSON report. Does not prove: the figures of
the real repository.
"""

import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "docs" / "instruction_budget.py"


def load_module():
    """
    --------------------------------------------------------------------------
    Purpose:
        Import instruction_budget.py by file path, since scripts/docs is not a package.

    Inputs:
        None

    Outputs:
        module: the loaded module.
    --------------------------------------------------------------------------
    """
    spec = importlib.util.spec_from_file_location("instruction_budget_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def entry(value, provenance="fixture, 2026-12-07"):
    """
    --------------------------------------------------------------------------
    Purpose:
        One configuration entry in the {value, provenance} shape (R4).

    Inputs:
        value (object): the value.
        provenance (str): where it comes from.

    Outputs:
        dict: the entry.
    --------------------------------------------------------------------------
    """
    return {"value": value, "provenance": provenance}


def base_config(**overrides):
    """
    --------------------------------------------------------------------------
    Purpose:
        A complete fixture configuration, with overrides by key name.

    Inputs:
        overrides (dict): key -> replacement value (not an entry).

    Outputs:
        dict: the configuration as written in the JSON file.
    --------------------------------------------------------------------------
    """
    values = {
        "repo_files": [".claude/CLAUDE.md", ".claude/rules/*.md", "CLAUDE.md"],
        "ancestor_walk": True,
        "global_file": "~/.claude/CLAUDE.md",
        "global_rules": [".claude/rules/*.md"],
        "total_ceiling_chars": 1000,
        "file_ceilings_chars": {".claude/rules/a.md": 300},
        "duplicate_min_chars": 40,
        "rule_ids": {"first": 1, "last": 3},
        "definition_pattern": r"^\*\*R(\d+) -",
        "definition_scan_files": [".claude/rules/*.md", ".claude/CLAUDE.md"],
    }
    values.update(overrides)
    return {key: entry(value) for key, value in values.items()}


class Fixture:
    """A throwaway clone, home directory and configuration file."""

    def __init__(self, testcase):
        """
        ----------------------------------------------------------------------
        Purpose:
            Create the temporary folders and register their cleanup.

        Inputs:
            testcase (unittest.TestCase): the owner of the cleanup.

        Outputs:
            None
        ----------------------------------------------------------------------
        """
        tmp = tempfile.TemporaryDirectory()
        testcase.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.root = self.top / "parent" / "clone"
        self.home = self.top / "home"
        self.root.mkdir(parents=True)
        self.home.mkdir()
        self.config_path = self.top / "budget.json"

    def write(self, base, rel, text):
        """
        ----------------------------------------------------------------------
        Purpose:
            Write a file below a base folder, creating parents.

        Inputs:
            base (Path): the folder.
            rel (str): relative path.
            text (str): content.

        Outputs:
            Path: the file.
        ----------------------------------------------------------------------
        """
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def config(self, **overrides):
        """
        ----------------------------------------------------------------------
        Purpose:
            Write the fixture configuration and return its loaded form.

        Inputs:
            overrides (dict): see base_config.

        Outputs:
            dict: the plain configuration.
        ----------------------------------------------------------------------
        """
        self.config_path.write_text(json.dumps(base_config(**overrides)), encoding="utf-8")
        return MODULE.load_config(self.config_path)


MODULE = load_module()


class LoadedSet(unittest.TestCase):
    """Which files are counted, per scope."""

    def test_repo_scope_lists_the_clone_files_and_leaves_out_a_paths_rule(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/CLAUDE.md", "a" * 10)
        fx.write(fx.root, ".claude/rules/a.md", "b" * 10)
        fx.write(fx.root, ".claude/rules/scoped.md", "---\npaths:\n  - src/**\n---\n" + "c" * 10)
        files = MODULE.loaded_files(fx.root, fx.home, fx.config(), "repo")
        names = sorted(p.name for p in files)
        self.assertEqual(names, ["CLAUDE.md", "a.md"])

    def test_live_scope_adds_global_and_ancestors_repo_scope_does_not(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/CLAUDE.md", "a")
        fx.write(fx.home, ".claude/CLAUDE.md", "global")
        fx.write(fx.root.parent, "CLAUDE.md", "ancestor")
        fx.write(fx.root.parent, ".claude/rules/r.md", "ancestor rule")
        config = fx.config()
        repo = {p.resolve() for p in MODULE.loaded_files(fx.root, fx.home, config, "repo")}
        live = {p.resolve() for p in MODULE.loaded_files(fx.root, fx.home, config, "live", stop_at=fx.top)}
        self.assertEqual(len(repo), 1)
        self.assertEqual(len(live), 4)
        self.assertTrue((fx.home / ".claude" / "CLAUDE.md").resolve() in live)

    def test_live_scope_counts_the_user_level_rules_and_counts_a_shared_file_once(self):
        # ~/.claude/rules is loaded in every project of the machine (a junction into the clone's own rules
        # on the owner's machine), so a thesis-folder session carries it (review finding, 2026-12-11).
        fx = Fixture(self)
        fx.write(fx.root, ".claude/CLAUDE.md", "a")
        fx.write(fx.home, ".claude/CLAUDE.md", "global")
        fx.write(fx.home, ".claude/rules/user.md", "user-level rule")
        fx.write(fx.home, ".claude/rules/scoped.md", "---\npaths:\n  - src/**\n---\nscoped")
        config = fx.config()
        live = MODULE.loaded_files(fx.root, fx.home, config, "live", stop_at=fx.top)
        self.assertIn((fx.home / ".claude" / "rules" / "user.md").resolve(), {p.resolve() for p in live})
        self.assertNotIn("scoped.md", {p.name for p in live})
        repo = MODULE.loaded_files(fx.root, fx.home, config, "repo")
        self.assertEqual({p.name for p in repo}, {"CLAUDE.md"})
        # the same file reached as a clone rule and as a user-level rule is counted once
        shared = MODULE.loaded_files(fx.home, fx.home, fx.config(ancestor_walk=False), "live")
        self.assertEqual(sorted(p.name for p in shared), ["CLAUDE.md", "user.md"])

    def test_an_ancestor_that_is_a_git_checkout_is_not_counted_twice(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/CLAUDE.md", "a")
        (fx.root.parent / ".git").mkdir()
        fx.write(fx.root.parent, ".claude/CLAUDE.md", "main checkout copy")
        live = MODULE.loaded_files(fx.root, fx.home, fx.config(), "live", stop_at=fx.top)
        self.assertEqual(len(live), 1)

    def test_a_missing_global_is_reported_absent_not_an_error(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/CLAUDE.md", "a")
        config = fx.config(rule_ids={"first": 1, "last": 0})
        report = MODULE.build_report(fx.root, fx.home, config, "live", stop_at=fx.top)
        self.assertTrue(report["ok"])
        self.assertEqual(len(report["absent"]), 1)

    def test_an_unknown_scope_is_refused(self):
        fx = Fixture(self)
        with self.assertRaises(MODULE.ConfigError):
            MODULE.loaded_files(fx.root, fx.home, fx.config(), "everywhere")


class Ceilings(unittest.TestCase):
    """Total and per-file ceilings, both sides of the boundary."""

    def test_total_over_the_ceiling_is_a_finding_naming_both_numbers(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/CLAUDE.md", "x" * 1001)
        report = MODULE.build_report(fx.root, fx.home, fx.config(), "repo")
        kinds = [f["kind"] for f in report["findings"]]
        self.assertIn("total-over", kinds)
        finding = next(f for f in report["findings"] if f["kind"] == "total-over")
        self.assertEqual((finding["total"], finding["ceiling"]), (1001, 1000))

    def test_total_exactly_at_the_ceiling_passes(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/CLAUDE.md", "x" * 1000)
        report = MODULE.build_report(fx.root, fx.home, fx.config(rule_ids={"first": 1, "last": 0}), "repo")
        self.assertEqual(report["findings"], [])

    def test_one_file_over_its_own_ceiling_is_named(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/rules/a.md", "x" * 301)
        report = MODULE.build_report(fx.root, fx.home, fx.config(), "repo")
        finding = next(f for f in report["findings"] if f["kind"] == "file-over")
        self.assertEqual(finding["file"], ".claude/rules/a.md")
        self.assertEqual((finding["chars"], finding["ceiling"]), (301, 300))

    def test_one_file_exactly_at_its_ceiling_passes(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/rules/a.md", "x" * 300)
        report = MODULE.build_report(fx.root, fx.home, fx.config(), "repo")
        self.assertEqual([f for f in report["findings"] if f["kind"] == "file-over"], [])

    def test_an_unreadable_file_is_a_named_finding_not_a_crash_or_a_zero(self):
        fx = Fixture(self)
        path = fx.root / ".claude" / "rules" / "bad.md"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\xff\xfe\x00 not utf-8 \xc3\x28")
        report = MODULE.build_report(fx.root, fx.home, fx.config(), "repo")
        finding = next(f for f in report["findings"] if f["kind"] == "unreadable")
        self.assertEqual(finding["file"], ".claude/rules/bad.md")


class Duplicates(unittest.TestCase):
    """Paragraphs present in two loaded files."""

    PARAGRAPH = "The same sentence is long enough to count as one repeated paragraph here."

    def test_a_shared_paragraph_is_reported_once_with_both_files(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/CLAUDE.md", "intro\n\n" + self.PARAGRAPH + "\n")
        fx.write(fx.root, ".claude/rules/a.md", self.PARAGRAPH.replace(" ", "  ") + "\n\nother\n")
        report = MODULE.build_report(fx.root, fx.home, fx.config(), "repo")
        dups = [f for f in report["findings"] if f["kind"] == "duplicate"]
        self.assertEqual(len(dups), 1)
        self.assertEqual(len(dups[0]["files"]), 2)

    def test_the_same_paragraph_under_the_threshold_is_not_reported(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/CLAUDE.md", "short text\n")
        fx.write(fx.root, ".claude/rules/a.md", "short text\n")
        report = MODULE.build_report(fx.root, fx.home, fx.config(), "repo")
        self.assertEqual([f for f in report["findings"] if f["kind"] == "duplicate"], [])

    def test_a_paragraph_repeated_inside_one_file_is_not_a_cross_file_duplicate(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/CLAUDE.md", self.PARAGRAPH + "\n\n" + self.PARAGRAPH + "\n")
        report = MODULE.build_report(fx.root, fx.home, fx.config(), "repo")
        self.assertEqual([f for f in report["findings"] if f["kind"] == "duplicate"], [])


class RuleDefinitions(unittest.TestCase):
    """One definition per rule id."""

    def test_a_rule_defined_in_two_files_lists_both_places(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/rules/a.md", "**R1 - first.**\n**R2 - second.**\n**R3 - third.**\n")
        fx.write(fx.root, ".claude/rules/b.md", "**R2 - again.**\n")
        report = MODULE.build_report(fx.root, fx.home, fx.config(), "repo")
        finding = next(f for f in report["findings"] if f["kind"] == "rule-multiple")
        self.assertEqual(finding["rule"], "R2")
        self.assertEqual(len(finding["places"]), 2)

    def test_a_rule_defined_nowhere_is_a_finding(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/rules/a.md", "**R1 - first.**\n**R2 - second.**\n")
        report = MODULE.build_report(fx.root, fx.home, fx.config(), "repo")
        finding = next(f for f in report["findings"] if f["kind"] == "rule-undefined")
        self.assertEqual(finding["rule"], "R3")

    def test_an_id_inside_a_fenced_block_is_not_a_definition(self):
        fx = Fixture(self)
        fx.write(
            fx.root,
            ".claude/rules/a.md",
            "**R1 - one.**\n**R2 - two.**\n```\n**R3 - in a fence.**\n```\n",
        )
        report = MODULE.build_report(fx.root, fx.home, fx.config(), "repo")
        undefined = [f["rule"] for f in report["findings"] if f["kind"] == "rule-undefined"]
        self.assertEqual(undefined, ["R3"])

    def test_a_scoped_rule_file_still_counts_for_definitions(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/rules/a.md", "**R1 - one.**\n**R2 - two.**\n")
        fx.write(fx.root, ".claude/rules/s.md", "---\npaths:\n  - x/**\n---\n**R3 - three.**\n")
        report = MODULE.build_report(fx.root, fx.home, fx.config(), "repo")
        self.assertEqual([f for f in report["findings"] if f["kind"].startswith("rule-")], [])


class Configuration(unittest.TestCase):
    """Named errors and exit codes."""

    def test_a_missing_key_is_named_with_the_file(self):
        fx = Fixture(self)
        data = base_config()
        del data["duplicate_min_chars"]
        fx.config_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(MODULE.ConfigError) as ctx:
            MODULE.load_config(fx.config_path)
        self.assertIn("duplicate_min_chars", str(ctx.exception))
        self.assertIn("budget.json", str(ctx.exception))

    def test_a_missing_provenance_is_named(self):
        fx = Fixture(self)
        data = base_config()
        del data["total_ceiling_chars"]["provenance"]
        fx.config_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(MODULE.ConfigError) as ctx:
            MODULE.load_config(fx.config_path)
        self.assertIn("total_ceiling_chars", str(ctx.exception))
        self.assertIn("provenance", str(ctx.exception))

    def test_the_shipped_configuration_loads_and_every_value_has_provenance(self):
        config = MODULE.load_config(REPO / "scripts" / "docs" / "instruction-budget.json")
        self.assertGreater(config["total_ceiling_chars"], 0)

    def test_the_shipped_pattern_accepts_a_bullet_and_refuses_prose_ids(self):
        config = MODULE.load_config(REPO / "scripts" / "docs" / "instruction-budget.json")
        import re
        pattern = re.compile(config["definition_pattern"])
        self.assertTrue(pattern.match("- **R14 - no invented API.**"))
        self.assertTrue(pattern.match("**R2 - one source.**"))
        self.assertIsNone(pattern.match("Stated as a citable rule: **R18** - a script."))
        self.assertIsNone(pattern.match("**R18** - bold id closed before the hyphen."))

    def run_cli(self, fx, *args):
        """
        ----------------------------------------------------------------------
        Purpose:
            Run main() with the fixture folders and capture stdout.

        Inputs:
            fx (Fixture): the fixture.
            args (tuple): extra command-line arguments.

        Outputs:
            tuple: (exit code, stdout text).
        ----------------------------------------------------------------------
        """
        out = io.StringIO()
        argv = ["--root", str(fx.root), "--home", str(fx.home), "--config", str(fx.config_path), *args]
        with redirect_stdout(out):
            code = MODULE.main(argv)
        return code, out.getvalue()

    def test_exit_codes_clean_findings_and_refusal(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/rules/a.md", "**R1 - a.**\n**R2 - b.**\n**R3 - c.**\n")
        fx.config()
        self.assertEqual(self.run_cli(fx, "--check")[0], 0)
        fx.write(fx.root, ".claude/CLAUDE.md", "x" * 2000)
        self.assertEqual(self.run_cli(fx, "--check")[0], 1)
        fx.config_path.write_text("{ not json", encoding="utf-8")
        self.assertEqual(self.run_cli(fx, "--check")[0], 2)

    def test_report_mode_never_fails_on_findings(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/CLAUDE.md", "x" * 2000)
        fx.config()
        self.assertEqual(self.run_cli(fx, "--report")[0], 0)

    def test_json_report_has_the_documented_keys(self):
        fx = Fixture(self)
        fx.write(fx.root, ".claude/rules/a.md", "**R1 - a.**\n**R2 - b.**\n**R3 - c.**\n")
        fx.config()
        code, text = self.run_cli(fx, "--check", "--json")
        data = json.loads(text)
        self.assertEqual(code, 0)
        for key in ("ok", "findings", "total_chars", "files", "scope"):
            self.assertIn(key, data)

    def test_exactly_one_of_check_or_report_is_required(self):
        fx = Fixture(self)
        fx.config()
        with self.assertRaises(SystemExit) as ctx:
            self.run_cli(fx)
        self.assertEqual(ctx.exception.code, 2)


class RealRepository(unittest.TestCase):
    """The ceilings are enforced here: this repository's own loaded set is within them (review finding, 2026-12-10)."""

    def test_the_loaded_set_of_this_repository_is_within_its_ceilings(self):
        done = subprocess.run(
            [sys.executable, str(SCRIPT), "--check", "--scope", "repo", "--root", str(REPO)],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(done.returncode, 0, done.stdout[-1500:] + done.stderr[-500:])


if __name__ == "__main__":
    unittest.main()
