# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-06

"""
Tests of ugs_retry.py (2026-12-06, R01 acceptance, owner decision): `run --retry-blocked` reopens what a run left
blocked for a reason a rerun can lift. A record the resume would reuse (a not_run grade item, a figure with a
not_run criterion, a language page that did not run) is removed so the step does it again, the ledger lines are
opened, and the steps that depend on it are opened too. A flagged audit disagreement is a verdict, not a failure:
it stays flagged. Fictitious ids and codes only (R34); no model runs (R21).
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))
_LOOP_ENGINEER = SCRIPTS.parent.parent / "loop-engineer" / "scripts"
if _LOOP_ENGINEER.exists() and str(_LOOP_ENGINEER) not in sys.path:
    sys.path.insert(0, str(_LOOP_ENGINEER))

import ugs_language  # noqa: E402
import ugs_ledger  # noqa: E402
import ugs_retry  # noqa: E402
from ugs_bridge import NotRun  # noqa: E402
from ugs_text import StepContext  # noqa: E402

REPORT = "R01"


def _grade_record(item_id, status="rated", **extra):
    return dict({"item_id": item_id, "status": status, "audit": "agree" if status == "rated" else "not_run",
                 "flag": False}, **extra)


def _figure_record(figure_id, not_run=False):
    criteria = {"axis_titles": {"verdict": "pass", "reason": ""}}
    if not_run:
        criteria["legend"] = {"verdict": "not_run", "reason": "no_answer"}
    return {"figure_id": figure_id, "kind": "chart", "criteria": criteria}


class RetryFixture(unittest.TestCase):
    """A work folder with one report: items I01 and I02, figures F1 and F2, a language file of two pages."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.loop_dir = self.tmp / "loop-1" / REPORT
        self.loop_dir.mkdir(parents=True)
        text = ugs_ledger.new_ledger("fictitious")
        text = ugs_ledger.add_report(text, REPORT, ["I01", "I02"])
        text = ugs_ledger.add_figures(text, REPORT, ["F1", "F2"])
        for label in ("prepare", "grade I01", "grade I02", "language", "figures", "figure F1", "figure F2", "audit",
                      "assemble"):
            text = ugs_ledger.set_mark(text, REPORT, label, "x")
        ugs_ledger.write(self.ledger_path, text)

    @property
    def ledger_path(self):
        return self.tmp / "ledger.md"

    def mark(self, label, mark, note=None):
        ugs_ledger.write(self.ledger_path, ugs_ledger.set_mark(ugs_ledger.read(self.ledger_path), REPORT, label,
                                                               mark, note))

    def marks(self):
        return {line["label"]: line["mark"] for line in ugs_ledger.parse(ugs_ledger.read(self.ledger_path))
                if line["report_id"] == REPORT}

    def write(self, name, data):
        (self.loop_dir / name).write_text(json.dumps(data, indent=2), encoding="utf-8")

    def read(self, name):
        return json.loads((self.loop_dir / name).read_text(encoding="utf-8"))

    def snapshot(self):
        return {path.name: path.read_bytes() for path in [self.ledger_path, *self.loop_dir.iterdir()]}

    def reopen(self, steps=None, dry_run=False, report=REPORT):
        return ugs_retry.reopen_blocked(self.tmp, 1, report, steps, dry_run=dry_run)


