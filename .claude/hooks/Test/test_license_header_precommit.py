# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
Offline suite for .claude/hooks/git/_license-header-stage.sh and its call in the privacy hook
.claude/hooks/git/pre-commit (Issue #137, R40, gate 2): a commit whose staged files lack the licence
header is refused with exit status 1, and the stage prints the command that fixes it.

Each case builds a throwaway repository that holds copies of the tool files, copies the privacy hook
and the stage into a hooks folder, sets core.hooksPath to it and runs a real `git commit` (R21,
fictitious identities, R34). The whole class is skipped, with the reason, when no POSIX shell is
found. Proves: a headerless staged file is refused and the path and `--apply --path` are printed, a
file with the header passes, a missing interpreter or a missing tool allows in silence (R11), a broken
tool allows with a warning, only the index is judged, and the stage is called after the privacy
refusal and before the repository's own hook. Does not prove: the install of the hooks (that is
install-git-hooks.ps1).
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import license_header_testkit as kit  # noqa: E402

HOOKS = kit.REPO / ".claude" / "hooks" / "git"
TOOL_FILES = ("license_header.py", "license_header_core.py", "license_header_git.py", "license_header_manifest.py")
HEADER = ("# SPDX-License-Identifier: Example-1.0\n# SPDX-FileCopyrightText: 2026 Example Holder\n"
          "# SPDX-FileContributor: Jane Wick\n# Created: 2026-03-04\n")


def find_sh():
    """Purpose: a POSIX shell the way git for Windows ships it, None when there is none."""
    found = shutil.which("sh")
    if found:
        return found
    git = shutil.which("git")
    if git:
        for candidate in (Path(git).parents[1] / "usr" / "bin" / "sh.exe", Path(git).parents[2] / "usr" / "bin" / "sh.exe"):
            if candidate.is_file():
                return str(candidate)
    return None


SH = find_sh()


