# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-12

"""
Offline tests of page_scope.py (Issue #126, plan 43, owner 2026-12-12): the pages the owner says hold no content to evaluate
become excluded pages, and what the loop folders kept for them is removed. Fictitious folders only (R34).
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import page_coverage
import page_scope
import ugs_config

META_NAME = ugs_config.load(ugs_config.default_path())[page_coverage.META_NAME_KEY]


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


class ParsePagesTests(unittest.TestCase):

    def test_ranges_and_lists_give_the_sorted_pages_once_each(self):
        self.assertEqual(page_scope.parse_pages("90-95", 95), [90, 91, 92, 93, 94, 95])
        self.assertEqual(page_scope.parse_pages("7,3-4,4", 10), [3, 4, 7])

    def test_a_bad_list_a_reversed_range_or_a_page_outside_the_report_is_refused(self):
        for bad in ("", "a-b", "9-3", "0-2", "90-96", "3;4"):
            with self.subTest(bad=bad), self.assertRaises(page_scope.PageScopeError):
                page_scope.parse_pages(bad, 95)


class MarkNoContentTests(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        write(self.tmp / "R01" / META_NAME, {"language": "fr", "excluded_pages": [{"page": 1, "reason": "cover"}],
                                             "text_quality": [{"page": number, "empty": False} for number in range(1, 11)],
                                             "front_roles": {}})
        loop = self.tmp / "loop-1" / "R01"
        write(loop / "language.json", {"annotations": [], "rejected": 0, "not_run": [], "pages": {
            str(number): {"annotations": [{"page": number, "code": "O", "quote": "x"}] if number in (9, 4) else [], "rejected": 0,
                          "not_run": False} for number in range(2, 11)}})
        write(loop / "sections.json", {"headings": [], "items": {}, "uncovered": {"pages": [8, 9, 10], "headings": []}})

    def test_the_pages_become_excluded_with_the_reason_and_the_cover_keeps_its_own(self):
        result = page_scope.mark_no_content(self.tmp, "R01", [9, 10])
        meta = json.loads((self.tmp / "R01" / META_NAME).read_text(encoding="utf-8"))
        self.assertEqual(result["excluded"], 2)
        self.assertEqual(meta["excluded_pages"], [{"page": 1, "reason": "cover"}, {"page": 9, "reason": "owner_no_content"},
                                                  {"page": 10, "reason": "owner_no_content"}])
        self.assertEqual(page_coverage.report_kinds(self.tmp, "R01")["excluded"], [1, 9, 10])

    def test_the_language_records_and_findings_of_these_pages_are_removed_and_the_others_kept(self):
        result = page_scope.mark_no_content(self.tmp, "R01", [9, 10])
        language = json.loads((self.tmp / "loop-1" / "R01" / "language.json").read_text(encoding="utf-8"))
        self.assertEqual(result["language_pages"], 2)
        self.assertNotIn("9", language["pages"])
        self.assertEqual([a["page"] for a in language["annotations"]], [4])

    def test_the_pages_leave_the_uncovered_list_of_the_sections(self):
        result = page_scope.mark_no_content(self.tmp, "R01", [9, 10])
        sections = json.loads((self.tmp / "loop-1" / "R01" / "sections.json").read_text(encoding="utf-8"))
        self.assertEqual((sections["uncovered"]["pages"], result["uncovered"]), ([8], 2))

    def test_a_second_run_changes_nothing_and_a_dry_run_writes_nothing(self):
        before = (self.tmp / "R01" / META_NAME).read_text(encoding="utf-8")
        self.assertEqual(page_scope.mark_no_content(self.tmp, "R01", [9], dry_run=True)["excluded"], 1)
        self.assertEqual((self.tmp / "R01" / META_NAME).read_text(encoding="utf-8"), before)
        page_scope.mark_no_content(self.tmp, "R01", [9])
        again = page_scope.mark_no_content(self.tmp, "R01", [9])
        self.assertEqual((again["excluded"], again["language_pages"], again["uncovered"]), (0, 0, 0))

    def test_a_run_interrupted_after_the_metadata_is_finished_by_the_next_one(self):
        # review round 1: the metadata is written first, so a crash before language.json leaves the pages excluded with their findings
        meta_path = self.tmp / "R01" / META_NAME
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["excluded_pages"].append({"page": 9, "reason": "owner_no_content"})
        write(meta_path, meta)
        again = page_scope.mark_no_content(self.tmp, "R01", [9])
        language = json.loads((self.tmp / "loop-1" / "R01" / "language.json").read_text(encoding="utf-8"))
        self.assertEqual((again["excluded"], again["language_pages"]), (0, 1))
        self.assertNotIn("9", language["pages"])

    def test_a_loop_folder_moved_aside_by_reopen_is_never_rewritten(self):
        # code review 2026-12-18: `loop-*/R01` also matched `loop-1.reopened/R01`, which `reopen` keeps untouched on purpose
        aside = self.tmp / "loop-1.reopened" / "R01"
        write(aside / "language.json", {"annotations": [], "rejected": 0, "not_run": [], "pages": {
            "9": {"annotations": [{"page": 9, "code": "O", "quote": "x"}], "rejected": 0, "not_run": False}}})
        before = (aside / "language.json").read_text(encoding="utf-8")
        result = page_scope.mark_no_content(self.tmp, "R01", [9])
        self.assertEqual((aside / "language.json").read_text(encoding="utf-8"), before)
        self.assertEqual(result["language_pages"], 1)  # the one of loop-1 only

    def test_a_report_with_no_metadata_is_refused(self):
        with self.assertRaises(page_coverage.CoverageError):
            page_scope.mark_no_content(self.tmp, "R09", [3])


if __name__ == "__main__":
    unittest.main()
