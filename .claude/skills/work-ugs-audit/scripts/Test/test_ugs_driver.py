# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

"""
Offline tests of ugs_driver.py (Issue #104): fictitious reports built with PyMuPDF in a temporary folder, a
fake kind-aware model call, an injected window and counter and no network. Fictitious data only (R34).
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent / "figure-review" / "scripts" / "Test"))

import report_prepare
import text_quality
import formula_ocr
import ugs_driver
import ugs_tables
import ugs_ledger
from ugs_ledger import parse as parse_ledger
from _pdf_fixtures import make_report
from text_quality import OcrUnavailable
from ugs_bridge import NotRun

MARKER = "UNIQUE-MARKER-SENTENCE-ZEBRA"
_PATCHES = []
SCHEMAS = ugs_driver.load_schemas(ugs_driver.SCHEMAS_FILE, ugs_driver.SCHEMA_NAMES)
RUBRIC = {"assessment_type": "lab_report", "total_points": 10,
          "items": [{"id": "I01", "title": "Method", "max_points": 10, "criteria": ["The method is clear."],
                     "checklist": ["Equipment is listed."]}]}

SPLIT_SOURCE = """# Fictitious rubric

**Total : 15 points**

| Acronym | Meaning |
|---------|---------|
| ABC | Fictitious guide |

---

## 1. Method (/10)

The method is described with its tables:

| Type | What to document |
|------|------------------|
| Tests | name of the instrument |

> A quotation of the guide that must stay whole.

---

## 2. Conclusion (/5)

