# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-18

"""
Offline tests of page_roles_check.py (Issue #126, owner 2026-12-18): the vision model says what each first page of a report is
and so where the content begins, with no threshold. The cases are the nine profiles the owner described: a report that opens
on content, a presentation page with a table of contents, a list of figures and a list of tables on one page, half a page of
contents above the text. Fictitious PDFs and texts (R34), the model is a script, nothing needs Ollama.
"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fitz

import page_roles_check as prc
from ugs_bridge import NotRun

SETTINGS = {"dpi": 60, "retries": 1, "late_pages": 4}
FIT = {"max_long_edge": 800, "photo_colors": 256, "jpeg_quality": 80}


def make_pdf(path: Path, texts):
    """A PDF with one fictitious page per text."""
    doc = fitz.open()
    for text in texts:
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 100), text.split("\n")[0], fontsize=11)
    doc.save(str(path))
    doc.close()


def says(*roles, first="", last="", present=None):
    """One answer of the model; a block is declared when lines are given, unless `present` says otherwise."""
    return {"roles": list(roles), "contents_block_present": bool(first or last) if present is None else present,
            "contents_first_line": first, "contents_last_line": last}


class ByPage:
    """A scripted vision call: the answer comes from the marker word of the page found in the prompt (the text layer is in it)."""

    def __init__(self, answers, contents=True):
        self.answers, self.asked, self.contents = answers, [], contents

    def __call__(self, prompt, schema, images=None):
        if "A program thinks it is a printed table of contents" in prompt:  # the question that confirms a contents block
            self.asked.append("check")
            return {"is_contents": self.contents}
        for marker, item in self.answers.items():
            if marker in prompt:
                self.asked.append(marker)
                if isinstance(item, Exception):
                    raise item
                return item
        raise AssertionError("no scripted answer for this prompt")


COVER, TOC, LISTS, BODY1, BODY2 = "AAA cover text", "BBB contents text", "CCC lists text", "DDD introduction", "EEE method"


class CheckReportTests(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.images = self.tmp / "model_images"

    def run_check(self, texts, answers, state=None, on_page=None, contents=True):
        pdf = self.tmp / "report.pdf"
        make_pdf(pdf, texts)
        model = ByPage(answers, contents)
        doc = prc.check_report(pdf, texts, model, SETTINGS, FIT, self.images, state=state, on_page=on_page)
        return doc, model

    def test_a_report_that_opens_on_content_asks_one_page_and_the_content_begins_on_page_1(self):
        doc, model = self.run_check([BODY1, BODY2], {"DDD": says("content")})
        self.assertEqual(doc["first_content"], 1)
        self.assertTrue(doc["complete"])
        self.assertEqual(model.asked, ["DDD"])  # no threshold: the second page is never asked

    def test_a_presentation_page_and_a_contents_page_come_before_the_content(self):
        doc, model = self.run_check([COVER, TOC, BODY1, BODY2],
                                    {"AAA": says("cover"), "BBB": says("table_of_contents"), "DDD": says("content")})
        self.assertEqual(doc["first_content"], 3)
        self.assertEqual(model.asked, ["AAA", "BBB", "DDD"])  # the page after the first content page is not asked

    def test_one_page_can_hold_a_list_of_figures_and_a_list_of_tables(self):
        doc, _ = self.run_check([COVER, TOC, LISTS, BODY1],
                                {"AAA": says("cover"), "BBB": says("table_of_contents"),
                                 "CCC": says("list_of_tables", "list_of_figures"), "DDD": says("content")})
        self.assertEqual(doc["pages"]["3"]["roles"], ["list_of_figures", "list_of_tables"])
        self.assertEqual(doc["first_content"], 4)

    def test_content_with_other_roles_is_content(self):
        doc, _ = self.run_check([BODY1], {"DDD": says("content", "table_of_contents")})
        self.assertEqual(doc["pages"]["1"]["roles"], ["content"])
        self.assertEqual(doc["first_content"], 1)

    def test_half_a_page_of_contents_above_the_text_gives_a_block_found_in_the_page_and_confirmed(self):
        text = "DDD title\nContents\n1 Intro ..... 2\n2 Method ..... 4\nThe report begins here."
        doc, model = self.run_check([text], {"DDD": says("content", first="Contents", last="2 Method ..... 4")})
        record = doc["pages"]["1"]
        self.assertTrue(record["block_found"])
        self.assertTrue(record["block_confirmed"])
        self.assertEqual(record["block"], {"first": "Contents", "last": "2 Method ..... 4"})
        self.assertEqual(model.asked, ["DDD", "check"])

    def test_a_block_that_the_second_question_refuses_is_not_kept(self):
        # Measured 2026-12-18: the model gave the first and the last line of a whole page of text as a contents block.
        text = "DDD title\nA paragraph of the report.\nAnother paragraph of the report."
        doc, _ = self.run_check([text], {"DDD": says("content", first="DDD title", last="Another paragraph of the report.")},
                                contents=False)
        record = doc["pages"]["1"]
        self.assertTrue(record["block_found"])
        self.assertFalse(record["block_confirmed"])
        self.assertIsNone(record["block"])
        roles, _, _ = prc.settle(doc, {"cover": None, "body_start": 1}, [], 1)
        self.assertNotIn("inline_contents", roles)

    def test_a_block_whose_lines_are_not_in_the_page_is_not_found_and_is_not_confirmed_by_a_second_question(self):
        doc, model = self.run_check(["DDD text only"], {"DDD": says("content", first="Contents", last="9 Nothing ..... 9")})
        self.assertIs(doc["pages"]["1"]["block_found"], False)
        self.assertIsNone(doc["pages"]["1"]["block"])
        self.assertEqual(model.asked, ["DDD"])  # nothing to confirm, no second question

    def test_a_page_with_no_block_declared_keeps_no_block_even_when_lines_are_given(self):
        doc, model = self.run_check(["DDD text only"], {"DDD": says("content", first="DDD text only", last="DDD text only", present=False)})
        self.assertNotIn("block", doc["pages"]["1"])
        self.assertEqual(model.asked, ["DDD"])

    def test_an_unusable_answer_after_the_asks_again_stops_the_check_and_it_is_not_complete(self):
        saved = []
        doc, model = self.run_check([COVER, TOC, BODY1], {"AAA": says("cover"), "BBB": {"roles": ["not a role"]}},
                                    on_page=lambda current: saved.append(sorted(current["pages"])))
        self.assertEqual(doc["pages"]["2"], {"status": "not_run", "code": "invalid"})
        self.assertFalse(doc["complete"])
        self.assertIsNone(doc["first_content"])
        self.assertNotIn("DDD", model.asked)  # nobody knows where the content begins past an unreadable page
        self.assertEqual(saved[-1], ["1", "2"])

    def test_a_page_the_bridge_refuses_on_every_attempt_is_not_run_by_name_and_does_not_stop_the_batch(self):
        # Measured 2026-12-18: the bridge refused one answer on every attempt (a schema refusal raised as NotRun).
        doc, model = self.run_check([COVER, TOC, BODY1], {"AAA": says("cover"), "BBB": NotRun("invalid", "roles: expected type ['array'], got str")})
        self.assertEqual(doc["pages"]["2"], {"status": "not_run", "code": "invalid"})
        self.assertFalse(doc["complete"])
        self.assertIsNone(doc["first_content"])

    def test_an_empty_roles_list_is_refused_and_asked_again(self):
        doc, model = self.run_check([BODY1], {"DDD": {"roles": [], "contents_first_line": "", "contents_last_line": ""}})
        self.assertFalse(doc["complete"])
        self.assertEqual(len(model.asked), SETTINGS["retries"] + 1)

    def test_a_page_already_done_is_not_asked_again(self):
        state = {"pages": {"1": {"status": "done", "roles": ["cover"]}}}
        doc, model = self.run_check([COVER, BODY1], {"AAA": says("cover"), "DDD": says("content")}, state=state)
        self.assertEqual(model.asked, ["DDD"])
        self.assertEqual(doc["first_content"], 2)

    def test_a_model_that_cannot_be_reached_propagates_after_the_pages_done_were_saved(self):
        saved = []
        with self.assertRaises(NotRun):
            self.run_check([COVER, TOC], {"AAA": says("cover"), "BBB": NotRun("unreachable", "down")},
                           on_page=lambda current: saved.append(sorted(current["pages"])))
        self.assertEqual(saved, [["1"]])

    def test_the_image_of_the_page_goes_to_the_model_and_no_page_text_leaves_the_prompt_file(self):
        pdf = self.tmp / "report.pdf"
        make_pdf(pdf, [BODY1])
        seen = []
        prc.check_report(pdf, [BODY1], lambda prompt, schema, images=None: (seen.append(images), says("content"))[1],
                         SETTINGS, FIT, self.images)
        self.assertEqual(len(seen[0]), 1)
        self.assertTrue(Path(seen[0][0]).is_file())


class LateListTests(unittest.TestCase):
    """A summary or a foreword stands before the table of contents (measured 2026-12-28: five reports of five)."""

    setUp, run_check = CheckReportTests.setUp, CheckReportTests.run_check

    SUMMARY, LATE_TOC, NEXT, FIGURES = "SSS resume executif", "TTT Table des matieres", "NNN suite", "FFF Table des figures"

    def test_a_contents_page_and_its_next_page_after_the_summary_are_asked_and_kept(self):
        doc, model = self.run_check([COVER, self.SUMMARY, self.LATE_TOC, self.NEXT, BODY1, BODY2],
                                    {"AAA": says("cover"), "SSS": says("content"), "TTT": says("table_of_contents"),
                                     "NNN": says("list_of_figures", "list_of_tables"), "DDD": says("content")})
        self.assertEqual(model.asked, ["AAA", "SSS", "TTT", "NNN", "DDD"])  # the page after a list is asked, the one after content is not
        self.assertEqual(doc["first_content"], 2)
        roles, _excluded, _changed = prc.settle(doc, SettleTests.SCRIPT, [], 6)
        self.assertEqual((roles["table_of_contents"], roles["list_of_figures"], roles["list_of_tables"]), ([3], [4], [4]))
        self.assertEqual(roles["body_start"], 5)

    def test_a_body_page_that_names_a_list_stays_content_when_the_model_says_so(self):
        doc, _model = self.run_check([BODY1, self.FIGURES], {"DDD": says("content"), "FFF": says("content")})
        roles, _excluded, _changed = prc.settle(doc, SettleTests.SCRIPT, [], 2)
        self.assertIsNone(roles["list_of_figures"])
        self.assertEqual(roles["body_start"], 1)

    def test_a_late_page_with_no_usable_answer_stays_content_and_the_check_goes_on(self):
        doc, _model = self.run_check([BODY1, self.LATE_TOC, self.FIGURES],
                                     {"DDD": says("content"), "TTT": {"roles": []}, "FFF": says("list_of_figures")})
        self.assertTrue(doc["complete"])
        self.assertEqual(doc["pages"]["2"]["status"], "not_run")
        roles, _excluded, _changed = prc.settle(doc, SettleTests.SCRIPT, [], 3)
        self.assertIsNone(roles["table_of_contents"])
        self.assertEqual(roles["list_of_figures"], [3])

    def test_a_list_far_after_the_first_content_page_is_not_asked(self):
        _doc, model = self.run_check([BODY1] + [BODY2] * SETTINGS["late_pages"] + [self.LATE_TOC], {"DDD": says("content")})
        self.assertEqual(model.asked, ["DDD"])


class SettleTests(unittest.TestCase):

    SCRIPT = {"cover": [1], "version_signature": None, "table_of_contents": None, "list_of_figures": None, "list_of_tables": None,
              "executive_summary": None, "body_start": 2}

    def doc(self, pages, first):
        return {"pages": {str(n): {"status": "done", "roles": roles} for n, roles in pages.items()}, "first_content": first,
                "complete": True}

    def test_the_model_replaces_the_roles_of_the_script_before_the_first_content_page(self):
        doc = self.doc({1: ["cover"], 2: ["table_of_contents"], 3: ["list_of_figures", "list_of_tables"], 4: ["content"]}, 4)
        roles, excluded, changed = prc.settle(doc, self.SCRIPT, [{"page": 1, "reason": "cover"}], 20)
        self.assertEqual(roles["cover"], [1])
        self.assertEqual(roles["table_of_contents"], [2])
        self.assertEqual(roles["list_of_figures"], [3])
        self.assertEqual(roles["list_of_tables"], [3])
        self.assertEqual(roles["body_start"], 4)
        self.assertEqual(excluded, [{"page": 1, "reason": "cover"}])
        self.assertEqual(changed, [2, 3])  # the script saw the cover only

    def test_a_cover_the_script_missed_is_excluded(self):
        script = dict(self.SCRIPT, cover=None, table_of_contents=[2], body_start=3)
        doc = self.doc({1: ["cover"], 2: ["table_of_contents"], 3: ["content"]}, 3)
        roles, excluded, changed = prc.settle(doc, script, [], 19)
        self.assertEqual(excluded, [{"page": 1, "reason": "cover"}])
        self.assertEqual(changed, [1])

    def test_a_report_that_opens_on_content_loses_a_cover_the_script_invented(self):
        doc = self.doc({1: ["content"]}, 1)
        roles, excluded, changed = prc.settle(doc, self.SCRIPT, [{"page": 1, "reason": "cover"}], 8)
        self.assertEqual(excluded, [])
        self.assertIsNone(roles["cover"])
        self.assertEqual(roles["body_start"], 1)
        self.assertEqual(changed, [1])

    def test_a_front_role_the_script_found_past_the_first_content_page_is_dropped_and_a_late_signature_table_is_kept(self):
        script = dict(self.SCRIPT, cover=None, table_of_contents=[5], body_start=6)
        doc = self.doc({1: ["content"]}, 1)
        roles, excluded, changed = prc.settle(doc, script, [{"page": 7, "reason": "signature_table"}], 9)
        self.assertIsNone(roles["table_of_contents"])
        self.assertEqual(excluded, [{"page": 7, "reason": "signature_table"}])
        self.assertEqual(changed, [5])

    def test_a_version_page_keeps_the_script_reason_and_gets_a_default_otherwise(self):
        doc = self.doc({1: ["version_signature"], 2: ["version_signature"], 3: ["content"]}, 3)
        script = dict(self.SCRIPT, cover=None, body_start=1)
        _, excluded, _ = prc.settle(doc, script, [{"page": 1, "reason": "signature_table"}], 6)
        self.assertEqual(excluded, [{"page": 1, "reason": "signature_table"}, {"page": 2, "reason": "version_table"}])

    def test_a_check_that_is_not_complete_changes_nothing(self):
        doc = {"pages": {"1": {"status": "not_run", "code": "invalid"}}, "first_content": None, "complete": False}
        roles, excluded, changed = prc.settle(doc, self.SCRIPT, [{"page": 1, "reason": "cover"}], 8)
        self.assertEqual(roles, self.SCRIPT)
        self.assertEqual(excluded, [{"page": 1, "reason": "cover"}])
        self.assertEqual(changed, [])

    def test_a_contents_block_is_kept_for_the_language_step(self):
        doc = self.doc({1: ["content"]}, 1)
        doc["pages"]["1"]["block"] = {"first": "Contents", "last": "2 Method ..... 4"}
        roles, _, _ = prc.settle(doc, dict(self.SCRIPT, cover=None, body_start=1), [], 8)
        self.assertEqual(roles["inline_contents"], {"1": {"first": "Contents", "last": "2 Method ..... 4"}})


class MaskTests(unittest.TestCase):

    ROLES = {"inline_contents": {"1": {"first": "Contents", "last": "2 Method ..... 4"}}}

    def test_the_lines_of_the_block_are_emptied_and_no_other_line_is(self):
        page = "Title\nContents\n1 Intro ..... 2\n2 Method ..... 4\nThe report begins here."
        masked = prc.mask_inline_contents([page], self.ROLES)
        self.assertEqual(masked[0].split("\n"), ["Title", "", "", "", "The report begins here."])

    def test_the_block_is_found_again_when_the_page_graded_has_more_lines_than_the_page_the_model_read(self):
        page = "| a | b |\n|---|---|\n\nTitle\nContents\n1 Intro ..... 2\n2   Method ..... 4\nThe report."
        masked = prc.mask_inline_contents([page], self.ROLES)
        self.assertIn("The report.", masked[0])
        self.assertNotIn("Intro", masked[0])

    def test_a_block_that_is_not_in_the_page_changes_nothing_and_the_input_is_not_changed(self):
        pages = ["Only text"]
        self.assertEqual(prc.mask_inline_contents(pages, self.ROLES), ["Only text"])
        self.assertEqual(pages, ["Only text"])

    def test_no_roles_or_no_block_changes_nothing(self):
        self.assertEqual(prc.mask_inline_contents(["a"], None), ["a"])
        self.assertEqual(prc.mask_inline_contents(["a"], {"cover": [1]}), ["a"])

    def test_a_contents_list_joined_into_one_line_is_found_from_the_parts_the_model_copied(self):
        # Measured 2026-12-18: the text layer of a real report holds its half page of contents as one line with the dot leaders.
        page = "Title\nContents 1 Intro ..... 2 2 Method ..... 4 3 Results ..... 7\nThe report begins here."
        self.assertEqual(prc.locate_block(page, "Contents 1 Intro ..... 2", "3 Results ..... 7"), (1, 1))
        masked = prc.mask_inline_contents([page], {"inline_contents": {"1": {"first": "Contents 1 Intro", "last": "3 Results ..... 7"}}})
        self.assertEqual(masked[0].split("\n"), ["Title", "", "The report begins here."])

    def test_a_line_equal_to_the_copied_one_is_preferred_to_a_line_that_only_contains_it(self):
        page = "Method\nthe Method section\nMethod"
        self.assertEqual(prc.locate_block(page, "Method", "Method"), (0, 0))

    def test_a_copied_line_that_is_nowhere_in_the_page_is_not_found_even_by_containment(self):
        self.assertIsNone(prc.locate_block("Title\nsome text", "Contents", "some text"))

    def test_the_last_line_before_the_first_is_not_a_block(self):
        self.assertIsNone(prc.locate_block("last\nfirst", "first", "last"))


class SummaryTests(unittest.TestCase):

    def test_the_three_states(self):
        self.assertEqual(prc.summary_row(None, []), {"status": "not_applicable"})
        done = {"pages": {"1": {"status": "done", "roles": ["cover"]}, "2": {"status": "done", "roles": ["content"]}},
                "first_content": 2, "complete": True}
        self.assertEqual(prc.summary_row(done, [1]), {"status": "done", "first_content": 2, "pages_checked": 2, "changed": [1]})
        stopped = {"pages": {"1": {"status": "not_run", "code": "invalid"}}, "first_content": None, "complete": False}
        self.assertEqual(prc.summary_row(stopped, []), {"status": "not_run", "pages_checked": 0})


class SettingsTests(unittest.TestCase):

    def test_the_shipped_settings_are_positive_numbers(self):
        settings = prc.read_settings()
        self.assertGreater(settings["dpi"], 0)
        self.assertGreater(settings["retries"], 0)
        self.assertGreater(settings["late_pages"], 0)

    def test_a_missing_key_is_named(self):
        import json
        path = Path(tempfile.mkdtemp()) / "config.json"
        self.addCleanup(lambda: shutil.rmtree(path.parent, ignore_errors=True))
        doc = json.loads((Path(prc.__file__).resolve().parent.parent / "assets" / "ugs_config.json").read_text(encoding="utf-8"))
        del doc["page_roles_check.dpi"]
        path.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "page_roles_check.dpi"):
            prc.read_settings(path)


if __name__ == "__main__":
    unittest.main()
