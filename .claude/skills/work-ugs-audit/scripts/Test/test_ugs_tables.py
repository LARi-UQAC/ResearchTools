# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-16

"""
Offline tests of ugs_tables.py and of the `elements` parameter of ugs_figures.figures_report (Issue #122,
plan 4). Fictitious element records and a fixture PDF built with PyMuPDF (R34). No model call: vision is off.
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent / "figure-review" / "scripts" / "Test"))

import ugs_figures
import ugs_tables
from _pdf_fixtures import make_report
from ugs_text import StepContext

FIGURE_SKILL = Path(__file__).resolve().parent.parent.parent.parent / "figure-review"
FIGURE_PROMPT = (FIGURE_SKILL / "prompts" / "figure.md").read_text(encoding="utf-8")
REAL_EXTRACT = ugs_figures.extract

PAGES = [
    {"text": "Figure 1 shows the plant and how it reacts.\n\nMore text.", "image": True, "caption": "Figure 1: The plant."},
    {"text": "Figure 2 shows the loop.\n\nMore text.", "image": True, "caption": "Figure 2: The loop."},
]

MARKDOWN_ALPHA = "| Name | Value |\n|---|---|\n| Alpha | 12 |\n| Beta | 13 |"
MARKDOWN_GAMMA = "| Name | Value |\n| :--- | ---: |\n| Gamma | 7 |"
MARKDOWN_LONG = "| Name | Value |\n|---|---|\n| Alphabetical trial | 12 |"
MARKDOWN_NUMERIC = "| Count | Total |\n|---|---|\n| 2 | 3 |"


def make_ctx():
    """Return a StepContext carrying the real figure prompt; no model is called with vision off."""
    return StepContext(prompts={"figure": FIGURE_PROMPT}, schemas={"figure": {}, "figure_set": {}}, levels={},
                       window_tokens=1000, reserve_tokens=100, count=lambda s: 10, grade_retries=1,
                       audit_retries=1, min_word_len=3)


def table(element_id, page, top, markdown):
    """Return a fictitious table element record."""
    return {"element_id": element_id, "element_type": "table", "page": page,
            "rect": [72.0, top, 500.0, top + 80.0], "file": f"{element_id}.png", "title": None,
            "legend": "", "notes": [], "caption": None, "markdown": markdown}


def figure(element_id, page, top, caption):
    """Return a fictitious figure element record."""
    return {"element_id": element_id, "element_type": "figure", "page": page,
            "rect": [72.0, top, 500.0, top + 200.0], "file": f"{element_id}.png", "title": None,
            "legend": "", "notes": [], "caption": caption, "markdown": None}


class TestUgsTables(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_enrich_adds_a_missing_table(self):
        tables = [table("T01", 1, 100.0, MARKDOWN_ALPHA)]
        out = ugs_tables.enrich_page_text("Some prose about the study.", tables, "en")
        self.assertNotEqual(out, "Some prose about the study.")
        self.assertIn("## Table T01 (detected)", out)
        self.assertIn(MARKDOWN_ALPHA, out)
        self.assertIn("Some prose about the study.", out)

    def test_enrich_skips_a_table_already_in_the_text(self):
        # The anchor row must be long enough to prove the table is in the text (tables.min_anchor_chars).
        text = "The results were Alphabetical trial 12 and Beta 13 in the first trial."
        tables = [table("T01", 1, 100.0, MARKDOWN_LONG)]
        self.assertEqual(ugs_tables.enrich_page_text(text, tables, "en", min_anchor_chars=12), text)

    def test_short_numeric_anchor_still_adds_the_table(self):
        text = "The sample of 23 students completed the trial."
        tables = [table("T01", 1, 100.0, MARKDOWN_NUMERIC)]
        out = ugs_tables.enrich_page_text(text, tables, "en", min_anchor_chars=12)
        self.assertIn("## Table T01 (detected)", out)
        self.assertIn(MARKDOWN_NUMERIC, out)

    # Owner, 2026-12-06: on a real report the same table was written twice on four pages, once by the converter and
    # once appended from the element, because its first data row was not found in the converter text as written
    # (another column split, <br>, a short anchor). A table whose words are already in the page is already there.
    WORDS = "Alpha Beta Gamma Delta Epsilon Zeta Eta Theta Iota Kappa Lambda"
    PAGE_WITH_WORDS = "Intro text. " + WORDS + " and some more prose around it."
    ELEMENT = ("| Item | Rank |\n|---|---|\n| Alpha Beta Gamma | 1 |\n| Delta Epsilon Zeta | 2 |\n"
               "| Eta Theta Iota | 3 |\n| Kappa Lambda | 4 |")

    # The same table written by the converter with another cell split is REPLACED by the table of the PDF at the same
    # place: one copy, and the cells the converter lost (the numbers) come back.
    # Bold marks and another cell split: the anchor row of the element is not found as written.
    CONVERTER_BLOCK = ("|**Alpha** Beta|Gamma|1|\n|---|---|---|\n|Delta **Epsilon**|Zeta|2|\n|Eta Theta|**Iota**|3|\n|Kappa|Lambda|4|")

    def page(self, block):
        return "Intro text before.\n\n" + block + "\n\nClosing text after."

    def test_a_table_already_in_the_page_in_another_form_replaces_the_converter_block_in_place(self):
        text = self.page(self.CONVERTER_BLOCK)
        out = ugs_tables.enrich_page_text(text, [table("T01", 1, 100.0, self.ELEMENT)], "en", min_anchor_chars=12,
                                          overlap=(0.7, 8))
        self.assertEqual(out, self.page(self.ELEMENT))
        self.assertEqual(out.count("Alpha"), 1)

    def test_words_found_only_in_prose_do_not_replace_anything_the_table_is_added(self):
        # No table block to replace: the words may come from the text, and a table is never dropped for that.
        out = ugs_tables.enrich_page_text(self.PAGE_WITH_WORDS, [table("T01", 1, 100.0, self.ELEMENT)], "en",
                                          min_anchor_chars=12, overlap=(0.7, 8))
        self.assertTrue(out.startswith(self.PAGE_WITH_WORDS))
        self.assertIn(self.ELEMENT, out)

    def test_a_block_with_other_words_is_not_replaced(self):
        # A large unrelated block holding the table words among many others: low precision, so the table is added.
        noise = " ".join(f"noise{n}x" for n in range(60))
        block = "|" + noise + " Alpha Beta Gamma Delta Epsilon Zeta Eta Theta Iota Kappa Lambda|\n|---|\n|row|"
        out = ugs_tables.enrich_page_text(self.page(block), [table("T01", 1, 100.0, self.ELEMENT)], "en",
                                          min_anchor_chars=12, overlap=(0.7, 8))
        self.assertIn(block, out)
        self.assertIn(self.ELEMENT, out)

    def test_two_tables_each_replace_their_own_block(self):
        other_block = "|Mercury Venus|Earth|\n|---|---|\n|Mars Jupiter|Saturn|\n|Uranus Neptune|Pluto|\n|Ceres Eris|Haumea|"
        other_element = ("| Planet | Order |\n|---|---|\n| Mercury Venus Earth | 1 |\n| Mars Jupiter Saturn | 2 |\n"
                         "| Uranus Neptune Pluto | 3 |\n| Ceres Eris Haumea | 4 |")
        text = "Top.\n\n" + self.CONVERTER_BLOCK + "\n\nMiddle.\n\n" + other_block + "\n\nEnd."
        out = ugs_tables.enrich_page_text(text, [table("T01", 1, 100.0, self.ELEMENT),
                                                 table("T02", 1, 300.0, other_element)], "en",
                                          min_anchor_chars=500, overlap=(0.7, 8))
        self.assertEqual(out, "Top.\n\n" + self.ELEMENT + "\n\nMiddle.\n\n" + other_element + "\n\nEnd.")

    def test_a_table_with_few_words_in_the_page_is_still_added(self):
        out = ugs_tables.enrich_page_text("Intro text and Alpha only.", [table("T01", 1, 100.0, self.ELEMENT)], "en",
                                          min_anchor_chars=12, overlap=(0.7, 8))
        self.assertIn(self.ELEMENT, out)

    def test_a_small_table_is_added_whatever_its_overlap(self):
        # Under the minimum word count the share proves nothing: a small table is added, as before.
        small = "| A | B |\n|---|---|\n| Alpha | Beta |"
        out = ugs_tables.enrich_page_text(self.PAGE_WITH_WORDS, [table("T01", 1, 100.0, small)], "en",
                                          min_anchor_chars=100, overlap=(0.7, 8))
        self.assertIn(small, out)

    def test_the_share_at_the_limit_counts_as_present(self):
        words = [f"w{n}x" for n in range(10)]
        element = "| T |\n|---|\n| " + " ".join(words) + " |"
        block = "|**" + " ".join(words[:7]) + "**|\n|---|\n|x|"  # 7 of the 10 words of the table, nothing else
        out = ugs_tables.enrich_page_text(self.page(block), [table("T01", 1, 100.0, element)], "en", min_anchor_chars=500,
                                          overlap=(0.7, 8))
        self.assertEqual(out, self.page(element))

    def test_just_under_the_limit_adds_the_table(self):
        words = [f"w{n}x" for n in range(10)]
        element = "| T |\n|---|\n| " + " ".join(words) + " |"
        block = "|**" + " ".join(words[:6]) + "**|\n|---|\n|x|"
        out = ugs_tables.enrich_page_text(self.page(block), [table("T01", 1, 100.0, element)], "en", min_anchor_chars=500,
                                          overlap=(0.7, 8))
        self.assertIn(block, out)
        self.assertIn(element, out)

    def test_the_overlap_settings_are_read_from_the_configuration(self):
        share, minimum = ugs_tables.load_overlap_settings()
        self.assertTrue(0 < share <= 1)
        self.assertGreaterEqual(minimum, 1)

    def test_a_missing_overlap_key_is_named(self):
        path = self.tmp / "ugs_config.json"
        path.write_text(json.dumps({"tables.min_word_overlap": {"value": 0.7, "provenance": "fixture"}}),
                        encoding="utf-8")
        with self.assertRaises(ugs_tables.TablesError) as ctx:
            ugs_tables.load_overlap_settings(path)
        self.assertIn("tables.overlap_min_words", str(ctx.exception))

    def test_a_share_outside_zero_and_one_is_refused(self):
        path = self.tmp / "ugs_config.json"
        path.write_text(json.dumps({"tables.min_word_overlap": {"value": 1.5, "provenance": "fixture"},
                                    "tables.overlap_min_words": {"value": 8, "provenance": "fixture"}}),
                        encoding="utf-8")
        with self.assertRaises(ugs_tables.TablesError):
            ugs_tables.load_overlap_settings(path)

    def test_missing_min_anchor_key_is_named(self):
        path = self.tmp / "ugs_config.json"
        path.write_text(json.dumps({"other.key": {"value": 1, "provenance": "fictitious"}}), encoding="utf-8")
        with self.assertRaises(ugs_tables.TablesError) as ctx:
            ugs_tables.load_min_anchor_chars(path)
        self.assertIn("tables.min_anchor_chars", str(ctx.exception))
        self.assertIn("ugs_config.json", str(ctx.exception))

    def test_shipped_min_anchor_key_is_read_with_provenance(self):
        value = ugs_tables.load_min_anchor_chars()
        self.assertIsInstance(value, int)
        self.assertGreater(value, 0)

    def test_enrich_empty_markdown_adds_nothing(self):
        text = "Prose only."
        self.assertEqual(ugs_tables.enrich_page_text(text, [table("T01", 1, 100.0, "")], "en"), text)
        self.assertEqual(ugs_tables.enrich_page_text(text, [table("T02", 1, 100.0, "  \n ")], "en"), text)

    def test_table_image_enters_the_page_only_with_markdown(self):
        """Issue 126 plan 8 E3: a table_image is a table of its page once its Markdown exists, never before."""
        readable = {"element_id": "T01", "element_type": "table_image", "page": 1, "rect": [0, 10, 5, 20],
                    "markdown": "| a | b |"}
        unreadable = {"element_id": "T02", "element_type": "table_image", "page": 1, "rect": [0, 30, 5, 40],
                      "status": "table_image_unreadable"}
        found = ugs_tables.tables_on_page([unreadable, readable], 1)
        self.assertEqual([record["element_id"] for record in found], ["T01"])

    def test_two_tables_in_reading_order(self):
        page_tables = [table("T02", 1, 500.0, MARKDOWN_GAMMA), table("T01", 1, 100.0, MARKDOWN_ALPHA),
                       table("T09", 2, 50.0, MARKDOWN_GAMMA)]
        on_page = ugs_tables.tables_on_page(page_tables, 1)
        self.assertEqual([t["element_id"] for t in on_page], ["T01", "T02"])
        out = ugs_tables.enrich_page_text("Prose.", on_page, "en")
        self.assertIn("## Table T01 (detected)", out)
        self.assertIn("## Table T02 (detected)", out)
        self.assertLess(out.index("## Table T01"), out.index("## Table T02"))
        self.assertNotIn("T09", out)

    def test_figure_records_keep_only_figures_and_add_figure_id(self):
        elements = [figure("F02", 2, 100.0, "Figure 2: The loop."), table("T01", 1, 50.0, MARKDOWN_ALPHA),
                    figure("F01", 1, 300.0, "Figure 1: The plant."),
                    {"element_id": "L01", "element_type": "logo", "page": 1, "rect": [0.0, 0.0, 10.0, 10.0]}]
        records = ugs_tables.figure_records(elements)
        self.assertEqual([r["element_id"] for r in records], ["F01", "F02"])
        self.assertEqual([r["figure_id"] for r in records], ["F01", "F02"])
        self.assertTrue(all(r["element_type"] == "figure" for r in records))

    def test_load_elements_missing_file_is_empty(self):
        self.assertEqual(ugs_tables.load_elements(self.tmp / "elements.json"), [])

    def test_load_elements_bad_json_is_named(self):
        path = self.tmp / "elements.json"
        path.write_text("[{\"element_id\": ", encoding="utf-8")
        with self.assertRaises(ugs_tables.TablesError) as ctx:
            ugs_tables.load_elements(path)
        self.assertIn("elements.json", str(ctx.exception))

    def test_load_elements_not_a_list_is_named(self):
        path = self.tmp / "elements.json"
        path.write_text(json.dumps({"elements": []}), encoding="utf-8")
        with self.assertRaises(ugs_tables.TablesError):
            ugs_tables.load_elements(path)

    def test_figures_report_with_elements_never_extracts(self):
        pdf = make_report(self.tmp / "report.pdf", PAGES)
        with fitz.open(str(pdf)) as doc:
            pages = [page.get_text() for page in doc]
        elements = [figure("F01", 1, 300.0, "Figure 1: The plant."), table("T01", 1, 100.0, MARKDOWN_ALPHA),
                    {"element_id": "L01", "element_type": "logo", "page": 2, "rect": [0.0, 0.0, 10.0, 10.0]},
                    figure("F02", 2, 300.0, "Figure 2: The loop.")]
        report_dir = self.tmp / "R01"
        report_dir.mkdir()
        criteria_doc = json.loads((FIGURE_SKILL / "assets" / "figure_criteria.json").read_text(encoding="utf-8"))
        with mock.patch.object(ugs_figures, "extract", side_effect=AssertionError("extract must not run")) as spy:
            result = ugs_figures.figures_report(pdf, report_dir, "R01", pages, lambda *a: {}, make_ctx(),
                                                criteria_doc, "en", False, elements=elements)
        self.assertFalse(spy.called)
        self.assertEqual([f["figure_id"] for f in result["figures"]], ["F01", "F02"])

    def test_figures_report_without_elements_is_unchanged(self):
        pdf = make_report(self.tmp / "report.pdf", PAGES)
        with fitz.open(str(pdf)) as doc:
            pages = [page.get_text() for page in doc]
        report_dir = self.tmp / "R01"
        report_dir.mkdir()
        criteria_doc = json.loads((FIGURE_SKILL / "assets" / "figure_criteria.json").read_text(encoding="utf-8"))
        with mock.patch.object(ugs_figures, "extract", wraps=REAL_EXTRACT) as spy:
            result = ugs_figures.figures_report(pdf, report_dir, "R01", pages, lambda *a: {}, make_ctx(),
                                                criteria_doc, "en", False)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(len(result["figures"]), 2)


class TestTableTextByLanguage(unittest.TestCase):
    """D3: the heading and the page line of an added table are data per language, never a literal of the module."""

    def test_french_report_gets_french_heading(self):
        out = ugs_tables.enrich_page_text("Texte.", [table("T01", 1, 100.0, MARKDOWN_ALPHA)], "fr", min_anchor_chars=12)
        self.assertIn("## Tableau T01 (détecté)", out)
        self.assertIn("Page 1", out)

    def test_english_report_gets_english_heading(self):
        out = ugs_tables.enrich_page_text("Text.", [table("T01", 1, 100.0, MARKDOWN_ALPHA)], "en", min_anchor_chars=12)
        self.assertIn("## Table T01 (detected)", out)
        self.assertNotIn("Tableau", out)

    def test_unknown_language_is_named_error(self):
        with self.assertRaises(ugs_tables.TablesError) as ctx:
            ugs_tables.enrich_page_text("Text.", [table("T01", 1, 100.0, MARKDOWN_ALPHA)], "de", min_anchor_chars=12)
        self.assertIn("'de'", str(ctx.exception))
        self.assertIn("table_text.json", str(ctx.exception))

    def test_no_english_literal_in_module(self):
        source = Path(ugs_tables.__file__).read_text(encoding="utf-8")
        self.assertNotIn("(detected)", source)
        self.assertNotIn("TABLE_HEADING", source)

    def test_element_id_with_braces_and_percent_is_not_interpreted(self):
        out = ugs_tables.enrich_page_text("Texte.", [table("T{page}%s{x}", 3, 100.0, MARKDOWN_ALPHA)], "fr",
                                          min_anchor_chars=12)
        self.assertIn("## Tableau T{page}%s{x} (détecté)", out)
        self.assertIn("Page 3", out)


if __name__ == "__main__":
    unittest.main()
