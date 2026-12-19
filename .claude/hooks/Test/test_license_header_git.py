# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
Offline suite for scripts/docs/license_header_git.py, the git layer of the licence header tool
(Issue #137): the file universe, dates and authors from history, the attestation record found from
a second checkout, the licence identifier and the profile author.

Every repository is a throwaway built with fixed dates (1999-01-15, 1999-06-20) and fictitious
identities (R34, R21). Proves: tracked and untracked-not-ignored files are listed and ignored ones are
not, names with spaces and accents survive, the staged universe holds only added or modified files,
the creation date follows a rename, an untracked file has none, the first author is the adder, the
record is the same from a second checkout, an absent record is None and a broken one is named, the
last revision and the contributors come from history, and a path or a profile name that leaves its
folder is refused. Does not prove: the command line or the classification.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import license_header_testkit as kit  # noqa: E402

sys.path.insert(0, str(kit.SCRIPTS_DOCS))
import license_header_git as lhg  # noqa: E402

T = kit.GIT_TIMEOUT_S


class GitFixture(unittest.TestCase):
    """A temporary folder that holds one repository, removed after each test."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.repo = kit.make_repo(self.base / "repo")


class TestUniverse(GitFixture):
    """list_universe reads the index and the working tree through git."""

    def test_universe_has_tracked_and_untracked_not_ignored(self):
        kit.write_file(self.repo, ".gitignore", "ignored.txt\n")
        kit.write_file(self.repo, "tracked.py", "x = 1\n")
        kit.commit_all(self.repo, "first")
        kit.write_file(self.repo, "untracked.py", "y = 2\n")
        kit.write_file(self.repo, "ignored.txt", "z\n")
        self.assertEqual(lhg.list_universe(self.repo, T), [".gitignore", "tracked.py", "untracked.py"])

    def test_universe_handles_spaces_and_accents(self):
        name = "dossier é/fichier à b.py"
        kit.write_file(self.repo, name, "x = 1\n")
        self.assertEqual(lhg.list_universe(self.repo, T), [name])

    def test_staged_universe_has_added_files_only(self):
        kit.write_file(self.repo, "old.py", "x = 1\n")
        kit.write_file(self.repo, "gone.py", "x = 1\n")
        kit.commit_all(self.repo, "first")
        kit.write_file(self.repo, "new.py", "y = 2\n")
        kit.write_file(self.repo, "unstaged.py", "z = 3\n")
        kit.run_git(self.repo, "add", "new.py")
        kit.run_git(self.repo, "rm", "-q", "gone.py")
        self.assertEqual(lhg.list_universe(self.repo, T, staged_only=True), ["new.py"])

    def test_a_folder_that_is_not_a_repository_raises_naming_the_command(self):
        with self.assertRaises(lhg.GitError) as ctx:
            lhg.list_universe(self.base, T)
        self.assertIn("ls-files", str(ctx.exception))


class TestHistory(GitFixture):
    """Dates and authors come from the commits that added or touched a file."""

    def test_creation_date_follows_a_rename(self):
        kit.write_file(self.repo, "a.py", "x = 1\nprint(x)\nprint(x + 1)\nprint(x + 2)\n")
        kit.commit_all(self.repo, "add", date=kit.FIRST_DATE)
        kit.run_git(self.repo, "mv", "a.py", "b.py")
        kit.commit_all(self.repo, "rename", author=kit.SECOND_AUTHOR, date=kit.SECOND_DATE)
        self.assertEqual(lhg.creation_date(self.repo, "b.py", T), "1999-01-15")

    def test_creation_date_is_none_for_untracked(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        kit.commit_all(self.repo, "add")
        kit.write_file(self.repo, "new.py", "y = 2\n")
        self.assertIsNone(lhg.creation_date(self.repo, "new.py", T))

    def test_first_author_is_the_adder(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        kit.commit_all(self.repo, "add", author=kit.AUTHOR, date=kit.FIRST_DATE)
        kit.write_file(self.repo, "a.py", "x = 2\n")
        kit.commit_all(self.repo, "edit", author=kit.SECOND_AUTHOR, date=kit.SECOND_DATE)
        self.assertEqual(lhg.first_author(self.repo, "a.py", T), kit.AUTHOR)

    def test_a_repository_without_a_commit_has_no_history(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        self.assertIsNone(lhg.creation_date(self.repo, "a.py", T))
        self.assertEqual(lhg.contributors(self.repo, "a.py", T), [])

    def test_first_author_is_none_for_untracked(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        self.assertIsNone(lhg.first_author(self.repo, "a.py", T))

    def test_last_revision_date_is_the_newest_commit_touching_the_file(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        kit.commit_all(self.repo, "add", date=kit.FIRST_DATE)
        kit.write_file(self.repo, "a.py", "x = 2\n")
        kit.commit_all(self.repo, "edit", author=kit.SECOND_AUTHOR, date=kit.SECOND_DATE)
        kit.write_file(self.repo, "other.py", "z = 1\n")
        kit.commit_all(self.repo, "other", date="1999-12-01T12:00:00+0000")
        self.assertEqual(lhg.last_revision_date(self.repo, "a.py", T), "1999-06-20")
        kit.write_file(self.repo, "fresh.py", "y = 1\n")
        self.assertIsNone(lhg.last_revision_date(self.repo, "fresh.py", T))

    def test_contributors_are_distinct_authors_sorted(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        kit.commit_all(self.repo, "add", author=kit.SECOND_AUTHOR, date=kit.FIRST_DATE)
        kit.write_file(self.repo, "a.py", "x = 2\n")
        kit.commit_all(self.repo, "edit", author=kit.AUTHOR, date=kit.SECOND_DATE)
        kit.write_file(self.repo, "a.py", "x = 3\n")
        kit.commit_all(self.repo, "edit again", author=kit.SECOND_AUTHOR, date="1999-07-01T12:00:00+0000")
        self.assertEqual(lhg.contributors(self.repo, "a.py", T), [kit.AUTHOR, kit.SECOND_AUTHOR])

    def test_a_name_that_looks_like_a_glob_is_taken_literally(self):
        kit.write_file(self.repo, "a[1].py", "x = 1\n")
        kit.write_file(self.repo, "a1.py", "x = 2\n")
        kit.commit_all(self.repo, "add", date=kit.FIRST_DATE)
        self.assertEqual(lhg.creation_date(self.repo, "a[1].py", T), "1999-01-15")


class TestHistoryIndex(GitFixture):
    """One pass over the history answers what the per-file calls answer, for every file at once."""

    def build_history(self):
        body = "".join(f"line {i}\n" for i in range(12))
        kit.write_file(self.repo, "a.py", body)
        kit.write_file(self.repo, "keep.py", "keep = 1\n")
        kit.commit_all(self.repo, "add", author=kit.AUTHOR, date=kit.FIRST_DATE)
        kit.write_file(self.repo, "a.py", body + "more\n")
        kit.commit_all(self.repo, "edit", author=kit.SECOND_AUTHOR, date=kit.SECOND_DATE)
        kit.run_git(self.repo, "mv", "a.py", "b.py")
        kit.commit_all(self.repo, "rename", author=kit.AUTHOR, date="1999-07-01T12:00:00+0000")
        kit.run_git(self.repo, "rm", "-q", "keep.py")
        kit.write_file(self.repo, "c.py", "c = 1\n")
        kit.commit_all(self.repo, "delete and add", author=kit.SECOND_AUTHOR, date="1999-08-01T12:00:00+0000")

    def test_index_lists_the_files_that_exist_and_drops_the_deleted_and_renamed_names(self):
        self.build_history()
        index = lhg.history_index(self.repo, T)
        self.assertEqual(sorted(index), ["b.py", "c.py"])

    def test_index_follows_a_rename_for_creation_authors_and_contributors(self):
        self.build_history()
        entry = lhg.history_index(self.repo, T)["b.py"]
        self.assertEqual(entry.created, "1999-01-15")
        self.assertEqual(entry.first_author, kit.AUTHOR)
        self.assertEqual(entry.last_revised, "1999-07-01")
        self.assertEqual(entry.contributors, [kit.AUTHOR, kit.SECOND_AUTHOR])

    def test_index_agrees_with_the_per_file_functions(self):
        self.build_history()
        index = lhg.history_index(self.repo, T)
        for rel in ("b.py", "c.py"):
            with self.subTest(rel=rel):
                self.assertEqual(index[rel].created, lhg.creation_date(self.repo, rel, T))
                self.assertEqual(index[rel].first_author, lhg.first_author(self.repo, rel, T))
                self.assertEqual(index[rel].last_revised, lhg.last_revision_date(self.repo, rel, T))
                self.assertEqual(index[rel].contributors, lhg.contributors(self.repo, rel, T))

    def test_index_of_a_repository_without_a_commit_is_empty(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        self.assertEqual(lhg.history_index(self.repo, T), {})

    def test_index_of_a_folder_that_is_not_a_repository_raises_naming_the_command(self):
        with self.assertRaises(lhg.GitError) as ctx:
            lhg.history_index(self.base, T)
        self.assertIn("log", str(ctx.exception))


class TestRecord(GitFixture):
    """The attestation record lives in the main checkout and is read from any checkout."""

    def write_record(self, text: str) -> Path:
        path = self.repo / ".claude" / "local-attestation.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_record_found_from_a_second_checkout(self):
        kit.write_file(self.repo, "a.py", "x = 1\n")
        kit.commit_all(self.repo, "add")
        self.write_record(json.dumps({"schema": 1, "profile": "wick"}))
        second = self.base / "second"
        kit.run_git(self.repo, "worktree", "add", "-q", str(second), "-b", "side")
        self.assertEqual(lhg.read_record(second, T)["profile"], "wick")
        self.assertEqual(lhg.main_clone_root(second, T).resolve(), self.repo.resolve())

    def test_record_absent_is_none(self):
        self.assertIsNone(lhg.read_record(self.repo, T))

    def test_record_not_json_raises_naming_the_path(self):
        self.write_record("not json")
        with self.assertRaises(ValueError) as ctx:
            lhg.read_record(self.repo, T)
        self.assertIn("local-attestation.json", str(ctx.exception))


class TestLicenceAndProfile(unittest.TestCase):
    """The licence identifier and the profile author are read from plain files."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_licence_id_read_from_the_first_spdx_line(self):
        (self.root / "LICENSE").write_text("SPDX-License-Identifier: Example-1.0\n\nText\n", encoding="utf-8")
        self.assertEqual(lhg.read_licence_id(self.root / "LICENSE"), "Example-1.0")

    def test_licence_id_missing_raises_naming_the_file(self):
        (self.root / "LICENSE").write_text("Just text\n", encoding="utf-8")
        with self.assertRaises(ValueError) as ctx:
            lhg.read_licence_id(self.root / "LICENSE")
        self.assertIn("LICENSE", str(ctx.exception))
        with self.assertRaises(ValueError):
            lhg.read_licence_id(self.root / "absent")

    def test_profile_author_name_reads_the_author_block(self):
        (self.root / "profiles").mkdir()
        (self.root / "profiles" / "wick.yaml").write_text(
            'name: top-level-name\nauthor:\n  # comment\n  name: "Jane Wick"  # trailing\n  email: student@example.org\n'
            "scopus:\n  name: not-this\n", encoding="utf-8")
        self.assertEqual(lhg.profile_author_name(self.root, "wick"), "Jane Wick")

    def test_profile_author_name_refuses_a_name_that_leaves_the_folder_and_a_missing_name(self):
        (self.root / "profiles").mkdir()
        (self.root / "profiles" / "bare.yaml").write_text("name: bare\nauthor:\n  email: x@example.org\n", encoding="utf-8")
        for bad in ("../secret", "a/b", "", "..\\x"):
            with self.assertRaises(ValueError, msg=bad):
                lhg.profile_author_name(self.root, bad)
        with self.assertRaises(ValueError) as ctx:
            lhg.profile_author_name(self.root, "bare")
        self.assertIn("bare.yaml", str(ctx.exception))
        with self.assertRaises(ValueError):
            lhg.profile_author_name(self.root, "ghost")

    def test_profile_reader_decodes_what_the_powershell_writer_escapes(self):
        # ConvertTo-RtYamlQuoted writes a backslash and a double quote escaped; a single-quoted value doubles its quote.
        (self.root / "profiles").mkdir()
        lines = ["name: esc", "author:",
                 r'  name: "Marie \"Mimi\" O' + "'" + 'Neil"',
                 "  email: 'a''b@example.org'",
                 r'  institution: "C:\\labs"']
        (self.root / "profiles" / "esc.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
        fields = lhg.profile_author_fields(self.root / "profiles" / "esc.yaml")
        self.assertEqual(fields["name"], 'Marie "Mimi" O' + "'" + 'Neil')
        self.assertEqual(fields["email"], "a'b@example.org")
        self.assertEqual(fields["institution"], "C:" + chr(92) + "labs")

    def test_profile_author_fields_reads_the_block_as_a_mapping(self):
        (self.root / "profiles").mkdir()
        (self.root / "profiles" / "wick.yaml").write_text(
            "name: wick\nauthor:\n  name: Jane Wick\n  email: Student@Example.org\n  orcid: \"0000-0002-1825-0097\"\n"
            "  researchgate: \"\"\n  letter:\n    email: nested@example.org\n", encoding="utf-8")
        fields = lhg.profile_author_fields(self.root / "profiles" / "wick.yaml")
        self.assertEqual(fields["name"], "Jane Wick")
        self.assertEqual(fields["email"], "Student@Example.org")
        self.assertEqual(fields["orcid"], "0000-0002-1825-0097")
        self.assertEqual(fields["researchgate"], "")


if __name__ == "__main__":
    unittest.main()
