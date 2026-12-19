# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
Offline tests of page_coverage.py (Issue #126, plan 43, owner 2026-12-07): a counter that proves every content page of a
report is used in an evaluation, by an item and by the language step. No model, no clock, fictitious text (R34).
Written before the module, so every test fails until it exists (R20).
"""
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import page_coverage

PAGES = 12


class Fixture:
    """A work folder with one report of 12 pages: an excluded cover, two contents pages, an annex at the end."""

    def __init__(self, folder, excluded=(1,), front=(3, 4), empty=(), sections=None, sent=None, language=None,
                 write_sent=True):
        self.work = Path(folder)
        report = self.work / "R01"
        (report / "pages").mkdir(parents=True)
        for number in range(1, PAGES + 1):
            (report / "pages" / f"p{number:03d}.md").write_text("text" if number not in empty else "", encoding="utf-8")
        meta = {"language": "fr", "excluded_pages": [{"page": n, "reason": "cover"} for n in excluded],
                "text_quality": [{"page": n, "replacement_chars": 0, "ocr": False, "empty": n in empty}
                                 for n in range(1, PAGES + 1)],
                "front_roles": {"cover": [1], "table_of_contents": list(front), "list_of_figures": None,
                                "list_of_tables": None, "executive_summary": [2], "body_start": 5}}
        (report / "report_meta.json").write_text(json.dumps(meta), encoding="utf-8")
        loop = self.work / "loop-1" / "R01"
        loop.mkdir(parents=True)
        (self.work / "loop_state.json").write_text(json.dumps({"loop": 1}), encoding="utf-8")
        sections = {"I01": [2], "I02": [5, 6, 7], "I03": [8, 9]} if sections is None else sections
        (loop / "sections.json").write_text(json.dumps({"headings": [], "items": {
            item: {"status": "ok", "pages": pages} for item, pages in sections.items()}}), encoding="utf-8")
        items = []
        for item, pages in sections.items():
            record = {"item_id": item, "status": "rated"}
            shown = pages if sent is None else sent.get(item, pages)
            if write_sent:
                record["pages_sent"] = list(shown)
            items.append(record)
        (loop / "grade.json").write_text(json.dumps({"report_id": "R01", "loop": 1, "items": items}), encoding="utf-8")
        if language is not None:
            pages = {str(n): {"annotations": [], "rejected": 0, "not_run": n in language.get("not_run", ())}
                     for n in language["judged"]}
            (loop / "language.json").write_text(json.dumps({"annotations": [], "rejected": 0, "pages": pages}), encoding="utf-8")


class CoverageTests(unittest.TestCase):

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)

    def build(self, **kw):
        Fixture(self.folder, **kw)
        return page_coverage.build_document(self.folder, "R01", 1)

    def test_the_pages_are_sorted_by_kind_and_the_annexes_after_the_references_are_uncovered(self):
        doc = self.build()
        self.assertEqual(doc["pages_total"], PAGES)
        self.assertEqual(doc["kinds"]["excluded"], [1])
        self.assertEqual(doc["kinds"]["front"], [3, 4])
        self.assertEqual(doc["kinds"]["content"], [2, 5, 6, 7, 8, 9, 10, 11, 12])
        self.assertEqual((doc["content_pages"], doc["covered_pages"], doc["uncovered_pages"]), (9, 6, 3))
        self.assertEqual(doc["uncovered"], [10, 11, 12])
        self.assertEqual(doc["uncovered_ranges"], "10-12")
        self.assertFalse(doc["complete"])

    def test_an_annex_held_by_an_item_is_covered(self):
        doc = self.build(sections={"I01": [2], "I02": [5, 6, 7], "I03": [8, 9, 10, 11, 12]})
        self.assertEqual(doc["uncovered"], [])
        self.assertTrue(doc["complete"])

    def test_the_front_and_excluded_pages_are_never_listed_as_uncovered(self):
        doc = self.build(sections={"I01": [2]})
        for number in (1, 3, 4):
            self.assertNotIn(number, doc["uncovered"])

    def test_a_blank_page_is_neither_content_nor_expected_by_the_language_step(self):
        doc = self.build(empty=(12,), language={"judged": [2, 5, 6, 7, 8, 9, 10, 11, 3, 4]})
        self.assertIn(12, doc["kinds"]["blank"])
        self.assertNotIn(12, doc["kinds"]["content"])
        self.assertEqual(doc["language"]["missing"], [])

    def test_the_pages_each_item_sent_are_counted_from_the_record(self):
        doc = self.build()
        self.assertEqual(doc["items"]["I02"], {"section_pages": 3, "pages_sent": 3, "source": "recorded"})

    def test_a_page_of_a_section_that_was_not_sent_is_a_refusal_naming_the_item_and_the_page(self):
        Fixture(self.folder, sent={"I02": [5, 6]})
        with self.assertRaises(page_coverage.CoverageError) as caught:
            page_coverage.build_document(self.folder, "R01", 1)
        self.assertIn("I02", str(caught.exception))
        self.assertIn("7", str(caught.exception))

    def test_a_page_not_sent_is_not_covered_even_when_the_section_holds_it_in_an_old_record(self):
        # An old record has no pages_sent: the section pages are read and the item says so.
        doc = self.build(write_sent=False)
        self.assertEqual(doc["items"]["I02"]["source"], "section_pages")
        self.assertEqual(doc["covered_pages"], 6)
        self.assertEqual(doc["records_without_pages_sent"], ["I01", "I02", "I03"])

    def test_the_language_pages_judged_are_read_against_the_pages_expected(self):
        doc = self.build(language={"judged": [2, 3, 4, 5, 6, 7, 8, 9, 10], "not_run": [4]})
        self.assertEqual(doc["language"]["expected"], 11)  # every page that is neither excluded nor blank
        self.assertEqual(doc["language"]["judged"], 8)
        self.assertEqual(doc["language"]["not_run"], [4])
        self.assertEqual(doc["language"]["missing"], [11, 12])

    def test_an_item_whose_section_is_not_ok_covers_nothing(self):
        Fixture(self.folder)
        path = self.folder / "loop-1" / "R01" / "sections.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["items"]["I03"] = {"status": "section_not_found"}
        path.write_text(json.dumps(data), encoding="utf-8")
        doc = page_coverage.build_document(self.folder, "R01", 1)
        self.assertIn(8, doc["uncovered"])
        self.assertNotIn("I03", doc["items"])

    def test_a_not_run_record_covers_nothing_even_when_it_names_pages_sent(self):
        # Review round 1 of plan 43: pages_sent is filled before the call, so a record that did not run still lists them.
        Fixture(self.folder)
        path = self.folder / "loop-1" / "R01" / "grade.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for record in data["items"]:
            if record["item_id"] == "I03":
                record["status"] = "not_run"
        path.write_text(json.dumps(data), encoding="utf-8")
        doc = page_coverage.build_document(self.folder, "R01", 1)
        self.assertIn(8, doc["uncovered"])
        self.assertIn(9, doc["uncovered"])

    def test_the_refusal_for_a_page_not_sent_carries_the_item_and_the_pages(self):
        Fixture(self.folder, sent={"I02": [5, 6]})
        with self.assertRaises(page_coverage.PageNotSentError) as caught:
            page_coverage.build_document(self.folder, "R01", 1)
        self.assertEqual((caught.exception.item_id, caught.exception.pages), ("I02", [7]))

    def test_a_cover_page_of_a_front_role_is_excluded_even_when_the_excluded_list_misses_it(self):
        Fixture(self.folder, excluded=())
        doc = page_coverage.build_document(self.folder, "R01", 1)
        self.assertEqual(doc["kinds"]["excluded"], [1])
        self.assertNotIn(1, doc["kinds"]["content"])

    def test_a_malformed_language_page_key_or_grade_record_is_a_named_refusal_never_a_crash(self):
        Fixture(self.folder, language={"judged": [2]})
        path = self.folder / "loop-1" / "R01" / "language.json"
        path.write_text(json.dumps({"pages": {"first": {"not_run": False}}}), encoding="utf-8")
        with self.assertRaises(page_coverage.CoverageError):
            page_coverage.build_document(self.folder, "R01", 1)
        (self.folder / "loop-1" / "R01" / "grade.json").write_text(json.dumps({"items": [{"status": "rated"}]}), encoding="utf-8")
        path.unlink()
        doc = page_coverage.build_document(self.folder, "R01", 1)  # a record with no item id is ignored
        self.assertEqual(doc["covered_pages"], 0)

    def test_the_same_files_give_the_same_document_every_time(self):
        doc = self.build(language={"judged": [2, 5]})
        again = page_coverage.build_document(self.folder, "R01", 1)
        self.assertEqual(json.dumps(doc, sort_keys=True), json.dumps(again, sort_keys=True))

    def test_the_document_holds_numbers_and_ids_only(self):
        text = json.dumps(self.build())
        self.assertNotIn("text", text.replace("pages_total", "").replace("content", "").replace("records", ""))


class CommandLineTests(unittest.TestCase):

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)

    def run_main(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = page_coverage.main([str(a) for a in argv])
        return code, out.getvalue()

    def test_exit_1_names_the_uncovered_pages_and_exit_0_is_a_complete_count(self):
        Fixture(self.folder)
        code, text = self.run_main("--work", self.folder, "--report", "R01", "--json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(text)["uncovered_ranges"], "10-12")
        other = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other, True)
        Fixture(other, sections={"I01": [2], "I02": [5, 6, 7], "I03": [8, 9, 10, 11, 12]})
        self.assertEqual(self.run_main("--work", other, "--report", "R01")[0], 0)

    def test_exit_2_for_a_page_not_sent_and_for_a_missing_report(self):
        Fixture(self.folder, sent={"I03": [8]})
        self.assertEqual(self.run_main("--work", self.folder, "--report", "R01")[0], 2)
        self.assertEqual(self.run_main("--work", self.folder, "--report", "R09")[0], 2)

    def test_the_loop_defaults_to_the_current_loop(self):
        Fixture(self.folder)
        code, text = self.run_main("--work", self.folder, "--report", "R01", "--json")
        self.assertEqual(json.loads(text)["loop"], 1)

    def test_a_missing_front_roles_setting_is_named(self):
        Fixture(self.folder)
        settings = Path(tempfile.mkdtemp()) / "settings.json"
        self.addCleanup(shutil.rmtree, settings.parent, True)
        settings.write_text("{}", encoding="utf-8")
        with self.assertRaises(page_coverage.CoverageError) as caught:
            page_coverage.build_document(self.folder, "R01", 1, settings_path=settings)
        self.assertIn("front_roles", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
