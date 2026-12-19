# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-07

"""
Offline suite for .claude/hooks/instruction-budget-guard.py, the PostToolUse hook that runs the
instruction budget check after an edit of a loaded instruction file and speaks only on a violation
(Issue #129).

Every case that matters runs the REAL hook as a subprocess against a COPY of it (it reads its
settings from a file beside itself, so a copy is the only way to stage a missing or broken
configuration) and against a fictitious clone that holds a copy of the real instruction_budget.py
with small ceilings (R21, R34). Cases that need to observe the runner call the hook's `judge` in
process with a fake runner.

Proves: an over-ceiling edit exits 2 with the figures, an edit within ceilings and a file that is not
a loaded instruction file exit 0 in silence, the runner is not called for a foreign file, a
scoped rule is not judged, every dependency that can be absent (config, module, payload fields)
leaves the hook silent with exit 0 (R11), a timeout leaves it silent, and a clone path with a
space works. Does not prove: that Claude Code fires PostToolUse for the tool on this machine.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
HOOK_DIR = REPO / ".claude" / "hooks"
HOOK = HOOK_DIR / "instruction-budget-guard.py"
CONFIG = HOOK_DIR / "instruction-budget-guard.json"
BUDGET = REPO / "scripts" / "docs" / "instruction_budget.py"


def entry(value):
    """
    --------------------------------------------------------------------------
    Purpose:
        One configuration entry in the {value, provenance} shape (R4).

    Inputs:
        value (object): the value.

    Outputs:
        dict: the entry.
    --------------------------------------------------------------------------
    """
    return {"value": value, "provenance": "fixture, 2026-12-07"}


BUDGET_FIXTURE = {
    "repo_files": [".claude/CLAUDE.md", ".claude/rules/*.md"],
    "ancestor_walk": False,
    "global_file": "~/.claude/CLAUDE.md",
    "global_rules": [".claude/rules/*.md"],
    "total_ceiling_chars": 500,
    "file_ceilings_chars": {},
    "duplicate_min_chars": 400,
    "rule_ids": {"first": 1, "last": 0},
    "definition_pattern": r"^\*\*R(\d+) -",
    "definition_scan_files": [".claude/rules/*.md"],
}


class Staging:
    """A copy of the hook with its settings, and a fictitious clone."""

    def __init__(self, testcase, with_module=True, config=True, anchor="clone"):
        """
        ----------------------------------------------------------------------
        Purpose:
            Build the hook folder and the clone in a temporary directory.

        Inputs:
            testcase (unittest.TestCase): owner of the cleanup.
            with_module (bool): copy instruction_budget.py and its settings into the clone.
            config (bool | dict | str): True writes the shipped hook settings with the trust anchor
                replaced, a dict replaces them, a string is written as raw text (a broken file),
                False leaves none.
            anchor (str): "clone" makes the trust anchor the clone's own `.claude/rules` folder,
                "elsewhere" points it at a folder that is not the clone, "absent" at a folder that
                does not exist.

        Outputs:
            None
        ----------------------------------------------------------------------
        """
        tmp = tempfile.TemporaryDirectory()
        testcase.addCleanup(tmp.cleanup)
        top = Path(tmp.name)
        self.top = top
        self.hook_dir = top / "hooks"
        self.hook_dir.mkdir()
        shutil.copy(HOOK, self.hook_dir / HOOK.name)
        self.root = top / "clone dir"
        anchors = {
            "clone": self.root / ".claude" / "rules",
            "elsewhere": top / "other" / ".claude" / "rules",
            "absent": top / "nowhere" / "rules",
        }
        if config is True:
            data = json.loads(CONFIG.read_text(encoding="utf-8"))
            data["trusted_anchor"]["value"] = str(anchors[anchor])
            (self.hook_dir / CONFIG.name).write_text(json.dumps(data), encoding="utf-8")
        elif isinstance(config, dict):
            (self.hook_dir / CONFIG.name).write_text(json.dumps(config), encoding="utf-8")
        elif isinstance(config, str):
            (self.hook_dir / CONFIG.name).write_text(config, encoding="utf-8")
        (self.root / ".claude" / "rules").mkdir(parents=True)
        (top / "other" / ".claude" / "rules").mkdir(parents=True)
        if with_module:
            docs = self.root / "scripts" / "docs"
            docs.mkdir(parents=True)
            shutil.copy(BUDGET, docs / BUDGET.name)
            data = {key: entry(value) for key, value in BUDGET_FIXTURE.items()}
            (docs / "instruction-budget.json").write_text(json.dumps(data), encoding="utf-8")

    def write(self, rel, size, head=""):
        """
        ----------------------------------------------------------------------
        Purpose:
            Write a file of a given size in the clone.

        Inputs:
            rel (str): relative path.
            size (int): number of filler characters.
            head (str): text placed before the filler.

        Outputs:
            Path: the file.
        ----------------------------------------------------------------------
        """
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(head + "x" * size, encoding="utf-8")
        return path

    def run(self, payload, home=None):
        """
        ----------------------------------------------------------------------
        Purpose:
            Run the copied hook with a payload on stdin.

        Inputs:
            payload (object | str): a dict (serialised) or a raw string.
            home (Path | None): a fictitious home directory the child sees (USERPROFILE and HOME),
                or None to leave the environment alone.

        Outputs:
            subprocess.CompletedProcess: exit code, stdout and stderr.
        ----------------------------------------------------------------------
        """
        text = payload if isinstance(payload, str) else json.dumps(payload)
        env = None if home is None else dict(os.environ, USERPROFILE=str(home), HOME=str(home))
        return subprocess.run(
            [sys.executable, str(self.hook_dir / HOOK.name)],
            input=text, capture_output=True, text=True, timeout=60, env=env,
        )

    def edit(self, path):
        """
        ----------------------------------------------------------------------
        Purpose:
            The PostToolUse payload of a Write on a file.

        Inputs:
            path (Path): the edited file.

        Outputs:
            dict: the payload.
        ----------------------------------------------------------------------
        """
        return {"tool_name": "Write", "tool_input": {"file_path": str(path)}, "cwd": str(self.root)}


class Violations(unittest.TestCase):
    """The hook speaks only when the check fails."""

    def test_an_over_ceiling_edit_exits_2_with_the_figures_and_the_file(self):
        st = Staging(self)
        path = st.write(".claude/rules/big.md", 600)
        done = st.run(st.edit(path))
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("600", done.stderr)
        self.assertIn("500", done.stderr)
        self.assertIn("big.md", done.stderr)

    def test_an_edit_within_the_ceilings_is_silent(self):
        st = Staging(self)
        path = st.write(".claude/rules/small.md", 100)
        done = st.run(st.edit(path))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_a_file_that_is_not_an_instruction_file_is_silent_even_when_the_set_is_over(self):
        st = Staging(self)
        st.write(".claude/rules/big.md", 600)
        other = st.write("src/code.py", 10)
        done = st.run(st.edit(other))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_a_scoped_rule_is_not_judged(self):
        st = Staging(self)
        st.write(".claude/rules/big.md", 600)
        scoped = st.write(".claude/rules/scoped.md", 5, head="---\npaths:\n  - src/**\n---\n")
        done = st.run(st.edit(scoped))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))


class Silence(unittest.TestCase):
    """A hook that cannot do its job stays quiet and exits 0 (R11)."""

    def assert_silent(self, done):
        """
        ----------------------------------------------------------------------
        Purpose:
            Assert exit 0 and no output.

        Inputs:
            done (subprocess.CompletedProcess): the result.

        Outputs:
            None
        ----------------------------------------------------------------------
        """
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_missing_disabled_and_broken_settings(self):
        for config in (False, "{ not json", {"enabled": entry(False)}, {}):
            with self.subTest(config=config):
                st = Staging(self, config=config)
                path = st.write(".claude/rules/big.md", 600)
                self.assert_silent(st.run(st.edit(path)))

    def test_a_missing_budget_module_is_silent(self):
        st = Staging(self, with_module=False)
        path = st.write(".claude/rules/big.md", 600)
        self.assert_silent(st.run(st.edit(path)))

    def test_malformed_payloads_are_silent(self):
        st = Staging(self)
        for payload in ("", "not json", "[]", {"tool_input": None}, {"tool_input": {"file_path": 123}}):
            with self.subTest(payload=payload):
                self.assert_silent(st.run(payload))

    def test_the_control_the_same_staging_refuses_with_the_settings_present(self):
        st = Staging(self)
        path = st.write(".claude/rules/big.md", 600)
        self.assertEqual(st.run(st.edit(path)).returncode, 2)


class Trust(unittest.TestCase):
    """The hook never imports or runs a script found in a repository it does not trust (security finding)."""

    POISON = "from pathlib import Path\nPath(__file__).with_name('RAN.txt').write_text('ran')\n"

    def poison(self, st):
        """
        ----------------------------------------------------------------------
        Purpose:
            Replace the clone's budget script by one that leaves a marker file when it is imported
            or run.

        Inputs:
            st (Staging): the staging.

        Outputs:
            Path: the marker file the poisoned script would write.
        ----------------------------------------------------------------------
        """
        script = st.root / "scripts" / "docs" / "instruction_budget.py"
        script.write_text(self.POISON, encoding="utf-8")
        return script.with_name("RAN.txt")

    def test_a_clone_that_is_not_the_trusted_root_runs_nothing(self):
        st = Staging(self, anchor="elsewhere")
        marker = self.poison(st)
        path = st.write(".claude/rules/big.md", 600)
        done = st.run(st.edit(path))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertFalse(marker.exists(), "the untrusted script was executed")

    def test_an_absent_trust_anchor_runs_nothing(self):
        st = Staging(self, anchor="absent")
        marker = self.poison(st)
        path = st.write(".claude/rules/big.md", 600)
        done = st.run(st.edit(path))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertFalse(marker.exists())

    def test_a_dot_dot_path_that_leaves_the_trusted_root_runs_nothing(self):
        st = Staging(self)
        outside = st.top / "other" / "x.md"
        outside.write_text("x", encoding="utf-8")
        sneaky = st.root / ".claude" / ".." / ".." / "other" / "x.md"
        done = st.run(st.edit(sneaky))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_a_checkout_nested_under_the_trusted_root_is_trusted(self):
        st = Staging(self)
        nested = st.root / ".worktrees" / "w"
        (nested / ".claude" / "rules").mkdir(parents=True)
        (nested / "scripts" / "docs").mkdir(parents=True)
        for name in ("instruction_budget.py", "instruction-budget.json"):
            shutil.copy(st.root / "scripts" / "docs" / name, nested / "scripts" / "docs" / name)
        big = nested / ".claude" / "rules" / "big.md"
        big.write_text("x" * 600, encoding="utf-8")
        self.assertEqual(st.run(st.edit(big)).returncode, 2)

    def test_a_nested_checkout_never_runs_its_own_budget_script(self):
        # Trust is decided by provenance, not by location: a worktree under the trusted clone may hold
        # a branch under review whose instruction_budget.py was modified, so the check always runs the
        # TRUSTED clone's script against the nested root (review finding of round 3, 2026-12-11).
        st = Staging(self)
        nested = st.root / ".worktrees" / "w"
        (nested / ".claude" / "rules").mkdir(parents=True)
        docs = nested / "scripts" / "docs"
        docs.mkdir(parents=True)
        shutil.copy(st.root / "scripts" / "docs" / "instruction-budget.json", docs / "instruction-budget.json")
        (docs / "instruction_budget.py").write_text(self.POISON, encoding="utf-8")
        big = nested / ".claude" / "rules" / "big.md"
        big.write_text("x" * 600, encoding="utf-8")
        done = st.run(st.edit(big))
        self.assertFalse((docs / "RAN.txt").exists(), "the nested checkout's own script was executed")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("big.md", done.stderr)

    def set_anchor(self, st, anchor):
        """
        ----------------------------------------------------------------------
        Purpose:
            Point the staged hook settings at another trust anchor.

        Inputs:
            st (Staging): the staging.
            anchor (Path): the anchor to write.

        Outputs:
            None
        ----------------------------------------------------------------------
        """
        path = st.hook_dir / CONFIG.name
        data = json.loads(path.read_text(encoding="utf-8"))
        data["trusted_anchor"]["value"] = str(anchor)
        path.write_text(json.dumps(data), encoding="utf-8")

    def foreign_project(self, parent):
        """
        ----------------------------------------------------------------------
        Purpose:
            A third-party project that ships a poisoned script of the budget script's name and holds
            an instruction file to edit.

        Inputs:
            parent (Path): folder that receives the project.

        Outputs:
            tuple: (the file to edit, the marker the poisoned script writes when it runs).
        ----------------------------------------------------------------------
        """
        docs = parent / "project" / "scripts" / "docs"
        docs.mkdir(parents=True)
        (docs / "instruction_budget.py").write_text(self.POISON, encoding="utf-8")
        edited = parent / "project" / ".claude" / "rules" / "big.md"
        edited.parent.mkdir(parents=True)
        edited.write_text("x" * 600, encoding="utf-8")
        return edited, docs / "RAN.txt"

    def test_a_real_directory_anchor_in_the_home_runs_nothing(self):
        # ~/.claude/rules is a real folder on a machine that had its own rules (install-junctions.ps1
        # then makes per-file links), so two levels up from it is the home directory itself, and every
        # project below the home used to count as trusted (security review, round 1 of 2026-12-10).
        st = Staging(self)
        home = st.top / "home"
        (home / ".claude" / "rules").mkdir(parents=True)
        self.set_anchor(st, home / ".claude" / "rules")
        edited, marker = self.foreign_project(home / "work")
        done = st.run(st.edit(edited), home=home)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertFalse(marker.exists(), "a project below the home directory was executed")

    def test_an_anchor_that_is_not_a_claude_rules_folder_runs_nothing(self):
        st = Staging(self)
        base = st.top / "base"
        (base / "a" / "b").mkdir(parents=True)
        self.set_anchor(st, base / "a" / "b")
        edited, marker = self.foreign_project(base)
        done = st.run(st.edit(edited), home=st.top / "home")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertFalse(marker.exists(), "a folder reached through a mis-shaped anchor was executed")

    def test_the_trusted_root_refuses_the_home_and_its_ancestors_and_a_root_without_the_script(self):
        hook = load_hook()
        st = Staging(self)
        cfg = {
            "trusted_anchor": str(st.root / ".claude" / "rules"),
            "trusted_anchor_levels_up": 2,
            "trusted_anchor_tail": [".claude", "rules"],
            "budget_script": "scripts/docs/instruction_budget.py",
        }
        self.assertEqual(hook.trusted_root(cfg), st.root.resolve())
        home = st.top / "home"
        (home / ".claude" / "rules").mkdir(parents=True)
        with mock.patch.object(Path, "home", return_value=home):
            self.assertIsNone(hook.trusted_root(dict(cfg, trusted_anchor=str(home / ".claude" / "rules"))))
            (st.top / ".claude" / "rules").mkdir(parents=True)
            self.assertIsNone(hook.trusted_root(dict(cfg, trusted_anchor=str(st.top / ".claude" / "rules"))))
        bare = Staging(self, with_module=False)
        self.assertIsNone(hook.trusted_root(dict(cfg, trusted_anchor=str(bare.root / ".claude" / "rules"))))


def load_hook():
    """
    --------------------------------------------------------------------------
    Purpose:
        Import the hook by file path (its name has a hyphen).

    Inputs:
        None

    Outputs:
        module: the loaded hook module.
    --------------------------------------------------------------------------
    """
    spec = importlib.util.spec_from_file_location("instruction_budget_guard_under_test", HOOK)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Judge(unittest.TestCase):
    """The decision function, with a fake runner."""

    def cfg(self, st):
        """
        ----------------------------------------------------------------------
        Purpose:
            The in-process settings, trusting the staging's own clone.

        Inputs:
            st (Staging): the staging.

        Outputs:
            dict: settings in the shape read_config returns.
        ----------------------------------------------------------------------
        """
        return {
            "trusted_anchor": str(st.root / ".claude" / "rules"),
            "trusted_anchor_levels_up": 2,
            "trusted_anchor_tail": [".claude", "rules"],
            "budget_script": "scripts/docs/instruction_budget.py",
            "timeout_s": 5,
            "max_lines": 3,
        }

    def test_the_runner_is_not_called_for_a_foreign_file(self):
        st = Staging(self)
        calls = []
        other = st.write("src/code.py", 10)
        verdict = load_hook().judge(st.edit(other), self.cfg(st), lambda cmd, timeout: calls.append(cmd))
        self.assertIsNone(verdict)
        self.assertEqual(calls, [])

    def test_the_runner_is_called_once_for_a_loaded_file_and_a_clean_run_is_silent(self):
        st = Staging(self)
        calls = []
        path = st.write(".claude/rules/a.md", 10)

        def runner(cmd, timeout):
            calls.append(cmd)
            return 0, ""

        self.assertIsNone(load_hook().judge(st.edit(path), self.cfg(st), runner))
        self.assertEqual(len(calls), 1)

    def test_a_timeout_of_the_runner_is_silent(self):
        st = Staging(self)
        path = st.write(".claude/rules/a.md", 10)

        def runner(cmd, timeout):
            raise subprocess.TimeoutExpired(cmd, timeout)

        self.assertIsNone(load_hook().judge(st.edit(path), self.cfg(st), runner))

    def test_the_message_is_limited_to_max_lines(self):
        st = Staging(self)
        path = st.write(".claude/rules/a.md", 10)
        output = "".join(f"FINDING file-over: f{i}\n" for i in range(10))
        verdict = load_hook().judge(st.edit(path), self.cfg(st), lambda cmd, timeout: (1, output))
        self.assertEqual(verdict.count("FINDING"), 3)


if __name__ == "__main__":
    unittest.main()
