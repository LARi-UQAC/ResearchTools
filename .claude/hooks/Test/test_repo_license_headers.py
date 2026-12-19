# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
Live-tree suite for the licence header rule (Issue #137, R40, gate 1): the tool of
scripts/docs/license_header.py runs `--check` over THIS repository, so a file with no header,
created by hand or by a session, stops the offline suite and prevents `.rt-green.json`.

Reads the tracked data file and LICENSE of the clone (no machine-local state, R21) and runs the
checker in a subprocess bounded by the `test_timeout_s` of the data file (R10). Proves: the real
tree has no missing, foreign, unsupported or non-UTF-8 file, the checker can fail (a throwaway
repository with one headerless file exits 2 and names it, R20), and a failure prints the command
that fixes it. Does not prove: the unit behaviour of the tool (test_license_header*.py).
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import license_header_testkit as kit  # noqa: E402

REPO = kit.REPO
TOOL = REPO / "scripts" / "docs" / "license_header.py"
DATA = REPO / "scripts" / "docs" / "license-header.json"


def timeout_s() -> int:
    """Purpose: the live-tree timeout, read from the data file (R0)."""
    return int(json.loads(DATA.read_text(encoding="utf-8"))["test_timeout_s"]["value"])


def run_tool(repo: Path, *args: str):
    """Purpose: run the checker on a repository and return the completed process."""
    return subprocess.run([sys.executable, str(TOOL), "--repo-root", str(repo), *args],
                          capture_output=True, text=True, encoding="utf-8", timeout=timeout_s())


class TestLiveTree(unittest.TestCase):
    """The real repository obeys R40."""

    def test_every_file_of_the_repository_carries_the_header_or_is_covered(self):
        proc = run_tool(REPO, "--check")
        offenders = [line for line in proc.stdout.splitlines() if "\t" in line]
        self.assertEqual(proc.returncode, 0,
                         "files without a valid licence header (R40):\n  " + "\n  ".join(offenders[:25])
                         + ("\n  ..." if len(offenders) > 25 else "")
                         + "\nfix: python scripts/docs/license_header.py --apply --path <file>\n" + proc.stderr)


class TestTheCheckCanFail(unittest.TestCase):
    """A check with no demonstrated failure is a check nobody has run (R20)."""

    def test_a_throwaway_repository_with_a_headerless_file_exits_2_and_names_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = kit.make_tool_repo(Path(tmp) / "repo", {})
            kit.write_file(repo, "new.py", "x = 1\n")
            proc = run_tool(repo, "--check")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("missing\tnew.py", proc.stdout)


def first_line_hides_the_description(text: str) -> bool:
    """Purpose: a command with no front matter takes its first line as its description, so an HTML comment there hides it."""
    return not text.startswith("---") and text.lstrip("\ufeff").startswith("<!--")


class TestACommandKeepsItsDescription(unittest.TestCase):
    """Claude Code reads the first line of a command with no front matter as its description (found after the sweep of
    Issue 137: 26 commands showed `<!--` in the skill list). The header of such a file goes below its title line."""

    def test_no_command_of_the_repository_starts_with_a_comment(self):
        offenders = []
        for path in sorted((REPO / ".claude" / "commands").glob("*.md")):
            if first_line_hides_the_description(path.read_text(encoding="utf-8")):
                offenders.append(path.name)
        self.assertEqual(offenders, [], "commands whose description is an HTML comment: " + ", ".join(offenders))

    def test_the_check_can_fail(self):
        self.assertTrue(first_line_hides_the_description("<!--\nSPDX-License-Identifier: X\n-->\n# Title\n"))
        self.assertFalse(first_line_hides_the_description("# Title\n\nBody\n"))
        self.assertFalse(first_line_hides_the_description("---\ndescription: x\n---\n<!--\nheader\n-->\n"))

    def test_every_command_still_carries_its_header_below_the_title(self):
        # R40 is unchanged: the header is not dropped, it moves below the title line.
        for path in sorted((REPO / ".claude" / "commands").glob("*.md")):
            text = path.read_text(encoding="utf-8")
            if not text.startswith("---"):
                self.assertTrue(text.startswith("# ") and "SPDX-License-Identifier:" in text.split("\n", 12)[1] + text.split("\n", 12)[2],
                                f"{path.name}: title, then the header expected")


if __name__ == "__main__":
    unittest.main()
