# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-17

"""
Offline tests of heading_check.py (Issue #126, owner 2026-12-17): the headings the converter gave are checked against the
layout of the PDF text layer (size and weight against the body text), the doubtful ones and the lines that look like a
heading and are not in the list are put to the vision model on the image of the page, and a heading the model rejects is
dropped. Fictitious PDFs and text (R34), the model is a script, nothing needs Ollama.
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fitz

import heading_check
import ugs_bridge
import ugs_sections

SETTINGS = {"row_overlap": 0.5, "similar_length": 0.75, "min_prefix_chars": 4, "line_shown_chars": 200, "retries": 1, "size_ratio": 1.1, "max_words": 12, "edge_share": 0.06, "repeat_share": 0.5, "max_candidates": 10, "dpi": 80, "match_ratio": 0.85}
BODY = "This sentence belongs to the body text of the fictitious report and runs for a while."


def make_pdf(path: Path, pages):
    """pages: a list of lists of (text, fontsize, bold) lines written down the page."""
    doc = fitz.open()
    for lines in pages:
        page = doc.new_page()
        y = 90
        for text, size, bold in lines:
            page.insert_text((72, y), text, fontsize=size, fontname="hebo" if bold else "helv")
            y += size * 1.8
    doc.save(str(path))
    doc.close()


def body_lines(count=8):
    return [(f"{BODY} {i}", 11, False) for i in range(count)]


class HeadingCheckTests(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.pdf = self.tmp / "report.pdf"
        make_pdf(self.pdf, [
            [("1 Introduction", 16, True)] + body_lines() + [("A short bold remark.", 11, True)],
            [("2 Method", 16, True)] + body_lines(),
        ])
        self.pages = ["## 1 Introduction\n\n" + BODY + "\n\n## " + BODY + " 3\n",
                      "## 2 Method\n\n" + BODY + "\n"]
        self.headings = ugs_sections.build_headings(self.pages)

    def lines_of_calls(self, answers):
        seen = []

        def call(prompt, schema, images=None):
            seen.append((prompt, images))
            return answers.pop(0)
        call.seen = seen
        return call

    def test_the_body_size_is_the_most_common_size_of_the_text_by_characters(self):
        self.assertAlmostEqual(heading_check.body_size(self.pdf), 11.0, places=1)

    def test_a_heading_printed_larger_or_bolder_than_the_body_is_confirmed_by_the_layout(self):
        found = heading_check.classify(self.headings, self.pdf, SETTINGS)
        titles = {h["id"]: h["title"] for h in self.headings}
        confirmed = {titles[i] for i, v in found["verdicts"].items() if v == "layout"}
        self.assertEqual(confirmed, {"1 Introduction", "2 Method"})

    def test_a_body_sentence_taken_for_a_heading_is_suspect_and_one_missing_from_the_text_layer_is_absent(self):
        found = heading_check.classify(self.headings, self.pdf, SETTINGS)
        by_title = {h["title"]: found["verdicts"][h["id"]] for h in self.headings}
        self.assertEqual(by_title[BODY + " 3"], "suspect")
        pages = list(self.pages)
        pages[1] = "## 2 Method\n\n## A title the PDF does not hold\n"
        headings = ugs_sections.build_headings(pages)
        absent = {h["title"]: v for h, v in ((h, heading_check.classify(headings, self.pdf, SETTINGS)["verdicts"][h["id"]]) for h in headings)}
        self.assertEqual(absent["A title the PDF does not hold"], "absent")

    def test_a_title_printed_as_a_number_and_words_in_two_pieces_on_one_row_is_one_line(self):
        # measured 2026-12-17 on a real report: 42 of 78 titles were two pieces, and each read as absent
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 90), "2.1", fontsize=14, fontname="hebo")
        page.insert_text((110, 90), "Scope of the work", fontsize=14, fontname="hebo")
        for i in range(8):
            page.insert_text((72, 130 + i * 20), f"{BODY} {i}", fontsize=11, fontname="helv")
        pdf = self.tmp / "two_pieces.pdf"
        doc.save(str(pdf))
        doc.close()
        headings = ugs_sections.build_headings(["## 2.1 Scope of the work\n\n" + BODY])
        found = heading_check.classify(headings, pdf, SETTINGS)
        self.assertEqual(list(found["verdicts"].values()), ["layout"])
        self.assertEqual(found["candidates"], [])

    def test_the_spans_of_a_line_are_read_left_to_right_not_in_the_order_of_the_stream(self):
        # measured 2026-12-17: letters with a descender were written out of order and four bold titles were not recognised
        line = {"bbox": (50, 100, 300, 120), "spans": [
            {"text": "ques", "size": 14, "flags": 16, "font": "Arial-Bold", "bbox": (150, 100, 190, 120)},
            {"text": "Biblioth", "size": 14, "flags": 16, "font": "Arial-Bold", "bbox": (50, 100, 150, 120)}]}
        record = heading_check._line_record(line)
        self.assertEqual(record["text"], "Bibliothques")
        self.assertEqual(heading_check._line_record({"bbox": (0, 0, 1, 1), "spans": [{"text": "  ", "size": 9, "bbox": (0, 0, 1, 1)}]}), None)

    def test_a_title_the_text_layer_spells_with_a_letter_out_of_place_still_matches_its_line(self):
        make_pdf(self.pdf, [[("1 Introduction", 16, True)] + body_lines(2) + [("2.1 Libraries used", 14, True)] + body_lines(2)])
        headings = ugs_sections.build_headings(["## 1 Introduction\n\n" + BODY + "\n\n## 2.1 Libraires used\n\n" + BODY])
        found = heading_check.classify(headings, self.pdf, SETTINGS)
        self.assertEqual(list(found["verdicts"].values()), ["layout", "layout"])
        self.assertEqual(found["candidates"], [])  # the line is not offered as a second, unlisted title
        far = ugs_sections.build_headings(["## 2.1 Something else entirely\n\n" + BODY])
        self.assertEqual(list(heading_check.classify(far, self.pdf, SETTINGS)["verdicts"].values()), ["absent"])

    def test_a_title_the_text_layer_does_not_hold_is_kept_and_never_asked_about(self):
        pages = ["## 1 Introduction\n\n" + BODY, "## 2 Method\n\n## A title the PDF does not hold\n"]
        headings = ugs_sections.build_headings(pages)
        call = self.lines_of_calls([])
        kept, report = heading_check.validate(headings, pages, self.pdf, call, SETTINGS, self.tmp / "img", self.fit())
        self.assertEqual(call.seen, [])
        self.assertIn("A title the PDF does not hold", [h["title"] for h in kept])
        self.assertEqual((report["absent"], report["dropped"]), (1, []))

    def test_a_line_that_looks_like_a_heading_and_is_not_in_the_list_is_a_candidate_but_a_repeated_header_is_not(self):
        make_pdf(self.pdf, [
            [("Running header of the report", 14, True), ("1 Introduction", 16, True)] + body_lines(),
            [("Running header of the report", 14, True), ("1.1 Scope", 14, True)] + body_lines(),
        ])
        headings = ugs_sections.build_headings(["## 1 Introduction\n\n" + BODY, BODY])
        found = heading_check.classify(headings, self.pdf, dict(SETTINGS, repeat_share=0.5))
        self.assertEqual([c["title"] for c in found["candidates"]], ["1.1 Scope"])
        self.assertEqual(found["candidates"][0]["page"], 2)

    def test_the_candidates_are_bounded(self):
        make_pdf(self.pdf, [[(f"{i} Part number {i}", 16, True) for i in range(1, 9)] + body_lines()])
        found = heading_check.classify([], self.pdf, dict(SETTINGS, max_candidates=3))
        self.assertEqual(len(found["candidates"]), 3)

    def test_nothing_is_asked_when_every_heading_is_confirmed_by_the_layout(self):
        headings = [h for h in self.headings if h["title"] in ("1 Introduction", "2 Method")]
        call = self.lines_of_calls([])
        kept, report = heading_check.validate(headings, self.pages, self.pdf, call, SETTINGS, self.tmp / "img",
                                              {"max_long_edge": 800, "photo_colors": 64, "jpeg_quality": 80})
        self.assertEqual(call.seen, [])
        self.assertEqual([h["title"] for h in kept], ["1 Introduction", "2 Method"])
        self.assertEqual((report["layout"], report["asked"], report["dropped"]), (2, 0, []))

    def fit(self):
        return {"max_long_edge": 800, "photo_colors": 64, "jpeg_quality": 80}

    def test_a_suspect_heading_the_model_rejects_is_dropped_and_the_ids_are_renumbered(self):
        call = self.lines_of_calls([{"lines": [{"index": 1, "is_heading": False}]}])
        kept, report = heading_check.validate(self.headings, self.pages, self.pdf, call, SETTINGS, self.tmp / "img", self.fit())
        self.assertEqual([h["title"] for h in kept], ["1 Introduction", "2 Method"])
        self.assertEqual([h["id"] for h in kept], ["S01", "S02"])
        self.assertEqual(report["dropped"], [{"page": 1, "title": BODY + " 3"}])
        self.assertEqual(len(call.seen), 1)
        self.assertTrue(call.seen[0][1] and call.seen[0][1][0].endswith((".png", ".jpg")))  # the image of the page goes with it
        self.assertIn(BODY, call.seen[0][0])

    def test_a_suspect_heading_the_model_confirms_stays(self):
        call = self.lines_of_calls([{"lines": [{"index": 1, "is_heading": True}]}])
        kept, report = heading_check.validate(self.headings, self.pages, self.pdf, call, SETTINGS, self.tmp / "img", self.fit())
        self.assertEqual(len(kept), 3)
        self.assertEqual(report["dropped"], [])

    def test_a_candidate_the_model_confirms_is_added_at_its_line_of_the_page_and_a_rejected_one_is_not(self):
        make_pdf(self.pdf, [[("1 Introduction", 16, True)] + body_lines(2) + [("1.1 Scope of the work", 14, True)] + body_lines(2)])
        pages = ["## 1 Introduction\n\n" + BODY + "\n\n" + BODY + "\n\n1.1 Scope of the work\n\n" + BODY]
        headings = ugs_sections.build_headings(pages)
        call = self.lines_of_calls([{"lines": [{"index": 1, "is_heading": True}]}])
        kept, report = heading_check.validate(headings, pages, self.pdf, call, SETTINGS, self.tmp / "img", self.fit())
        self.assertEqual([h["title"] for h in kept], ["1 Introduction", "1.1 Scope of the work"])
        self.assertEqual(kept[1]["line"], 6)
        self.assertEqual((kept[1]["depth"], kept[1]["page"], kept[1]["id"]), (2, 1, "S02"))
        self.assertEqual(report["added"], [{"page": 1, "title": "1.1 Scope of the work"}])
        call2 = self.lines_of_calls([{"lines": [{"index": 1, "is_heading": False}]}])
        kept2, report2 = heading_check.validate(headings, pages, self.pdf, call2, SETTINGS, self.tmp / "img", self.fit())
        self.assertEqual(len(kept2), 1)
        self.assertEqual(report2["added"], [])

    def test_a_candidate_whose_line_is_not_in_the_page_text_is_reported_not_added(self):
        make_pdf(self.pdf, [[("1 Introduction", 16, True)] + body_lines(2) + [("1.1 Scope of the work", 14, True)]])
        pages = ["## 1 Introduction\n\n" + BODY]
        call = self.lines_of_calls([{"lines": [{"index": 1, "is_heading": True}]}])
        kept, report = heading_check.validate(ugs_sections.build_headings(pages), pages, self.pdf, call, SETTINGS, self.tmp / "img", self.fit())
        self.assertEqual(len(kept), 1)
        self.assertEqual(report["unplaced"], [{"page": 1, "title": "1.1 Scope of the work"}])

    def test_an_answer_that_is_not_usable_keeps_the_headings_and_adds_nothing(self):
        call = self.lines_of_calls([{"lines": []}] * 3)
        kept, report = heading_check.validate(self.headings, self.pages, self.pdf, call, SETTINGS, self.tmp / "img", self.fit())
        self.assertEqual(len(kept), 3)
        self.assertEqual((report["dropped"], report["unanswered"]), ([], 1))

    def test_a_page_the_bridge_refuses_on_every_attempt_is_counted_unanswered_and_keeps_the_headings(self):
        # Measured 2026-12-18: the bridge refused one answer on every attempt (a schema refusal raised as NotRun).
        def call(prompt, schema, images=None):
            raise ugs_bridge.NotRun("invalid", "lines: expected type ['array'], got str")
        kept, report = heading_check.validate(self.headings, self.pages, self.pdf, call, SETTINGS, self.tmp / "img", self.fit())
        self.assertEqual(len(kept), 3)
        self.assertEqual((report["dropped"], report["unanswered"]), ([], 1))

    def test_a_model_that_cannot_be_reached_stops_the_check(self):
        def call(prompt, schema, images=None):
            raise ugs_bridge.NotRun("unreachable", "down")
        with self.assertRaises(ugs_bridge.NotRun):
            heading_check.validate(self.headings, self.pages, self.pdf, call, SETTINGS, self.tmp / "img", self.fit())

    def test_a_pdf_with_no_text_layer_asks_nothing_and_keeps_every_heading(self):
        blank = self.tmp / "blank.pdf"
        doc = fitz.open()
        doc.new_page()
        doc.new_page()
        doc.save(str(blank))
        doc.close()
        call = self.lines_of_calls([])
        kept, report = heading_check.validate(self.headings, self.pages, blank, call, SETTINGS, self.tmp / "img", self.fit())
        self.assertEqual((len(kept), call.seen, report["no_text_layer"]), (3, [], True))

    def test_the_shipped_settings_load_and_a_missing_key_is_named(self):
        settings = heading_check.read_settings()
        self.assertTrue(settings["size_ratio"] > 1 and settings["max_words"] > 0 and settings["dpi"] > 0)
        with self.assertRaises(ValueError) as caught:
            heading_check.read_settings(Path(self.tmp / "missing.json"))
        self.assertIn("missing.json", str(caught.exception))

    def test_no_tolerance_of_the_text_layer_is_a_literal_of_the_module(self):
        # code review round 1 (2026-12-17, R0): the row overlap, the similarity length, the prefix length, the cut of a line
        # shown to the model and the asks again are values of the configuration file, with a provenance
        shipped = heading_check.read_tolerances()
        self.assertEqual(set(shipped), set(heading_check.TOLERANCE_KEYS))
        self.assertTrue(set(heading_check.TOLERANCE_KEYS).isdisjoint(heading_check.read_settings()))  # not part of an injected dict
        for key in heading_check.TOLERANCE_KEYS:
            self.assertGreater(shipped[key], 0, key)
        for name in ("ROW_OVERLAP", "SIMILAR_LENGTH", "MIN_PREFIX_CHARS", "LINE_SHOWN_CHARS"):
            self.assertFalse(hasattr(heading_check, name), name)
        with self.assertRaises(ValueError) as caught:
            broken = Path(self.tmp / "config.json")
            document = json.loads(heading_check.ugs_config.default_path().read_text(encoding="utf-8"))
            document.pop("headings.row_overlap")
            broken.write_text(json.dumps(document), encoding="utf-8")
            heading_check.read_tolerances(broken)
        self.assertIn("headings.row_overlap", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