class TestSectionRetry(RetryFixture):
    """Plan 41: the saved sections hold the owner's assignments, so a retry never deletes them."""

    def setUp(self):
        super().setUp()
        self.write("sections.json", {"headings": [], "items": {"I01": {"status": "ok", "pages": [1]},
                                                                "I02": {"status": "section_not_found"}}})

    def block(self, code):
        self.write("grade.json", {"report_id": REPORT, "loop": 1,
                                  "items": [_grade_record("I01"), _grade_record("I02", "not_run", validation=code)]})
        self.mark("grade I02", "!", code)

    def test_an_item_blocked_for_its_section_is_reopened_and_the_saved_sections_stay(self):
        for code in ("section_not_found", "section_conflict", "section_invalid", "section_too_large"):
            with self.subTest(code=code):
                (self.loop_dir / "sections.json").write_text('{"confirmed": true}', encoding="utf-8")
                self.block(code)
                self.reopen()
                self.assertEqual((self.loop_dir / "sections.json").read_text(encoding="utf-8"), '{"confirmed": true}')
                grade = json.loads((self.loop_dir / "grade.json").read_text(encoding="utf-8"))
                self.assertEqual([r["item_id"] for r in grade["items"]], ["I01"])  # the blocked record was removed

    def test_an_item_blocked_for_another_reason_keeps_the_saved_sections(self):
        self.block("evidence_missing")
        self.reopen()
        self.assertTrue((self.loop_dir / "sections.json").exists())

    def test_a_dry_run_keeps_the_saved_sections(self):
        self.block("section_not_found")
        self.reopen(dry_run=True)
        self.assertTrue((self.loop_dir / "sections.json").exists())


class TestGradeRetry(RetryFixture):

    def setUp(self):
        super().setUp()
        self.write("grade.json", {"report_id": REPORT, "loop": 1,
                                  "items": [_grade_record("I01"), _grade_record("I02", "not_run",
                                                                                validation="evidence_missing")]})
        self.mark("grade I02", "!", "evidence_missing")

    def test_a_not_run_item_is_removed_and_its_line_opened_and_the_rest_is_kept(self):
        result = self.reopen()
        self.assertEqual(result["grade"], ["I02"])
        self.assertEqual([r["item_id"] for r in self.read("grade.json")["items"]], ["I01"])
        marks = self.marks()
        self.assertEqual((marks["grade I01"], marks["grade I02"]), ("x", " "))

    def test_the_steps_that_depend_on_the_grade_are_opened_with_it(self):
        result = self.reopen()
        marks = self.marks()
        self.assertEqual((marks["audit"], marks["assemble"]), (" ", " "))
        self.assertTrue(result["audit"] and result["assemble"])

    def test_a_steps_filter_leaves_the_other_steps_alone(self):
        result = self.reopen(steps=["figures"])
        self.assertEqual(result["grade"], [])
        self.assertEqual(self.marks()["grade I02"], "!")
        self.assertEqual(len(self.read("grade.json")["items"]), 2)

    def test_the_cascade_stays_inside_the_chosen_steps(self):
        result = self.reopen(steps=["grade"])
        self.assertEqual(result["grade"], ["I02"])
        self.assertEqual((self.marks()["audit"], self.marks()["assemble"]), ("x", "x"))
        self.assertFalse(result["audit"] or result["assemble"])


class TestFiguresRetry(RetryFixture):

    def setUp(self):
        super().setUp()
        self.write("figures.json", {"report_id": REPORT, "figures": [_figure_record("F1"),
                                                                      _figure_record("F2", not_run=True)],
                                    "report_criteria": {}})
        self.mark("figure F2", "!", "not_run")

    def test_a_figure_with_a_not_run_criterion_is_removed_and_the_clean_one_kept(self):
        result = self.reopen()
        self.assertEqual(result["figures"], ["F2"])
        self.assertEqual([f["figure_id"] for f in self.read("figures.json")["figures"]], ["F1"])
        marks = self.marks()
        self.assertEqual((marks["figure F1"], marks["figure F2"], marks["figures"]), ("x", " ", " "))
        self.assertEqual(marks["assemble"], " ")

    def test_the_review_is_opened_with_a_figure_because_the_review_reads_the_figures(self):
        # review round 1 of plan 44: a done review stayed done while its figures changed under it
        self.mark("review", "x")
        self.reopen()
        self.assertEqual(self.marks()["review"], " ")

    def test_a_figures_line_blocked_without_a_record_is_opened(self):
        # `vision_not_ok` leaves no record to remove: the next run judges the figures once vision is validated.
        self.write("figures.json", {"report_id": REPORT, "figures": [_figure_record("F1"), _figure_record("F2")],
                                    "report_criteria": {}})
        self.mark("figure F2", "x")
        self.mark("figures", "!", "vision_not_ok")
        result = self.reopen()
        self.assertEqual(self.marks()["figures"], " ")
        self.assertEqual(result["figures"], [])
        self.assertEqual(len(self.read("figures.json")["figures"]), 2)