Recall the objectives and the constraints of the client.
"""

TEXT_SOURCE = "Method: 10 points. The method is clear and complete."
TEXT_ANSWER = {"assessment_type": "lab_report", "total_points": 10,
               "items": [{"id": "I01", "title": "Method", "max_points": 10, "text": TEXT_SOURCE}]}


def answer_for_points(points):
    """
    Purpose: Give the fake model's answer that makes the points of a maximum of 10 (test fake only): every element
        present, and the report claimed exceptional at 9.5 points or more, which gives 10 points; otherwise
        complete_correct, 8.75 points.
    Inputs:
        points: float - the points the fake model used to mean.
    Outputs:
        dict - a rated answer with its elements.
    Raises:
        None.
    """
    # Points now come from the elements (2026-11-27): eight elements, all present gives 10; seven present and one
    # absent gives 8.75, the score the old level gave, so the batch statistics of these tests stay unchanged.
    quote = "Introduction text of the fictitious report"
    present = 8 if points >= 9.5 else 7
    elements = [{"element": "Element %d" % (index + 1), "verdict": "present" if index < present else "absent",
                 "page": 1 if index < present else None, "quote": quote if index < present else None}
                for index in range(8)]
    return {"status": "rated", "elements": elements, "exceptional": points >= 9.5}


_LOAD_CONFIG = ugs_driver._load_config
# The suites below prove the behaviour of always; the suites of the new options turn them on themselves.
OLD_DEFAULTS = (patch("evidence_coverage.enabled", return_value=False),
                patch("ugs_driver._load_config", lambda: dict(_LOAD_CONFIG(), **{"sections.wait_for_owner": True})))


class FakeModel:
    """A kind-aware call: a valid answer for every schema, the score read from `SCORE=` in the prompt."""

    def __init__(self, fail_with=None, echo=False, rubric_answer=None):
        self.calls = []
        self.fail_with = fail_with
        self.echo = echo
        self.rubric_answer = rubric_answer or RUBRIC

    def __call__(self, kind, prompt, schema, images=None):
        self.calls.append((kind, prompt))
        if self.fail_with is not None:
            raise self.fail_with
        if schema == SCHEMAS["grade_item"]:
            score = 9.0
            if "SCORE=" in prompt:
                score = float(prompt.split("SCORE=")[1].split()[0])
            comment = prompt[:300] if self.echo else "ok"
            answer = answer_for_points(score)
            answer["comment"] = comment
            return answer
        # The audit schema reaches the call with the number of verdicts fixed (review round 1), so it is known by
        # the two properties only it has and not by equality.
        if {"verdict", "elements"} <= set(schema.get("properties", {})):
            # Plan 35: the auditor gives a verdict for each of the eight elements the fake grader writes.
            return {"verdict": "agree", "reason": "r", "elements": ["present"] * 8}
        if schema == SCHEMAS["language"]:
            return {"findings": []}
        if schema == SCHEMAS["rubric"]:
            return self.rubric_answer
        properties = set(schema.get("properties", {}))
        # Plan 44: the review step. A report with nothing wrong has no finding, so no confirmation is asked.
        if {"findings", "cohesion", "project_management"} <= properties:
            return {"findings": [], "cohesion": "ok", "project_management": {"positive": [], "improve": []}}
        if {"findings", "coherence"} <= properties:
            return {"findings": [], "coherence": "sound", "explained": True}
        if properties == {"confirmed", "visuals"}:  # plan 45: the figure check, a page with nothing missing
            return {"confirmed": [], "visuals": []}
        if properties == {"verdicts"}:
            return {"verdicts": []}
        if properties == {"text"}:
            return {"text": " ".join(["word"] * 220)}
        if properties == {"pages", "match"}:  # the pages of an item that no heading holds
            return {"pages": [1], "match": "close"}
        if properties == {"sentences"}:
            # 220 words in all, spread over the number of sentences asked.
            count = schema["properties"]["sentences"]["minItems"]
            return {"sentences": [" ".join(["word"] * (220 // count + (i < 220 % count))) for i in range(count)]}
        if properties == {"notes"}:
            return {"notes": "n"}
        raise AssertionError("unexpected schema")


class LanguageDownModel(FakeModel):
    """A model whose language answers are unreachable; the grade and every other schema are answered as usual."""

    def __call__(self, kind, prompt, schema, images=None):
        if schema == SCHEMAS["language"]:
            self.calls.append((kind, prompt))
            raise NotRun("unreachable", "the daemon went away")
        return super().__call__(kind, prompt, schema, images)


def snapshot(folder: Path):
    return sorted((str(p.relative_to(folder)), p.stat().st_size) for p in folder.rglob("*"))


def _fixed_ocr_page(pdf_path, page_number, tesseract_language, dpi=None):
    """Stand in for the real OCR of a page: return a fixed text, so no Tesseract installation is needed."""
    return "Fixed OCR text of a fictitious page."


def _every_item_on_every_page(rubric, pages, call, ctx, headings=None):
    """
    Purpose: Stand in for the locate call (plan 37): the plain-text fixture reports of this module have no heading, so
        the real step would block every item. Each item is given the whole report as its section. The locate step has
        its own suite (test_ugs_sections.py) and its wiring is tested in test_ugs_run.py.
    Inputs: the arguments of ugs_sections.locate_sections.
    Outputs: a sections map in which every item is ok on every page.
    """
    numbers = list(range(1, len(pages) + 1))
    return {"headings": [], "items": {item["id"]: {"status": "ok", "ranges": [], "pages": numbers, "title_id": "S01",
                                                   "title": item.get("title", ""), "page": 1}
                                      for item in rubric["items"]}}


def setUpModule():
    """
    Purpose: Replace the OCR preflight and the OCR call of report_prepare for this module, which builds no Tesseract
        installation. prepare() runs the preflight by default, and without these stubs the suite depends on the
        machine (it passed only with TESSDATA_PREFIX set).
    Inputs: None.
    Outputs: None. Patches are started here and stopped in tearDownModule.
    """
    global _PATCHES
    _PATCHES = [
        patch.object(report_prepare, "_run_preflight", lambda languages: None, create=True),
        patch.object(report_prepare, "_run_ocr_page", _fixed_ocr_page, create=True),
        patch("ugs_run.locate_sections", _every_item_on_every_page),
    ]
    for patcher in _PATCHES:
        patcher.start()
    for patcher in OLD_DEFAULTS:
        patcher.start()


def tearDownModule():
    """Stop the patches started by setUpModule."""
    for patcher in (*_PATCHES, *OLD_DEFAULTS):
        patcher.stop()


class TestUgsDriver(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.reports = self.tmp / "reports"
        self.reports.mkdir()
        self.work = self.reports / "_correction"
        self.rubric_file = self.tmp / "rubric.json"
        self.rubric_file.write_text(json.dumps(RUBRIC), encoding="utf-8")
        self.model = FakeModel()
        patcher = patch("ugs_driver.ugs_config.annotation_author", return_value="Fictitious Author")
        patcher.start()
        self.addCleanup(patcher.stop)
        # Plan 30: an unreachable model is retried after a pause of driver.unreachable_pause_s; no test waits for it.
        sleeper = patch("ugs_driver.time.sleep")
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add_reports(self, scores):
        for index, score in enumerate(scores, start=1):
            make_report(self.reports / f"student{index}.pdf",
                        [{"text": f"SCORE={score} Introduction text of the fictitious report. {MARKER}"}])

    def drv(self, argv, model=None):
        model = model or self.model
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = ugs_driver.main(argv, call=model, fetch=None, window=100000, count=lambda text: len(text.split()))
        lines = [json.loads(line) for line in buffer.getvalue().splitlines() if line.strip()]
        return code, lines, buffer.getvalue()

    def prepare(self, extra=()):
        return self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(self.rubric_file),
                         "--type", "lab_report", *extra])

    def run_loop(self, loop=1, extra=(), model=None):
        return self.drv(["run", "--work", str(self.work), "--reports", str(self.reports), "--loop", str(loop),
                         *extra], model=model)

    def ledger(self):
        return (self.work / "ledger.md").read_text(encoding="utf-8")

    def graded_batch(self, scores):
        self.add_reports(scores)
        self.prepare()
        self.run_loop()

    # --- prepare ---

    def test_prepare_writes_ids_rubric_spec_and_ledger(self):
        self.add_reports([9, 9])
        code, lines, _ = self.prepare()
        self.assertEqual(code, 0)
        self.assertEqual(lines, [{"report_id": "R01", "pages": 1, "step": "prepare", "status": "done"},
                                 {"report_id": "R02", "pages": 1, "step": "prepare", "status": "done"}])
        self.assertEqual(json.loads((self.work / "ids.json").read_text(encoding="utf-8")),
                         {"R01": "student1.pdf", "R02": "student2.pdf"})
        self.assertEqual(json.loads((self.work / "rubric.json").read_text(encoding="utf-8")), RUBRIC)
        rubric_md = (self.work / "rubric.md").read_text(encoding="utf-8")
        self.assertIn("## I01 - Method (10)", rubric_md)
        self.assertIn("- Equipment is listed.", rubric_md)
        text = self.ledger()
        self.assertIn("## R01", text)
        self.assertIn("- [x] prepare", text)
        self.assertIn("- [ ] grade I01", text)
        self.assertFalse((self.work / "loop_state.json").exists())

    def test_prepare_twice_adds_no_duplicate_section(self):
        self.add_reports([9])
        self.prepare()
        first = self.ledger()
        self.prepare()
        self.assertEqual(self.ledger(), first)
        self.assertEqual(first.count("## R01"), 1)

    def test_prepare_only_prepares_the_named_reports_again(self):
        self.add_reports([9, 9])
        self.prepare()
        code, lines, _ = self.prepare(["--only", "R02"])
        self.assertEqual(code, 0)
        self.assertEqual(lines, [{"report_id": "R02", "pages": 1, "step": "prepare", "status": "done"}])

    def test_prepare_only_with_an_unknown_id_is_refused(self):
        self.add_reports([9])
        self.prepare()
        code, _, output = self.prepare(["--only", "R09"])
        self.assertEqual(code, 2)
        self.assertIn("R09", output)

    def test_refused_prepare_is_not_marked_done(self):
        self.add_reports([9])
        make_report(self.reports / "student2.pdf", [{"text": "Zxq wvb plm kkr."}])
        code, lines, _ = self.prepare()
        self.assertEqual(code, 0)
        refused = [line for line in lines if line.get("report_id") == "R02"]
        self.assertEqual(refused[0]["status"], "refused")
        self.assertTrue(refused[0]["reason"].startswith("R02: "))
        marks = {(s["report_id"], s["label"]): s["mark"] for s in parse_ledger(self.ledger())}
        self.assertEqual(marks[("R01", "prepare")], "x")
        self.assertEqual(marks[("R02", "prepare")], " ")

    def test_missing_min_anchor_key_is_named_by_prepare(self):
        self.add_reports([9])
        config = json.loads(ugs_tables.DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
        del config["tables.min_anchor_chars"]
        partial = self.tmp / "ugs_config.json"
        partial.write_text(json.dumps(config), encoding="utf-8")
        with patch("ugs_tables.DEFAULT_CONFIG_PATH", partial):
            code, lines, _ = self.prepare()
        self.assertEqual(code, 2)
        self.assertEqual(lines[-1]["status"], "refused")
        self.assertIn("tables.min_anchor_chars", lines[-1]["error"])

    def test_prepare_json_rubric_is_validated_and_not_sent_to_the_model(self):
        self.add_reports([9])
        model = FakeModel(fail_with=AssertionError("no model call for a JSON rubric"))
        code, _, _ = self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(self.rubric_file),
                               "--type", "lab_report"], model=model)
        self.assertEqual(code, 0)
        self.assertEqual(model.calls, [])
        bad = dict(RUBRIC, total_points=99)
        self.rubric_file.write_text(json.dumps(bad), encoding="utf-8")
        shutil.rmtree(self.work)
        code, lines, _ = self.prepare()
        self.assertEqual(code, 2)
        self.assertIn("invalid rubric", lines[0]["error"])
        self.assertFalse(self.work.exists(), "a refusal leaves nothing behind")

    def test_a_text_rubric_goes_through_the_grader_model(self):
        self.add_reports([9])
        text_rubric = self.tmp / "rubric.md"
        text_rubric.write_text(TEXT_SOURCE, encoding="utf-8")
        model = FakeModel(rubric_answer=TEXT_ANSWER)
        code, lines, _ = self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(text_rubric),
                                   "--type", "lab_report"], model=model)
        self.assertEqual(code, 0)
        self.assertEqual([k for k, _ in model.calls], ["grader"])
        self.assertEqual(json.loads((self.work / "rubric.json").read_text(encoding="utf-8")), TEXT_ANSWER)
        self.assertIn({"warning": "rubric_model_split"}, lines)

    def test_a_numbered_markdown_rubric_is_split_by_code_without_a_model_call(self):
        self.add_reports([4])
        source = self.tmp / "grille.md"
        source.write_text(SPLIT_SOURCE, encoding="utf-8")
        model = FakeModel(fail_with=AssertionError("no model call for a numbered Markdown rubric"))
        code, lines, _ = self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(source),
                                   "--type", "lab_report"], model=model)
        self.assertEqual(code, 0)
        self.assertEqual(model.calls, [])
        self.assertNotIn({"warning": "rubric_model_split"}, lines)
        rubric = json.loads((self.work / "rubric.json").read_text(encoding="utf-8"))
        self.assertEqual([i["max_points"] for i in rubric["items"]], [10, 5])
        self.assertEqual(rubric["total_points"], 15)
        shown = (self.work / "rubric.md").read_text(encoding="utf-8")
        for line in SPLIT_SOURCE.splitlines():
            if line.strip() and line.strip() != "---":
                self.assertIn(line, shown)
        # the ledger names items I01 and I02: rubric.md must say which section each id is
        self.assertIn("[I01]\n## 1.", shown)
        self.assertIn("[I02]\n## 2.", shown)

    def test_the_dry_run_counts_only_pdf_files_not_a_folder_named_like_one(self):
        self.add_reports([9])
        (self.reports / "old.pdf").mkdir()
        code, lines, _ = self.prepare(["--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(lines[0]["reports"], 1)

    def test_a_stated_total_that_differs_from_the_sum_is_refused_and_nothing_is_written(self):
        self.add_reports([4])
        source = self.tmp / "grille.md"
        source.write_text(SPLIT_SOURCE.replace("**Total : 15 points**", "**Total : 99 points**"), encoding="utf-8")
        code, lines, _ = self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(source),
                                   "--type", "lab_report"])
        self.assertEqual(code, 2)
        self.assertIn("99", lines[0]["error"])
        self.assertIn("15", lines[0]["error"])
        self.assertFalse(self.work.exists())

    def test_the_preamble_the_model_returns_is_copied_into_every_item(self):
        self.add_reports([4])
        source = self.tmp / "grille.txt"
        source.write_text("Acronym ABC means a fictitious guide of practice.\n" + TEXT_SOURCE, encoding="utf-8")
        answer = dict(TEXT_ANSWER, preamble="Acronym ABC means a fictitious guide of practice.")
        answer["items"] = [dict(answer["items"][0], text=TEXT_SOURCE)]
        code, _, _ = self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(source),
                               "--type", "lab_report"], model=FakeModel(rubric_answer=answer))
        self.assertEqual(code, 0)
        rubric = json.loads((self.work / "rubric.json").read_text(encoding="utf-8"))
        self.assertEqual(rubric["items"][0]["preamble"], "Acronym ABC means a fictitious guide of practice.")

    def test_a_pdf_rubric_goes_to_the_model_and_is_reported_unverified_not_refused(self):
        self.add_reports([4])
        source = self.tmp / "grille.pdf"
        make_report(source, [{"text": "Method: 10 points. Page 1 of the fictitious rubric."}])
        shortened = {"assessment_type": "lab_report", "total_points": 10,
                     "items": [{"id": "I01", "title": "Method", "max_points": 10, "text": "Method: 10 points."}]}
        code, lines, _ = self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(source),
                                   "--type", "lab_report"], model=FakeModel(rubric_answer=shortened))
        self.assertEqual(code, 0)
        self.assertIn({"warning": "rubric_pdf_text_unverified"}, lines)

    def test_a_numbered_heading_without_points_is_refused_by_prepare(self):
        self.add_reports([4])
        source = self.tmp / "grille.md"
        source.write_text(SPLIT_SOURCE + "\n---\n\n## 3. Annexes\n\ntexte\n", encoding="utf-8")
        code, lines, _ = self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(source),
                                   "--type", "lab_report"])
        self.assertEqual(code, 2)
        self.assertIn("## 3. Annexes", lines[0]["error"])
        self.assertFalse(self.work.exists())

    def test_a_model_that_drops_a_line_of_an_unnumbered_rubric_is_refused(self):
        self.add_reports([4])
        source = self.tmp / "grille.txt"
        source.write_text(TEXT_SOURCE, encoding="utf-8")
        shortened = {"assessment_type": "lab_report", "total_points": 10,
                     "items": [{"id": "I01", "title": "Method", "max_points": 10, "text": "Method: 10 points."}]}
        code, lines, _ = self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(source),
                                   "--type", "lab_report"], model=FakeModel(rubric_answer=shortened))
        self.assertEqual(code, 2)
        self.assertIn("The method is clear and complete", lines[-1]["error"])
        self.assertFalse(self.work.exists())

    def test_the_grader_receives_the_exact_section_and_the_acronym_block(self):
        self.add_reports([4])
        source = self.tmp / "grille.md"
        source.write_text(SPLIT_SOURCE, encoding="utf-8")
        self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(source), "--type", "lab_report"])
        self.run_loop()
        prompts = [prompt for kind, prompt in self.model.calls if kind == "grader" and "Conclusion (/5)" in prompt]
        self.assertTrue(prompts)
        self.assertIn("Recall the objectives and the constraints of the client.", prompts[0])
        self.assertIn("| ABC | Fictitious guide |", prompts[0])
        self.assertNotIn("{'id'", prompts[0])

    def test_a_json_rubric_without_text_keeps_the_old_rendering(self):
        self.add_reports([4])
        self.prepare()
        shown = (self.work / "rubric.md").read_text(encoding="utf-8")
        self.assertIn("## I01 - Method (10)", shown)

    def test_unsupported_rubric_extension_is_a_refusal(self):
        self.add_reports([9])
        odd = self.tmp / "rubric.xlsx"
        odd.write_bytes(b"x")
        code, lines, _ = self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(odd),
                                   "--type", "lab_report"])
        self.assertEqual(code, 2)
        self.assertIn("convert", lines[0]["error"])
        self.assertFalse(self.work.exists())

    def test_a_type_that_differs_from_the_rubric_is_refused(self):
        self.add_reports([9])
        code, lines, _ = self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(self.rubric_file),
                                   "--type", "project_report"])
        self.assertEqual(code, 2)
        self.assertIn("differs", lines[0]["error"])

    def test_missing_configuration_key_is_named_and_exit_2(self):
        self.add_reports([9])
        config = dict(ugs_driver.ugs_config.load(ugs_driver.ugs_config.default_path()))
        del config["roles.vision"]
        with patch("ugs_driver.ugs_config.load", return_value=config):
            code, lines, _ = self.prepare()
        self.assertEqual(code, 2)
        self.assertIn("roles.vision", lines[0]["error"])

    def test_work_path_outside_the_reports_folder_is_refused(self):
        self.add_reports([9])
        elsewhere = self.tmp / "other" / "_correction"
        code, lines, _ = self.prepare(["--work", str(elsewhere)])
        self.assertEqual(code, 2)
        self.assertIn("directly inside", lines[0]["error"])
        beside = self.tmp / "_correction"
        code, _, _ = self.prepare(["--work", str(beside)])
        self.assertEqual(code, 2)
        self.assertFalse(elsewhere.exists() or beside.exists())

    def test_the_default_work_folder_is_inside_the_reports_folder(self):
        self.add_reports([9])
        code, _, _ = self.prepare()
        self.assertEqual(code, 0)
        self.assertTrue((self.reports / "_correction" / "rubric.json").is_file())
        self.assertFalse((self.tmp / "_correction").exists())

    # --- run ---

    def test_run_grades_every_report_and_prints_json_lines_only(self):
        self.graded_batch([9, 9])
        code, lines, raw = self.run_loop(extra=["--only", "R01"])
        # the first run already happened in graded_batch, so this one only confirms the shape
        self.assertEqual(code, 0)
        for line in raw.splitlines():
            self.assertIsInstance(json.loads(line), dict)
        self.assertEqual(lines[0]["report_id"], "R01")
        text = self.ledger()
        for label in ("grade I01", "language", "audit", "assemble"):
            self.assertIn(f"- [x] {label}", text)
        self.assertTrue((self.work / "loop-1" / "R01" / "annotated.pdf").exists())
        self.assertTrue((self.work / "loop_state.json").exists())

    def test_the_report_line_carries_the_page_counts_and_the_uncovered_ranges(self):
        # Plan 43 task 4: counts and ranges only, no text of the report.
        self.add_reports([9])
        self.prepare()
        code, lines, _ = self.run_loop()
        self.assertEqual(code, 0)
        line = next(l for l in lines if l.get("report_id") == "R01" and "done" in l)
        for key in ("content_pages", "covered_pages", "uncovered_pages"):
            self.assertIsInstance(line[key], int)
        self.assertEqual(line["content_pages"], line["covered_pages"] + line["uncovered_pages"])
        self.assertIn("uncovered_ranges", line)

    def test_the_role_of_each_step_is_chosen_by_the_driver(self):
        self.add_reports([9])
        self.prepare()
        self.run_loop()
        # grade, language, audit, then the review: the chunk and the general text (grader), the notes on it (auditor), the rework (grader)
        self.assertEqual([k for k, _ in self.model.calls], ["grader", "grader", "auditor", "grader", "grader", "auditor", "grader"])

    def test_run_twice_makes_no_second_model_call(self):
        self.add_reports([9])
        self.prepare()
        self.run_loop()
        before = len(self.model.calls)
        code, lines, _ = self.run_loop()
        self.assertEqual(code, 0)
        self.assertEqual(len(self.model.calls), before)
        self.assertEqual(lines[0]["done"], 0)

    def test_unreachable_daemon_stops_with_exit_1_and_resume_continues(self):
        self.add_reports([9, 9])
        self.prepare()
        down = FakeModel(fail_with=NotRun("unreachable", "down"))
        code, lines, _ = self.run_loop(model=down)
        self.assertEqual(code, 1)
        self.assertEqual(lines, [{"report_id": "R01", "step": "grade I01", "status": "not_run", "kind": "unreachable"}])
        self.assertIn("- [ ] grade I01", self.ledger())
        code, lines, _ = self.run_loop(extra=["--resume"])
        self.assertEqual(code, 0)
        self.assertEqual([l["report_id"] for l in lines], ["R01", "R02"])
        self.assertIn("- [x] assemble", self.ledger())

    def test_stop_line_names_the_failing_step_not_the_first_open_line(self):
        self.add_reports([9])
        self.prepare()
        # A figure line is the first open line of the whole ledger; the language step is the one that fails.
        ledger = self.ledger().replace("- [ ] language", "- [ ] figure F44\n- [ ] language", 1)
        (self.work / "ledger.md").write_text(ledger, encoding="utf-8")
        code, lines, _ = self.run_loop(model=LanguageDownModel())
        self.assertEqual(code, 1)
        self.assertEqual(lines, [{"report_id": "R01", "step": "language", "status": "not_run",
                                  "kind": "unreachable"}])

    def test_marker_sentence_never_reaches_stdout_ledger_or_batch_files(self):
        self.add_reports([9, 9])
        self.prepare()
        echo = FakeModel(echo=True)
        _, lines_run, raw_run = self.run_loop(model=echo)
        _, lines_batch, raw_batch = self.drv(["batch", "--work", str(self.work), "--loop", "1"])
        self.assertTrue(any(MARKER in prompt for _, prompt in echo.calls), "the marker did reach the model")
        for text in (raw_run, raw_batch, self.ledger(),
                     (self.work / "loop-1" / "batch.json").read_text(encoding="utf-8"),
                     (self.work / "loop-1" / "grades.csv").read_text(encoding="utf-8"),
                     (self.work / "loop-1" / "batch_report.md").read_text(encoding="utf-8")):
            self.assertNotIn(MARKER, text)

    def test_a_loop_number_other_than_the_current_one_is_refused(self):
        self.graded_batch([9])
        code, lines, _ = self.run_loop(loop=3)
        self.assertEqual(code, 2)
        self.assertIn("not the current loop", lines[0]["error"])
        code, _, _ = self.drv(["batch", "--work", str(self.work), "--loop", "2"])
        self.assertEqual(code, 2)

    def test_run_refuses_an_unknown_report_and_a_folder_that_is_not_prepared(self):
        self.graded_batch([9])
        code, _, _ = self.run_loop(extra=["--only", "R99"])
        self.assertEqual(code, 2)
        code, _, _ = self.drv(["status", "--work", str(self.tmp / "nothing")])
        self.assertEqual(code, 2)

    # --- batch ---

    def test_batch_in_band_exits_0_and_writes_batch_json(self):
        # Plan 25 (review round 1): the fake names its elements; the points are computed from them, so these eight reports give 88 and 100
        # percent: a mean of 91 and a sample standard deviation of 3.2, both in the calibration band.
        self.graded_batch([9, 8.5, 9.5, 8.8, 9, 8.8, 9.5, 8.5])
        code, lines, _ = self.drv(["batch", "--work", str(self.work), "--loop", "1"])
        self.assertEqual(code, 0)
        self.assertEqual(lines[0]["verdict"], "in_band")
        stored = json.loads((self.work / "loop-1" / "batch.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["verdict"], "in_band")
        self.assertIn("- [x] assemble", self.ledger())

    def test_batch_out_of_band_exits_3_reopens_the_ledger_and_loop_two_prompt_has_the_note(self):
        self.graded_batch([3, 3, 10, 10])
        code, lines, _ = self.drv(["batch", "--work", str(self.work), "--loop", "1"])
        self.assertEqual(code, 3)
        self.assertNotEqual(lines[0]["verdict"], "in_band")
        text = self.ledger()
        self.assertIn("- [x] prepare", text)
        self.assertIn("- [ ] grade I01", text)
        self.assertNotIn("- [x] grade", text)
        self.assertIn("loop 2 opened", text)
        self.assertEqual(json.loads((self.work / "loop_state.json").read_text(encoding="utf-8")), {"loop": 2})
        second = FakeModel()
        code, _, _ = self.run_loop(loop=2, model=second)
        self.assertEqual(code, 0)
        grader_prompts = [p for k, p in second.calls if k == "grader"]
        self.assertTrue(all("This is loop 2 of the batch" in p for p in grader_prompts[:1]))
        self.assertTrue((self.work / "loop-2" / "R01" / "grade.json").exists())
        self.assertTrue((self.work / "loop-1" / "R01" / "grade.json").exists())

    def test_third_loop_is_refused_without_the_flag_and_allowed_with_it(self):
        self.graded_batch([3, 3, 10, 10])
        self.drv(["batch", "--work", str(self.work), "--loop", "1"])
        self.run_loop(loop=2)
        code, lines, _ = self.drv(["batch", "--work", str(self.work), "--loop", "2"])
        self.assertEqual(code, 2)
        self.assertEqual(lines[-1], {"status": "refused", "reason": "loop_limit"})
        self.assertEqual(json.loads((self.work / "loop_state.json").read_text(encoding="utf-8")), {"loop": 2})
        code, _, _ = self.drv(["batch", "--work", str(self.work), "--loop", "2", "--allow-third"])
        self.assertEqual(code, 3)
        self.assertEqual(json.loads((self.work / "loop_state.json").read_text(encoding="utf-8")), {"loop": 3})

    # --- status and dry run ---

    def test_status_line(self):
        self.add_reports([9])
        self.prepare()
        code, lines, _ = self.drv(["status", "--work", str(self.work)])
        self.assertEqual(code, 0)
        self.assertEqual(lines, [{"done": 1, "open": 6, "blocked": 0, "first_open_report": "R01",
                                  "first_open_step": "grade I01"}])

    def test_dry_run_writes_nothing_for_every_subcommand(self):
        self.add_reports([9])
        before = snapshot(self.tmp)
        code, lines, _ = self.prepare(["--dry-run"])
        self.assertEqual((code, lines[0]["dry_run"]), (0, True))
        self.assertEqual(snapshot(self.tmp), before)
        self.prepare()
        prepared = snapshot(self.tmp)
        for argv in (["run", "--work", str(self.work), "--reports", str(self.reports), "--dry-run"],
                     ["batch", "--work", str(self.work), "--loop", "1", "--dry-run"],
                     ["status", "--work", str(self.work), "--dry-run"]):
            code, _, _ = self.drv(argv)
            self.assertEqual(code, 0)
            self.assertEqual(snapshot(self.tmp), prepared)
        self.assertEqual(self.model.calls, [])


    # --- run_done.json: the completion marker (plan 18, N6) ---

    def marker_path(self):
        return self.work / ugs_driver.RUN_DONE_NAME

    def marker(self):
        return json.loads(self.marker_path().read_text(encoding="utf-8"))

    def test_a_finished_run_writes_the_marker(self):
        self.add_reports([9])
        self.prepare()
        code, _, _ = self.run_loop()
        self.assertEqual(code, 0)
        record = self.marker()
        self.assertEqual(record["exit_code"], 0)
        self.assertEqual(record["loop"], 1)
        self.assertEqual(record["reports"], ["R01"])
        self.assertEqual(record["open_steps"], 0)
        self.assertIsNone(record["stopped_at"])

    def test_an_unreachable_model_writes_the_marker_with_stopped_at(self):
        self.add_reports([9])
        self.prepare()
        down = FakeModel(fail_with=NotRun("unreachable", "down"))
        code, _, _ = self.run_loop(model=down)
        self.assertEqual(code, 1)
        record = self.marker()
        self.assertEqual(record["exit_code"], 1)
        self.assertEqual(record["stopped_at"], {"report": "R01", "step": "grade I01", "kind": "unreachable"})
        self.assertGreaterEqual(record["open_steps"], 1)

    def test_a_refused_run_writes_no_marker(self):
        self.add_reports([9])
        self.prepare()
        code, _, _ = self.run_loop(loop=2)
        self.assertEqual(code, 2)
        self.assertFalse(self.marker_path().exists())

    def test_a_new_run_removes_an_old_marker_first(self):
        self.add_reports([9])
        self.prepare()
        self.marker_path().write_text(json.dumps({"exit_code": 0, "planted": True}), encoding="utf-8")
        code, _, _ = self.run_loop(model=FakeModel(fail_with=NotRun("unreachable", "down")))
        self.assertEqual(code, 1)
        record = self.marker()
        self.assertEqual(record["exit_code"], 1)
        self.assertNotIn("planted", record)

    def test_a_refusal_before_any_work_folder_work_removes_a_planted_marker(self):
        self.add_reports([9])
        self.prepare()
        self.marker_path().write_text(json.dumps({"exit_code": 0, "planted": True}), encoding="utf-8")
        code, _, _ = self.run_loop(extra=["--steps", "unknown_step"])
        self.assertEqual(code, 2)
        self.assertFalse(self.marker_path().exists())

    def test_a_refused_loop_removes_a_planted_marker(self):
        self.add_reports([9])
        self.prepare()
        self.marker_path().write_text(json.dumps({"exit_code": 0, "planted": True}), encoding="utf-8")
        code, _, _ = self.run_loop(loop=2)
        self.assertEqual(code, 2)
        self.assertFalse(self.marker_path().exists())

    def test_a_driver_refusal_inside_the_loop_writes_exit_2_in_the_marker(self):
        self.add_reports([9])
        self.prepare()
        with patch("ugs_driver.run_report", side_effect=ugs_driver.DriverError("planted refusal")):
            code, _, _ = self.run_loop()
        self.assertEqual(code, 2)
        self.assertEqual(self.marker()["exit_code"], 2)

    def test_an_ordinary_error_inside_the_loop_writes_exit_1_and_propagates_to_main(self):
        self.add_reports([9])
        self.prepare()
        with patch("ugs_driver.run_report", side_effect=RuntimeError("planted")):
            code, lines, _ = self.run_loop()
        self.assertEqual(code, 1)
        self.assertEqual(self.marker()["exit_code"], 1)
        self.assertEqual(lines[-1], {"status": "failed", "error": "RuntimeError"})

    def test_a_marker_write_failure_never_masks_the_original_error(self):
        self.add_reports([9])
        self.prepare()
        with patch("ugs_driver.run_report", side_effect=RuntimeError("planted")):
            with patch("ugs_driver.write_run_done", side_effect=OSError("planted write failure")):
                code, lines, _ = self.run_loop()
        self.assertEqual(code, 1)
        self.assertEqual(lines[-1], {"status": "failed", "error": "RuntimeError"})

    def test_a_failed_replace_removes_the_temporary_marker(self):
        work = self.tmp / "w"
        work.mkdir()
        with patch("file_replace.os.replace", side_effect=OSError("planted replace failure")):
            with self.assertRaises(OSError):
                ugs_driver.write_run_done(work, {key: 0 for key in ugs_driver.RUN_DONE_KEYS})
        self.assertEqual(sorted(p.name for p in work.iterdir()), [])

    def test_an_unremovable_marker_is_a_named_refusal_with_exit_2_and_no_traceback(self):
        # Review 5: a marker path that cannot be removed is refused with a reason, never a traceback.
        self.add_reports([9])
        self.prepare()
        self.marker_path().mkdir()
        code, lines, _ = self.run_loop()
        self.assertEqual(code, 2)
        self.assertEqual(lines[-1]["status"], "refused")
        self.assertIn("completion marker", lines[-1]["error"])

    def test_an_argparse_refusal_writes_no_marker(self):
        # Review 5: the argument parser refuses before the work folder is known, so nothing is written.
        self.add_reports([9])
        self.prepare()
        with self.assertRaises(SystemExit) as ctx:
            with contextlib.redirect_stderr(io.StringIO()):
                ugs_driver.main(["run", "--work", str(self.work), "--reports", str(self.reports), "--no-such-option"],
                                call=self.model, fetch=None, window=100000,
                                count=lambda text: len(text.split()))
        self.assertEqual(ctx.exception.code, 2)
        self.assertFalse(self.marker_path().exists())

    def test_a_dry_run_writes_no_marker(self):
        self.add_reports([9])
        self.prepare()
        code, _, _ = self.drv(["run", "--work", str(self.work), "--reports", str(self.reports), "--loop", "1",
                               "--dry-run"])
        self.assertEqual(code, 0)
        self.assertFalse(self.marker_path().exists())

    def test_the_marker_holds_no_report_text(self):
        self.add_reports([9])
        self.prepare()
        self.run_loop()
        self.assertNotIn(MARKER, self.marker_path().read_text(encoding="utf-8"))

    def test_the_marker_is_written_without_a_temporary_file_left_behind(self):
        self.add_reports([9])
        self.prepare()
        self.run_loop()
        self.assertEqual(sorted(p.name for p in self.work.glob("*.tmp")), [])


class TestReopenCommand(unittest.TestCase):
    """`reopen` tries the current loop again for the named reports: their loop folders are moved aside, never deleted, and their
    ledger lines (but prepare) return to open. Fictitious data only (R34)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.work = self.tmp / "_corr"
        self.work.mkdir()
        (self.work / "ids.json").write_text(json.dumps({"R01": "a.pdf", "R02": "b.pdf"}), encoding="utf-8")
        (self.work / "loop_state.json").write_text('{"loop": 2}', encoding="utf-8")
        (self.work / "rubric.json").write_text("{}", encoding="utf-8")
        text = ugs_ledger.new_ledger("L")
        for report_id in ("R01", "R02"):
            text = ugs_ledger.add_report(text, report_id, ["I01"])
            for label in ("prepare", "grade I01", "language"):
                text = ugs_ledger.set_mark(text, report_id, label, "x")
        (self.work / "ledger.md").write_text(text, encoding="utf-8")
        for report_id in ("R01", "R02"):
            (self.work / "loop-2" / report_id).mkdir(parents=True)
            (self.work / "loop-2" / report_id / "grade.json").write_text("{}", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def reopen(self, *extra):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = ugs_driver.main(["reopen", "--work", str(self.work), *extra])
        return code, [json.loads(line) for line in buffer.getvalue().splitlines() if line.strip().startswith("{")]

    def marks(self):
        return {(s["report_id"], s["label"]): s["mark"] for s in parse_ledger((self.work / "ledger.md").read_text(encoding="utf-8"))}

    def test_the_named_report_is_moved_aside_and_reopened_and_the_other_is_untouched(self):
        code, lines = self.reopen("--only", "R01")
        self.assertEqual(code, 0)
        self.assertEqual((lines[0]["report_id"], lines[0]["moved"], lines[0]["reopened"]), ("R01", True, 2))
        self.assertFalse((self.work / "loop-2" / "R01").exists())
        self.assertTrue((self.work / "loop-2.reopened" / "R01" / "grade.json").is_file())
        self.assertTrue((self.work / "loop-2" / "R02" / "grade.json").is_file())
        marks = self.marks()
        self.assertEqual((marks[("R01", "prepare")], marks[("R01", "grade I01")], marks[("R02", "grade I01")]), ("x", " ", "x"))

    def test_a_dry_run_changes_nothing(self):
        before = (self.work / "ledger.md").read_text(encoding="utf-8")
        code, lines = self.reopen("--only", "R01", "--dry-run")
        self.assertEqual(code, 0)
        self.assertTrue(lines[0]["dry_run"])
        self.assertEqual((self.work / "ledger.md").read_text(encoding="utf-8"), before)
        self.assertTrue((self.work / "loop-2" / "R01").exists())
        self.assertFalse((self.work / "loop-2.reopened").exists())

    def test_an_unknown_report_is_refused_and_nothing_moves(self):
        code, _ = self.reopen("--only", "R01,R09")
        self.assertEqual(code, 2)
        self.assertTrue((self.work / "loop-2" / "R01").exists())

    def test_an_existing_aside_folder_is_a_refusal_never_overwritten(self):
        (self.work / "loop-2.reopened" / "R01").mkdir(parents=True)
        code, _ = self.reopen("--only", "R01")
        self.assertEqual(code, 2)
        self.assertTrue((self.work / "loop-2" / "R01" / "grade.json").is_file())
        self.assertEqual(self.marks()[("R01", "grade I01")], "x")

    def test_a_report_with_no_loop_folder_is_only_reopened(self):
        shutil.rmtree(self.work / "loop-2" / "R02")
        code, lines = self.reopen("--only", "R02")
        self.assertEqual((code, lines[0]["moved"]), (0, False))
        self.assertEqual(self.marks()[("R02", "grade I01")], " ")


class TestOcrPreflightRefusal(unittest.TestCase):

    def test_preflight_refusal_is_named_when_tesseract_is_missing(self):
        """
        Purpose: Prove that the real text_quality.ocr_preflight refuses, with a message naming TESSDATA_PREFIX, when
            that variable is absent from the environment. The refusal is the real one, not a stub: this test calls the
            module function directly, so setUpModule's patches do not reach it.
        Inputs: None. The environment is copied and restored by mock.patch.dict.
        Outputs: None. Asserts OcrUnavailable is raised and its message contains TESSDATA_PREFIX.
        Raises: AssertionError when the refusal is missing or does not name the variable.
        """
        with patch.dict(os.environ, clear=False):
            os.environ.pop("TESSDATA_PREFIX", None)
            with self.assertRaises(OcrUnavailable) as ctx:
                text_quality.ocr_preflight(["fra", "eng"])
        self.assertIn("TESSDATA_PREFIX", str(ctx.exception))


class TestStepsFilter(unittest.TestCase):
    """N1: `run --steps` runs only the named steps; an unknown name is refused naming it."""

    def test_empty_steps_list_is_refused(self):
        """F5: `--steps ""` names no step and is refused, never read as every step."""
        with self.assertRaises(ugs_driver.DriverError):
            ugs_driver.parse_steps("")
        with self.assertRaises(ugs_driver.DriverError):
            ugs_driver.parse_steps(" , ")

    def test_unknown_steps_are_refused_before_any_write(self):
        """F5: the steps are parsed at the top of run, before the dry-run return and before loop_state.json."""
        import argparse
        args = argparse.Namespace(work="Z:/no-such-work-folder", reports="Z:/no-such-reports", loop=1,
                                  only=None, steps="bogus", dry_run=True)
        with self.assertRaises(ugs_driver.DriverError) as ctx:
            ugs_driver.cmd_run(args, None, None, None, None)
        self.assertIn("bogus", str(ctx.exception))

    def test_steps_filter_runs_only_named_steps(self):
        self.assertEqual(ugs_driver.parse_steps("language,figures"), ["language", "figures"])
        self.assertEqual(ugs_driver.parse_steps(" language "), ["language"])
        self.assertIsNone(ugs_driver.parse_steps(None))

    def test_unknown_step_is_refused(self):
        with self.assertRaises(ugs_driver.DriverError) as ctx:
            ugs_driver.parse_steps("grade,bogus")
        self.assertIn("bogus", str(ctx.exception))

class TestLoopStateRefusal(unittest.TestCase):
    """Review round 2 F (Issue 126): the driver refuses a corrupt loop state, it never reads it as loop 1."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="ugs-driver-loop-"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.work, ignore_errors=True)

    def test_corrupt_loop_state_is_refused(self):
        (self.work / "loop_state.json").write_text("{broken", encoding="utf-8")
        with self.assertRaises(ugs_driver.DriverError):
            ugs_driver._current_loop(self.work)

    def test_loop_state_that_is_not_an_object_is_refused(self):
        (self.work / "loop_state.json").write_text("[3]", encoding="utf-8")
        with self.assertRaises(ugs_driver.DriverError):
            ugs_driver._current_loop(self.work)


FIXTURE_EXPECTED = json.loads((ugs_driver.ASSETS / "vision_probe_fixture.json").read_text(encoding="utf-8"))


def _probe_call(words, kind="chart", fail=False):
    """A fictitious vision answer: the words and kind of the shipped fixture, and a token count with and without
    the image (the probe measures the image cost as the difference). No model is called (R21)."""
    def call(prompt, schema, images=None):
        if fail:
            raise NotRun("unreachable", "the daemon went away")
        if images:
            return ({"figure_kind": kind, "visible_text": words}, {"prompt_tokens": 150})
        return ({"figure_kind": kind, "visible_text": []}, {"prompt_tokens": 50})
    return call


class TestVisionProbeByRun(unittest.TestCase):
    """Plan 22 task 3: the run probes the vision role itself when no verdict exists, and never twice (R01 case 4
    context). A fictitious chart and its words only."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def test_run_probes_vision_when_no_verdict_exists(self):
        status, reason = ugs_driver.run_vision_probe(self.work, call_usage=_probe_call(FIXTURE_EXPECTED["words"]))
        self.assertEqual((status, reason), ("ran", ""))
        verdict = json.loads((self.work / "vision_probe.json").read_text(encoding="utf-8"))
        self.assertIs(verdict["ok"], True)

    def test_run_does_not_probe_twice(self):
        (self.work / "vision_probe.json").write_text(json.dumps({"ok": True, "image_tokens": 100}), encoding="utf-8")

        def must_not_be_called(prompt, schema, images=None):
            raise AssertionError("the model was called although a verdict exists")
        status, _reason = ugs_driver.run_vision_probe(self.work, call_usage=must_not_be_called)
        self.assertEqual(status, "present")

    def test_a_not_ok_verdict_is_probed_again(self):
        # Review round 1, decision 5: a verdict that is not ok is no reason to skip the probe.
        (self.work / "vision_probe.json").write_text(json.dumps({"ok": False}), encoding="utf-8")
        status, _reason = ugs_driver.run_vision_probe(self.work, call_usage=_probe_call(FIXTURE_EXPECTED["words"]))
        self.assertEqual(status, "ran")
        self.assertIs(json.loads((self.work / "vision_probe.json").read_text(encoding="utf-8"))["ok"], True)

    def test_an_exception_of_the_probe_is_reported_by_its_type(self):
        with patch.object(ugs_driver.vision_probe, "main", side_effect=ValueError("secret detail")):
            status, reason = ugs_driver.run_vision_probe(self.work, call_usage=None)
        self.assertEqual((status, reason), ("failed", "ValueError"))
        self.assertNotIn("secret", reason)

    def test_a_failed_probe_is_recorded_as_not_validated_and_the_run_goes_on(self):
        # The probe writes ok false when the model does not answer; the figures step then runs with vision not
        # validated, so the status is "ran" and the verdict says ok false.
        status, reason = ugs_driver.run_vision_probe(self.work, call_usage=_probe_call([], fail=True))
        self.assertEqual(status, "failed")
        self.assertTrue(reason)
        verdict = json.loads((self.work / "vision_probe.json").read_text(encoding="utf-8"))
        self.assertIs(verdict["ok"], False)


class FlakyModel(FakeModel):
    """Refuses the first `failures` calls as unreachable, then answers like FakeModel (fictitious, R21)."""

    def __init__(self, failures):
        super().__init__()
        self.failures = failures

    def __call__(self, kind, prompt, schema, images=None):
        if self.failures > 0:
            self.failures -= 1
            self.calls.append((kind, prompt))
            raise NotRun("unreachable", "down for a moment")
        return super().__call__(kind, prompt, schema, images)


class PageRolesCallTests(unittest.TestCase):
    """Owner, 2026-12-18: the preparation asks the vision model where the content begins, only on a real run whose vision role
    was probed; the line of a report says it in numbers."""

    drv = TestUgsDriver.drv
    add_reports = TestUgsDriver.add_reports

    def setUp(self):
        TestUgsDriver.setUp(self)
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def test_an_injected_call_never_builds_the_check(self):
        self.assertIsNone(ugs_driver._page_roles_call(ugs_driver._load_config(), self.work, self.model))

    def test_a_real_run_whose_probe_failed_gets_no_check_and_says_so(self):
        buffer = io.StringIO()
        with patch.object(ugs_driver, "run_vision_probe", return_value=("failed", "not_ok")), contextlib.redirect_stdout(buffer):
            check = ugs_driver._page_roles_call(ugs_driver._load_config(), self.work, None)
        self.assertIsNone(check)
        self.assertEqual(json.loads(buffer.getvalue().splitlines()[0]),
                         {"step": "vision_probe", "status": "failed", "reason": "not_ok"})

    def test_a_real_run_whose_probe_passed_gets_a_check_that_asks_the_vision_role(self):
        asked = []

        def model_call(kind, prompt, schema, images=None):
            asked.append(kind)
            return {"roles": ["content"], "contents_block_present": False, "contents_first_line": "", "contents_last_line": ""}

        pdf = self.tmp / "one.pdf"
        make_report(pdf, [{"text": "Introduction text of the fictitious report."}])
        with patch.object(ugs_driver, "run_vision_probe", return_value=("ran", "")), \
                patch.object(ugs_driver, "_inputs", return_value=(model_call, 1000, len)):
            check = ugs_driver._page_roles_call(ugs_driver._load_config(), self.work, None)
            doc = check(pdf, ["Introduction text of the fictitious report."], self.tmp / "images")
        self.assertEqual(asked, ["vision"])
        self.assertEqual(doc["first_content"], 1)

    def test_the_prepare_line_of_a_report_carries_where_the_content_begins_when_the_check_ran(self):
        self.add_reports([9])
        done = {"pages": {"1": {"status": "done", "roles": ["content"]}}, "first_content": 1, "complete": True}
        with patch.object(ugs_driver, "_page_roles_call", return_value=lambda pdf, texts, image_dir: done):
            code, lines, _ = TestUgsDriver.prepare(self)
        self.assertEqual(code, 0)
        self.assertEqual(lines[0]["page_roles"], {"status": "done", "first_content": 1, "pages_checked": 1, "changed": []})

    def test_the_prepare_line_has_no_page_roles_key_when_the_check_did_not_run(self):
        self.add_reports([9])
        code, lines, _ = TestUgsDriver.prepare(self)
        self.assertNotIn("page_roles", lines[0])

    def test_a_missing_setting_of_the_check_is_a_refusal_naming_it_not_a_traceback(self):
        # code review 2026-12-18: page_roles_check.read_settings raises ValueError (R3), which only DriverError was caught for
        bad = ValueError("page_roles_check.dpi is missing from ugs_config.json")
        with patch.object(ugs_driver, "run_vision_probe", return_value=("ran", "")), \
                patch.object(ugs_driver, "_inputs", return_value=(lambda *a, **k: {}, 1000, len)), \
                patch.object(ugs_driver.page_roles_check, "read_settings", side_effect=bad):
            with self.assertRaises(ugs_driver.DriverError) as caught:
                ugs_driver._page_roles_call(ugs_driver._load_config(), self.work, None)
        self.assertIn("page_roles_check.dpi", str(caught.exception))

    def test_a_value_error_that_is_not_a_setting_is_not_relabelled_as_one(self):
        # round 2 of the same review: a corrupt probe verdict file must not send the owner looking for a missing key
        with patch.object(ugs_driver, "run_vision_probe", side_effect=ValueError("Expecting value: line 1 column 1")):
            with self.assertRaises(ValueError) as caught:
                ugs_driver._page_roles_call(ugs_driver._load_config(), self.work, None)
        self.assertNotIsInstance(caught.exception, ugs_driver.DriverError)


class AuditorCountTests(unittest.TestCase):
    """2026-12-28: the audit prompt is counted with the model that receives it, and only when an audit runs."""

    def test_the_counter_is_built_once_at_its_first_use(self):
        with patch("ugs_driver._real_deps", return_value={"audit_count": lambda text: 7}) as deps:
            count = ugs_driver._auditor_count({})
            deps.assert_not_called()
            self.assertEqual((count("a"), count("b")), (7, 7))
            deps.assert_called_once()

    def test_the_real_counters_name_each_model(self):
        seen = []
        fake = MagicMock()
        fake.tag.side_effect = lambda role: "tag-" + role
        fake.window.side_effect = lambda tag, role: {"tag-g": 100, "tag-a": 90}[tag]
        fake.count.side_effect = lambda text, tag, window: seen.append((tag, window)) or 1
        with patch("ugs_driver.OllamaDeps", return_value=fake), patch("ugs_driver._residency"):
            real = ugs_driver._real_deps({"driver.count_timeout_s": 1, "roles.grader": "g", "roles.auditor": "a"})
            real["count"]("x")
            real["audit_count"]("x")
        self.assertEqual(seen, [("tag-g", 90), ("tag-a", 90)])

    def test_an_unreachable_server_is_still_named_at_the_first_count(self):
        with patch("ugs_driver._real_deps", side_effect=NotRun("unreachable", "down")):
            with self.assertRaises(NotRun):
                ugs_driver._auditor_count({})("a")


class RunProbesBeforeItReadsTheVerdictTests(unittest.TestCase):
    """The first run of a fresh work folder probes the vision role, and the same run then uses the verdict it wrote
    (2026-12-18: the services were read before the probe, so every figures line of loop 1 was blocked vision_not_ok)."""

    # The helpers of TestUgsDriver, shared without rerunning its tests.
    drv = TestUgsDriver.drv
    add_reports = TestUgsDriver.add_reports
    ledger = TestUgsDriver.ledger

    def setUp(self):
        TestUgsDriver.setUp(self)
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def run_with_real_probe(self, probe_ok):
        """Runs loop 1 on the path of a real run (no injected call) with the model and the probe replaced by fakes."""
        work = self.work

        def fake_probe(folder, call_usage=None):
            (folder / "vision_probe.json").write_text(json.dumps({"ok": probe_ok}), encoding="utf-8")
            return ("ran", "") if probe_ok else ("failed", "not_ok")

        buffer = io.StringIO()
        with patch.object(ugs_driver, "_inputs", return_value=(self.model, 100000, lambda text: len(text.split()))), \
                patch.object(ugs_driver, "write_loop_models"), patch.object(ugs_driver, "OllamaDeps"), \
                patch.object(ugs_driver, "run_vision_probe", side_effect=fake_probe), contextlib.redirect_stdout(buffer):
            return ugs_driver.main(["run", "--work", str(work), "--reports", str(self.reports), "--loop", "1"],
                                   call=None, fetch=None, window=None, count=None)

    def test_the_figures_line_is_not_blocked_when_the_probe_of_the_same_run_succeeded(self):
        self.add_reports([9])
        TestUgsDriver.prepare(self)
        self.assertFalse((self.work / "vision_probe.json").exists())
        self.run_with_real_probe(True)
        self.assertNotIn("vision_not_ok", self.ledger())

    def test_the_figures_line_is_blocked_when_the_probe_of_the_same_run_failed(self):
        self.add_reports([9])
        TestUgsDriver.prepare(self)
        self.run_with_real_probe(False)
        self.assertIn("vision_not_ok", self.ledger())


class RunContinueTests(unittest.TestCase):
    """Plan 30, Task 2: run --continue restarts with the arguments of the interrupted run; unreachable is retried."""

    # The helpers of TestUgsDriver, shared without rerunning its tests.
    drv = TestUgsDriver.drv
    add_reports = TestUgsDriver.add_reports
    run_loop = TestUgsDriver.run_loop
    marker = TestUgsDriver.marker
    marker_path = TestUgsDriver.marker_path

    def setUp(self):
        TestUgsDriver.setUp(self)
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def state_path(self):
        return self.work / "run_state.json"

    def test_continue_without_run_state_is_refused_naming_the_file(self):
        self.add_reports([9])
        TestUgsDriver.prepare(self)
        code, _, text = self.drv(["run", "--work", str(self.work), "--continue"])
        self.assertEqual(code, 2)
        self.assertIn("run_state.json", text)

    def test_continue_with_steps_is_refused(self):
        self.add_reports([9])
        TestUgsDriver.prepare(self)
        TestUgsDriver.run_loop(self)
        code, _, _ = self.drv(["run", "--work", str(self.work), "--continue", "--steps", "language"])
        self.assertEqual(code, 2)

    def test_continue_dry_run_prints_the_arguments_and_writes_nothing(self):
        self.add_reports([9])
        TestUgsDriver.prepare(self)
        TestUgsDriver.run_loop(self)
        marker_before = self.marker_path().read_bytes()
        code, lines, _ = self.drv(["run", "--work", str(self.work), "--continue", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertTrue(any(line.get("dry_run") for line in lines))
        self.assertEqual(self.marker_path().read_bytes(), marker_before)

    def test_a_run_started_with_only_and_steps_continues_exactly_those(self):
        self.add_reports([9, 8])
        TestUgsDriver.prepare(self)
        TestUgsDriver.run_loop(self, extra=["--only", "R01", "--steps", "language"])
        self.assertEqual(json.loads(self.state_path().read_text(encoding="utf-8"))["reports"], str(self.reports))
        code, lines, _ = self.drv(["run", "--work", str(self.work), "--continue"])
        self.assertEqual(code, 0)
        self.assertEqual(self.marker()["reports"], ["R01"])
        self.assertEqual({line.get("report_id") for line in lines if "report_id" in line}, {"R01"})

    def test_an_unreachable_model_is_retried_twice_then_the_run_finishes(self):
        self.add_reports([9])
        TestUgsDriver.prepare(self)
        with patch("ugs_driver.time.sleep") as sleep:
            code, _, _ = self.run_loop(model=FlakyModel(2))
        self.assertEqual(code, 0)
        self.assertEqual(self.marker()["unreachable_retries"], 2)
        self.assertEqual(sleep.call_count, 2)

    def test_an_unreachable_model_four_times_stops_after_the_configured_retries(self):
        self.add_reports([9])
        TestUgsDriver.prepare(self)
        with patch("ugs_driver.time.sleep") as sleep:
            code, _, _ = self.run_loop(model=FlakyModel(4))
        self.assertEqual(code, 1)
        self.assertEqual(self.marker()["unreachable_retries"], 3)
        self.assertEqual(sleep.call_count, 3)

    def test_the_continued_run_records_the_stop_it_continues_from(self):
        self.add_reports([9])
        TestUgsDriver.prepare(self)
        code, _, _ = self.run_loop(model=FakeModel(fail_with=NotRun("unreachable", "down")))
        self.assertEqual(code, 1)
        stopped = self.marker()["stopped_at"]
        code, _, _ = self.drv(["run", "--work", str(self.work), "--continue"])
        self.assertEqual(code, 0)
        self.assertEqual(self.marker()["continued_from"], stopped)


class RetryBlockedTests(unittest.TestCase):
    """2026-12-06 (R01 acceptance, owner decision): `run --retry-blocked` reopens what a run left blocked for a reason
    a rerun can lift, and a run without it leaves the block alone."""

    drv = TestUgsDriver.drv
    add_reports = TestUgsDriver.add_reports
    run_loop = TestUgsDriver.run_loop
    ledger = TestUgsDriver.ledger

    def setUp(self):
        TestUgsDriver.setUp(self)
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.add_reports([9])
        TestUgsDriver.prepare(self)
        self.run_loop()
        self.grade_path = self.work / "loop-1" / "R01" / "grade.json"
        document = json.loads(self.grade_path.read_text(encoding="utf-8"))
        self.item_id = document["items"][0]["item_id"]
        document["items"][0] = {"item_id": self.item_id, "status": "not_run", "score": None, "comment": "",
                                "evidence": [], "missing": "", "audit": "not_run", "flag": True,
                                "validation": "evidence_missing", "attempts": 2}
        self.grade_path.write_text(json.dumps(document), encoding="utf-8")
        ledger_path = self.work / "ledger.md"
        ugs_ledger.write(ledger_path, ugs_ledger.set_mark(ugs_ledger.read(ledger_path), "R01",
                                                          "grade " + self.item_id, "!", "evidence_missing"))

    def status_of(self):
        return json.loads(self.grade_path.read_text(encoding="utf-8"))["items"][0]["status"]

    def test_a_plain_run_leaves_the_blocked_item_alone(self):
        code, _, _ = self.run_loop()
        self.assertEqual(code, 0)
        self.assertIn(f"- [!] grade {self.item_id} - evidence_missing", self.ledger())
        self.assertEqual(self.status_of(), "not_run")

    def test_retry_blocked_grades_the_item_again_and_says_what_it_reopened(self):
        code, lines, _ = self.run_loop(extra=["--retry-blocked"])
        self.assertEqual(code, 0)
        self.assertEqual(self.status_of(), "rated")
        self.assertIn(f"- [x] grade {self.item_id}", self.ledger())
        reopened = [line for line in lines if line.get("step") == "retry_blocked"]
        self.assertEqual(len(reopened), 1)
        self.assertEqual(reopened[0]["report_id"], "R01")
        self.assertEqual(reopened[0]["reopened"]["grade"], [self.item_id])
        self.assertNotIn("comment", json.dumps(reopened[0]))

    def test_retry_blocked_with_a_steps_filter_leaves_the_other_steps_blocked(self):
        code, _, _ = self.run_loop(extra=["--retry-blocked", "--steps", "language"])
        self.assertEqual(code, 0)
        self.assertEqual(self.status_of(), "not_run")
        self.assertIn(f"- [!] grade {self.item_id}", self.ledger())

    def test_a_dry_run_names_the_plan_and_writes_nothing(self):
        ledger_before = self.ledger()
        grade_before = self.grade_path.read_bytes()
        code, lines, _ = self.run_loop(extra=["--retry-blocked", "--dry-run"])
        self.assertEqual(code, 0)
        plan = [line for line in lines if line.get("step") == "retry_blocked"]
        self.assertEqual([entry["reopened"]["grade"] for entry in plan], [[self.item_id]])
        self.assertTrue(all(entry.get("dry_run") for entry in plan))
        self.assertEqual(self.ledger(), ledger_before)
        self.assertEqual(self.grade_path.read_bytes(), grade_before)

    def plain(self, extra=()):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = ugs_driver.main(["run", "--work", str(self.work), "--reports", str(self.reports), "--loop", "1",
                                    "--plain", *extra], call=self.model, fetch=None, window=100000,
                                   count=lambda text: len(text.split()))
        return code, buffer.getvalue()

    def test_plain_shows_every_step_and_item_as_text_not_json(self):
        # Owner, 2026-12-06: a run from the terminal must show I01, I02, ... as the full correction does.
        code, out = self.plain(extra=["--retry-blocked"])
        self.assertEqual(code, 0)
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertFalse(any(line.lstrip().startswith("{") for line in lines), out)
        for expected in ("R01  report 1 of 1", "R01  reopened: grade " + self.item_id, "R01  step grade",
                         "R01  grade  " + self.item_id, "R01  step audit", "R01  step assemble", "Run finished"):
            self.assertIn(expected, out)

    def test_without_plain_the_output_stays_json_lines(self):
        code, lines, raw = self.run_loop(extra=["--retry-blocked"])
        self.assertTrue(lines)
        self.assertNotIn("Run finished", raw)

    def test_json_wins_over_plain(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            ugs_driver.main(["run", "--work", str(self.work), "--reports", str(self.reports), "--loop", "1",
                             "--plain", "--json"], call=self.model, fetch=None, window=100000,
                            count=lambda text: len(text.split()))
        self.assertTrue(all(line.startswith("{") for line in buffer.getvalue().splitlines() if line.strip()))

    def test_the_flag_is_in_the_help_of_run(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), self.assertRaises(SystemExit):
            ugs_driver.main(["run", "--help"])
        self.assertIn("--retry-blocked", buffer.getvalue())


class PreflightTests(unittest.TestCase):
    """Owner, 2026-12-06: a page larger than the window is an error named before any model call, never a page skipped."""

    drv = TestUgsDriver.drv
    add_reports = TestUgsDriver.add_reports
    run_loop = TestUgsDriver.run_loop
    ledger = TestUgsDriver.ledger

    def setUp(self):
        TestUgsDriver.setUp(self)
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.add_reports([9, 8.5])
        TestUgsDriver.prepare(self)
        self.pages = self.work / "R01" / "pages"
        self.first_page = sorted(self.pages.glob("*.md"))[0]

    def plain(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = ugs_driver.main(["run", "--work", str(self.work), "--reports", str(self.reports), "--loop", "1",
                                    "--plain"], call=self.model, fetch=None, window=100000,
                                   count=lambda text: len(text.split()))
        return code, buffer.getvalue()

    def make_page_huge(self):
        # 150000 words against a window of 100000: far over, whatever the tokenizer.
        self.first_page.write_text("word " * 150000, encoding="utf-8")

    def test_a_page_larger_than_the_window_refuses_the_run_before_any_model_call(self):
        self.make_page_huge()
        code, lines, raw = self.run_loop()
        self.assertEqual(code, 2)
        refusal = [line for line in lines if line.get("status") == "refused"]
        self.assertEqual(len(refusal), 1, raw)
        for part in ("R01", "page 1", "nothing was graded"):
            self.assertIn(part, refusal[0]["error"].lower() if part == "nothing was graded" else refusal[0]["error"])
        self.assertEqual(self.model.calls, [])
        self.assertNotIn("grade", [line.get("step") for line in lines])

    def test_the_other_reports_are_not_graded_either(self):
        self.make_page_huge()
        self.run_loop()
        self.assertFalse((self.work / "loop-1" / "R02" / "grade.json").exists())

    def test_normal_pages_pass_and_the_plain_run_says_the_largest_page(self):
        code, out = self.plain()
        self.assertEqual(code, 0)
        self.assertIn("Pages checked: 2", out)
        self.assertRegex(out, r"the largest is R0[12] page \d+ \(\d+ tokens, limit \d+\)")

    def test_a_json_run_keeps_one_line_per_report_and_no_preflight_line(self):
        code, lines, _ = self.run_loop()
        self.assertEqual(code, 0)
        self.assertEqual([line for line in lines if line.get("step") == "preflight"], [])
        self.assertEqual(lines[0]["report_id"], "R01")

    def test_the_preflight_command_prints_the_ok_line(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = ugs_driver.main(["preflight", "--work", str(self.work), "--reports", str(self.reports)],
                                   call=self.model, fetch=None, window=100000, count=lambda text: len(text.split()))
        line = json.loads(buffer.getvalue().strip().splitlines()[-1])
        self.assertEqual((code, line["step"], line["status"], line["pages"]), (0, "preflight", "ok", 2))

    def test_a_dry_run_names_the_check_and_writes_nothing(self):
        self.make_page_huge()
        before = (self.work / "ledger.md").read_text(encoding="utf-8")
        code, _, _ = self.run_loop(extra=["--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual((self.work / "ledger.md").read_text(encoding="utf-8"), before)

    def test_the_preflight_command_checks_without_grading(self):
        self.make_page_huge()
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = ugs_driver.main(["preflight", "--work", str(self.work), "--reports", str(self.reports)],
                                   call=self.model, fetch=None, window=100000, count=lambda text: len(text.split()))
        self.assertEqual(code, 2)
        self.assertIn("R01", buffer.getvalue())
        self.assertEqual(self.model.calls, [])


class PrepareWarningTests(unittest.TestCase):
    """Owner, 2026-12-06: the conversion warns of a page whose Markdown does not match its PDF page, then of a page
    that does not fit the window. Warnings never stop the preparation."""

    drv = TestUgsDriver.drv
    add_reports = TestUgsDriver.add_reports
    prepare = TestUgsDriver.prepare

    def setUp(self):
        TestUgsDriver.setUp(self)
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.add_reports([9])

    def inflated(self, words):
        return patch.object(report_prepare, "enrich_page_text", side_effect=lambda text, *a, **k: "word " * words)

    def test_a_page_whose_markdown_is_far_longer_than_its_pdf_is_warned_and_the_preparation_goes_on(self):
        with self.inflated(20000):
            code, lines, _ = self.prepare()
        self.assertEqual(code, 0)
        warnings = [line for line in lines if line.get("step") == "page_check"]
        self.assertEqual(len(warnings), 1)
        self.assertEqual((warnings[0]["status"], warnings[0]["report_id"], warnings[0]["page"], warnings[0]["kind"]),
                         ("warning", "R01", 1, "too_long"))
        self.assertEqual([line["status"] for line in lines if line.get("step") == "prepare"], ["done"])

    def test_a_page_larger_than_the_window_is_warned_at_conversion_time(self):
        with self.inflated(150000):
            code, lines, _ = self.prepare()
        self.assertEqual(code, 0)
        tokens = [line for line in lines if line.get("step") == "token_check"]
        self.assertEqual(len(tokens), 1)
        self.assertEqual((tokens[0]["status"], tokens[0]["report_id"], tokens[0]["page"]), ("warning", "R01", 1))
        self.assertGreater(tokens[0]["tokens"], tokens[0]["limit"])

    def test_ordinary_pages_give_neither_warning(self):
        code, lines, _ = self.prepare()
        self.assertEqual(code, 0)
        self.assertEqual([line for line in lines if line.get("step") in ("page_check", "token_check")], [])

    def test_the_warnings_name_no_report_text(self):
        with self.inflated(150000):
            _, _, raw = self.prepare()
        self.assertNotIn(MARKER, raw)


IN_BAND = [9, 8.5, 9.5, 8.8, 9, 8.8, 9.5, 8.5]  # the in-band batch of test_batch_in_band_exits_0_and_writes_batch_json


class AutoCommandTests(unittest.TestCase):
    """The auto subcommand (owner, 2026-11-28): prepare when needed, run every report, batch, summary, one line."""

    drv = TestUgsDriver.drv
    add_reports = TestUgsDriver.add_reports

    def setUp(self):
        TestUgsDriver.setUp(self)
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        gpu = patch("ugs_driver.gpu_busy", return_value=[])
        self.gpu = gpu.start()
        self.addCleanup(gpu.stop)

    def auto(self, extra=(), model=None):
        return self.drv(["auto", "--reports", str(self.reports), "--rubric", str(self.rubric_file),
                         "--type", "lab_report", "--json", *extra], model=model)

    def test_a_new_folder_is_prepared_graded_and_summarised(self):
        self.add_reports(IN_BAND)
        code, lines, _ = self.auto()
        self.assertEqual(code, 0)
        self.assertTrue((self.work / "rubric.json").is_file())
        summary = [line for line in lines if line.get("step") == "summary"]
        self.assertEqual(sorted(line["report_id"] for line in summary), ["R0%d" % n for n in range(1, 9)])
        self.assertTrue(all("total" in line and "percent" in line for line in summary))
        text = (self.work / "ledger.md").read_text(encoding="utf-8")
        self.assertEqual(ugs_driver.ledger_counts(text)["open"], 0)
        self.assertTrue((self.work / "loop-1" / "batch.json").is_file())

    def test_a_second_auto_makes_no_model_call(self):
        self.add_reports(IN_BAND)
        self.auto()
        self.model.calls.clear()
        code, _, _ = self.auto()
        self.assertEqual(code, 0)
        self.assertEqual(self.model.calls, [])

    def test_a_stopped_run_is_resumed_by_the_same_command(self):
        self.add_reports(IN_BAND)
        code, _, _ = self.auto(model=FlakyModel(failures=20))
        self.assertEqual(code, 1)
        code, _, _ = self.auto()
        self.assertEqual(code, 0)
        text = (self.work / "ledger.md").read_text(encoding="utf-8")
        self.assertEqual(ugs_driver.ledger_counts(text)["open"], 0)

    def test_a_new_folder_without_type_is_refused_and_nothing_is_written(self):
        self.add_reports([9])
        code, _, text = self.drv(["auto", "--reports", str(self.reports), "--rubric", str(self.rubric_file), "--json"])
        self.assertEqual(code, 2)
        self.assertIn("--type", text)
        self.assertFalse(self.work.exists())

    def test_a_missing_default_rubric_is_refused_naming_the_file(self):
        self.add_reports([9])
        code, _, text = self.drv(["auto", "--reports", str(self.reports), "--type", "lab_report", "--json"])
        self.assertEqual(code, 2)
        self.assertIn(ugs_driver._load_config()["auto.rubric_name"], text)

    def test_a_busy_gpu_stops_before_anything_and_ignore_gpu_goes_on(self):
        self.add_reports(IN_BAND)
        self.gpu.return_value = ["python.exe"]
        code, _, text = self.auto()
        self.assertEqual(code, 2)
        self.assertIn("python.exe", text)
        self.assertIn("--ignore-gpu", text)
        self.assertFalse(self.work.exists())
        code, _, _ = self.auto(extra=["--ignore-gpu"])
        self.assertEqual(code, 0)

    def human(self, extra=(), model=None):
        """auto without --json: plain progress lines on stdout, no JSON (owner, 2026-11-28)."""
        buffer, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(errors):
            code = ugs_driver.main(["auto", "--reports", str(self.reports), "--rubric", str(self.rubric_file),
                                    "--type", "lab_report", *extra], call=model or self.model, fetch=None,
                                   window=100000, count=lambda text: len(text.split()))
        return code, buffer.getvalue()

    def test_without_json_every_stage_is_printed_as_plain_text(self):
        self.add_reports(IN_BAND)
        code, out = self.human()
        self.assertEqual(code, 0)
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertFalse(any(line.lstrip().startswith("{") for line in lines))
        for expected in ("graphics card", "Preparing", "R01", "grade", "I01", "audit", "assemble", "Calibration",
                         "Summary", "R08"):
            self.assertIn(expected, out)

    def test_every_progress_line_names_its_report_never_none(self):
        # Owner, 2026-12-06: the audit calls printed "None  audit  I03" because the step did not pass the report id.
        self.add_reports(IN_BAND)
        code, out = self.human()
        self.assertEqual(code, 0)
        self.assertNotIn("None", out)

    def test_a_blocked_report_says_why_and_which_file(self):
        # Owner request 2026-12-06: "failed: 0 steps done, 1 blocked" names the blocked line, its code, why, the file.
        self.add_reports(IN_BAND)
        code, out = self.human(model=FakeModel(fail_with=ValueError("SECRET MARKER SENTENCE of the report")))
        lines = out.splitlines()
        failed = [i for i, line in enumerate(lines) if "failed:" in line and "blocked" in line]
        self.assertTrue(failed, out)
        following = "\n".join(lines[failed[0] + 1:failed[0] + 4])
        self.assertIn("blocked: grade I01 - error=ValueError", following)
        self.assertIn("an unexpected error stopped this step", following)
        self.assertIn("loop-1/R01/grade.json", following)
        self.assertRegex(out, r"raised ValueError in [A-Za-z0-9_]+\.py:\d+")
        self.assertNotIn("SECRET", out)

    def test_a_stop_says_how_to_resume(self):
        self.add_reports(IN_BAND)
        code, out = self.human(model=FlakyModel(failures=20))
        self.assertEqual(code, 1)
        self.assertIn("retry", out)
        self.assertIn("run the same command again", out)

    def test_a_refusal_is_printed_as_plain_text(self):
        self.add_reports([9])
        self.gpu.return_value = ["python.exe"]
        code, out = self.human()
        self.assertEqual(code, 2)
        self.assertIn("python.exe", out)
        self.assertFalse(out.lstrip().startswith("{"))

    def test_dry_run_writes_nothing(self):
        self.add_reports([9])
        code, lines, _ = self.auto(extra=["--dry-run"])
        self.assertEqual(code, 0)
        self.assertTrue(any(line.get("dry_run") for line in lines))
        self.assertFalse(self.work.exists())


@unittest.skipUnless(os.name == "nt", "the launcher is a Windows batch file")
class LauncherTests(unittest.TestCase):
    """report-ugs-correction.bat holds no logic: it finds the interpreter and calls auto (R37: never PATH)."""

    BAT = Path(__file__).resolve().parent.parent / "report-ugs-correction.bat"

    def launch(self, *args):
        import subprocess
        # A .bat given as argv[0] runs through cmd with its own quoting; "cmd /c" would strip the outer quotes of a
        # path holding a space (the clone path has one).
        return subprocess.run([str(self.BAT), *args], capture_output=True, text=True, timeout=120)

    def test_no_argument_prints_the_usage_and_exits_2(self):
        done = self.launch()
        self.assertEqual(done.returncode, 2)
        self.assertIn("Usage", done.stdout)

    def test_a_dry_run_reaches_auto_and_writes_nothing(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        reports = tmp / "fictitious reports"
        reports.mkdir()
        rubric = tmp / "rubric.json"
        rubric.write_text(json.dumps(RUBRIC), encoding="utf-8")
        import subprocess
        root = self.BAT.parents[4]
        common = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, timeout=30).stdout.strip()
        candidates = [root / ".venv-skills" / "Scripts" / "python.exe"]
        if common:
            candidates.append(Path(common).parent / ".venv-skills" / "Scripts" / "python.exe")
        if not any(path.is_file() for path in candidates):  # skipped only when no interpreter exists at all
            self.skipTest("no .venv-skills in this clone or its main clone")
        done = self.launch(str(reports), "--rubric", str(rubric), "--type", "lab_report", "--ignore-gpu", "--dry-run")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Dry run", done.stdout)
        self.assertFalse((reports / ugs_driver.WORK_FOLDER_NAME).exists())

    def test_a_driver_subcommand_is_passed_through_so_the_owner_never_needs_another_program(self):
        # owner 2026-12-17: `sections --assign ...` is not a command of its own and the launcher only knew `auto`
        import subprocess
        root = self.BAT.parents[4]
        common = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, timeout=30).stdout.strip()
        if not any(p.is_file() for p in [root / ".venv-skills" / "Scripts" / "python.exe",
                                         Path(common).parent / ".venv-skills" / "Scripts" / "python.exe"]):
            self.skipTest("no .venv-skills in this clone or its main clone")
        for command, option in (("sections", "--assign"), ("annex", "--html"), ("equations", "--check")):
            done = self.launch(command, "--help")
            self.assertEqual(done.returncode, 0, command + done.stdout + done.stderr)
            self.assertIn(option, done.stdout, command)

    def test_the_help_lists_the_subcommands_the_launcher_passes_through(self):
        done = self.launch("?")
        for word in ("sections", "annex", "sections_owner.txt"):
            self.assertIn(word, done.stdout)

    def test_a_question_mark_prints_the_help_and_runs_nothing(self):
        for flag in ("?", "/?", "-h", "--help"):
            done = self.launch(flag)
            self.assertEqual(done.returncode, 0, flag)
            for expected in ("Usage", "--work", "--type", "--ignore-gpu", "--dry-run", "again"):
                self.assertIn(expected, done.stdout, flag)

    def test_the_launcher_holds_no_logic_and_never_uses_path(self):
        text = self.BAT.read_text(encoding="utf-8")
        self.assertIn("ugs_driver.py\" auto", text)
        self.assertNotIn("where python", text.lower())
        for word in ("prepare", " batch", "--continue"):
            self.assertNotIn(word, text.split("rem", 1)[0])


TWO_ITEMS = {"assessment_type": "lab_report", "total_points": 10,
             "items": [{"id": "I01", "title": "Method", "max_points": 6, "criteria": ["The method is clear."],
                        "checklist": ["Equipment is listed."]},
                       {"id": "I02", "title": "Notes", "max_points": 4, "criteria": ["The notes are clear."],
                        "checklist": ["Notes are dated."]}]}
GAP_HEADINGS = [{"id": "S01", "page": 1, "line": 0, "level": 2, "title": "1 Fictitious method", "first_on_page": True,
                 "snippet": "", "depth": 1},
                {"id": "S02", "page": 1, "line": 5, "level": 2, "title": "2 Fictitious notes", "first_on_page": False,
                 "snippet": "", "depth": 1}]


def _located_with_a_gap(rubric, pages, call, ctx, headings=None):
    """Stand in for the locate call: I01 has a section, every other item is not found (a gap for the owner)."""
    ok = {"status": "ok", "ranges": [{"start": "S01", "stop": "S02"}], "pages": list(range(1, len(pages) + 1)),
          "title_id": "S01", "title": "1 Fictitious method", "page": 1, "how": "model"}
    return {"headings": [dict(h) for h in GAP_HEADINGS],
            "items": {item["id"]: dict(ok) if item["id"] == "I01" else
                      {"status": "section_not_found", "reason": "no heading holds this item",
                       "suggestion": {"title_id": "S02", "title": "2 Fictitious notes", "page": 1}}
                      for item in rubric["items"]}}


class EquationModel(FakeModel):
    """The fake model of the equation step: a page with a symbol-font line gets one equation only the model sees."""

    def __call__(self, kind, prompt, schema, images=None):
        if schema == SCHEMAS["equation_transcribe"]:
            self.calls.append((kind, prompt))
            if self.fail_with is not None:
                raise self.fail_with
            return {"equations": [], "extra": [{"latex": "z = 2", "number": "3", "after_text": ""}]}
        if schema == SCHEMAS["equation_read"]:
            self.calls.append((kind, prompt))
            return {"latex": "z = 2"}
        return super().__call__(kind, prompt, schema, images)


class AnnexCommandTests(unittest.TestCase):
    """Owner 2026-12-12: `annex` puts an edited annex.html back at the end of the annotated report."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.work = self.tmp / "_correction"
        self.loop_dir = self.work / "loop-1" / "R01"
        self.loop_dir.mkdir(parents=True)
        (self.work / "rubric.json").write_text("{}", encoding="utf-8")
        (self.work / "ledger.md").write_text("", encoding="utf-8")
        (self.work / "loop_state.json").write_text('{"loop": 1}', encoding="utf-8")
        self.pdf = self.loop_dir / "annotated.pdf"
        make_report(self.pdf, [{"text": "Body page of the report"}])
        import pdf_annex
        html_text = "<html><body><p>First annex text</p></body></html>"
        pages = pdf_annex.append_annex(self.pdf, html_text)
        (self.loop_dir / "annex.html").write_text(html_text, encoding="utf-8")
        (self.loop_dir / "annex.json").write_text(json.dumps({"first_page": 2, "pages": pages}), encoding="utf-8")

    def annex(self, *extra):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = ugs_driver.main(["annex", "--work", str(self.work), "--report", "R01", *extra])
        return code, [json.loads(line) for line in buffer.getvalue().splitlines() if line.strip().startswith("{")]

    def pdf_text(self):
        import fitz
        with fitz.open(str(self.pdf)) as doc:
            return "\n".join(page.get_text() for page in doc)

    def test_an_edited_annex_html_replaces_the_annex_in_the_annotated_report(self):
        (self.loop_dir / "annex.html").write_text("<html><body><p>My own annex text</p></body></html>", encoding="utf-8")
        code, lines = self.annex()
        self.assertEqual(code, 0)
        self.assertEqual((lines[-1]["step"], lines[-1]["report_id"]), ("annex", "R01"))
        text = self.pdf_text()
        self.assertIn("My own annex text", text)
        self.assertNotIn("First annex text", text)
        self.assertIn("Body page of the report", text)
        self.assertNotIn("My own annex text", json.dumps(lines))  # the JSON line holds numbers only

    def test_a_html_file_given_by_the_owner_is_used_and_then_kept_as_the_annex_file(self):
        other = self.tmp / "mine.html"
        other.write_text("<html><body><p>Annex from another document</p></body></html>", encoding="utf-8")
        code, _ = self.annex("--html", str(other))
        self.assertEqual(code, 0)
        self.assertIn("Annex from another document", self.pdf_text())
        self.assertIn("Annex from another document", (self.loop_dir / "annex.html").read_text(encoding="utf-8"))

    def test_a_dry_run_changes_nothing(self):
        (self.loop_dir / "annex.html").write_text("<html><body><p>My own annex text</p></body></html>", encoding="utf-8")
        before = self.pdf.read_bytes()
        code, _ = self.annex("--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(self.pdf.read_bytes(), before)

    def test_refusals_leave_the_report_untouched(self):
        before = self.pdf.read_bytes()
        (self.loop_dir / "annex.json").unlink()
        self.assertEqual(self.annex()[0], 2)  # annex position unknown: assemble first
        (self.loop_dir / "annex.json").write_text('{"first_page": 2, "pages": 1}', encoding="utf-8")
        (self.loop_dir / "annex.html").unlink()
        self.assertEqual(self.annex()[0], 2)  # no annex file
        self.assertEqual(self.annex("--html", str(self.tmp / "absent.html"))[0], 2)
        code = ugs_driver.main(["annex", "--work", str(self.work), "--report", "R99"])
        self.assertEqual(code, 2)
        self.assertEqual(self.pdf.read_bytes(), before)


class EquationsCommandTests(unittest.TestCase):
    """Plan 44 Task 0b: the equation step makes the equations exact in the page text before the sections are located."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.reports = self.tmp / "reports"
        self.reports.mkdir()
        self.work = self.reports / "_correction"
        self.rubric_file = self.tmp / "rubric.json"
        self.rubric_file.write_text(json.dumps(RUBRIC), encoding="utf-8")
        self.model = EquationModel()
        for patcher in (patch("ugs_driver.ugs_config.annotation_author", return_value="Fictitious Author"),
                        patch("ugs_driver.time.sleep")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add_plain(self, name="student1.pdf"):
        make_report(self.reports / name, [{"text": f"Introduction text of the fictitious report. {MARKER}"}])

    def add_symbol_page(self, name="student1.pdf"):
        import fitz
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 100), f"Introduction text of the fictitious report. {MARKER}", fontsize=11)
        page.insert_text((72, 160), "\u03b1", fontname="symb", fontsize=11)
        doc.save(str(self.reports / name))
        doc.close()

    def drv(self, argv, model=None):
        model = model or self.model
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = ugs_driver.main(argv, call=model, fetch=None, window=100000, count=lambda text: len(text.split()))
        return code, [json.loads(line) for line in buffer.getvalue().splitlines() if line.strip().startswith("{")], buffer.getvalue()

    def prepare(self):
        return self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(self.rubric_file), "--type", "lab_report"])

    def equations(self, *extra, model=None):
        return self.drv(["equations", "--work", str(self.work), *extra], model)

    def vision_calls(self):
        return [call for call in self.model.calls if call[0] == "vision"]

    def test_a_report_with_no_equation_is_settled_with_no_model_call(self):
        self.add_plain()
        self.prepare()
        code, lines, _ = self.equations()
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], {"report_id": "R01", "step": "equations", "pages": 0, "not_run": 0, "equations": 0,
                                    "verified": 0, "needs_review": 0, "vision_only": 0, "status": "done"})
        self.assertEqual(self.vision_calls(), [])
        saved = json.loads((self.work / "R01" / "equations.json").read_text(encoding="utf-8"))
        self.assertTrue(saved["complete"])

    def test_a_page_with_a_symbol_line_is_read_by_the_vision_role_and_the_page_file_gets_the_equation(self):
        self.add_symbol_page()
        self.prepare()
        before = (self.work / "R01" / "pages" / "p001.md").read_text(encoding="utf-8")
        code, lines, text = self.equations()
        self.assertEqual(code, 0)
        self.assertEqual((lines[0]["equations"], lines[0]["vision_only"]), (1, 1))
        self.assertEqual(len(self.vision_calls()), 1)
        page = (self.work / "R01" / "pages" / "p001.md").read_text(encoding="utf-8")
        self.assertIn("[equation p1 #1] z = 2", page)
        self.assertEqual((self.work / "R01" / "equations_backup" / "p001.md").read_text(encoding="utf-8"), before)
        self.assertNotIn("z = 2", text)  # the JSON line holds numbers only

    def test_a_second_run_makes_no_call_and_changes_nothing(self):
        self.add_symbol_page()
        self.prepare()
        self.equations()
        page = (self.work / "R01" / "pages" / "p001.md").read_text(encoding="utf-8")
        calls = len(self.model.calls)
        code, _, _ = self.equations()
        self.assertEqual(code, 0)
        self.assertEqual(len(self.model.calls), calls)
        self.assertEqual((self.work / "R01" / "pages" / "p001.md").read_text(encoding="utf-8"), page)

    def test_run_settles_the_equations_before_the_sections_and_the_grading(self):
        self.add_symbol_page()
        self.prepare()
        with patch("ugs_run.locate_sections", _located_with_a_gap):
            code, _, _ = self.drv(["run", "--work", str(self.work), "--reports", str(self.reports), "--loop", "1"])
        self.assertTrue((self.work / "R01" / "equations.json").is_file())
        kinds = [kind for kind, _ in self.model.calls]
        self.assertEqual(kinds[0], "vision")  # the first model call of the run is the equation step

    def test_an_unreachable_vision_role_stops_the_step_with_exit_1_and_the_page_unchanged(self):
        self.add_symbol_page()
        self.prepare()
        before = (self.work / "R01" / "pages" / "p001.md").read_text(encoding="utf-8")
        code, lines, _ = self.equations(model=EquationModel(fail_with=NotRun("unreachable", "down")))
        self.assertEqual(code, 1)
        self.assertEqual(lines[-1], {"status": "not_run", "kind": "unreachable"})
        self.assertEqual((self.work / "R01" / "pages" / "p001.md").read_text(encoding="utf-8"), before)

    def test_an_unparsable_vision_answer_marks_the_page_not_run_and_the_step_goes_on(self):
        # Real R01 2026-12-11: a page of 13 equations came back unparsable, and the whole run stopped with exit 1.
        self.add_symbol_page()
        self.prepare()
        before = (self.work / "R01" / "pages" / "p001.md").read_text(encoding="utf-8")
        code, lines, _ = self.equations(model=EquationModel(fail_with=NotRun("unparsable", "bad json")))
        self.assertEqual(code, 1)  # the command reports a page that did not run; a `run` goes on past it
        self.assertEqual((lines[0]["pages"], lines[0]["not_run"]), (1, 1))
        saved = json.loads((self.work / "R01" / "equations.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["pages"]["1"]["status"], "not_run")
        self.assertEqual(saved["pages"]["1"]["code"], "unparsable")
        self.assertFalse(saved["complete"])
        self.assertEqual((self.work / "R01" / "pages" / "p001.md").read_text(encoding="utf-8"), before)

    def test_pages_restricts_the_step_and_a_bad_list_is_refused(self):
        self.add_symbol_page()
        self.prepare()
        self.equations("--pages", "7")
        self.assertEqual(self.vision_calls(), [])  # page 7 does not exist: nothing is read
        code, lines, _ = self.equations("--pages", "x")
        self.assertEqual(code, 2)
        self.assertEqual(lines[-1]["status"], "refused")

    def test_check_reads_the_equations_back_from_the_page_files_and_calls_a_changed_page_not_ok(self):
        # owner 2026-12-12: the equations must be adequately transcribed in the markdown, read back and not assumed
        self.add_symbol_page()
        self.prepare()
        self.equations()
        code, lines, _ = self.equations("--check")
        self.assertEqual(code, 0)
        line = [l for l in lines if l.get("step") == "equations_check"][0]
        self.assertEqual((line["equations"], line["written"], line["missing"], line["ok"]), (1, 1, 0, True))
        page = self.work / "R01" / "pages" / "p001.md"
        page.write_text(page.read_text(encoding="utf-8").replace("[equation p1 #1]", "[x]"), encoding="utf-8")
        code, lines, _ = self.equations("--check")
        self.assertEqual(code, 1)
        self.assertFalse([l for l in lines if l.get("step") == "equations_check"][0]["ok"])

    def test_check_with_no_equation_step_run_is_refused_naming_the_command(self):
        self.add_plain()
        self.prepare()
        code, lines, _ = self.equations("--check")
        self.assertEqual(code, 2)

    class FakeOcrService:
        """Stands in for formula_ocr.Service: records what the step asks and whether it was closed."""

        def __init__(self):
            self.readers, self.closed = [], False

        def reader_for(self, pdf_path, report_dir):
            self.readers.append((Path(pdf_path).name, Path(report_dir).name))
            return lambda page, equations: {}

        def close(self):
            self.closed = True

    def settled_document(self, with_ocr, with_second=True):
        equation = {"index": 1, "rect": [1.0, 2.0, 3.0, 4.0], "before": "a", "after": "a", "status": "verified"}
        if with_ocr:
            equation["ocr_latex"] = "a"
            if with_second:
                equation["qwen_latex"] = "a"
        return {"report_id": "R01", "complete": True, "pages": {"1": {"status": "done", "equations": [equation], "candidates": 0}}}

    def test_every_equation_is_validated_by_the_ocr_service_which_is_closed_after_the_step(self):
        # owner 2026-12-12: all the equations are validated by the OCR or a specialised local model
        self.add_plain()
        self.prepare()
        service = self.FakeOcrService()
        document = {"report_id": "R01", "complete": True, "pages": {}}
        with patch("ugs_driver._ocr_service", return_value=service), patch("ugs_driver.ugs_equations.settle_report", return_value=document) as settle:
            code, _, _ = self.equations()
        self.assertEqual(code, 0)
        self.assertEqual(service.readers, [("student1.pdf", "R01")])
        self.assertIsNotNone(settle.call_args.kwargs["ocr_reader"])
        self.assertTrue(service.closed)

    def test_an_unavailable_ocr_stops_the_step_with_a_named_refusal_and_still_closes_the_service(self):
        self.add_plain()
        self.prepare()
        service = self.FakeOcrService()
        with patch("ugs_driver._ocr_service", return_value=service), \
                patch("ugs_driver.ugs_equations.settle_report", side_effect=formula_ocr.OcrUnavailable("the pdf2md interpreter is missing")):
            code, lines, _ = self.equations()
        self.assertEqual(code, 2)
        self.assertIn("equation OCR unavailable", json.dumps(lines))
        self.assertTrue(service.closed)

    def test_a_report_settled_before_the_ocr_existed_is_settled_again_and_one_read_by_it_is_not(self):
        self.add_plain()
        self.prepare()
        path = self.work / "R01" / "equations.json"
        for with_ocr, expected_calls in ((False, 1), (True, 0)):
            with self.subTest(with_ocr=with_ocr):
                path.write_text(json.dumps(self.settled_document(with_ocr)), encoding="utf-8")
                with patch("ugs_driver._ocr_service", return_value=self.FakeOcrService()), \
                        patch("ugs_driver.ugs_equations.settle_report", return_value=self.settled_document(True)) as settle:
                    self.equations()
                self.assertEqual(settle.call_count, expected_calls)

    def test_the_second_reader_is_built_on_the_equation_reader_role_and_given_to_the_step(self):
        # owner 2026-12-12: a Qwen vision model chosen by the resolver reads each equation crop in addition to MinerU
        self.add_plain()
        self.prepare()
        document = {"report_id": "R01", "complete": True, "pages": {}}
        built = []
        with patch("ugs_driver._ocr_service", return_value=self.FakeOcrService()), \
                patch("ugs_driver.ugs_equations.second_reader", side_effect=lambda call, *a, **k: built.append(call) or (lambda page, eqs: {})), \
                patch("ugs_driver.ugs_equations.settle_report", return_value=document) as settle:
            self.equations()
        self.assertIsNotNone(settle.call_args.kwargs["second_reader"])
        built[0]("prompt", SCHEMAS["equation_read"], ["x.png"])
        self.assertIn("equation_reader", [kind for kind, _ in self.model.calls])

    def test_the_second_reader_can_be_switched_off_by_the_configuration(self):
        self.add_plain()
        self.prepare()
        real = ugs_driver.ugs_equations.load_settings
        document = {"report_id": "R01", "complete": True, "pages": {}}
        with patch("ugs_driver._ocr_service", return_value=self.FakeOcrService()), \
                patch("ugs_driver.ugs_equations.load_settings", side_effect=lambda *a, **k: dict(real(*a, **k), qwen_reader=False)), \
                patch("ugs_driver.ugs_equations.settle_report", return_value=document) as settle:
            self.equations()
        self.assertIsNone(settle.call_args.kwargs["second_reader"])

    def test_a_report_read_by_the_ocr_but_not_by_the_second_reader_is_settled_again(self):
        self.add_plain()
        self.prepare()
        path = self.work / "R01" / "equations.json"
        path.write_text(json.dumps(self.settled_document(True, with_second=False)), encoding="utf-8")
        with patch("ugs_driver._ocr_service", return_value=self.FakeOcrService()), \
                patch("ugs_driver.ugs_equations.settle_report", return_value=self.settled_document(True)) as settle:
            self.equations()
        self.assertEqual(settle.call_count, 1)

    def test_the_ocr_reads_every_page_first_and_is_released_before_any_model_runs_again(self):
        # review round 1: a server restarted for every page unloaded and reloaded the big models for every page, and the card cannot
        # hold MinerU beside them (measured 2026-12-12, device lost)
        self.add_plain()
        self.prepare()
        events = []

        class Service:
            def reader_for(inner, pdf_path, report_dir):
                return lambda page, equations: events.append(("ocr", page)) or {}

            def close(inner):
                events.append(("close",))

        import fitz
        two = fitz.open()
        for _ in range(2):
            page = two.new_page()
            page.insert_text((72, 100), f"Introduction text of the fictitious report. {MARKER}", fontsize=11)
        two.save(str(self.reports / "student1.pdf"))
        two.close()
        self.prepare()
        listed = {"equations": [{"index": 1, "text": "a = b", "rect": [72.0, 90.0, 150.0, 105.0], "number": None, "lines": 1, "page": 1,
                                 "anchor_before": None}], "candidates": []}
        model = self.model
        base = model.__call__

        def spy(kind, prompt, schema, images=None):
            events.append(("model", kind))
            return base(kind, prompt, schema, images)
        with patch("ugs_driver._ocr_service", return_value=Service()), \
                patch("ugs_driver.ugs_equations.equation_text.find_equations", return_value=listed):
            self.drv(["equations", "--work", str(self.work)], spy)
        kinds = [event[0] for event in events]
        self.assertIn("ocr", kinds)
        self.assertEqual(kinds.count("close"), 2)  # once after the OCR of the pages, once by the driver's final close
        self.assertLess(max(i for i, k in enumerate(kinds) if k == "ocr"), kinds.index("close"))
        self.assertLess(kinds.index("close"), kinds.index("model") if "model" in kinds else 99)

    def test_an_unadopted_role_is_named_in_the_stop_line_so_the_owner_knows_what_to_adopt(self):
        # review round 1: a step stopped on `unadopted` said nothing about which role
        self.add_symbol_page()
        self.prepare()
        code, lines, _ = self.equations(model=EquationModel(fail_with=NotRun("unadopted", "Failed to resolve role ugs-equation-reader: none")))
        self.assertEqual(code, 1)
        self.assertEqual(lines[-1]["kind"], "unadopted")
        self.assertIn("ugs-equation-reader", lines[-1]["reason"])

    def test_the_models_the_ocr_unloads_are_announced(self):
        self.assertIn("unloaded", ugs_driver.unload_notice(2))
        self.assertEqual(ugs_driver.unload_notice(0), "")

    def test_a_measure_on_other_pages_does_not_settle_the_report_for_the_full_run(self):
        # review round 2 of plan 44: `--pages 13` once marked the whole report complete and the next run skipped it
        self.add_symbol_page()
        self.prepare()
        self.equations("--pages", "7")
        self.assertFalse(json.loads((self.work / "R01" / "equations.json").read_text(encoding="utf-8"))["complete"])
        self.equations()
        self.assertEqual(len(self.vision_calls()), 1)

    def test_a_dry_run_writes_nothing(self):
        self.add_symbol_page()
        self.prepare()
        before = snapshot(self.work)
        code, lines, _ = self.equations("--dry-run")
        self.assertEqual(code, 0)
        self.assertTrue(lines[0]["dry_run"])
        self.assertEqual(snapshot(self.work), before)

    def test_an_unknown_report_is_refused(self):
        self.add_plain()
        self.prepare()
        code, lines, _ = self.equations("--only", "R09")
        self.assertEqual(code, 2)


class ElementsCommandTests(unittest.TestCase):
    """Plan 45: `elements` finds the elements of prepared reports again and reopens what depended on them."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.reports = self.tmp / "reports"
        self.reports.mkdir()
        self.work = self.reports / "_correction"
        self.rubric_file = self.tmp / "rubric.json"
        self.rubric_file.write_text(json.dumps(RUBRIC), encoding="utf-8")
        import fitz
        doc = fitz.open()
        first = doc.new_page(width=612, height=792)
        first.insert_text((72, 100), f"Introduction text of the fictitious report. {MARKER}", fontsize=11)
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 100), "Le montage experimental est decrit ici avec le schema suivant.", fontsize=11)
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 80), False)
        pix.set_rect(pix.irect, (200, 30, 30))
        page.insert_image(fitz.Rect(100, 300, 400, 480), stream=pix.tobytes("png"))
        page.insert_text((200, 495), "Figure 1 : Montage", fontsize=11)
        doc.save(str(self.reports / "student1.pdf"))
        doc.close()
        self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(self.rubric_file), "--type", "lab_report"])
        for patcher in (patch("ugs_driver.time.sleep"),):
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def drv(self, argv):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = ugs_driver.main(argv, call=None, fetch=None, window=100000, count=lambda text: len(text.split()))
        return code, [json.loads(line) for line in buffer.getvalue().splitlines() if line.strip().startswith("{")]

    def stale(self):
        """Make the report look as it did before the finder was corrected: no element, the late steps done."""
        (self.work / "R01" / "elements.json").write_text("[]", encoding="utf-8")
        ledger_path = self.work / "ledger.md"
        text = ugs_ledger.read(ledger_path)
        for label in ("figures", "review", "assemble"):
            text = ugs_ledger.set_mark(text, "R01", label, "x")
        ugs_ledger.write(ledger_path, text)
        loop_dir = self.work / "loop-1" / "R01"
        loop_dir.mkdir(parents=True, exist_ok=True)
        (loop_dir / "figures.json").write_text('{"figures": []}', encoding="utf-8")

    def marks(self):
        return {step["label"]: step["mark"] for step in parse_ledger(ugs_ledger.read(self.work / "ledger.md"))
                if step["report_id"] == "R01"}

    def test_the_elements_are_found_again_and_the_dependent_steps_are_reopened(self):
        self.stale()
        code, lines = self.drv(["elements", "--work", str(self.work), "--only", "R01"])
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], {"step": "elements", "report_id": "R01", "old": {}, "new": {"figure": 1},
                                    "written": True, "reopened": ["figures", "review", "assemble"]})
        elements = json.loads((self.work / "R01" / "elements.json").read_text(encoding="utf-8"))
        self.assertEqual([e["element_type"] for e in elements], ["figure"])
        marks = self.marks()
        self.assertEqual([marks[label] for label in ("figures", "review", "assemble")], [" ", " ", " "])
        loop_dir = self.work / "loop-1" / "R01"
        self.assertFalse((loop_dir / "figures.json").exists())
        self.assertTrue((loop_dir / "figures.before-refresh.json").exists())

    def test_a_dry_run_and_an_unchanged_result_touch_nothing(self):
        self.stale()
        before = {str(p): p.read_bytes() for p in self.work.rglob("*") if p.is_file()}
        code, lines = self.drv(["elements", "--work", str(self.work), "--only", "R01", "--dry-run"])
        self.assertEqual((code, lines[0]["written"], lines[0]["new"]), (0, False, {"figure": 1}))
        self.assertEqual({str(p): p.read_bytes() for p in self.work.rglob("*") if p.is_file()}, before)
        self.drv(["elements", "--work", str(self.work), "--only", "R01"])
        self.assertEqual(self.marks()["assemble"], " ")
        again = self.drv(["elements", "--work", str(self.work), "--only", "R01"])[1][0]
        self.assertEqual((again["old"], again["new"], again["reopened"]), ({"figure": 1}, {"figure": 1}, []))

    def test_an_unknown_report_is_refused(self):
        code, lines = self.drv(["elements", "--work", str(self.work), "--only", "R09"])
        self.assertEqual(code, 2)
        self.assertEqual(lines[0]["status"], "refused")


class WholeReportTests(unittest.TestCase):
    """grade.whole_report from end to end (owner, 2026-12-27): prepare, run, and the check of what was really sent."""

    def test_an_item_with_a_loss_is_searched_in_the_whole_report_and_every_part_was_read(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        reports, work = tmp / "reports", tmp / "reports" / "_correction"
        reports.mkdir()
        rubric = tmp / "rubric.json"
        rubric.write_text(json.dumps(RUBRIC), encoding="utf-8")
        make_report(reports / "student1.pdf", [{"text": "SCORE=4 Introduction text of the fictitious report."}, {"text": "Annex text, no heading."}])
        model = FakeModel()

        def drv(*argv):
            with contextlib.redirect_stdout(io.StringIO()):
                return ugs_driver.main(list(argv), call=model, fetch=None, window=100000, count=lambda text: len(text.split()))
        with patch("evidence_coverage.enabled", return_value=True), patch("ugs_driver.time.sleep"), \
                patch("ugs_driver.ugs_config.annotation_author", return_value="Fictitious Author"):
            self.assertEqual(drv("prepare", "--reports", str(reports), "--rubric", str(rubric), "--type", "lab_report"), 0)
            drv("run", "--work", str(work), "--reports", str(reports), "--loop", "1")
        folder = work / "loop-1" / "R01"
        found = json.loads((folder / "evidence_coverage.json").read_text(encoding="utf-8"))
        self.assertEqual((found["complete"], found["characters"]["unread"], found["unread_pages"]), (True, 0, []))
        record = json.loads((folder / "grade.json").read_text(encoding="utf-8"))["items"][0]
        self.assertEqual(record["completed_pages"], [1, 2])
        self.assertTrue(any("You look for proof that a first reader could have missed" in prompt for _kind, prompt in model.calls))


class SectionsCommandTests(unittest.TestCase):
    """Plan 41 (owner, 2026-12-07): the owner sees the map of item to section and confirms it before any grading."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.reports = self.tmp / "reports"
        self.reports.mkdir()
        self.work = self.reports / "_correction"
        self.rubric_file = self.tmp / "rubric.json"
        self.rubric_file.write_text(json.dumps(TWO_ITEMS), encoding="utf-8")
        self.model = FakeModel()
        self.locate_calls = []

        def counting(rubric, pages, call, ctx, headings=None):
            self.locate_calls.append(1)
            return _located_with_a_gap(rubric, pages, call, ctx)

        self.wait = True  # the default of the skill: a report with a gap waits for the owner
        load = ugs_driver._load_config
        for patcher in (patch("ugs_driver._load_config", lambda: dict(load(), **{"sections.wait_for_owner": self.wait})),
                        patch("ugs_driver.ugs_config.annotation_author", return_value="Fictitious Author"),
                        patch("ugs_driver.time.sleep"), patch("ugs_run.locate_sections", counting)):
            patcher.start()
            self.addCleanup(patcher.stop)
        for index in (1, 2):
            make_report(self.reports / f"student{index}.pdf",
                        [{"text": f"Introduction text of the fictitious report. {MARKER}"}])
        self.drv(["prepare", "--reports", str(self.reports), "--rubric", str(self.rubric_file), "--type", "lab_report"])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def drv(self, argv):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = ugs_driver.main(argv, call=self.model, fetch=None, window=100000, count=lambda text: len(text.split()))
        return code, [json.loads(line) for line in buffer.getvalue().splitlines() if line.strip().startswith("{")], buffer.getvalue()

    def sections(self, *extra):
        return self.drv(["sections", "--work", str(self.work), *extra])

    def run_all(self, *extra):
        return self.drv(["run", "--work", str(self.work), "--reports", str(self.reports), "--loop", "1", *extra])

    def test_with_the_option_off_a_gap_never_stops_the_run(self):
        self.wait = False
        code, lines, text = self.run_all()
        self.assertEqual(code, 0)
        entry = self.saved()["items"]["I02"]
        self.assertEqual((entry["status"], entry["how"], entry["pages"]), ("ok", "text", [1]))
        settled = [line for line in lines if line.get("step") == "sections" and line.get("status") == "settled"]
        self.assertEqual([(line["report_id"], line["unresolved"]) for line in settled], [("R01", ["I02"]), ("R02", ["I02"])])
        self.assertNotIn(MARKER, text)

    def test_with_the_option_on_a_gap_stops_the_run(self):
        code, lines, _ = self.run_all()
        self.assertEqual(code, 2)
        self.assertIn("sections-review", json.dumps(lines[-1]))

    def test_no_content_excludes_the_pages_and_says_so_with_numbers_only(self):
        # owner 2026-12-12: the annexes of R01 hold nothing to evaluate
        code, lines, text = self.sections("--no-content", "R01:1")
        self.assertEqual(code, 0)
        line = [l for l in lines if l.get("step") == "no_content"][0]
        self.assertEqual((line["report_id"], line["pages"], line["excluded"]), ("R01", 1, 1))
        meta = json.loads((self.work / "R01" / "report_meta.json").read_text(encoding="utf-8"))
        self.assertIn({"page": 1, "reason": "owner_no_content"}, meta["excluded_pages"])

    def test_no_content_refuses_a_bad_value_an_unknown_report_and_a_page_outside_the_report(self):
        for bad in ("R01", "R01:x", "R09:1", "R01:99"):
            with self.subTest(bad=bad):
                code, lines, _ = self.sections("--no-content", bad)
                self.assertEqual(code, 2)
                self.assertEqual(lines[-1]["status"], "refused")

    def test_a_dry_run_of_no_content_writes_nothing(self):
        before = snapshot(self.work)
        code, lines, _ = self.sections("--no-content", "R01:1", "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(snapshot(self.work), before)

    def saved(self, report_id="R01"):
        return json.loads((self.work / "loop-1" / report_id / "sections.json").read_text(encoding="utf-8"))

    def test_the_headings_are_checked_against_the_pdf_when_located_and_the_report_is_saved(self):
        # owner 2026-12-17: the check runs once with the sections, its counts are numbers and never a title
        code, lines, text = self.sections()
        self.assertEqual(code, 0)
        found = self.saved()["heading_check"]
        self.assertEqual(set(found), {"layout", "asked", "dropped", "added", "unplaced", "unanswered", "absent", "no_text_layer"})
        self.assertNotIn("headings_dropped", lines[0]) if not found["dropped"] else self.assertIsInstance(lines[0]["headings_dropped"], int)

    def test_relocate_keeps_the_saved_file_and_locates_the_sections_again(self):
        self.sections()
        self.assertEqual(len(self.locate_calls), 2)
        code, lines, _ = self.sections("--relocate")
        self.assertEqual(code, 0)
        self.assertEqual(len(self.locate_calls), 4)
        self.assertEqual([line["report_id"] for line in lines if line.get("step") == "relocate"], ["R01", "R02"])
        self.assertTrue((self.work / "loop-1" / "R01" / "sections.before-relocate.json").is_file())
        self.assertTrue((self.work / "loop-1" / "R01" / "sections.json").is_file())

    def test_a_dry_run_of_relocate_writes_nothing_and_counts_the_reports(self):
        self.sections()
        before = snapshot(self.work)
        code, lines, _ = self.sections("--relocate", "--dry-run")
        self.assertEqual((code, lines[0]["relocate"]), (0, 2))
        self.assertEqual(snapshot(self.work), before)

    def test_relocate_with_no_saved_file_is_a_plain_locate(self):
        code, lines, _ = self.sections("--relocate")
        self.assertEqual(code, 0)
        self.assertEqual([line for line in lines if line.get("step") == "relocate"], [])
        self.assertEqual(len(self.locate_calls), 2)

    def test_a_report_with_a_gap_is_reported_as_needing_review_with_ids_only(self):
        code, lines, text = self.sections()
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], {"report_id": "R01", "step": "sections", "status": "needs_review",
                                    "unresolved": ["I02"], "map": "loop-1/sections_map.md"})
        self.assertEqual([line["report_id"] for line in lines], ["R01", "R02"])
        self.assertNotIn("Fictitious method", text)  # a heading title is report text: the agent never sees it
        self.assertNotIn(MARKER, text)

    def test_the_map_file_holds_the_items_the_guess_and_the_heading_list_for_the_owner(self):
        self.sections()
        text = (self.work / "loop-1" / "sections_map.md").read_text(encoding="utf-8")
        self.assertIn("## R01", text)
        self.assertIn("I01  Method -> 1 Fictitious method (S01, p1) [model]", text)
        self.assertIn("I02  Notes -> NOT FOUND", text)
        self.assertIn("guess: 2 Fictitious notes (S02, p1)", text)
        self.assertIn("S02", text.split("Headings")[1])
        self.assertIn("--assign R01:I02=S02", text)

    def test_run_stops_before_any_grading_while_a_gap_is_not_confirmed(self):
        code, lines, _ = self.run_all()
        self.assertEqual(code, 2)
        self.assertEqual(lines[-1]["status"], "refused")
        self.assertIn("sections", lines[-1]["error"])
        self.assertIn("R01", lines[-1]["error"])
        self.assertIn("I02", lines[-1]["error"])
        self.assertEqual(self.model.calls, [])
        self.assertIn("- [ ] grade I01", (self.work / "ledger.md").read_text(encoding="utf-8"))

    def test_a_confirmed_gap_lets_the_run_go_on_and_the_item_stays_blocked_by_name(self):
        self.sections("--confirm")
        code, lines, _ = self.run_all()
        self.assertEqual(code, 0)
        ledger = (self.work / "ledger.md").read_text(encoding="utf-8")
        self.assertIn("[x] grade I01", ledger)
        self.assertIn("[!] grade I02", ledger)
        self.assertIn("section_not_found", ledger)

    def test_the_confirmation_is_shown_as_a_status(self):
        _, lines, _ = self.sections("--confirm")
        self.assertEqual(lines[0]["status"], "confirmed")
        self.assertEqual(lines[0]["unresolved"], ["I02"])

    def test_an_assignment_gives_the_item_its_section_and_clears_the_gap(self):
        code, lines, _ = self.sections("--only", "R01", "--assign", "R01:I02=S02")
        self.assertEqual(code, 0)
        self.assertEqual(lines[0]["status"], "ok")
        self.assertEqual(lines[0]["unresolved"], [])
        entry = self.saved()["items"]["I02"]
        self.assertEqual((entry["status"], entry["how"], entry["title_id"]), ("ok", "user", "S02"))
        self.assertEqual(self.model.calls, [])
        self.sections("--confirm", "--only", "R02")  # the other report keeps its own gap
        code, _, _ = self.run_all()
        self.assertEqual(code, 0)

    def test_an_assignment_to_none_keeps_the_gap_until_it_is_confirmed(self):
        _, lines, _ = self.sections("--only", "R01", "--assign", "R01:I02=none")
        self.assertEqual(lines[0]["status"], "needs_review")
        self.assertEqual(self.saved()["items"]["I02"]["how"], "user")

    def test_the_sections_are_located_once_and_a_second_call_asks_the_model_nothing(self):
        self.sections()
        self.sections()
        self.assertEqual(len(self.locate_calls), 2)  # one per report, not four

    def test_a_refused_assignment_changes_nothing(self):
        self.sections()
        before = (self.work / "loop-1" / "R01" / "sections.json").read_text(encoding="utf-8")
        for bad in ("R01:I02=S99", "R01:I99=S02", "R01-I02-S02", "R01:I02=S01"):
            code, lines, _ = self.sections("--assign", bad)
            self.assertEqual(code, 2, bad)
            self.assertEqual(lines[-1]["status"], "refused")
        self.assertEqual((self.work / "loop-1" / "R01" / "sections.json").read_text(encoding="utf-8"), before)

    def test_a_comma_list_of_headings_is_read_and_a_heading_held_by_another_item_in_it_is_refused(self):
        # Plan 43 task 3: `--assign R01:I02=S02,S75` gives the item one range per heading; S01 belongs to I01.
        self.sections()
        code, lines, _ = self.sections("--assign", "R01:I02=S02,S01")
        self.assertEqual(code, 2)
        self.assertIn("I01", lines[-1]["error"])
        for bad in ("R01:I02=S02,", "R01:I02=S02;S01", "R01:I02=none,S02", "R01:I02=,S02"):
            code, lines, _ = self.sections("--assign", bad)
            self.assertEqual(code, 2, bad)

    def test_the_message_of_the_gate_names_the_uncovered_pages_as_numbers(self):
        text = ugs_driver._waiting_text({"report_id": "R01", "unresolved": ["I02"], "uncovered": [90, 91, 92, 95]})
        self.assertEqual(text, "R01 (items I02; pages 90-92, 95)")
        self.assertEqual(ugs_driver._waiting_text({"report_id": "R02", "unresolved": [], "uncovered": [7]}), "R02 (pages 7)")

    def test_an_assignment_for_an_unknown_report_is_refused(self):
        code, lines, _ = self.sections("--assign", "R09:I02=S02")
        self.assertEqual(code, 2)
        self.assertIn("R09", lines[-1]["error"])

    def test_a_dry_run_writes_nothing(self):
        before = snapshot(self.work)
        code, lines, _ = self.sections("--dry-run")
        self.assertEqual(code, 0)
        self.assertTrue(lines[0]["dry_run"])
        self.assertEqual(snapshot(self.work), before)

    def test_a_run_of_other_steps_does_not_wait_for_the_sections(self):
        code, lines, _ = self.run_all("--steps", "language")
        self.assertEqual(code, 0)
        self.assertEqual(self.locate_calls, [])

    def test_the_plain_run_prints_the_map_for_the_person(self):
        code, _, text = self.run_all("--plain")
        self.assertEqual(code, 2)
        self.assertIn("I02  Notes -> NOT FOUND", text)
        self.assertIn("--confirm", text)

    def owner_file(self):
        return self.work / "loop-1" / "sections_owner.txt"

    def test_an_item_is_assigned_pages_from_the_command_line(self):
        # owner 2026-12-17: the assignment is on pages
        code, lines, _ = self.sections("--only", "R01", "--assign", "R01:I02=p1")
        self.assertEqual(code, 0)
        entry = self.saved()["items"]["I02"]
        self.assertEqual((entry["status"], entry["pages"], entry["how"], entry["title_id"]), ("ok", [1], "user", None))
        self.assertEqual(lines[0]["unresolved"], [])
        for good in ("R01:I02=1", "R01:I02=P1", "R01:I02=S01,p1"):
            self.assertEqual(self.sections("--only", "R01", "--assign", good)[0] in (0, 2), True, good)

    def test_the_map_writes_a_file_for_the_owner_choices_which_a_later_run_never_overwrites(self):
        self.sections()
        text = self.owner_file().read_text(encoding="utf-8")
        self.assertIn("confirm", text)
        self.assertIn("R01:I02=", text)  # a ready example the owner copies
        self.owner_file().write_text("# mine\nR01:I02=none\n", encoding="utf-8")
        self.sections()
        self.assertEqual(self.owner_file().read_text(encoding="utf-8"), "# mine\nR01:I02=none\n")

    def test_the_map_says_it_is_rewritten_and_names_the_owner_file_and_a_command_that_exists(self):
        self.sections()
        text = (self.work / "loop-1" / "sections_map.md").read_text(encoding="utf-8")
        self.assertIn("rewritten", text)
        self.assertIn("sections_owner.txt", text)
        self.assertIn("report-ugs-correction sections --work", text)

    def test_a_line_of_the_owner_file_is_applied_by_a_plain_run_with_no_other_command(self):
        # owner 2026-12-17: the manual choices were lost because the file was rewritten; the run now reads the owner file
        self.sections()
        self.owner_file().write_text("R01:I02=p1\nR02:I02=none\nconfirm\n", encoding="utf-8")
        code, lines, _ = self.run_all()
        self.assertEqual(code, 0)
        self.assertEqual(self.saved()["items"]["I02"]["pages"], [1])
        self.assertTrue(self.saved("R02").get("confirmed"))

    def test_confirm_for_one_report_only_confirms_that_report(self):
        self.sections()
        self.owner_file().write_text("R01:I02=p1\nconfirm R02\n", encoding="utf-8")
        _, lines, _ = self.sections()
        status = {line["report_id"]: line["status"] for line in lines}
        self.assertEqual(status, {"R01": "ok", "R02": "confirmed"})

    def test_a_standing_confirm_does_not_survive_a_relocate_but_a_confirm_given_with_it_does(self):
        # code review round 1 (2026-12-17): a relocate can change what is left without a section, the owner must see it
        self.sections()
        self.owner_file().write_text("R01:I02=p1\nconfirm R02\n", encoding="utf-8")
        _, lines, _ = self.sections("--relocate")
        status = {line["report_id"]: line["status"] for line in lines if line.get("step") != "relocate"}
        self.assertEqual(status["R02"], "needs_review")
        _, again, _ = self.sections("--relocate", "--confirm")
        self.assertEqual({line["report_id"]: line["status"] for line in again if line.get("step") != "relocate"}["R02"], "confirmed")

    def test_a_relocate_comments_out_the_standing_confirm_so_the_next_plain_run_does_not_confirm_the_new_map(self):
        # code review round 2 (2026-12-17)
        self.sections()
        self.owner_file().write_text("R01:I02=p1\nconfirm R02\n", encoding="utf-8")
        self.sections("--relocate")
        text = self.owner_file().read_text(encoding="utf-8")
        self.assertNotIn("\nconfirm R02", "\n" + text)
        self.assertIn("# cleared by --relocate: confirm R02", text)
        self.assertIn("R01:I02=p1", text)  # the choices of the owner stay
        _, lines, _ = self.sections()
        self.assertEqual({line["report_id"]: line["status"] for line in lines}["R02"], "needs_review")

    def test_the_example_of_the_template_for_one_report_is_a_line_the_file_accepts(self):
        # code review round 1 (2026-12-17): the template said `confirm R03:` and the parser refused that line
        template = ugs_driver._owner_template("R01:I05=7-12", 1)
        self.assertNotIn("confirm R03:", template)
        self.assertIn("confirm R03 for one report", template)

    def test_a_bad_line_of_the_owner_file_is_refused_naming_its_number_and_changes_nothing(self):
        self.sections()
        before = (self.work / "loop-1" / "R01" / "sections.json").read_text(encoding="utf-8")
        self.owner_file().write_text("# fine\nR01:I02=p999\n", encoding="utf-8")
        code, lines, _ = self.sections()
        self.assertEqual(code, 2)
        self.assertIn("line 2", lines[-1]["error"])
        self.owner_file().write_text("what is this\n", encoding="utf-8")
        code, lines, _ = self.sections()
        self.assertEqual((code, "line 1" in lines[-1]["error"]), (2, True))
        self.assertEqual((self.work / "loop-1" / "R01" / "sections.json").read_text(encoding="utf-8"), before)

    def test_a_command_line_choice_is_recorded_in_the_owner_file_and_replaces_the_line_of_the_same_item(self):
        self.sections()
        self.sections("--only", "R01", "--assign", "R01:I02=none")
        self.assertIn("R01:I02=none", self.owner_file().read_text(encoding="utf-8"))
        self.sections("--only", "R01", "--assign", "R01:I02=p1")
        text = self.owner_file().read_text(encoding="utf-8")
        active = [line for line in text.splitlines() if line.startswith("R01:I02=")]
        self.assertEqual(active, ["R01:I02=p1"])
        self.sections("--confirm", "--only", "R02")
        self.assertIn("confirm R02", self.owner_file().read_text(encoding="utf-8"))

    def test_a_dry_run_leaves_the_owner_file_alone(self):
        self.sections()
        before = self.owner_file().read_text(encoding="utf-8")
        self.sections("--dry-run", "--assign", "R01:I02=p1")
        self.assertEqual(self.owner_file().read_text(encoding="utf-8"), before)

    def test_the_refusal_of_the_run_names_the_owner_file_and_the_launcher_command_with_the_work_folder(self):
        _, lines, _ = self.run_all()
        error = lines[-1]["error"]
        self.assertIn("sections_owner.txt", error)
        self.assertIn("report-ugs-correction sections --work", error)
        self.assertIn(str(self.work), error)
        self.assertIn("--assign", error)

    def test_a_report_with_every_section_found_is_ok_and_not_asked_for(self):
        with patch("ugs_run.locate_sections", _every_item_on_every_page):
            _, lines, _ = self.sections("--only", "R02")
        self.assertEqual(lines[0]["status"], "ok")
        self.assertEqual(lines[0]["unresolved"], [])


class GpuBusyTests(unittest.TestCase):
    """gpu_busy reads nvidia-smi through an injected runner (R21): other programs only, by file name."""

    class Done:
        def __init__(self, stdout, returncode=0):
            self.stdout, self.returncode = stdout, returncode

    def test_the_model_server_is_allowed_and_another_program_is_named(self):
        output = "11, C:\\Fict\\ollama.exe\n12, C:\\Fict\\llama-server.exe\n13, C:\\Other\\python.exe\n"
        busy = ugs_driver.gpu_busy(run=lambda *a, **k: self.Done(output),
                                   allowed=["ollama.exe", "llama-server.exe"], timeout=5)
        self.assertEqual(busy, ["python.exe"])

    def test_no_program_gives_an_empty_list(self):
        busy = ugs_driver.gpu_busy(run=lambda *a, **k: self.Done(""), allowed=["ollama.exe"], timeout=5)
        self.assertEqual(busy, [])

    def test_no_nvidia_smi_or_a_timeout_gives_none(self):
        def missing(*a, **k):
            raise FileNotFoundError("nvidia-smi")

        def slow(*a, **k):
            raise ugs_driver.subprocess.TimeoutExpired("nvidia-smi", 5)
        self.assertIsNone(ugs_driver.gpu_busy(run=missing, allowed=[], timeout=5))
        self.assertIsNone(ugs_driver.gpu_busy(run=slow, allowed=[], timeout=5))
        self.assertIsNone(ugs_driver.gpu_busy(run=lambda *a, **k: self.Done("", 9), allowed=[], timeout=5))


class LoopModelsTests(unittest.TestCase):
    """Plan 35, owner 2026-12-07: the models of each loop are written once into loop-N/models.json so the annex can
    name the corrector and the auditor of every note. Fictitious tags only (R34)."""

    CONFIG = {"roles.grader": "role-grader", "roles.auditor": "role-auditor"}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def models(self, loop=1):
        return json.loads((self.tmp / ("loop-%d" % loop) / "models.json").read_text(encoding="utf-8"))

    def test_a_real_run_records_the_tag_of_each_role(self):
        ugs_driver.write_loop_models(self.tmp, 1, self.CONFIG, lambda role: "tag-of-" + role)
        self.assertEqual(self.models(), {"loop": 1,
                                         "corrector": {"role": "role-grader", "model": "tag-of-role-grader"},
                                         "auditor": {"role": "role-auditor", "model": "tag-of-role-auditor"}})

    def test_an_injected_run_records_the_role_names_and_no_tag(self):
        ugs_driver.write_loop_models(self.tmp, 1, self.CONFIG, None)
        data = self.models()
        self.assertEqual((data["corrector"]["role"], data["auditor"]["role"]), ("role-grader", "role-auditor"))
        self.assertIsNone(data["corrector"]["model"])
        self.assertIsNone(data["auditor"]["model"])

    def test_a_second_run_of_the_same_loop_keeps_the_file(self):
        ugs_driver.write_loop_models(self.tmp, 1, self.CONFIG, lambda role: "first")
        ugs_driver.write_loop_models(self.tmp, 1, self.CONFIG, lambda role: "second")
        self.assertEqual(self.models()["corrector"]["model"], "first")

    def test_each_loop_has_its_own_file(self):
        ugs_driver.write_loop_models(self.tmp, 1, self.CONFIG, lambda role: "one")
        ugs_driver.write_loop_models(self.tmp, 2, self.CONFIG, lambda role: "two")
        self.assertEqual((self.models(1)["auditor"]["model"], self.models(2)["auditor"]["model"]), ("one", "two"))

    def test_a_resolver_that_fails_writes_nothing_so_a_resume_can_try_again(self):
        # Review rounds 1 and 2: a lookup that fails must not abort the run, and must not store a null model for good.
        def failing(role):
            raise NotRun("unadopted", "daemon starting")
        ugs_driver.write_loop_models(self.tmp, 1, self.CONFIG, failing)
        self.assertFalse((self.tmp / "loop-1" / "models.json").exists())
        ugs_driver.write_loop_models(self.tmp, 1, self.CONFIG, lambda role: "later")
        self.assertEqual(self.models()["corrector"]["model"], "later")

    def test_a_loop_already_graded_gets_no_models_file(self):
        # Review round 1: the file would name the models adopted now, not the ones that graded.
        (self.tmp / "loop-1" / "R01").mkdir(parents=True)
        (self.tmp / "loop-1" / "R01" / "grade.json").write_text("{}", encoding="utf-8")
        ugs_driver.write_loop_models(self.tmp, 1, self.CONFIG, lambda role: "now")
        self.assertFalse((self.tmp / "loop-1" / "models.json").exists())

    def test_a_missing_role_key_is_named(self):
        with self.assertRaises(ugs_driver.DriverError) as raised:
            ugs_driver.write_loop_models(self.tmp, 1, {"roles.grader": "g"}, None)
        self.assertIn("roles.auditor", str(raised.exception))

    def test_an_injected_driver_run_writes_the_file(self):
        reports = self.tmp / "reports"
        reports.mkdir()
        make_report(reports / "student1.pdf", [{"text": "SCORE=9 Introduction text of the fictitious report."}])
        rubric = self.tmp / "rubric.json"
        rubric.write_text(json.dumps(RUBRIC), encoding="utf-8")
        buffer = io.StringIO()
        author = patch("ugs_driver.ugs_config.annotation_author", return_value="Fictitious Author")
        sleeper = patch("ugs_driver.time.sleep")
        with author, sleeper, contextlib.redirect_stdout(buffer):
            for argv in (["prepare", "--reports", str(reports), "--rubric", str(rubric), "--type", "lab_report"],
                         ["run", "--work", str(reports / "_correction"), "--reports", str(reports), "--loop", "1"]):
                ugs_driver.main(argv, call=FakeModel(), fetch=None, window=100000,
                                count=lambda text: len(text.split()))
        written = json.loads((reports / "_correction" / "loop-1" / "models.json").read_text(encoding="utf-8"))
        self.assertIsNone(written["corrector"]["model"])


class TestUtf8Streams(unittest.TestCase):
    """Measured 2026-12-07 on R01: a heading character outside cp1252 stopped a run that wrote to a file."""

    def _cp1252_stream(self):
        return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")

    def test_a_cp1252_stream_would_refuse_the_character_before_the_fix(self):
        stream = self._cp1252_stream()
        with self.assertRaises(UnicodeEncodeError):
            stream.write("a ≤ b")
            stream.flush()

    def test_the_streams_take_any_character_after_the_fix(self):
        stream = self._cp1252_stream()
        ugs_driver._utf8_streams([stream])
        stream.write("l’analyse ≤")
        stream.flush()
        self.assertEqual(stream.buffer.getvalue().decode("utf-8"), "l’analyse ≤")

    def test_a_stream_without_reconfigure_is_left_alone(self):
        ugs_driver._utf8_streams([object()])


if __name__ == "__main__":
    unittest.main()
