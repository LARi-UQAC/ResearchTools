# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

"""
test_no_ignored_file_committed - git tracks no file that .gitignore excludes.

Offline, reads the index of git only. Why it exists: `docs/superpowers/` is ignored, yet 73 files of
plans, specs and ledgers had been committed there with `git add -f` over time (measured 2026-12-29,
Issue #154), so every clone received them. An ignored file that is tracked shows in no `git status`.
"""
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TIMEOUT_S = 60
# An example without a value, tracked on purpose. verify-no-personal-data.ps1 cannot read a negation
# in .gitignore, so the exception is named here.
ON_PURPOSE = ["deploy/.env.example"]


def git(folder, *args):
    """Purpose: run git in a folder. Inputs: folder (Path), args (str). Outputs: its text (str).
    Raises: CalledProcessError when git refuses."""
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True,
                          encoding="utf-8", timeout=TIMEOUT_S, check=True).stdout


def ignored_but_tracked(folder):
    """Purpose: the tracked files that the ignore rules of the repository exclude. Inputs: folder
    (Path). Outputs: paths (list[str]). The rules of one user or one clone do not count."""
    return git(folder, "ls-files", "--cached", "--ignored",
               "--exclude-per-directory=.gitignore").splitlines()


class IgnoredFiles(unittest.TestCase):

    def test_this_repository_tracks_none(self):
        if not (REPO / ".git").exists():
            self.skipTest("not a git clone")
        self.assertEqual(ON_PURPOSE, ignored_but_tracked(REPO),
                         "remove each one from git and keep it on disk: git rm --cached <file>")

    def test_a_file_added_by_force_is_found(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            git(root, "init", "-q")
            (root / ".gitignore").write_text("plans/\n", encoding="utf-8")
            (root / "plans").mkdir()
            (root / "plans/plan1.md").write_text("x", encoding="utf-8")
            (root / "kept.md").write_text("x", encoding="utf-8")
            git(root, "add", ".gitignore", "kept.md")
            self.assertEqual([], ignored_but_tracked(root))
            git(root, "add", "-f", "plans/plan1.md")
            self.assertEqual(["plans/plan1.md"], ignored_but_tracked(root))


if __name__ == "__main__":
    unittest.main()
