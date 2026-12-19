# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-06

"""
Offline tests of page_check.py (2026-12-06, owner request): during the PDF to Markdown conversion, the characters of
each converted page are compared with the characters of the PDF page, and a page far outside the usual ratio is
warned about. Fictitious figures only (R34); no PDF is opened by the comparison tests.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import page_check

LOW, HIGH, MIN_PDF = 0.3, 15.0, 50


def check(pdf_chars, texts, skip=()):
    """Run the comparison with the fixture thresholds."""
    return page_check.check_pages(pdf_chars, texts, set(skip), LOW, HIGH, MIN_PDF)


class TestTextChars(unittest.TestCase):

    def test_whitespace_is_not_counted(self):
        self.assertEqual(page_check.text_chars(" a b\n\tc  d "), 4)

    def test_an_empty_text_has_no_characters(self):
        self.assertEqual(page_check.text_chars(""), 0)


class TestCheckPages(unittest.TestCase):

    def test_a_page_inside_the_usual_ratio_gives_no_warning(self):
        self.assertEqual(check([200], ["x" * 220]), [])

    def test_a_markdown_far_longer_than_the_pdf_is_too_long(self):
        found = check([3417], ["x" * 178541])
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["page"], found[0]["kind"]), (1, "too_long"))
        self.assertEqual((found[0]["pdf_chars"], found[0]["md_chars"]), (3417, 178541))
        self.assertAlmostEqual(found[0]["ratio"], 52.2, places=1)

    def test_a_markdown_far_shorter_than_the_pdf_is_too_short(self):
        found = check([1000], ["x" * 100])
        self.assertEqual([(f["page"], f["kind"]) for f in found], [(1, "too_short")])

    def test_the_limits_themselves_pass(self):
        self.assertEqual(check([100, 100], ["x" * 30, "x" * 1500]), [])

    def test_just_past_a_limit_warns(self):
        found = check([100, 100], ["x" * 29, "x" * 1501])
        self.assertEqual([(f["page"], f["kind"]) for f in found], [(1, "too_short"), (2, "too_long")])

    def test_a_page_with_little_pdf_text_is_not_compared(self):
        # A scanned page repaired by OCR, or a page of one title: the PDF count says nothing there.
        self.assertEqual(check([49, 0], ["x" * 5000, "x" * 5000]), [])

    def test_a_skipped_page_is_not_compared(self):
        self.assertEqual(check([500], ["[page excluded: cover]"], skip={1}), [])

    def test_pages_are_numbered_from_one_in_order(self):
        found = check([100, 100, 100], ["x" * 100, "x" * 100000, "x" * 100])
        self.assertEqual([f["page"] for f in found], [2])

    def test_more_markdown_pages_than_pdf_pages_is_a_named_error(self):
        with self.assertRaises(ValueError):
            check([100], ["x" * 100, "x" * 100])


class TestMessage(unittest.TestCase):

    def test_a_warning_names_the_report_the_page_and_the_numbers_but_no_text(self):
        warning = {"page": 90, "kind": "too_long", "pdf_chars": 3417, "md_chars": 178541, "ratio": 52.25}
        message = page_check.warning_text("R01", warning)
        for part in ("R01", "page 90", "3417", "178541", "52"):
            self.assertIn(part, message)

    def test_the_two_kinds_read_differently(self):
        long_text = page_check.warning_text("R01", {"page": 1, "kind": "too_long", "pdf_chars": 1, "md_chars": 99, "ratio": 99.0})
        short_text = page_check.warning_text("R01", {"page": 1, "kind": "too_short", "pdf_chars": 99, "md_chars": 1, "ratio": 0.01})
        self.assertNotEqual(long_text, short_text)


if __name__ == "__main__":
    unittest.main()