class TestLanguageRetry(RetryFixture):

    def test_the_pages_that_did_not_run_are_removed_and_the_answered_ones_kept(self):
        self.write("language.json", {"annotations": [], "rejected": 0, "not_run": [2], "pages": {
            "1": {"annotations": [], "rejected": 0, "not_run": False},
            "2": {"annotations": [], "rejected": 0, "not_run": True}}})
        self.mark("language", "!", "pages=1")
        result = self.reopen()
        self.assertEqual(result["language"], [2])
        self.assertEqual(sorted(self.read("language.json")["pages"]), ["1"])
        self.assertEqual((self.marks()["language"], self.marks()["assemble"]), (" ", " "))


class TestAuditRetry(RetryFixture):

    def test_a_blocked_audit_line_is_opened_and_no_record_is_removed(self):
        self.write("grade.json", {"report_id": REPORT, "loop": 1, "items": [
            _grade_record("I01", audit="disagree", flag=True, audit_reason="bad"), _grade_record("I02")]})
        self.mark("audit", "!", "flags=1")
        before = self.read("grade.json")
        result = self.reopen()
        self.assertTrue(result["audit"])
        self.assertEqual(self.marks()["audit"], " ")
        self.assertEqual(self.read("grade.json"), before)

    def test_the_review_is_reopened_with_the_audit_and_left_alone_when_nothing_upstream_opens(self):
        self.write("grade.json", {"report_id": REPORT, "loop": 1, "items": [_grade_record("I01"), _grade_record("I02")]})
        self.mark("review", "x")
        self.mark("audit", "!", "not_run=1")
        self.assertTrue(self.reopen()["review"])
        self.assertEqual(self.marks()["review"], " ")
        self.mark("review", "x")
        self.mark("audit", "x")
        self.assertFalse(self.reopen()["review"])
        self.assertEqual(self.marks()["review"], "x")

    def test_a_done_audit_line_with_a_disagreement_note_is_not_reopened(self):
        # Plan 35: a disagreement leaves the line done, so a retry has nothing to open there.
        self.write("grade.json", {"report_id": REPORT, "loop": 1, "items": [
            _grade_record("I01", audit="disagree", flag=True, audit_reason="bad"), _grade_record("I02")]})
        self.mark("audit", "x", "disagree=1")
        result = self.reopen()
        self.assertFalse(result["audit"])
        self.assertEqual(self.marks()["audit"], "x")

    def test_the_assemble_is_opened_with_the_audit_because_the_audit_can_change_a_grade(self):
        # R01 acceptance, 2026-12-06: the rerun of a blocked audit regraded I12 and left the totals and the annex
        # of the first assembly in place. An audit that runs can change a record, so the assemble follows it.
        self.mark("audit", "!", "flags=1")
        result = self.reopen()
        self.assertTrue(result["assemble"])
        self.assertEqual(self.marks()["assemble"], " ")

    def test_the_assemble_stays_settled_when_the_audit_is_outside_the_steps(self):
        self.mark("audit", "!", "flags=1")
        result = self.reopen(steps=["figures"])
        self.assertFalse(result["audit"] or result["assemble"])
        self.assertEqual((self.marks()["audit"], self.marks()["assemble"]), ("!", "x"))


class TestNothingToRetry(RetryFixture):

    def test_a_report_with_no_blocked_line_changes_nothing(self):
        self.write("grade.json", {"report_id": REPORT, "loop": 1, "items": [_grade_record("I01"),
                                                                           _grade_record("I02")]})
        before = self.snapshot()
        result = self.reopen()
        self.assertEqual(result, {"grade": [], "language": [], "figures": [], "audit": False, "review": False, "assemble": False})
        self.assertEqual(self.snapshot(), before)

    def test_an_unknown_report_changes_nothing_and_raises_nothing(self):
        before = self.snapshot()
        result = self.reopen(report="R99")
        self.assertEqual(result["grade"], [])
        self.assertEqual(self.snapshot(), before)

    def test_a_missing_result_file_is_not_an_error(self):
        self.mark("grade I02", "!", "evidence_missing")  # no grade.json at all
        result = self.reopen()
        self.assertEqual(result["grade"], ["I02"])
        self.assertEqual(self.marks()["grade I02"], " ")