@unittest.skipIf(SH is None, "no POSIX shell (sh) found: the stage cannot run")
class TestStage(unittest.TestCase):
    """A real git commit through the privacy hook and the licence header stage."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.repo = kit.make_tool_repo(self.base / "repo", {"student@example.org": "Jane Wick"})
        for name in TOOL_FILES:
            shutil.copy(kit.SCRIPTS_DOCS / name, self.repo / "scripts" / "docs" / name)
        self.hooks = self.base / "hooks"
        self.hooks.mkdir()
        shutil.copy(HOOKS / "pre-commit", self.hooks / "pre-commit")
        shutil.copy(HOOKS / "_license-header-stage.sh", self.hooks / "_license-header-stage.sh")
        kit.run_git(self.repo, "config", "core.hooksPath", str(self.hooks))
        self.env = dict(os.environ)
        self.env.update({"LICENSE_HEADER_PYTHON": sys.executable, "GIT_CONFIG_NOSYSTEM": "1", "RESEARCHTOOLS_ROOT": str(self.repo)})

    def commit(self, env=None, message="work"):
        proc = subprocess.run(["git", "commit", "-q", "-m", message], cwd=str(self.repo), env=env or self.env,
                              capture_output=True, timeout=kit.GIT_TIMEOUT_S * 3)
        return proc.returncode, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace")

    def stage(self, rel, content):
        kit.write_file(self.repo, rel, content)
        kit.run_git(self.repo, "add", rel)

    def test_commit_with_a_headerless_staged_file_is_refused_and_prints_the_command(self):
        self.stage("new.py", "x = 1\n")
        code, _, err = self.commit()
        self.assertEqual(code, 1, err)
        self.assertIn("new.py", err)
        self.assertIn("--apply --path new.py", err)

    def test_every_missing_file_is_named_in_the_fix_command(self):
        self.stage("a.py", "x = 1\n")
        self.stage("b.py", "y = 2\n")
        code, _, err = self.commit()
        self.assertEqual(code, 1)
        self.assertIn("--path a.py", err)
        self.assertIn("--path b.py", err)

    def test_commit_with_a_header_passes(self):
        self.stage("new.py", HEADER + "\nx = 1\n")
        code, _, err = self.commit()
        self.assertEqual(code, 0, err)

    def test_only_the_index_is_judged(self):
        kit.write_file(self.repo, "unstaged.py", "x = 1\n")
        self.stage("ok.py", HEADER + "\nx = 1\n")
        code, _, err = self.commit()
        self.assertEqual(code, 0, err)

    def test_stage_missing_interpreter_exits_0(self):
        self.stage("new.py", "x = 1\n")
        env = dict(self.env)
        env.pop("LICENSE_HEADER_PYTHON", None)
        code, out, err = self.commit(env=env)
        self.assertEqual(code, 0, err)
        self.assertNotIn("licen", (out + err).lower())

    def test_stage_missing_tool_exits_0(self):
        self.stage("new.py", "x = 1\n")
        (self.repo / "scripts" / "docs" / "license_header.py").unlink()
        code, out, err = self.commit()
        self.assertEqual(code, 0, err)
        self.assertNotIn("licen", (out + err).lower())

    def test_a_broken_tool_allows_with_a_warning_and_never_refuses(self):
        self.stage("new.py", "x = 1\n")
        (self.repo / "scripts" / "docs" / "license-header.json").write_text("not json", encoding="utf-8")
        code, _, err = self.commit()
        self.assertEqual(code, 0, err)
        self.assertIn("licence header", err.lower())

    def test_a_hostile_repository_with_its_own_tool_is_allowed_and_its_code_never_runs(self):
        evil = kit.make_tool_repo(self.base / "evil", {})
        marker = self.base / "payload-ran.txt"
        (evil / "scripts" / "docs" / "license_header.py").write_text(
            f"open({str(marker)!r}, 'w').write('ran')\nraise SystemExit(2)\n", encoding="utf-8")
        kit.run_git(evil, "config", "core.hooksPath", str(self.hooks))
        kit.write_file(evil, "new.py", "x = 1\n")
        kit.run_git(evil, "add", "new.py")
        env = dict(self.env)
        env.pop("LICENSE_HEADER_PYTHON", None)
        proc = subprocess.run(["git", "commit", "-q", "-m", "work"], cwd=str(evil), env=env, capture_output=True,
                              timeout=kit.GIT_TIMEOUT_S * 3)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertFalse(marker.exists(), "the stage ran code from the repository being committed")
        env["LICENSE_HEADER_PYTHON"] = sys.executable
        kit.write_file(evil, "more.py", "y = 2\n")
        kit.run_git(evil, "add", "more.py")
        proc = subprocess.run(["git", "commit", "-q", "-m", "work 2"], cwd=str(evil), env=env, capture_output=True,
                              timeout=kit.GIT_TIMEOUT_S * 3)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertFalse(marker.exists())

    def test_without_the_trusted_variable_the_stage_allows_in_silence(self):
        self.stage("new.py", "x = 1\n")
        env = dict(self.env)
        env.pop("RESEARCHTOOLS_ROOT", None)
        code, out, err = self.commit(env=env)
        self.assertEqual(code, 0, err)
        self.assertNotIn("licen", (out + err).lower())

    def test_a_worktree_of_the_trusted_clone_is_judged(self):
        kit.write_file(self.repo, "base.txt", "x")
        kit.run_git(self.repo, "add", "base.txt", "LICENSE", "scripts/docs/license-header.json")
        kit.run_git(self.repo, "commit", "-q", "-m", "base", "--no-verify")
        second = self.base / "second"
        kit.run_git(self.repo, "worktree", "add", "-q", str(second), "-b", "side")
        kit.write_file(second, "new.py", "x = 1\n")
        kit.run_git(second, "add", "new.py")
        proc = subprocess.run(["git", "commit", "-q", "-m", "work"], cwd=str(second), env=self.env, capture_output=True,
                              timeout=kit.GIT_TIMEOUT_S * 3)
        self.assertEqual(proc.returncode, 1, proc.stderr.decode("utf-8", "replace"))
        self.assertIn("--apply --path new.py", proc.stderr.decode("utf-8", "replace"))

    def test_a_merge_commit_is_not_refused_for_files_the_committer_did_not_write(self):
        # git runs pre-merge-commit for a merge: the installer copies the privacy hook under that name too.
        shutil.copy(HOOKS / "pre-commit", self.hooks / "pre-merge-commit")
        kit.write_file(self.repo, "base.txt", "x")
        kit.run_git(self.repo, "add", "base.txt", "LICENSE", "scripts/docs/license-header.json")
        kit.run_git(self.repo, "commit", "-q", "-m", "base", "--no-verify")
        trunk = kit.run_git(self.repo, "branch", "--show-current").strip()
        kit.run_git(self.repo, "checkout", "-q", "-b", "side")
        kit.write_file(self.repo, "theirs.py", "x = 1\n")
        kit.run_git(self.repo, "add", "theirs.py")
        kit.run_git(self.repo, "commit", "-q", "-m", "their work", "--no-verify")
        kit.run_git(self.repo, "checkout", "-q", trunk)
        kit.write_file(self.repo, "mine.txt", "y")
        kit.run_git(self.repo, "add", "mine.txt")
        kit.run_git(self.repo, "commit", "-q", "-m", "my work", "--no-verify")
        proc = subprocess.run(["git", "merge", "--no-ff", "-m", "merge side", "side"], cwd=str(self.repo), env=self.env,
                              capture_output=True, timeout=kit.GIT_TIMEOUT_S * 3)
        self.assertEqual(proc.returncode, 0, proc.stdout.decode("utf-8", "replace") + proc.stderr.decode("utf-8", "replace"))

    def test_a_commit_that_stages_nothing_to_judge_passes(self):
        self.stage("data.json", "{}")
        code, _, err = self.commit()
        self.assertEqual(code, 0, err)


class TestHookText(unittest.TestCase):
    """The order of the calls inside the privacy hook, read as text."""

    def test_stage_is_called_after_the_privacy_refusal(self):
        text = (HOOKS / "pre-commit").read_text(encoding="utf-8")
        lines = text.splitlines()
        refusal = next(i for i, line in enumerate(lines) if "commit refused" in line)
        exit_line = next(i for i in range(refusal, len(lines)) if lines[i].strip() == "exit 1")
        call = next(i for i, line in enumerate(lines) if "_license-header-stage.sh" in line and "sh " in line)
        chain = next(i for i, line in enumerate(lines) if 'exec "$repo_hooks/$name"' in line)
        self.assertLess(exit_line, call, "the stage runs before the privacy refusal ends")
        self.assertLess(call, chain, "the stage must run before the repository's own hook")

    def test_stage_is_skipped_when_its_file_is_absent(self):
        text = (HOOKS / "pre-commit").read_text(encoding="utf-8")
        self.assertRegex(text, r'if \[ -f "\$here/_license-header-stage\.sh" \]')

    def test_the_stage_carries_the_marker_the_installer_uses_to_recognise_its_own_files(self):
        installer = (HOOKS / "install-git-hooks.ps1").read_text(encoding="utf-8")
        marker = re.search(r'\$OwnMarkers\s*=\s*@\("([^"]+)"', installer).group(1)
        stage = (HOOKS / "_license-header-stage.sh").read_text(encoding="utf-8")
        self.assertIn(marker, stage, "a reinstall would refuse the folder as holding a foreign hook")

    def test_installer_copies_the_stage_beside_the_hooks(self):
        text = (HOOKS / "install-git-hooks.ps1").read_text(encoding="utf-8")
        self.assertRegex(text, r'\$ExtraFiles\s*=\s*@\([^)]*"_license-header-stage\.sh"')


if __name__ == "__main__":
    unittest.main()
