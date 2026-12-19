# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
Offline suite for scripts/docs/license_header_manifest.py, the provenance manifest of the licence
header tool (Issue #137): per file its licence, holder, creation date, last revision and
contributors, with an ORCID and a ResearchGate link when a profile matches.

Every repository is a throwaway with fixed dates and fictitious identities (R34, R21). Proves: the
manifest is deterministic, no e-mail address ever reaches it, a contributor whose e-mail matches
(any letter case) the author of a profile gets that profile's identifiers when they are not empty,
an unmatched contributor has a name only, an empty path list gives an empty files list, and an
untracked file has empty dates and is listed under `untracked`. Does not prove: the command line flag.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import license_header_testkit as kit  # noqa: E402

sys.path.insert(0, str(kit.SCRIPTS_DOCS))
import license_header_core as core  # noqa: E402
import license_header_manifest as lhm  # noqa: E402

T = kit.GIT_TIMEOUT_S


class ManifestFixture(unittest.TestCase):
    """A repository with two commits by two authors and a profile for the first one."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = kit.make_tool_repo(Path(self._tmp.name) / "repo", {})
        self.config = core.load_config(self.repo / "scripts/docs/license-header.json")
        kit.write_file(self.repo, "a.py", "x = 1\n")
        kit.write_file(self.repo, "profiles/wick.yaml",
                       'name: wick\nauthor:\n  name: Jane Wick\n  email: STUDENT@example.org\n'
                       '  orcid: "0000-0002-1825-0097"\n  researchgate: ""\n')
        kit.commit_all(self.repo, "add", author=kit.AUTHOR, date=kit.FIRST_DATE)
        kit.write_file(self.repo, "a.py", "x = 2\n")
        kit.commit_all(self.repo, "edit", author=kit.SECOND_AUTHOR, date=kit.SECOND_DATE)

    def build(self, rels):
        return lhm.build_manifest(self.repo, rels, self.config, "Example-1.0", T)


class TestManifest(ManifestFixture):
    """The manifest is derived from history and profiles only."""

    def test_manifest_is_deterministic(self):
        first = json.dumps(self.build(["a.py", "profiles/wick.yaml"]), sort_keys=True, indent=2)
        second = json.dumps(self.build(["profiles/wick.yaml", "a.py"]), sort_keys=True, indent=2)
        self.assertEqual(first, second)

    def test_manifest_asks_git_once_not_once_per_file(self):
        with mock.patch.object(lhm.git_layer, "creation_date", side_effect=AssertionError("per-file creation_date")), \
                mock.patch.object(lhm.git_layer, "contributors", side_effect=AssertionError("per-file contributors")), \
                mock.patch.object(lhm.git_layer, "last_revision_date", side_effect=AssertionError("per-file last_revision_date")):
            manifest = self.build(["a.py", "profiles/wick.yaml"])
        self.assertEqual({f["path"] for f in manifest["files"]}, {"a.py", "profiles/wick.yaml"})
        self.assertEqual(manifest["untracked"], [])

    def test_manifest_has_no_at_sign(self):
        self.assertNotIn("@", json.dumps(self.build(["a.py", "profiles/wick.yaml"])))

    def test_manifest_shape_and_dates(self):
        manifest = self.build(["a.py"])
        self.assertEqual(manifest["schema"], 1)
        self.assertEqual(manifest["licence_id"], "Example-1.0")
        self.assertEqual(manifest["holder"], "Example Holder")
        entry = manifest["files"][0]
        self.assertEqual(entry["path"], "a.py")
        self.assertEqual(entry["licence"], "Example-1.0")
        self.assertEqual(entry["holder"], "Example Holder")
        self.assertEqual(entry["created"], "1999-01-15")
        self.assertEqual(entry["last_revised"], "1999-06-20")

    def test_contributor_joined_to_profile_gets_orcid(self):
        contributors = {c["name"]: c for c in self.build(["a.py"])["files"][0]["contributors"]}
        self.assertEqual(contributors["Jane Wick"]["orcid"], "0000-0002-1825-0097")
        self.assertNotIn("researchgate", contributors["Jane Wick"])

    def test_unmatched_contributor_has_name_only(self):
        contributors = {c["name"]: c for c in self.build(["a.py"])["files"][0]["contributors"]}
        self.assertEqual(contributors["Sam Doe"], {"name": "Sam Doe"})

    def test_contributors_are_sorted_by_name(self):
        names = [c["name"] for c in self.build(["a.py"])["files"][0]["contributors"]]
        self.assertEqual(names, sorted(names))

    def test_empty_path_list_gives_empty_files(self):
        manifest = self.build([])
        self.assertEqual(manifest["files"], [])
        self.assertEqual(manifest["untracked"], [])

    def test_untracked_file_has_no_dates_and_is_reported(self):
        kit.write_file(self.repo, "new.py", "y = 1\n")
        manifest = self.build(["new.py", "a.py"])
        entries = {f["path"]: f for f in manifest["files"]}
        self.assertEqual(entries["new.py"]["created"], "")
        self.assertEqual(entries["new.py"]["last_revised"], "")
        self.assertEqual(entries["new.py"]["contributors"], [])
        self.assertEqual(manifest["untracked"], ["new.py"])
        self.assertEqual([f["path"] for f in manifest["files"]], ["a.py", "new.py"])


if __name__ == "__main__":
    unittest.main()