class TestDryRun(RetryFixture):

    def test_a_dry_run_reports_the_same_plan_and_writes_nothing(self):
        self.write("grade.json", {"report_id": REPORT, "loop": 1, "items": [
            _grade_record("I01"), _grade_record("I02", "not_run", validation="evidence_missing")]})
        self.write("figures.json", {"report_id": REPORT, "figures": [_figure_record("F1", not_run=True)],
                                    "report_criteria": {}})
        self.mark("grade I02", "!", "evidence_missing")
        self.mark("figure F1", "!", "not_run")
        before = self.snapshot()
        planned = self.reopen(dry_run=True)
        self.assertEqual(self.snapshot(), before)
        real = self.reopen()
        self.assertEqual(planned, real)
        self.assertEqual((planned["grade"], planned["figures"]), (["I02"], ["F1"]))


class _ScriptedModel:
    """
    Purpose: a fake model call that answers from a script; an exception in the script is raised.
    Inputs: responses (list): one entry per call, a dict answer or an exception.
    Outputs: the answer of the next entry; `calls` counts the prompts sent.
    Raises: the scripted exception, when the entry is one.
    """

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def __call__(self, prompt, schema, images=None):
        self.calls += 1
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _language_ctx():
    """
    Purpose: a minimal StepContext for language_report, with no token counting needed.
    Inputs: none.
    Outputs: a StepContext whose prompt has the three slots of the language prompt.
    Raises: None.
    """
    return StepContext(prompts={"language": "{{LANGUAGE_TABLE}} {{SECTION}} {{LANGUAGE_OF_REPORT}}"},
                       schemas={"language": {}}, levels={}, window_tokens=1000, reserve_tokens=100,
                       count=lambda text: 1, grade_retries=0, audit_retries=0, min_word_len=3)


class TestLanguageRetryFromRealResult(RetryFixture):
    """The language.json is the FINAL result of language_report, not a hand-written file (R34: fictitious pages)."""

    def setUp(self):
        super().setUp()
        entries = [{"code": "SP", "label_fr": "Ortho", "label_en": "Spelling", "severity": "minor"}]
        model = _ScriptedModel([NotRun("unparsable", "Bad JSON"), {"findings": []}])
        final = ugs_language.language_report(["Page one", "Page two"], model, _language_ctx(), entries, "en")
        self.write("language.json", final)
        self.mark("language", "!", "pages=1")

    def test_only_the_page_that_did_not_run_is_removed_and_its_number_returned(self):
        result = self.reopen()
        self.assertEqual(result["language"], [1])
        self.assertEqual(sorted(self.read("language.json")["pages"]), ["2"])
        self.assertEqual(self.marks()["language"], " ")

    def test_a_language_file_without_pages_reports_its_not_run_pages_and_removes_nothing(self):
        # A file written before the final result kept `pages`: the whole step reruns, and the report says which pages.
        self.write("language.json", {"annotations": [], "rejected": 0, "not_run": [1]})
        result = self.reopen()
        self.assertEqual(result["language"], [1])
        self.assertEqual(self.read("language.json")["not_run"], [1])

    def test_a_rerun_sends_only_the_page_that_did_not_run(self):
        self.reopen()
        saved = self.read("language.json")
        existing = {int(number): record for number, record in saved.get("pages", {}).items()}
        entries = [{"code": "SP", "label_fr": "Ortho", "label_en": "Spelling", "severity": "minor"}]
        model = _ScriptedModel([{"findings": []}])
        ugs_language.language_report(["Page one", "Page two"], model, _language_ctx(), entries, "en",
                                     existing=existing)
        self.assertEqual(model.calls, 1)


if __name__ == "__main__":
    unittest.main()
