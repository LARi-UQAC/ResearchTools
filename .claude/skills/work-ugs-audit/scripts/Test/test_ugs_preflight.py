# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-06

"""
Offline tests of ugs_preflight.py (2026-12-06, owner request): before any model call, a run checks that every page of
every report fits the context window, and refuses with a clear message when a page does not. A page is never skipped.
Fictitious pages only (R34); the counter is injected, so no tokenizer is needed.
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ugs_preflight

CONFIG = {"estimate_margin": {"value": 1.25, "provenance": "fixture"}}


def words(text):
    """A fictitious counter: one token per word."""
    return len(text.split())


def ctx(window=1000, reserve=100, template="ITEM {{ITEM}} {{SECTIONS}} {{LEVELS}} {{LANGUAGE_OF_REPORT}} {{CALIBRATION_NOTE}}"):
    return SimpleNamespace(window_tokens=window, reserve_tokens=reserve, prompts={"grade_item": template},
                           levels={"absent": 0})


RUBRIC = {"items": [{"id": "I01", "title": "Short", "max_points": 5},
                    {"id": "I02", "title": "A much longer title for the second item of the rubric", "max_points": 5}]}


class TestEstimate(unittest.TestCase):

    def test_the_estimate_is_the_count_times_the_configured_margin(self):
        self.assertEqual(ugs_preflight.estimate("a b c d", words, CONFIG), 5)  # 4 * 1.25

    def test_a_missing_margin_is_a_named_error(self):
        with self.assertRaises(ugs_preflight.PreflightError) as caught:
            ugs_preflight.estimate("a", words, {})
        self.assertIn("estimate_margin", str(caught.exception))


class TestLimit(unittest.TestCase):

    def test_the_limit_is_the_window_less_the_reply_and_the_largest_template(self):
        result = ugs_preflight.page_limit(ctx(), RUBRIC, "", words, CONFIG)
        longest_item = max(ugs_preflight.estimate(
            ugs_preflight.fill_overhead(ctx(), item, "", "en"), words, CONFIG) for item in RUBRIC["items"])
        self.assertEqual(result, 1000 - 100 - longest_item)
        self.assertLess(result, 900)

    def test_a_rubric_with_no_item_is_a_named_error(self):
        # Review round 1 (2026-12-07): max() of an empty list raised a bare ValueError.
        with self.assertRaises(ugs_preflight.PreflightError) as caught:
            ugs_preflight.page_limit(ctx(), {"items": []}, "", words, CONFIG)
        self.assertIn("no item", str(caught.exception))

    def test_a_template_larger_than_the_window_is_a_named_error(self):
        with self.assertRaises(ugs_preflight.PreflightError) as caught:
            ugs_preflight.page_limit(ctx(window=10, reserve=5), RUBRIC, "", words, CONFIG)
        self.assertIn("window", str(caught.exception))


class TestOversizePages(unittest.TestCase):

    def test_the_pages_over_the_limit_are_listed_with_their_number_and_estimate(self):
        pages = ["a b", "w " * 100, "a b c", "w " * 60]
        found = ugs_preflight.oversize_pages("R01", pages, 50, words, CONFIG)
        self.assertEqual([(f["page"], f["tokens"]) for f in found], [(2, 125), (4, 75)])
        self.assertEqual({f["report_id"] for f in found}, {"R01"})

    def test_a_page_exactly_at_the_limit_passes(self):
        self.assertEqual(ugs_preflight.oversize_pages("R01", ["w " * 40], 50, words, CONFIG), [])

    def test_the_largest_page_is_reported_even_when_all_fit(self):
        summary = ugs_preflight.largest_page("R01", ["a b", "w " * 10, "a"], words, CONFIG)
        self.assertEqual(summary, {"report_id": "R01", "page": 2, "tokens": 13})


class TestMessage(unittest.TestCase):

    def test_the_refusal_names_the_report_the_page_the_numbers_and_the_cause_but_no_text(self):
        found = [{"report_id": "R01", "page": 90, "tokens": 92218}]
        message = ugs_preflight.refusal_message(found, 51000, 65536)
        for part in ("R01", "page 90", "92218", "51000", "65536"):
            self.assertIn(part, message)
        self.assertIn("nothing was graded", message.lower())

    def test_many_pages_are_summarised_not_listed_without_end(self):
        found = [{"report_id": "R01", "page": n, "tokens": 9000} for n in range(1, 40)]
        message = ugs_preflight.refusal_message(found, 8000, 10000, shown=5)
        self.assertIn("page 5", message)
        self.assertNotIn("page 6,", message)
        self.assertIn("34 more", message)


class TestCheckReports(unittest.TestCase):

    def setUp(self):
        import shutil
        import tempfile
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def write_pages(self, report_id, texts):
        folder = self.tmp / report_id / "pages"
        folder.mkdir(parents=True)
        for number, text in enumerate(texts, start=1):
            (folder / f"p{number:03d}.md").write_text(text, encoding="utf-8")

    def test_every_page_of_every_report_is_checked(self):
        self.write_pages("R01", ["a b", "w " * 800])
        self.write_pages("R02", ["a b c"])
        result = ugs_preflight.check_reports(self.tmp, ["R01", "R02"], ctx(), RUBRIC, "", "en", words, CONFIG)
        self.assertEqual([(f["report_id"], f["page"]) for f in result["oversize"]], [("R01", 2)])
        self.assertEqual(result["pages"], 3)
        self.assertEqual(result["largest"]["report_id"], "R01")

    def test_pages_that_fit_give_no_finding(self):
        self.write_pages("R01", ["a b", "c d e"])
        result = ugs_preflight.check_reports(self.tmp, ["R01"], ctx(), RUBRIC, "", "en", words, CONFIG)
        self.assertEqual(result["oversize"], [])

    def test_a_report_with_no_pages_folder_is_left_to_the_run(self):
        # The run already refuses a report whose pages are missing, by name; the preflight does not duplicate it.
        result = ugs_preflight.check_reports(self.tmp, ["R09"], ctx(), RUBRIC, "", "en", words, CONFIG)
        self.assertEqual(result["pages"], 0)


if __name__ == "__main__":
    unittest.main()
