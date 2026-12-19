# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

import json
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

# Put the parent folder of the test folder on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ugs_grade
from ugs_config import default_path
from ugs_grade import (
    normalize_rubric,
    grade_item,
    grade_report,
    read_grade_step,
    verdict_key,
)
from ugs_text import StepContext
import ugs_bridge
from ugs_bridge import NotRun

# The fictitious answers of this suite name elements, as the model now does; the level and the points are computed.


class FakeCall:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, prompt, schema, images=None):
        self.calls.append(prompt)
        if not self.responses:
            raise NotRun("unreachable", "No more responses")
        resp = self.responses.pop(0)
        if isinstance(resp, Exception):
            raise resp
        return resp


def make_ctx():
    return StepContext(
        prompts={
            "grade_item": "Grade {{ITEM}} on {{SECTIONS}}. Levels: {{LEVELS}}. Lang: {{LANGUAGE_OF_REPORT}}. Note: {{CALIBRATION_NOTE}}",
            "rubric_normalize": "Normalize {{RUBRIC_TEXT}} for {{ASSESSMENT_TYPE}}",
            "retry_grade_item": (
                "## fr_elements\nListe les éléments demandés.\n\n"
                "## en_elements\nList the elements asked.\n\n"
                "## fr_evidence\nCite une preuve exacte.\n\n"
                "## en_evidence\nCite an exact quote.\n\n"
                "## fr_exceptional\nNon justifié.\n\n"
                "## en_exceptional\nNot supported.\n\n"
                "## fr_not_applicable\nNon facultatif.\n\n"
                "## en_not_applicable\nNot optional.\n\n"
                "## fr_few\nFew.\n\n"
                "## en_few\nFew.\n"
            ),
        },
        schemas={
            "grade_item": {"type": "object"},
            "rubric": {"type": "object"},
        },
        levels={"absent": 0, "attempted": 0.5, "partial": 0.75, "complete_correct": 0.88, "exemplary": 1.0},
        window_tokens=1000,
        reserve_tokens=100,
        count=lambda text: len(text.split()),  # Simple word count as token proxy
        grade_retries=1,
        audit_retries=1,
        min_word_len=3,
    )


def _rated(elements, comment="Ok", missing=""):
    answer = {"status": "rated", "elements": elements, "comment": comment}
    if missing:
        answer["missing"] = missing
    return answer


def _present(page=1, quote="Page one text here", name="element"):
    return {"element": name, "verdict": "present", "page": page, "quote": quote}


class TestNormalizeRubric(unittest.TestCase):
    def test_normalize_rubric_returns_a_valid_rubric(self):
        ctx = make_ctx()
        valid_rubric = {
            "assessment_type": "lab_report",
            "total_points": 100,
            "items": [{"id": "I01", "title": "Intro", "max_points": 100}]
        }
        call = FakeCall([valid_rubric])
        result = normalize_rubric("text", "lab_report", call, ctx)
        self.assertEqual(result["total_points"], 100)

    def test_normalize_rubric_retries_an_invalid_answer_then_raises(self):
        ctx = make_ctx()
        call = FakeCall([{"bad": "data"}, {"bad": "data"}])
        with self.assertRaises(NotRun) as ctx_manager:
            normalize_rubric("text", "lab_report", call, ctx)
        self.assertEqual(ctx_manager.exception.kind, "invalid")


