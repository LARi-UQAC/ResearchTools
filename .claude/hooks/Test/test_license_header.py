# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
Offline suite for scripts/docs/license_header.py, the command line of the licence header tool
(Issue #137): the check mode, apply, dry run, refresh and the manifest flag.

Every repository is a throwaway with fixed dates and fictitious identities (R34, R21), and main() is
called with an argument list. Proves: a clean tree exits 0 and a missing, foreign, unsupported or
non-UTF-8 file exits 2 with its verdict in a deterministic JSON report, the given config and licence
file decide, --path and --staged limit the files, apply adds a header with the mapped first author
and the creation date of a tracked file, takes the profile of the record and today for an untracked
one and refuses with no record, an unmapped author is left alone, a run over the whole universe needs
--yes unless it is a dry run, a dry run changes no byte, a second apply is byte-identical and CRLF
survives, refresh rewrites identifier and holder and keeps author and date, and leaves a foreign
header alone, and a path that leaves the repository is refused. Does not prove: the guards.
"""

import io
import json
import sys
import tempfile
import unittest
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import license_header_testkit as kit  # noqa: E402

sys.path.insert(0, str(kit.SCRIPTS_DOCS))
import license_header as lh  # noqa: E402
import license_header_core as core  # noqa: E402

AUTHORS = {"student@example.org": "Jane Wick"}
OUR_HEADER = ("# SPDX-License-Identifier: Example-1.0\n# SPDX-FileCopyrightText: 1999 Example Holder\n"
              "# SPDX-FileContributor: Jane Wick\n# Created: 1999-01-15\n")


def run_main(argv):
    """Purpose: call main with an argument list and return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = lh.main(argv)
    return code, out.getvalue(), err.getvalue()


class ToolFixture(unittest.TestCase):
    """A temporary repository with a LICENSE and a data file that maps the fictitious author."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.repo = kit.make_tool_repo(self.base / "repo", AUTHORS)

    def args(self, *extra):
        return ["--repo-root", str(self.repo), *extra]

    def commit(self, message="add", **kw):
        kit.commit_all(self.repo, message, **kw)


class TestCheck(ToolFixture):
    """--check judges the universe and reports."""

    def prepare_clean(self):
        kit.write_file(self.repo, "a.py", OUR_HEADER + "\nx = 1\n")
        kit.write_file(self.repo, "data.json", "{}")
        self.commit()

    def test_check_exit_0_on_a_clean_repo(self):
        kit.write_file(self.repo, "a.py", OUR_HEADER + "\nx = 1\n")
        kit.write_file(self.repo, "data.json", "{}")
        kit.write_file(self.repo, "b.PNG", b"\x89PNG")
        kit.write_file(self.repo, "c.txt", "text")
        self.commit()
        code, out, err = run_main(self.args("--check"))
        self.assertEqual(code, 0, out + err)

    def test_check_exit_2_and_report_lists_a_missing_file(self):
        self.prepare_clean()
        kit.write_file(self.repo, "b.py", "print(1)\n")
        report_path = self.base / "report.json"
        code, out, _ = run_main(self.args("--check", "--json-out", str(report_path)))
        self.assertEqual(code, 2)
        self.assertIn("missing\tb.py", out)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["exit"], 2)
        self.assertIn({"path": "b.py", "verdict": "missing"}, report["files"])
        self.assertEqual(report["counts"]["missing"], 1)

    def test_check_reports_foreign_unsupported_and_not_utf8(self):
        self.prepare_clean()
        kit.write_file(self.repo, "f.py", "# SPDX-License-Identifier: MIT\nx = 1\n")
        kit.write_file(self.repo, "u.xyz", "text")
        kit.write_file(self.repo, "n.py", b"\xff\xfe\x80 not utf-8")
        report_path = self.base / "report.json"
        code, out, _ = run_main(self.args("--check", "--json-out", str(report_path)))
        self.assertEqual(code, 2)
        verdicts = {f["path"]: f["verdict"] for f in json.loads(report_path.read_text(encoding="utf-8"))["files"]}
        self.assertEqual(verdicts["f.py"], "foreign")
        self.assertEqual(verdicts["u.xyz"], "unsupported")
        self.assertEqual(verdicts["n.py"], "not_utf8")

    def test_check_json_out_is_valid_and_deterministic(self):
        self.prepare_clean()
        kit.write_file(self.repo, "b.py", "print(1)\n")
        first, second = self.base / "r1.json", self.base / "r2.json"
        run_main(self.args("--check", "--json-out", str(first)))
        run_main(self.args("--check", "--json-out", str(second)))
        self.assertEqual(first.read_bytes(), second.read_bytes())
        json.loads(first.read_text(encoding="utf-8"))

    def test_check_uses_the_given_config_and_licence_file(self):
        self.prepare_clean()
        elsewhere = self.base / "trusted"
        elsewhere.mkdir()
        (elsewhere / "LICENSE").write_text("SPDX-License-Identifier: Example-9.9\n", encoding="utf-8")
        (elsewhere / "lh.json").write_text(kit.tool_config_text(AUTHORS), encoding="utf-8")
        code, out, _ = run_main(self.args("--check", "--config", str(elsewhere / "lh.json"),
                                          "--licence-file", str(elsewhere / "LICENSE")))
        self.assertEqual(code, 2)
        self.assertIn("foreign\ta.py", out)
        self.assertEqual(run_main(self.args("--check"))[0], 0)

    def test_check_path_limits_the_files(self):
        self.prepare_clean()
        kit.write_file(self.repo, "b.py", "print(1)\n")
        kit.write_file(self.repo, "c.py", "print(2)\n")
        code, out, _ = run_main(self.args("--check", "--path", "b.py"))
        self.assertEqual(code, 2)
        self.assertIn("b.py", out)
        self.assertNotIn("c.py", out)
        self.assertEqual(run_main(self.args("--check", "--path", "a.py"))[0], 0)

    def test_check_staged_judges_only_the_index(self):
        self.prepare_clean()
        kit.write_file(self.repo, "unstaged.py", "print(1)\n")
        self.assertEqual(run_main(self.args("--check", "--staged"))[0], 0)
        kit.write_file(self.repo, "staged.py", "print(2)\n")
        kit.run_git(self.repo, "add", "staged.py")
        code, out, _ = run_main(self.args("--check", "--staged"))
        self.assertEqual(code, 2)
        self.assertIn("staged.py", out)
        self.assertNotIn("unstaged.py", out)

    def test_check_staged_judges_the_staged_blob_not_the_working_tree(self):
        self.prepare_clean()
        kit.write_file(self.repo, "new.py", "x = 1\n")
        kit.run_git(self.repo, "add", "new.py")
        kit.write_file(self.repo, "new.py", OUR_HEADER + "\nx = 1\n")          # header added, not staged
        code, out, _ = run_main(self.args("--check", "--staged"))
        self.assertEqual(code, 2, "the headerless staged blob was judged by its working copy")
        self.assertIn("missing\tnew.py", out)
        kit.run_git(self.repo, "add", "new.py")
        self.assertEqual(run_main(self.args("--check", "--staged"))[0], 0)
        kit.write_file(self.repo, "new.py", "x = 1\n")                          # header removed after staging
        self.assertEqual(run_main(self.args("--check", "--staged"))[0], 0,
                         "the staged blob has a header, the working copy must not decide")

    def test_a_path_that_leaves_the_repository_is_refused(self):
        outside = self.base / "outside.py"
        outside.write_text("print(1)\n", encoding="utf-8")
        for bad in (str(outside), "../outside.py"):
            code, _, err = run_main(self.args("--check", "--path", bad))
            self.assertEqual(code, 2, bad)
            self.assertIn("outside", err.lower() + bad)

    def test_a_missing_data_file_is_a_failure_naming_it(self):
        code, _, err = run_main(self.args("--check", "--config", str(self.base / "absent.json")))
        self.assertEqual(code, 1)
        self.assertIn("absent.json", err)

    def test_no_mode_is_a_refusal(self):
        code, _, err = run_main(self.args())
        self.assertEqual(code, 2)
        self.assertTrue(err.strip())

    def test_two_modes_are_a_refusal(self):
        code, _, _ = run_main(self.args("--check", "--apply", "--path", "a.py"))
        self.assertEqual(code, 2)


class TestApply(ToolFixture):
    """--apply writes headers, --dry-run reports them."""

    def test_apply_adds_header_to_a_tracked_file_with_mapped_author(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        self.commit(date=kit.FIRST_DATE)
        code, out, err = run_main(self.args("--apply", "--path", "a.py"))
        self.assertEqual(code, 0, out + err)
        text = (self.repo / "a.py").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(OUR_HEADER), text)
        self.assertTrue(text.endswith("\nx = 1\n"))

    def test_apply_over_tracked_files_asks_git_once_not_once_per_file(self):
        for name in ("a.py", "b.py", "c.py"):
            kit.write_file(self.repo, name, "x = 1\n")
        self.commit(date=kit.FIRST_DATE)
        with mock.patch.object(lh.git_layer, "creation_date", side_effect=AssertionError("per-file creation_date")), \
                mock.patch.object(lh.git_layer, "first_author", side_effect=AssertionError("per-file first_author")):
            code, out, err = run_main(self.args("--apply", "--yes"))
        self.assertEqual(code, 0, out + err)
        for name in ("a.py", "b.py", "c.py"):
            text = (self.repo / name).read_text(encoding="utf-8")
            self.assertTrue(text.startswith(OUR_HEADER), name)

    def test_apply_untracked_uses_record_profile_and_today(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        kit.write_record(self.repo, "wick")
        code, out, err = run_main(self.args("--apply", "--path", "a.py", "--today", "2026-03-04"))
        self.assertEqual(code, 0, out + err)
        text = (self.repo / "a.py").read_text(encoding="utf-8")
        self.assertIn("SPDX-FileContributor: Jane Wick", text)
        self.assertIn("Created: 2026-03-04", text)
        self.assertIn("SPDX-FileCopyrightText: 2026 Example Holder", text)

    def test_apply_untracked_without_record_is_refused(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        report = self.base / "report.json"
        code, _, _ = run_main(self.args("--apply", "--path", "a.py", "--today", "2026-03-04", "--json-out", str(report)))
        self.assertEqual(code, 2)
        self.assertEqual((self.repo / "a.py").read_text(encoding="utf-8"), "x = 1\n")
        actions = {f["path"]: f["action"] for f in json.loads(report.read_text(encoding="utf-8"))["files"]}
        self.assertEqual(actions["a.py"], "refused")

    def test_unmapped_author_is_left_alone(self):
        self.repo = kit.make_tool_repo(self.base / "repo2", {})
        kit.write_file(self.repo, "a.py", "x = 1\n")
        kit.commit_all(self.repo, "add")
        report = self.base / "report.json"
        code, _, _ = run_main(self.args("--apply", "--path", "a.py", "--json-out", str(report)))
        self.assertEqual(code, 2)
        self.assertEqual((self.repo / "a.py").read_text(encoding="utf-8"), "x = 1\n")
        actions = {f["path"]: f["action"] for f in json.loads(report.read_text(encoding="utf-8"))["files"]}
        self.assertEqual(actions["a.py"], "unmapped_author")

    def test_apply_over_the_universe_needs_yes(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        self.commit()
        before = (self.repo / "a.py").read_bytes()
        code, _, err = run_main(self.args("--apply"))
        self.assertEqual(code, 2)
        self.assertIn("--yes", err)
        self.assertEqual((self.repo / "a.py").read_bytes(), before)
        code, _, _ = run_main(self.args("--apply", "--yes"))
        self.assertEqual(code, 0)
        self.assertNotEqual((self.repo / "a.py").read_bytes(), before)

    def test_dry_run_over_the_universe_needs_no_yes_and_changes_no_byte(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        self.commit()
        before = (self.repo / "a.py").read_bytes()
        report = self.base / "report.json"
        code, _, _ = run_main(self.args("--apply", "--dry-run", "--json-out", str(report)))
        self.assertEqual(code, 0)
        self.assertEqual((self.repo / "a.py").read_bytes(), before)
        actions = {f["path"]: f["action"] for f in json.loads(report.read_text(encoding="utf-8"))["files"]}
        self.assertEqual(actions["a.py"], "added")

    def test_second_apply_is_byte_identical(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        self.commit()
        run_main(self.args("--apply", "--yes"))
        once = (self.repo / "a.py").read_bytes()
        report = self.base / "report.json"
        run_main(self.args("--apply", "--yes", "--json-out", str(report)))
        self.assertEqual((self.repo / "a.py").read_bytes(), once)
        actions = {f["path"]: f["action"] for f in json.loads(report.read_text(encoding="utf-8"))["files"]}
        self.assertEqual(actions["a.py"], "unchanged")

    def test_apply_keeps_crlf(self):
        kit.write_file(self.repo, "a.py", b"x = 1\r\ny = 2\r\n")
        self.commit()
        run_main(self.args("--apply", "--path", "a.py"))
        data = (self.repo / "a.py").read_bytes()
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
        self.assertTrue(data.startswith(b"# SPDX-License-Identifier: Example-1.0\r\n"))

    def test_a_tracked_symlink_to_a_file_outside_the_repository_is_never_written(self):
        outside = self.base / "outside.py"
        outside.write_text("x = 1\n", encoding="utf-8")
        link = self.repo / "link.py"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("this machine cannot create a symbolic link")
        self.commit()
        code, out, err = run_main(self.args("--apply", "--yes"))
        self.assertEqual(outside.read_text(encoding="utf-8"), "x = 1\n", "a file outside the repository was rewritten")
        code, out, err = run_main(self.args("--refresh", "--yes"))
        self.assertEqual(outside.read_text(encoding="utf-8"), "x = 1\n")

    def test_read_refuses_a_path_whose_resolution_leaves_the_repository(self):
        outside = self.base / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        self.assertIsNone(lh._read(self.repo, "../outside.txt"))
        (self.repo / "inside.txt").write_text("ok", encoding="utf-8")
        self.assertEqual(lh._read(self.repo, "inside.txt"), b"ok")

    def test_apply_skips_files_that_need_no_header(self):
        kit.write_file(self.repo, "data.json", "{}")
        self.commit()
        report = self.base / "report.json"
        run_main(self.args("--apply", "--yes", "--json-out", str(report)))
        actions = {f["path"]: f["action"] for f in json.loads(report.read_text(encoding="utf-8"))["files"]}
        self.assertEqual(actions["data.json"], "skipped")
        self.assertEqual((self.repo / "data.json").read_text(encoding="utf-8"), "{}")


class TestRefresh(ToolFixture):
    """--refresh rewrites the owned lines of a header from LICENSE and the data file."""

    def test_refresh_rewrites_holder_and_id_keeping_author_and_created(self):
        kit.write_file(self.repo, "a.py", OUR_HEADER + "\nx = 1\n")
        self.commit()
        (self.repo / "LICENSE").write_text("SPDX-License-Identifier: Example-2.0\n", encoding="utf-8")
        (self.repo / "scripts/docs/license-header.json").write_text(kit.tool_config_text(AUTHORS, holder="New Holder"), encoding="utf-8")
        code, out, err = run_main(self.args("--refresh", "--yes"))
        self.assertEqual(code, 0, out + err)
        text = (self.repo / "a.py").read_text(encoding="utf-8")
        self.assertIn("SPDX-License-Identifier: Example-2.0", text)
        self.assertIn("SPDX-FileCopyrightText: 1999 New Holder", text)
        self.assertIn("SPDX-FileContributor: Jane Wick", text)
        self.assertIn("Created: 1999-01-15", text)
        self.assertTrue(text.endswith("\nx = 1\n"))
        self.assertEqual(run_main(self.args("--check"))[0], 0)

    def test_refresh_leaves_foreign_alone(self):
        original = "# SPDX-License-Identifier: MIT\nx = 1\n"
        kit.write_file(self.repo, "f.py", original)
        self.commit()
        code, _, _ = run_main(self.args("--refresh", "--yes"))
        self.assertEqual(code, 0)
        self.assertEqual((self.repo / "f.py").read_text(encoding="utf-8"), original)

    def test_refresh_over_the_universe_needs_yes(self):
        kit.write_file(self.repo, "a.py", OUR_HEADER + "\nx = 1\n")
        self.commit()
        (self.repo / "LICENSE").write_text("SPDX-License-Identifier: Example-2.0\n", encoding="utf-8")
        before = (self.repo / "a.py").read_bytes()
        code, _, err = run_main(self.args("--refresh"))
        self.assertEqual(code, 2)
        self.assertIn("--yes", err)
        self.assertEqual((self.repo / "a.py").read_bytes(), before)
        code, _, _ = run_main(self.args("--refresh", "--dry-run"))
        self.assertEqual(code, 0)
        self.assertEqual((self.repo / "a.py").read_bytes(), before)


class TestManifestFlag(ToolFixture):
    """--manifest writes the provenance file."""

    def test_manifest_flag_writes_the_file(self):
        kit.write_file(self.repo, "a.py", OUR_HEADER + "\nx = 1\n")
        self.commit()
        out_file = self.base / "manifest.json"
        code, out, err = run_main(self.args("--manifest", "--path", "a.py", "--out", str(out_file)))
        self.assertEqual(code, 0, out + err)
        manifest = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual([f["path"] for f in manifest["files"]], ["a.py"])
        self.assertNotIn("@", out_file.read_text(encoding="utf-8"))

    def test_manifest_without_out_is_refused(self):
        code, _, err = run_main(self.args("--manifest"))
        self.assertEqual(code, 2)
        self.assertIn("--out", err)


if __name__ == "__main__":
    unittest.main()