class TestGradeItem(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()
        self.item = {"id": "I01", "title": "Intro", "max_points": 10}
        self.pages = ["Page one text here.", "Page two text here."]
        self.language = "en"
        self.calibration_note = ""

    def test_a_rated_item_is_recorded_with_its_elements_and_evidence(self):
        call = FakeCall([_rated([_present(), {"element": "other", "verdict": "absent"}])])
        result = grade_item(self.item, self.pages, call, self.ctx, self.language, self.calibration_note)
        self.assertEqual(result["status"], "rated")
        self.assertEqual(result["level"], "attempted")
        self.assertEqual(result["score"], 5.0)
        self.assertEqual(result["evidence"], [{"element": "element", "page": 1, "quote": "Page one text here"}])

    def test_not_applicable_has_a_null_score(self):
        answer = {"status": "not_applicable", "elements": [], "comment": "N/A"}
        call = FakeCall([answer])
        result = grade_item(dict(self.item, optional=True), self.pages, call, self.ctx, self.language,
                            self.calibration_note)
        self.assertEqual(result["status"], "not_applicable")
        self.assertIsNone(result["score"])

    def test_elements_missing_is_asked_again_with_its_note_and_then_accepted(self):
        call = FakeCall([_rated([]), _rated([_present()])])
        result = grade_item(self.item, self.pages, call, self.ctx, self.language, self.calibration_note)
        self.assertEqual(len(call.calls), 2)
        self.assertIn("List the elements asked.", call.calls[1])
        self.assertEqual(result["validation"], "ok")

    def test_quote_absent_from_its_page_is_refused_and_asked_again(self):
        bad = _rated([_present(quote="NOT IN PAGE")])
        call = FakeCall([bad, _rated([_present()])])
        result = grade_item(self.item, self.pages, call, self.ctx, self.language, self.calibration_note)
        self.assertEqual(len(call.calls), 2)
        self.assertEqual(result["validation"], "ok")

    def test_a_quote_split_across_a_line_break_is_accepted(self):
        self.pages = ["Page 1\nsplit text"]
        answer = _rated([_present(quote="Page 1 split text")])
        result = grade_item(self.item, self.pages, FakeCall([answer]), self.ctx, self.language, self.calibration_note)
        self.assertEqual(result["status"], "rated")
        self.assertEqual(result["validation"], "ok")

    def test_an_item_with_no_verified_evidence_is_asked_again_then_kept_flagged(self):
        # The I08 and R01 I11 case: no verified quote after every attempt. The item is never blocked (owner, 2026-12-07):
        # the unverified elements are already counted down, the record is rated and flagged for the professor.
        unproven = _rated([{"element": "x", "verdict": "present"}])
        call = FakeCall([unproven, unproven])
        result = grade_item(self.item, self.pages, call, self.ctx, self.language, self.calibration_note)
        self.assertEqual(len(call.calls), 2)
        self.assertEqual(result["validation"], "evidence_weak")
        self.assertEqual(result["status"], "rated")
        self.assertIsNotNone(result["score"])
        self.assertIs(result["flag"], True)

    def test_an_unverified_item_scores_below_the_same_item_with_a_verified_quote(self):
        unproven = _rated([{"element": "x", "verdict": "present"}])
        weak = grade_item(self.item, self.pages, FakeCall([unproven, unproven]), self.ctx, self.language,
                          self.calibration_note)
        proven = grade_item(self.item, self.pages, FakeCall([_rated([_present()])]), self.ctx, self.language,
                            self.calibration_note)
        self.assertLess(float(weak["score"]), float(proven["score"]))

    def test_invalid_after_retries_is_not_run_and_flagged(self):
        bad = _rated([])
        bad["comment"] = "Bad"
        call = FakeCall([bad, bad])
        result = grade_item(self.item, self.pages, call, self.ctx, self.language, self.calibration_note)
        self.assertEqual(result["status"], "not_run")
        self.assertIsNone(result["score"])
        self.assertEqual(result["validation"], "elements_missing")
        self.assertEqual(result["comment"], "Bad")
        self.assertEqual(result["attempts"], 2)
        self.assertTrue(result["flag"])

    def test_over_budget_is_not_run(self):
        def fake_call(prompt, schema, images=None):
            raise NotRun("over_budget", "Too big")

        result = grade_item(self.item, self.pages, fake_call, self.ctx, self.language, self.calibration_note)
        self.assertEqual(result["status"], "not_run")
        self.assertEqual(result["comment"], "over_budget")

    def test_unreachable_propagates(self):
        def fake_call(prompt, schema, images=None):
            raise NotRun("unreachable", "Down")

        with self.assertRaises(NotRun) as ctx_manager:
            grade_item(self.item, self.pages, fake_call, self.ctx, self.language, self.calibration_note)
        self.assertEqual(ctx_manager.exception.kind, "unreachable")

    def test_large_report_is_graded_on_matching_pages_only(self):
        self.ctx.window_tokens = 45
        self.ctx.reserve_tokens = 10
        self.pages = ["## Intro\nIntro page with keyword", "## Methods\nOther page", "## Results\nAnother page"]
        self.item["title"] = "Intro"
        answer = _rated([_present(quote="Intro page with keyword")], comment="Ok")
        call = FakeCall([answer])
        grade_item(self.item, self.pages, call, self.ctx, self.language, self.calibration_note)
        self.assertIn("Intro page", call.calls[0])
        self.assertNotIn("Other page", call.calls[0])

    def test_item_that_still_does_not_fit_is_not_run_with_no_fit(self):
        self.ctx.window_tokens = 10
        self.ctx.reserve_tokens = 5
        self.pages = ["Very long page text that definitely exceeds the tiny budget limit"]

        def fake_call(prompt, schema, images=None):
            raise AssertionError("Should not call model if no pages fit")

        result = grade_item(self.item, self.pages, fake_call, self.ctx, self.language, self.calibration_note)
        self.assertEqual(result["status"], "not_run")
        self.assertEqual(result["comment"], "no_fit")
        self.assertTrue(result["flag"])


class TestGradeReport(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()
        self.rubric = {
            "assessment_type": "lab_report",
            "total_points": 20,
            "items": [
                {"id": "I01", "title": "Intro", "max_points": 10},
                {"id": "I02", "title": "Body", "max_points": 10}
            ]
        }
        self.pages = ["Page one text here.", "Page two text here."]
        self.report_id = "R01"
        self.loop = 1
        self.language = "en"
        self.calibration_note = ""

    def test_grade_report_skips_items_in_existing(self):
        existing = {
            "report_id": "R01",
            "loop": 1,
            "items": [
                {"item_id": "I01", "status": "rated", "level": "exemplary", "score": 10, "comment": "Done",
                 "evidence": [], "audit": "not_run", "flag": False}
            ]
        }
        answer_i02 = _rated([_present(page=1, quote="Page one text here")])
        call = FakeCall([answer_i02])
        result = grade_report(self.rubric, self.pages, self.report_id, self.loop, call, self.ctx, self.language,
                              self.calibration_note, existing=existing)
        self.assertEqual(len(result["items"]), 2)
        self.assertEqual(result["items"][0]["item_id"], "I01")
        self.assertEqual(result["items"][0]["score"], 10)  # From existing
        self.assertEqual(result["items"][1]["item_id"], "I02")
        self.assertEqual(result["items"][1]["score"], 10)  # every element present: the whole maximum (2026-11-27)
        self.assertEqual(len(call.calls), 1)

    def test_on_item_is_called_once_per_new_item(self):
        calls = []

        def on_item(item_id, record):
            calls.append(item_id)

        answer = _rated([_present(page=1, quote="Page one text here")])
        call = FakeCall([answer, answer])
        grade_report(self.rubric, self.pages, self.report_id, self.loop, call, self.ctx, self.language,
                     self.calibration_note, existing={}, on_item=on_item)
        self.assertEqual(calls, ["I01", "I02"])

    def test_calibration_note_reaches_the_prompt(self):
        answer = _rated([_present(page=1, quote="Page one text here")])
        call = FakeCall([answer, answer])
        grade_report(self.rubric, self.pages, self.report_id, self.loop, call, self.ctx, "en", "Important Note",
                     existing={})
        self.assertIn("Important Note", call.calls[0])


PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"


class TestMissingInThePromptAndSchema(unittest.TestCase):
    """The grader is asked for `missing` in the report language, and the schema does not require it."""

    def test_prompt_asks_for_missing_in_the_report_language(self):
        template = (PROMPTS_DIR / "grade_item.md").read_text(encoding="utf-8")
        ctx = StepContext(
            prompts={"grade_item": template},
            schemas={"grade_item": {"type": "object"}},
            levels={"absent": 0, "attempted": 0.5, "partial": 0.75, "complete_correct": 0.88, "exemplary": 1.0},
            window_tokens=100000,
            reserve_tokens=100,
            count=lambda text: len(text.split()),
            grade_retries=0,
            audit_retries=0,
            min_word_len=3,
        )
        call = FakeCall([_rated([_present(page=1, quote="Un texte du rapport")], comment="Fictitious.")])
        item = {"id": "I01", "title": "Intro", "max_points": 10}
        grade_item(item, ["Un texte du rapport."], call, ctx, "fr", "")
        prompt = call.calls[0]
        self.assertIn("'missing'", prompt)
        self.assertIn("in fr, one sentence at most", prompt)
        self.assertIn("status, elements, exceptional, comment and missing", prompt)
        self.assertNotIn("{{", prompt)

    def test_schema_accepts_an_answer_without_missing(self):
        schema = json.loads((PROMPTS_DIR / "schemas.json").read_text(encoding="utf-8"))["grade_item"]
        self.assertNotIn("missing", schema["required"])
        base = {"status": "rated", "elements": [_present()], "comment": "Fictitious."}
        self.assertEqual(ugs_bridge.validate_answer(base, schema), [])
        self.assertEqual(ugs_bridge.validate_answer(dict(base, missing="A gap."), schema), [])
        # Control: the key exists and is typed, so a number under it is refused.
        self.assertTrue(ugs_bridge.validate_answer(dict(base, missing=5), schema))


class TestTimeoutIsOneItem(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()
        self.rubric = {
            "assessment_type": "lab_report",
            "total_points": 30,
            "items": [
                {"id": "I01", "title": "Intro", "max_points": 10},
                {"id": "I02", "title": "Body", "max_points": 10},
                {"id": "I03", "title": "End", "max_points": 10},
            ]
        }
        self.pages = ["Page one text here.", "Page two text here."]
        self.full_answer = _rated([_present(page=1, quote="Page one text here")])

    def test_timeout_marks_only_its_item_and_the_grade_goes_on(self):
        call = FakeCall([
            self.full_answer,
            NotRun("timeout", "post timed out"),
            NotRun("timeout", "post timed out"),
            self.full_answer,
        ])
        result = grade_report(self.rubric, self.pages, "R01", 1, call, self.ctx, "en", "")
        by_id = {record["item_id"]: record for record in result["items"]}
        self.assertEqual(by_id["I01"]["status"], "rated")
        self.assertEqual(by_id["I03"]["status"], "rated")
        timed_out = by_id["I02"]
        self.assertEqual(timed_out["validation"], "timeout")
        self.assertEqual(timed_out["status"], "not_run")
        self.assertIsNone(timed_out["score"])
        self.assertIsNone(timed_out["model_score"])
        self.assertEqual(timed_out["comment"], "")
        self.assertEqual(timed_out["evidence"], [])
        self.assertEqual(timed_out["missing"], "")
        self.assertTrue(timed_out["flag"])
        self.assertEqual(timed_out["attempts"], self.ctx.grade_retries + 1)

    def test_unreachable_still_stops(self):
        call = FakeCall([self.full_answer, NotRun("unreachable", "daemon down")])
        with self.assertRaises(NotRun) as ctx:
            grade_report(self.rubric, self.pages, "R01", 1, call, self.ctx, "en", "")
        self.assertEqual(ctx.exception.kind, "unreachable")


class TestItemPromptText(unittest.TestCase):
    def test_the_item_slot_holds_the_exact_text_not_a_dict(self):
        ctx = make_ctx()
        item = {"id": "I01", "title": "Intro", "max_points": 2, "text": "## 1. Intro (/2)\n\nUne regle exacte.",
                "preamble": "| ABC | Guide fictif |"}
        call = FakeCall([_rated([_present(page=1, quote="Un texte du rapport")], comment="ok")])
        grade_item(item, ["Un texte du rapport."], call, ctx, "fr", "")
        self.assertIn("Une regle exacte.", call.calls[0])
        self.assertIn("| ABC | Guide fictif |", call.calls[0])
        self.assertNotIn("{'id'", call.calls[0])


class TestRecordIsStrictJson(unittest.TestCase):
    """Every grade record is strict JSON: the verdicts are text, so no non-finite number can reach it."""

    def test_an_element_record_round_trips_as_strict_json(self):
        ctx = make_ctx()
        item = {"id": "I01", "title": "Intro", "max_points": 10}
        record = grade_item(item, ["Page one text here."], FakeCall([_rated([_present()])]), ctx, "en", "")

        def refuse(name):
            raise ValueError("non-finite constant in JSON: " + name)

        back = json.loads(json.dumps(record, allow_nan=False), parse_constant=refuse)
        self.assertEqual(back["model_score"], "present 1, partial 0, absent 0")


class TestMissingLimitFromConfig(unittest.TestCase):
    """D2: the character limit of the missing-element text is configuration, read by name."""

    def _write_config(self, payload):
        import tempfile
        folder = Path(tempfile.mkdtemp())
        path = folder / "ugs_config.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_limit_is_read_from_config(self):
        from ugs_grade import read_missing_max_chars, _missing_text
        path = self._write_config({"grade.missing_max_chars": {"value": 10, "provenance": "test"}})
        limit = read_missing_max_chars(path)
        self.assertEqual(limit, 10)
        self.assertEqual(len(_missing_text({"missing": "x" * 50}, 2, 1, limit)), 10)

    def test_missing_key_is_named_with_its_file(self):
        from ugs_grade import read_missing_max_chars
        path = self._write_config({"other.key": {"value": 1, "provenance": "test"}})
        with self.assertRaises(ValueError) as ctx:
            read_missing_max_chars(path)
        message = str(ctx.exception)
        self.assertIn("grade.missing_max_chars", message)
        self.assertIn(path.name, message)

    def test_shipped_config_holds_the_limit(self):
        from ugs_grade import read_missing_max_chars
        from ugs_config import default_path
        self.assertEqual(read_missing_max_chars(default_path()), 300)


class RealR01GradeTest(unittest.TestCase):
    """Plan 25 Task 3, pre-batch acceptance on the owner's R01 report (grade step only). Skipped unless UGS_REAL_WORK
    names the check work folder holding R01/grade.json (R11). Only ids, levels, scores, pages and codes are asserted,
    never report text (R34)."""

    def setUp(self):
        """
        Purpose: Locate the R01 grade of the real-data work folder, or skip the class.
        Inputs:
            None.
        Outputs:
            None. Sets self.grade and self.pages.
        Raises:
            unittest.SkipTest: when UGS_REAL_WORK is not set or holds no grade of R01.
        """
        import os
        from ugs_text import read_pages
        work = os.environ.get("UGS_REAL_WORK", "")
        if not work:
            self.skipTest("UGS_REAL_WORK is not set (owner's real-data check)")
        grade_path = Path(work) / "loop-1" / "R01" / "grade.json"
        if not grade_path.exists():
            self.skipTest("no grade.json for R01 in UGS_REAL_WORK yet")
        self.grade = json.loads(grade_path.read_text(encoding="utf-8"))
        self.pages = read_pages(Path(work), "R01")

    def test_every_item_is_rated_with_a_level_and_no_score_above_its_maximum(self):
        items = self.grade["items"]
        self.assertTrue(items)
        self.assertEqual([item["item_id"] for item in items if item["status"] != "rated"], [])
        self.assertEqual([item["item_id"] for item in items if item["score"] is None], [])

    def test_the_levels_are_not_all_the_same_fraction(self):
        levels = {item["level"] for item in self.grade["items"]}
        self.assertGreater(len(levels), 1, "every item carries one level: check the element verdicts")

    def test_the_timesheet_item_is_graded_on_an_appendix_page(self):
        from ugs_text import _is_appendix_heading
        appendix_pages = [number for number, text in enumerate(self.pages, start=1)
                          if any(_is_appendix_heading(line) for line in text.split("\n"))]
        self.assertTrue(appendix_pages, "no appendix page found in the report")
        item = next(item for item in self.grade["items"] if item["item_id"] == "I07")
        self.assertEqual(item["status"], "rated")
        self.assertTrue(any(entry["page"] >= min(appendix_pages) for entry in item["evidence"]),
                        "I07 has no evidence on an appendix page")


class TestSectionPages(unittest.TestCase):
    """Plan 38 (owner, 2026-12-07): an item is graded on the exact pages of its section and on no other."""

    def setUp(self):
        self.ctx = make_ctx()
        self.item = {"id": "I01", "title": "Intro", "max_points": 10}
        self.pages = ["Alpha one text here.", "Beta two text here.", "Gamma three text here."]

    def test_the_prompt_holds_the_pages_of_the_section_and_no_other(self):
        call = FakeCall([_rated([_present(page=2, quote="Beta two text here")])])
        result = grade_item(self.item, self.pages, call, self.ctx, "en", "", section_pages=[2])
        self.assertEqual(result["status"], "rated")
        self.assertIn("Beta two text here", call.calls[0])
        self.assertNotIn("Alpha one", call.calls[0])
        self.assertNotIn("Gamma three", call.calls[0])

    def test_the_whole_report_is_not_sent_even_when_it_would_fit(self):
        call = FakeCall([_rated([_present(page=3, quote="Gamma three text here")])])
        grade_item(self.item, self.pages, call, self.ctx, "en", "", section_pages=[3])
        self.assertNotIn("Alpha one", call.calls[0])

    def test_a_quote_from_a_page_outside_the_section_is_not_verified(self):
        quote = _present(page=1, quote="Alpha one text here")
        call = FakeCall([_rated([quote]), _rated([quote]), _rated([quote])])
        result = grade_item(self.item, self.pages, call, self.ctx, "en", "", section_pages=[2])
        self.assertNotEqual(result.get("validation"), "ok")

    def test_a_section_that_does_not_fit_the_window_is_a_named_block_and_no_call_is_made(self):
        pages = ["word " * 2000, "word " * 2000]
        call = FakeCall([_rated([_present()])])
        result = grade_item(self.item, pages, call, self.ctx, "en", "", section_pages=[1, 2])
        self.assertEqual((result["status"], result["validation"]), ("not_run", "section_too_large"))
        self.assertEqual(call.calls, [])

    def test_the_read_record_names_the_range_of_the_section(self):
        events = []
        self.ctx.emit = lambda kind, target, **kw: events.append((kind, target))
        call = FakeCall([_rated([_present(page=2, quote="Beta two text here")])])
        grade_item(self.item, self.pages, call, self.ctx, "en", "", "R01", section_pages=[2, 3])
        self.assertIn(("read", "p2-3"), events)

    def test_a_report_grades_each_item_on_its_own_pages_and_blocks_an_item_with_no_section(self):
        rubric = {"items": [{"id": "I01", "title": "A", "max_points": 5}, {"id": "I02", "title": "B", "max_points": 5},
                            {"id": "I03", "title": "C", "max_points": 5}]}
        sections = {"items": {"I01": {"status": "ok", "pages": [1]},
                              "I02": {"status": "section_not_found", "reason": "no heading holds this item"},
                              "I03": {"status": "section_conflict", "reason": "same heading"}}}
        call = FakeCall([_rated([_present(page=1, quote="Alpha one text here")])])
        seen = []
        result = grade_report(rubric, self.pages, "R01", 1, call, self.ctx, "en", "", None,
                              lambda item_id, record: seen.append(item_id), sections=sections)
        by_id = {r["item_id"]: r for r in result["items"]}
        self.assertEqual(by_id["I01"]["status"], "rated")
        self.assertEqual((by_id["I02"]["status"], by_id["I02"]["validation"]), ("not_run", "section_not_found"))
        self.assertEqual(by_id["I03"]["validation"], "section_conflict")
        self.assertEqual(len(call.calls), 1)
        self.assertEqual(seen, ["I01", "I02", "I03"])

    def test_an_item_missing_from_the_section_map_is_not_found(self):
        rubric = {"items": [{"id": "I01", "title": "A", "max_points": 5}]}
        result = grade_report(rubric, self.pages, "R01", 1, FakeCall([]), self.ctx, "en", "", None, None,
                              sections={"items": {}})
        self.assertEqual(result["items"][0]["validation"], "section_not_found")

    def test_without_a_section_map_the_old_selection_still_runs(self):
        call = FakeCall([_rated([_present(page=1, quote="Alpha one text here")])])
        result = grade_item(self.item, self.pages, call, self.ctx, "en", "")
        self.assertEqual(result["status"], "rated")
        self.assertIn("Alpha one", call.calls[0])
        self.assertIn("Gamma three", call.calls[0])


class TestPromptName(unittest.TestCase):
    """Plan 47 Task 2 (owner, 2026-12-18): a caller may name another prompt template, the revision of loop 2; the default
    is the grade prompt. Fictitious text (R34)."""

    def setUp(self):
        self.ctx = make_ctx()
        self.ctx.prompts["revise_item"] = ("Revise {{ITEM}} on {{SECTIONS}}. Levels: {{LEVELS}}. "
                                           "Lang: {{LANGUAGE_OF_REPORT}}. Note: {{CALIBRATION_NOTE}}")
        self.item = {"id": "I01", "title": "Intro", "max_points": 10}
        self.pages = ["Alpha one text here.", "Beta two text here."]

    def test_the_named_prompt_is_the_one_sent(self):
        call = FakeCall([_rated([_present(page=1, quote="Alpha one text here")])])
        grade_item(self.item, self.pages, call, self.ctx, "en", "", section_pages=[1], prompt_name="revise_item")
        self.assertTrue(call.calls[0].startswith("Revise "))

    def test_the_default_prompt_is_the_grade_prompt(self):
        call = FakeCall([_rated([_present(page=1, quote="Alpha one text here")])])
        grade_item(self.item, self.pages, call, self.ctx, "en", "", section_pages=[1])
        self.assertTrue(call.calls[0].startswith("Grade "))

    def test_an_unknown_prompt_name_is_a_named_error_and_no_call_is_made(self):
        from ugs_text import PromptError
        call = FakeCall([_rated([_present()])])
        with self.assertRaises(PromptError) as raised:
            grade_item(self.item, self.pages, call, self.ctx, "en", "", section_pages=[1], prompt_name="no_such_prompt")
        self.assertIn("no_such_prompt", str(raised.exception))
        self.assertEqual(call.calls, [])


class TestPagesSent(unittest.TestCase):
    """Plan 43 task 1 (owner, 2026-12-07): a grade record names the pages shown to the model, so nothing has to be
    guessed about what the model saw. Fictitious text (R34)."""

    def setUp(self):
        self.ctx = make_ctx()
        self.item = {"id": "I01", "title": "Intro", "max_points": 10}
        self.pages = ["Alpha one text here.", "Beta two text here.", "Gamma three text here."]

    def test_a_section_records_exactly_its_pages_sorted_and_inside_the_report(self):
        call = FakeCall([_rated([_present(page=2, quote="Beta two text here")])])
        result = grade_item(self.item, self.pages, call, self.ctx, "en", "", section_pages=[3, 2, 2, 9])
        self.assertEqual(result["pages_sent"], [2, 3])

    def test_the_whole_report_is_recorded_when_it_fits_and_no_section_is_given(self):
        call = FakeCall([_rated([_present(page=1, quote="Alpha one text here")])])
        result = grade_item(self.item, self.pages, call, self.ctx, "en", "")
        self.assertEqual(result["pages_sent"], [1, 2, 3])

    def test_the_pages_chosen_by_keyword_are_recorded_when_the_report_does_not_fit(self):
        call = FakeCall([_rated([_present(page=2, quote="Beta two text here")])])
        with mock.patch("ugs_grade.select_pages", return_value=[2]):
            self.ctx.count = lambda text: len(text) * 100  # the three pages together do not fit, one page does
            self.ctx.window_tokens = 20000
            result = grade_item(self.item, self.pages, call, self.ctx, "en", "")
        self.assertEqual(result["pages_sent"], [2])

    def test_an_item_that_sent_nothing_records_no_page(self):
        pages = ["word " * 2000, "word " * 2000]
        result = grade_item(self.item, pages, FakeCall([_rated([_present()])]), self.ctx, "en", "", section_pages=[1, 2])
        self.assertEqual((result["validation"], result["pages_sent"]), ("section_too_large", []))

    def test_a_report_gives_every_graded_item_the_pages_of_its_section(self):
        rubric = {"items": [{"id": "I01", "title": "A", "max_points": 5}, {"id": "I02", "title": "B", "max_points": 5}]}
        sections = {"items": {"I01": {"status": "ok", "pages": [1]}, "I02": {"status": "section_not_found"}}}
        call = FakeCall([_rated([_present(page=1, quote="Alpha one text here")])])
        result = grade_report(rubric, self.pages, "R01", 1, call, self.ctx, "en", "", None, None, sections=sections)
        by_id = {record["item_id"]: record for record in result["items"]}
        self.assertEqual(by_id["I01"]["pages_sent"], [1])
        self.assertNotIn("pages_sent", by_id["I02"])  # no model call, no page shown, nothing to record


    def test_an_item_whose_section_ends_in_the_middle_of_a_page_is_not_shown_the_text_of_the_next_section(self):
        # owner 2026-12-17: the boundary page is shared; each item gets only its own part of it
        pages = ["Debut A.\n\nTexte de A.\n\n## 2 Suite B\n\nTexte de B seulement."]
        headings = [{"id": "S01", "page": 1, "line": 2, "level": 2, "depth": 1, "title": "1 A", "first_on_page": False, "snippet": ""},
                    {"id": "S02", "page": 1, "line": 4, "level": 2, "depth": 1, "title": "2 Suite B", "first_on_page": False, "snippet": ""}]
        sections = {"headings": headings, "items": {
            "I01": {"status": "ok", "pages": [1], "ranges": [{"start": "S01", "stop": "S02"}], "title_id": "S01", "title": "1 A", "page": 1},
            "I02": {"status": "ok", "pages": [1], "ranges": [{"start": "S02", "stop": "END"}], "title_id": "S02", "title": "2 Suite B", "page": 1}}}
        rubric = {"items": [{"id": "I01", "title": "A", "max_points": 5}, {"id": "I02", "title": "B", "max_points": 5}]}
        call = FakeCall([_rated([_present(page=1, quote="Texte de A")]), _rated([_present(page=1, quote="Texte de B seulement")])])
        grade_report(rubric, pages, "R01", 1, call, self.ctx, "en", "", None, None, sections=sections)
        first, second = call.calls[0], call.calls[1]
        self.assertIn("Texte de A", first)
        self.assertNotIn("Texte de B seulement", first)
        self.assertIn("Texte de B seulement", second)
        self.assertNotIn("Texte de A", second)


_MIN_ELEMENTS = mock.patch("ugs_grade.read_min_model_elements", return_value=1)


def setUpModule():
    """Pin the minimum of model-named elements to 1: these tests pin the other grading rules (review round 1,
    finding 7); the minimum itself is tested in test_grade_validation.py with explicit settings."""
    _MIN_ELEMENTS.start()


def tearDownModule():
    _MIN_ELEMENTS.stop()


class TestReferenceElementsAreJudgedByScript(unittest.TestCase):
    """2026-12-08, owner order after R01 item I11: the two reference elements need no model quote."""

    def setUp(self):
        self.ctx = make_ctx()
        self.item = {"id": "I11", "title": "Références", "max_points": 0.5}
        self.language = "fr"

    def _pages(self, body, refs):
        return [body, "## **10 Références** \n" + "\n".join(refs)]

    def _answer(self):
        return _rated([
            {"element": "Citation dans le texte adéquate", "verdict": "absent"},
            {"element": "Présentation adéquate des références", "verdict": "present", "page": 2,
             "quote": "10 Références"}])

    def test_the_two_elements_take_the_verdict_of_the_script_and_are_never_blocked(self):
        pages = self._pages("Le premier fait est bien établi [1]. Le second fait est aussi connu [2].", ["[1] A, B.", "[2] C, D."])
        result = grade_item(self.item, pages, FakeCall([self._answer()]), self.ctx, self.language, "")
        self.assertEqual(result["validation"], "ok")
        self.assertIs(result["flag"], False)
        self.assertEqual({e["element"]: (e["verdict"], e["verified"], e["tier"]) for e in result["elements"]},
                         {"Citation dans le texte adéquate": ("present", True, "script"),
                          "Présentation adéquate des références": ("present", True, "script")})
        self.assertEqual(result["evidence"], [])

    def test_an_uncited_reference_lowers_the_in_text_element(self):
        pages = self._pages("Le premier fait est bien établi [1].", ["[1] A, B.", "[2] C, D."])
        result = grade_item(self.item, pages, FakeCall([self._answer()]), self.ctx, self.language, "")
        verdicts = {e["element"]: e["verdict"] for e in result["elements"]}
        self.assertEqual(verdicts["Citation dans le texte adéquate"], "partial")

    def test_with_no_reference_list_found_the_model_judgment_stands(self):
        pages = ["Un fait [1].", "Aucune liste ici."]
        result = grade_item(self.item, pages, FakeCall([self._answer(), self._answer()]), self.ctx, self.language, "")
        self.assertNotIn("script", [e["tier"] for e in result["elements"]])

    def test_another_element_keeps_the_model_verdict_and_its_quote_check(self):
        pages = self._pages("Le premier fait est bien établi [1].", ["[1] A, B."])
        answer = _rated([{"element": "Schéma clair", "verdict": "absent"}])
        result = grade_item(self.item, pages, FakeCall([answer, answer]), self.ctx, self.language, "")
        self.assertEqual(result["elements"][0]["tier"], None)


class TestVerdictKey(unittest.TestCase):
    """The one comparison of a grade record that a revision and an arbitration share (code review 2026-12-18: it was written
    twice, with the rounding as a literal; it now rounds to the score step of the configuration)."""

    def record(self, score, *verdicts, effective=None):
        elements = [{"element": f"e{n}", "verdict": v} for n, v in enumerate(verdicts)]
        if effective:
            elements[0]["effective"] = effective
        return {"score": score, "elements": elements}

    def test_scores_within_one_step_and_the_same_verdicts_in_any_order_are_equal(self):
        step = Decimal("0.001")
        self.assertEqual(verdict_key(self.record(5.0004, "present", "absent"), step),
                         verdict_key(self.record(5.0, "absent", "present"), step))

    def test_a_score_a_step_apart_or_another_verdict_is_different(self):
        step = Decimal("0.001")
        self.assertNotEqual(verdict_key(self.record(5.002, "present"), step), verdict_key(self.record(5.0, "present"), step))
        self.assertNotEqual(verdict_key(self.record(5.0, "present"), step), verdict_key(self.record(5.0, "partial"), step))

    def test_the_verified_verdict_wins_over_the_model_verdict(self):
        step = Decimal("0.001")
        self.assertEqual(verdict_key(self.record(5.0, "present", effective="absent"), step),
                         verdict_key(self.record(5.0, "absent"), step))

    def test_the_configuration_is_read_once_for_many_comparisons(self):
        # code review round 2: one comparison per item, so one read of the file per item was a read per call
        ugs_grade._configured_step.cache_clear()
        self.addCleanup(ugs_grade._configured_step.cache_clear)
        with mock.patch.object(ugs_grade, "read_grade_step", return_value=Decimal("0.001")) as read:
            for _ in range(5):
                verdict_key(self.record(5.0, "present"))
        self.assertEqual(read.call_count, 1)

    def test_the_step_comes_from_the_configuration_when_none_is_given(self):
        self.assertEqual(verdict_key(self.record(5.0, "present")),
                         verdict_key(self.record(5.0, "present"), read_grade_step(default_path())))


if __name__ == "__main__":
    unittest.main()
