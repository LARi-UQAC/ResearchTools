# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

"""
Offline tests of ugs_run.py (Issue #104): the five steps of one report with every step function patched, a
fixture PDF and a temporary work folder. Fictitious data only (R34).
"""
import contextlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

# Put the parent folder of the test folder (scripts) on the path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Put the figure-review test folder on the path for _pdf_fixtures
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent / "figure-review" / "scripts" / "Test"))

import os
import ugs_revise
from ugs_run import run_report, load_or_locate_sections
from ugs_ledger import new_ledger, add_report, read
from ugs_bridge import NotRun
from _pdf_fixtures import make_report

MARKER = "SECRET MARKER SENTENCE of the report"


def grade_record(item_id="I01", status="rated", comment="ok", flag=False, audit="not_run"):
    return {"item_id": item_id, "status": status, "score": 10 if status == "rated" else None,
            "comment": comment, "evidence": [], "audit": audit, "flag": flag}


def grade_doc(*records):
    return {"report_id": "R01", "loop": 1, "items": list(records)}


FIGURES_DOC = {"report_id": "R01", "figures": [], "report_criteria": {}}
LANGUAGE_DOC = {"annotations": [], "rejected": 0, "not_run": []}
ASSEMBLE_DOC = {"report_id": "R01", "placed": 1, "not_found": 0, "duplicates": 0, "annex_pages": 1,
                "complete": True, "percent": 100.0}
SECTIONS_DOC = {"headings": [{"id": "S01", "page": 1, "line": 0, "level": 2, "title": "1 Item", "first_on_page": True}],
                "items": {"I01": {"status": "ok", "ranges": [{"start": "S01", "stop": "END"}], "pages": [1],
                                  "title_id": "S01", "title": "1 Item", "page": 1}}}


class TestRunReport(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.tmp_dir = Path(self.tmp)
        self.work_dir = self.tmp_dir / "work"
        self.work_dir.mkdir()
        self.pdf_path = self.tmp_dir / "report.pdf"
        make_report(self.pdf_path, [{"text": "text"}])
        pages_dir = self.work_dir / "R01" / "pages"
        pages_dir.mkdir(parents=True)
        (pages_dir / "p001.md").write_text("text on page 1", encoding="utf-8")
        self.rubric = {"assessment_type": "lab_report", "total_points": 10,
                       "items": [{"id": "I01", "title": "Item 1", "max_points": 10}]}
        self.ledger_path = self.work_dir / "ledger.md"
        self.ledger_path.write_text(add_report(new_ledger("Test Ledger"), "R01", ["I01"]), encoding="utf-8")
        fit = {key: {"value": 100} for key in ("max_long_edge", "photo_colors", "jpeg_quality")}
        self.services = {"rubric": self.rubric, "entries": [], "criteria_doc": {"extraction": fit}, "hints": {},
                         "vision_ok": True, "settings": {}}
        self.ctx = MagicMock()
        self.call = MagicMock()
        self.fetch = MagicMock()
        self.whole = patch("evidence_coverage.enabled", return_value=False)  # the behaviour of always; WholeReportTests turns it on
        self.whole.start()
        self.addCleanup(patch.stopall)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_it(self, **kwargs):
        args = {"work_dir": self.work_dir, "report_id": "R01", "loop": 1, "src_pdf": self.pdf_path,
                "call": self.call, "ctx": self.ctx, "services": self.services, "calibration_note": "",
                "fetch": self.fetch}
        args.update(kwargs)
        return run_report(**args)

    @contextlib.contextmanager
    def steps(self, grade=None, language=None, figures=None, audit=None, assemble=None):
        """Patch the five step functions; each answers a valid document unless one is given."""
        grade = grade if grade is not None else grade_doc(grade_record())
        with patch("ugs_run.grade_report") as g, patch("ugs_run.language_report") as lang, \
                patch("ugs_run.figures_report") as fig, patch("ugs_run.audit_report") as aud, \
                patch("ugs_run.assemble_report") as asm, patch("ugs_run.locate_sections") as loc, \
                patch("ugs_run.review_step.review_report", return_value={"counts": {"not_run": 0, "confirmed": 0}}) as rev:
            loc.return_value = SECTIONS_DOC
            g.return_value = grade
            lang.return_value = language if language is not None else LANGUAGE_DOC
            fig.return_value = figures if figures is not None else FIGURES_DOC
            # By default the audit answers the grade with every rated item audited and agreed.
            audited = dict(grade, items=[dict(item, audit="agree") if item.get("status") == "rated" else item
                                         for item in grade["items"]])
            aud.return_value = audit if audit is not None else audited
            asm.return_value = assemble if assemble is not None else ASSEMBLE_DOC
            yield {"grade": g, "language": lang, "figures": fig, "audit": aud, "assemble": asm, "locate": loc, "review": rev}

    def ledger(self):
        return read(self.ledger_path)

    def test_all_five_steps_run_and_the_ledger_is_marked(self):
        with self.steps():
            result = self.run_it()
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["steps"], {s: "done" for s in ("grade", "language", "figures", "audit", "review", "assemble")})
        text = self.ledger()
        for line in ("- [x] grade I01", "- [x] language", "- [x] figures", "- [x] audit", "- [x] review - problems=0", "- [x] assemble - pages=1"):
            self.assertIn(line, text)

    def test_the_grade_step_locates_the_sections_saves_them_and_grades_on_them(self):
        with self.steps() as m:
            self.run_it()
        self.assertEqual(m["locate"].call_count, 1)
        saved = json.loads((self.work_dir / "loop-1" / "R01" / "sections.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["items"]["I01"]["pages"], [1])
        self.assertEqual(m["grade"].call_args.kwargs["sections"], SECTIONS_DOC)
        self.assertEqual(m["audit"].call_args.kwargs["sections"], SECTIONS_DOC)

    def test_a_resume_reuses_the_saved_sections_and_does_not_call_the_model_for_them(self):
        folder = self.work_dir / "loop-1" / "R01"
        folder.mkdir(parents=True)
        (folder / "sections.json").write_text(json.dumps(SECTIONS_DOC), encoding="utf-8")
        with self.steps() as m:
            self.run_it()
        self.assertEqual(m["locate"].call_count, 0)
        self.assertEqual(m["grade"].call_args.kwargs["sections"], SECTIONS_DOC)

    def test_a_locate_that_cannot_run_stops_the_report_and_grades_nothing(self):
        with self.steps() as m:
            m["locate"].side_effect = NotRun("unreachable", "gone")
            with self.assertRaises(NotRun):
                self.run_it()
        self.assertEqual(m["grade"].call_count, 0)
        self.assertFalse((self.work_dir / "loop-1" / "R01" / "sections.json").exists())

    def test_vision_not_validated_blocks_the_figures_line_only(self):
        self.services["vision_ok"] = False
        with self.steps():
            result = self.run_it()
        self.assertEqual(result["steps"]["figures"], "blocked")
        self.assertEqual(result["steps"]["audit"], "done")
        self.assertIn("- [!] figures - vision_not_ok", self.ledger())

    def test_second_run_makes_no_model_call(self):
        with self.steps():
            self.run_it()
        with self.steps() as mocks:
            result = self.run_it()
        self.assertEqual(result["status"], "done")
        self.assertEqual(set(result["steps"].values()), {"skipped"})
        for mock in mocks.values():
            mock.assert_not_called()

    def test_a_call_per_step_is_used_when_a_map_is_given(self):
        calls = {step: MagicMock(name=step) for step in ("grade", "language", "figures", "audit")}
        with self.steps() as mocks:
            self.run_it(call=calls)
        self.assertIs(mocks["grade"].call_args[0][4], calls["grade"])
        self.assertIs(mocks["language"].call_args[0][1], calls["language"])
        self.assertIs(mocks["figures"].call_args[0][4], calls["figures"])
        self.assertIs(mocks["audit"].call_args[0][3], calls["audit"])

    def test_a_blocked_step_is_settled_and_not_run_again(self):
        with self.steps(grade=grade_doc(grade_record(status="not_run", comment="no_fit"))):
            self.run_it()
        with self.steps() as mocks:
            self.run_it()
        mocks["grade"].assert_not_called()

    def test_resume_continues_at_the_first_item_not_saved(self):
        self.rubric["items"].append({"id": "I02", "title": "Item 2", "max_points": 10})
        self.ledger_path.write_text(add_report(new_ledger("Test Ledger"), "R01", ["I01", "I02"]), encoding="utf-8")

        def interrupted(rubric, pages, report_id, loop, call, ctx, language, note, existing=None, on_item=None,
                        sections=None):
            on_item("I01", grade_record("I01"))
            raise NotRun("unreachable", "the daemon went away")

        with self.steps() as mocks:
            mocks["grade"].side_effect = interrupted
            with self.assertRaises(NotRun):
                self.run_it()
        partial = json.loads((self.work_dir / "loop-1" / "R01" / "grade.json").read_text(encoding="utf-8"))
        self.assertEqual([i["item_id"] for i in partial["items"]], ["I01"])
        text = self.ledger()
        self.assertIn("- [x] grade I01", text)
        self.assertIn("- [ ] grade I02", text)

        both = grade_doc(grade_record("I01"), grade_record("I02"))
        with self.steps(grade=both) as mocks:
            result = self.run_it()
        existing = mocks["grade"].call_args[0][8]
        self.assertEqual([i["item_id"] for i in existing["items"]], ["I01"])
        self.assertEqual(result["steps"]["grade"], "done")
        self.assertIn("- [x] grade I02", self.ledger())

    def test_unreachable_leaves_the_step_open_and_propagates(self):
        with self.steps() as mocks:
            mocks["grade"].side_effect = NotRun("unreachable", "Model down")
            with self.assertRaises(NotRun):
                self.run_it()
        self.assertIn("- [ ] grade I01", self.ledger())
        mocks["language"].assert_not_called()

    def test_not_run_item_is_marked_blocked(self):
        with self.steps(grade=grade_doc(grade_record(status="not_run", comment="no_fit", flag=True))):
            result = self.run_it()
        self.assertIn("- [!] grade I01 - no_fit", self.ledger())
        self.assertEqual(result["steps"]["grade"], "blocked")

    def test_a_not_run_comment_that_is_not_a_code_never_reaches_the_ledger(self):
        with self.steps(grade=grade_doc(grade_record(status="not_run", comment=MARKER))):
            self.run_it()
        self.assertNotIn("SECRET", self.ledger())
        self.assertIn("- [!] grade I01 - not_run", self.ledger())

    def test_figure_lines_are_added_and_marked(self):
        record = {"figure_id": "F01", "page": 1, "rect": [0, 0, 10, 10], "file": "f01.png", "kind": "chart",
                  "criteria": {"c1": {"verdict": "pass", "reason": "ok"}}}
        blocked = {"figure_id": "F02", "page": 1, "rect": [0, 0, 10, 10], "file": "f02.png", "kind": "chart",
                   "criteria": {"c1": {"verdict": "not_run", "reason": "x"}}}
        with self.steps(figures={"report_id": "R01", "figures": [record, blocked], "report_criteria": {}}):
            self.run_it()
        text = self.ledger()
        self.assertEqual(text.count("figure F01"), 1)
        self.assertIn("- [x] figure F01", text)
        self.assertIn("- [!] figure F02 - not_run", text)
        saved = json.loads((self.work_dir / "loop-1" / "R01" / "figures.json").read_text(encoding="utf-8"))
        self.assertEqual([f["figure_id"] for f in saved["figures"]], ["F01", "F02"])

    def test_figures_resume_passes_the_saved_figures_by_id(self):
        loop_dir = self.work_dir / "loop-1" / "R01"
        loop_dir.mkdir(parents=True)
        saved = {"report_id": "R01", "report_criteria": {},
                 "figures": [{"figure_id": "F01", "criteria": {}}]}
        (loop_dir / "figures.json").write_text(json.dumps(saved), encoding="utf-8")
        with self.steps() as mocks:
            self.run_it()
        existing = mocks["figures"].call_args[0][9]
        self.assertEqual(list(existing), ["F01"])

    def test_a_disagreement_leaves_the_audit_line_done_with_its_count(self):
        # Plan 35, owner 2026-12-07: a disagreement must not stop a note. The auditor's own note sits beside the
        # corrector's and the professor decides, so the line is done and the count is only a note.
        flagged = grade_doc(grade_record(audit="disagree", flag=True))
        with self.steps(audit=flagged):
            result = self.run_it()
        self.assertIn("- [x] audit - disagree=1", self.ledger())
        self.assertNotIn("- [!] audit", self.ledger())
        self.assertEqual(result["steps"]["audit"], "done")

    def test_a_rated_item_whose_audit_did_not_run_blocks_the_audit_line_with_a_count(self):
        # Plan 34 follow-up (owner, 2026-12-06): an unaudited item is not a finished audit.
        unaudited = grade_doc(grade_record(audit="not_run", flag=False))
        with self.steps(audit=unaudited):
            result = self.run_it()
        self.assertIn("- [!] audit - not_run=1", self.ledger())
        self.assertEqual(result["steps"]["audit"], "blocked")

    def test_an_item_that_was_never_rated_is_not_counted_as_unaudited(self):
        # Control: a grade that did not run has nothing to audit, its audit is not_run by design.
        blocked_grade = grade_doc(grade_record(item_id="I01", status="not_run", audit="not_run"),
                                  grade_record(item_id="I02", audit="agree"))
        with self.steps(audit=blocked_grade):
            result = self.run_it()
        self.assertEqual(result["steps"]["audit"], "done")
        self.assertIn("- [x] audit", self.ledger())

    def test_an_unaudited_item_still_blocks_a_line_that_also_has_a_disagreement(self):
        mixed = grade_doc(grade_record(item_id="I01", audit="disagree", flag=True),
                          grade_record(item_id="I02", audit="not_run"))
        with self.steps(audit=mixed):
            result = self.run_it()
        self.assertIn("- [!] audit - not_run=1 disagree=1", self.ledger())
        self.assertEqual(result["steps"]["audit"], "blocked")

    def test_a_grade_that_did_not_run_is_not_counted_as_an_audit_disagreement(self):
        # R05 of a real batch: the item I11 was not graded (evidence_missing) and its record carries a flag. Its own
        # grade line is already blocked; the audit line must not call it an auditor disagreement.
        not_graded = grade_record(item_id="I01", status="not_run", audit="not_run", flag=True)
        flagged = grade_record(item_id="I02", audit="disagree", flag=True)
        with self.steps(audit=grade_doc(not_graded, flagged)):
            self.run_it()
        self.assertIn("- [x] audit - disagree=1", self.ledger())

    def test_only_a_not_graded_item_leaves_the_audit_line_done(self):
        not_graded = grade_record(item_id="I01", status="not_run", audit="not_run", flag=True)
        audited = grade_record(item_id="I02", audit="agree")
        with self.steps(audit=grade_doc(not_graded, audited)):
            result = self.run_it()
        self.assertEqual(result["steps"]["audit"], "done")

    def test_the_audit_rewrites_the_saved_grade(self):
        flagged = grade_doc(grade_record(audit="disagree", flag=True))
        with self.steps(audit=flagged):
            self.run_it()
        saved = json.loads((self.work_dir / "loop-1" / "R01" / "grade.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["items"][0]["audit"], "disagree")

    def test_ordinary_error_blocks_the_step_and_stops_the_report(self):
        with self.steps() as mocks:
            mocks["language"].side_effect = ValueError("Something went wrong")
            result = self.run_it()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["steps"]["language"], "blocked")
        self.assertEqual(result["steps"]["figures"], "skipped")
        mocks["figures"].assert_not_called()
        self.assertIn("- [!] language - error=ValueError", self.ledger())

    def test_a_failed_report_names_the_exception_type_and_the_place_but_not_its_message(self):
        with self.steps() as mocks:
            mocks["language"].side_effect = ValueError(MARKER)
            result = self.run_it()
        self.assertEqual(result["error"]["type"], "ValueError")
        self.assertRegex(result["error"]["where"], r"^[A-Za-z0-9_]+\.py:\d+$")
        self.assertNotIn("SECRET", json.dumps(result))

    def test_a_report_that_ends_done_has_no_error_key(self):
        with self.steps():
            result = self.run_it()
        self.assertNotIn("error", result)

    def test_an_ordinary_error_in_the_grade_step_marks_the_first_open_grade_line(self):
        with self.steps() as mocks:
            mocks["grade"].side_effect = KeyError("rubric")
            result = self.run_it()
        self.assertEqual(result["steps"]["grade"], "blocked")
        self.assertIn("- [!] grade I01 - error=KeyError", self.ledger())

    def test_loop_two_writes_into_its_own_folder_and_keeps_loop_one(self):
        with self.steps():
            self.run_it()
        loop_one = (self.work_dir / "loop-1" / "R01" / "grade.json").read_text(encoding="utf-8")
        # a new loop reopens the ledger, as the driver does
        self.ledger_path.write_text(add_report(new_ledger("Test Ledger"), "R01", ["I01"]), encoding="utf-8")
        with self.steps():
            self.run_it(loop=2)
        self.assertTrue((self.work_dir / "loop-2" / "R01" / "grade.json").exists())
        self.assertEqual((self.work_dir / "loop-1" / "R01" / "grade.json").read_text(encoding="utf-8"), loop_one)

    def test_marker_sentence_never_reaches_the_ledger(self):
        with self.steps(grade=grade_doc(grade_record(comment=MARKER))):
            self.run_it()
        self.assertNotIn("SECRET", self.ledger())

    def test_returned_summary_holds_no_report_text(self):
        with self.steps(grade=grade_doc(grade_record(comment=MARKER))):
            result = self.run_it()
        self.assertNotIn("SECRET", str(result))
        self.assertEqual(set(result), {"report_id", "status", "steps"})

    @patch("ugs_run.figure_check.check_report", return_value={"pages": {}, "added": [], "complete": True, "counts": {"not_run": 0}})
    def test_figure_step_passes_element_records_to_figures_report(self, _check):
        records = [{"element_id": "F01", "element_type": "figure", "page": 1,
                    "rect": [72.0, 100.0, 500.0, 300.0], "file": "F01.png", "title": None, "legend": "",
                    "notes": [], "caption": "Figure 1: A fictitious plant.", "markdown": None}]
        (self.work_dir / "R01" / "elements.json").write_text(json.dumps(records), encoding="utf-8")
        with self.steps() as mocks:
            self.run_it()
        self.assertEqual(mocks["figures"].call_args.kwargs["elements"], records)

    @patch("ugs_run.figure_check.check_report", return_value={"pages": {}, "added": [], "complete": True, "counts": {"not_run": 0}})
    def test_figure_step_reads_prepared_figures_folder(self, _check):
        (self.work_dir / "R01" / "elements.json").write_text("[]", encoding="utf-8")
        with self.steps() as mocks:
            self.run_it()
        report_dir = mocks["figures"].call_args.args[1]
        self.assertEqual(report_dir, self.work_dir / "R01")
        self.assertNotEqual(report_dir, self.work_dir / "loop-1" / "R01")

    def write_elements(self, records):
        (self.work_dir / "R01" / "elements.json").write_text(json.dumps(records), encoding="utf-8")

    @staticmethod
    def check_doc(added=(), not_run=0):
        return {"pages": {}, "added": list(added), "complete": not_run == 0,
                "counts": {"pages_done": 1, "not_run": not_run, "added": len(added), "duplicates": 0, "ignored": 0, "unconfirmed": 0}}

    def test_the_figure_check_runs_first_and_its_pictures_join_the_element_list_the_figures_step_gets(self):
        found = {"element_id": "F01", "element_type": "figure", "page": 1, "rect": [1, 2, 3, 4], "title": None}
        added = {"element_id": "F-uv01", "element_type": "figure", "page": 1, "rect": [5, 6, 7, 8], "title": None,
                 "found_by": "vision", "file": "untitled/F-uv01.png"}
        self.write_elements([found])
        with patch("ugs_run.figure_check.check_report", return_value=self.check_doc([added])) as check, \
                patch("ugs_run.report_prepare.classify_added_elements", side_effect=lambda *args: args[3]) as rules, self.steps() as mocks:
            result = self.run_it()
        self.assertEqual(rules.call_args.args[3], [added])  # the rules of the preparation see only the new pictures
        self.assertEqual(result["steps"]["figures"], "done")
        self.assertEqual(check.call_args.args[1], [found])
        self.assertEqual(check.call_args.args[2], [1])
        self.assertEqual(mocks["figures"].call_args.kwargs["elements"], [found, added])
        saved = json.loads((self.work_dir / "R01" / "elements.json").read_text(encoding="utf-8"))
        self.assertEqual([record["element_id"] for record in saved], ["F01", "F-uv01"])
        state = json.loads((self.work_dir / "loop-1" / "R01" / "figure_check.json").read_text(encoding="utf-8"))
        self.assertEqual(state["counts"]["added"], 1)

    def test_a_page_the_model_could_not_check_blocks_the_figures_line_by_name_and_the_figures_are_not_judged(self):
        self.write_elements([])
        with patch("ugs_run.figure_check.check_report", return_value=self.check_doc(not_run=2)), self.steps() as mocks:
            result = self.run_it()
        self.assertEqual(result["steps"]["figures"], "blocked")
        self.assertIn("- [!] figures - figure_check=2", self.ledger())
        self.assertEqual(mocks["figures"].call_count, 0)
        self.assertEqual(result["steps"]["audit"], "done")

    def test_the_figure_check_is_not_run_without_a_validated_vision_role_or_an_element_file(self):
        with patch("ugs_run.figure_check.check_report") as check, self.steps():
            self.run_it()  # no elements.json
            self.write_elements([])
            self.services["vision_ok"] = False
            self.run_it(loop=2)
        self.assertEqual(check.call_count, 0)

    def test_a_resume_gives_the_saved_state_and_a_picture_already_in_the_list_is_not_added_twice(self):
        added = {"element_id": "F-uv01", "element_type": "figure", "page": 1, "rect": [5, 6, 7, 8], "title": None, "found_by": "vision"}
        self.write_elements([added])
        folder = self.work_dir / "loop-1" / "R01"
        folder.mkdir(parents=True)
        (folder / "figure_check.json").write_text(json.dumps(self.check_doc([added])), encoding="utf-8")
        with patch("ugs_run.figure_check.check_report", return_value=self.check_doc([added])) as check, self.steps() as mocks:
            self.run_it()
        self.assertEqual(check.call_args.kwargs["state"]["added"], [added])
        self.assertEqual(mocks["figures"].call_args.kwargs["elements"], [added])

    def test_a_picture_the_rules_made_a_table_image_is_written_as_that_and_not_added_again_on_a_resume(self):
        raw = {"element_id": "F-uv01", "vision_id": "F-uv01", "element_type": "figure", "page": 1, "rect": [5, 6, 7, 8], "title": None}
        settled = dict(raw, element_id="T-iv01", element_type="table_image", file="untitled/T-iv01.png")
        self.write_elements([])
        with patch("ugs_run.figure_check.check_report", return_value=self.check_doc([raw])), \
                patch("ugs_run.report_prepare.classify_added_elements", return_value=[settled]) as rules, self.steps():
            self.run_it()
            self.run_it(loop=2)
        saved = json.loads((self.work_dir / "R01" / "elements.json").read_text(encoding="utf-8"))
        self.assertEqual([(r["element_id"], r["element_type"]) for r in saved], [("T-iv01", "table_image")])
        self.assertEqual(rules.call_count, 1)  # the second run finds the picture already in the list by its vision id

    def test_the_excluded_pages_are_not_checked_and_every_other_page_is(self):
        make_report(self.pdf_path, [{"text": "cover"}, {"text": "body"}, {"text": "more"}])
        pages_dir = self.work_dir / "R01" / "pages"
        for number in (2, 3):
            (pages_dir / f"p{number:03d}.md").write_text(f"text {number}", encoding="utf-8")
        (self.work_dir / "R01" / "report_meta.json").write_text(json.dumps({"language": "fr", "excluded_pages": [{"page": 1, "reason": "cover"}],
                                                                              "front_roles": {"body_start": 1}}), encoding="utf-8")
        self.write_elements([])
        with patch("ugs_run.figure_check.check_report", return_value=self.check_doc()) as check, self.steps():
            self.run_it()
        self.assertEqual(check.call_args.args[2], [2, 3])

    def test_the_lines_of_a_contents_block_on_a_content_page_are_not_sent_to_the_language_step(self):
        # Owner, 2026-12-18: half a page of contents above the text is not the student's writing.
        (self.work_dir / "R01" / "pages" / "p001.md").write_text(
            "Title\nContents\n1 Intro ..... 2\n2 Method ..... 4\nThe report begins here.", encoding="utf-8")
        (self.work_dir / "R01" / "report_meta.json").write_text(json.dumps({
            "language": "fr", "excluded_pages": [],
            "front_roles": {"body_start": 1, "inline_contents": {"1": {"first": "Contents", "last": "2 Method ..... 4"}}}}),
            encoding="utf-8")
        with self.steps() as mocks:
            self.run_it()
        sent = mocks["language"].call_args.args[0]
        self.assertEqual(sent[0].split("\n"), ["Title", "", "", "", "The report begins here."])

    def test_a_page_without_a_contents_block_reaches_the_language_step_whole(self):
        with self.steps() as mocks:
            self.run_it()
        self.assertEqual(mocks["language"].call_args.args[0], ["text on page 1"])

    def test_a_step_that_raised_is_retried_on_resume(self):
        with self.steps() as mocks:
            mocks["audit"].side_effect = TypeError("Something went wrong")
            first = self.run_it()
        self.assertEqual(first["status"], "failed")
        self.assertIn("- [!] audit - error=TypeError", self.ledger())
        order = []
        grade = grade_doc(grade_record(audit="agree"))
        with self.steps() as mocks:
            mocks["audit"].side_effect = lambda *args, **kwargs: (order.append("audit"), grade)[1]
            mocks["assemble"].side_effect = lambda *args, **kwargs: (order.append("assemble"), ASSEMBLE_DOC)[1]
            second = self.run_it()
        self.assertEqual(second["status"], "done")
        self.assertEqual(order, ["audit", "assemble"])
        self.assertIn("- [x] audit", self.ledger())

    def test_the_review_line_is_added_to_an_older_ledger_and_marked(self):
        text = self.ledger().replace("- [ ] review\n", "")
        self.ledger_path.write_text(text, encoding="utf-8")
        self.assertNotIn("review", text)
        with self.steps():
            result = self.run_it()
        self.assertEqual(result["status"], "done")
        self.assertIn("- [x] review - problems=0", self.ledger())

    def test_a_review_with_a_unit_not_run_blocks_its_line_and_is_not_asked_again_by_a_plain_resume(self):
        with self.steps() as mocks:
            mocks["review"].return_value = {"counts": {"not_run": 2, "confirmed": 1}}
            first = self.run_it()
        self.assertEqual(first["steps"]["review"], "blocked")
        self.assertIn("- [!] review - not_run=2", self.ledger())

    def test_a_bad_language_stops_only_its_report(self):
        self.ledger_path.write_text(
            add_report(add_report(new_ledger("Test Ledger"), "R01", ["I01"]), "R02", ["I01"]), encoding="utf-8")
        pages_dir = self.work_dir / "R02" / "pages"
        pages_dir.mkdir(parents=True)
        (pages_dir / "p001.md").write_text("text on page 1", encoding="utf-8")
        (self.work_dir / "R01" / "report_meta.json").write_text(json.dumps({"language": "xx"}), encoding="utf-8")
        with self.steps() as mocks:
            bad = self.run_it()
            good = self.run_it(report_id="R02")
        self.assertEqual(bad["status"], "failed")
        self.assertIn("language", bad["reason"])
        self.assertIn("report_meta.json", bad["reason"])
        self.assertEqual(good["status"], "done")
        self.assertEqual(mocks["grade"].call_count, 1)

    def test_undecidable_language_fails_only_its_report(self):
        self.services["hints"] = {"fr": ["le", "la", "les"], "en": ["the", "and", "of"]}
        self.ledger_path.write_text(
            add_report(add_report(new_ledger("Test Ledger"), "R01", ["I01"]), "R02", ["I01"]), encoding="utf-8")
        (self.work_dir / "R01" / "pages" / "p001.md").write_text("zzz qqq xyzzy", encoding="utf-8")
        pages_dir = self.work_dir / "R02" / "pages"
        pages_dir.mkdir(parents=True)
        (pages_dir / "p001.md").write_text("the report of the fictive lab and the results", encoding="utf-8")
        with self.steps() as mocks:
            bad = self.run_it()
            good = self.run_it(report_id="R02")
        self.assertEqual(bad["status"], "failed")
        self.assertEqual(bad["reason"], "R01: language undecidable")
        self.assertNotIn("zzz", str(bad))
        self.assertEqual(good["status"], "done")
        self.assertEqual(mocks["grade"].call_count, 1)

    def test_report_without_pages_fails_only_itself(self):
        self.ledger_path.write_text(
            add_report(add_report(new_ledger("Test Ledger"), "R01", ["I01"]), "R02", ["I01"]), encoding="utf-8")
        shutil.rmtree(self.work_dir / "R01" / "pages")
        pages_dir = self.work_dir / "R02" / "pages"
        pages_dir.mkdir(parents=True)
        (pages_dir / "p001.md").write_text("text on page 1", encoding="utf-8")
        with self.steps() as mocks:
            bad = self.run_it()
            good = self.run_it(report_id="R02")
        self.assertEqual(bad["status"], "failed")
        self.assertEqual(bad["reason"], "R01: pages missing")
        self.assertEqual(set(bad["steps"].values()), {"skipped"})
        self.assertEqual(good["status"], "done")
        self.assertEqual(mocks["grade"].call_count, 1)


class WholeReportTests(unittest.TestCase):
    """Owner, 2026-12-27: with grade.whole_report no part of the report stays outside the grading."""
    setUp, tearDown, run_it, steps, ledger = (getattr(TestRunReport, name) for name in ("setUp", "tearDown", "run_it", "steps", "ledger"))

    def whole_run(self, grade, **patches):
        self.whole.stop()
        self.ctx.prompts = {"evidence_note": "EVIDENCE NOTE"}
        with self.steps(grade=grade) as m, patch("evidence_coverage.enabled", return_value=True), \
                patch("ugs_revise.describe_pictures", return_value={"notes": {}, "missing": {}}) as pictures, \
                patch("evidence_coverage.search_whole_report", side_effect=lambda item, record, *rest: record) as search:
            result = self.run_it()
        return m, pictures, search, result

    def test_pictures_are_described_the_rest_is_searched_and_the_check_is_saved(self):
        m, pictures, search, result = self.whole_run(grade_doc(dict(grade_record(), pages_sent=[1])))
        self.assertEqual(result["status"], "done")
        self.assertEqual((pictures.call_count, search.call_count), (1, 1))
        self.assertIn("EVIDENCE NOTE", m["grade"].call_args.args[7])
        saved = json.loads((self.work_dir / "loop-1" / "R01" / "evidence_coverage.json").read_text(encoding="utf-8"))
        self.assertTrue(saved["complete"])
        self.assertEqual(saved["characters"]["unread"], 0)

    def test_a_part_that_was_never_sent_blocks_the_audit(self):
        m, _, _, result = self.whole_run(grade_doc(dict(grade_record(), pages_sent=[])))
        self.assertEqual(result["steps"]["audit"], "blocked")
        self.assertEqual(m["audit"].call_count, 0)
        self.assertIn("- [!] audit - unread=14", self.ledger())


class SectionsCarryForwardTests(unittest.TestCase):
    """Review round 1 (2026-12-07): a new loop reads the sections of the earlier one, with the owner's choices."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work, True)
        self.calls = []
        patcher = patch("ugs_run.locate_sections", lambda *args: self.calls.append(1) or SECTIONS_DOC)
        patcher.start()
        self.addCleanup(patcher.stop)

    def folder(self, loop):
        path = self.work / f"loop-{loop}" / "R01"
        path.mkdir(parents=True)
        return path

    def load(self, loop_dir):
        return load_or_locate_sections(loop_dir, "R01", {"items": []}, ["page"], lambda prompt, schema: {},
                                       MagicMock(emit=None))

    def test_a_new_loop_takes_the_sections_of_the_previous_one_and_asks_the_model_nothing(self):
        saved = dict(SECTIONS_DOC, confirmed=True)
        (self.folder(1) / "sections.json").write_text(json.dumps(saved), encoding="utf-8")
        loop_two = self.folder(2)
        self.assertEqual(self.load(loop_two), saved)
        self.assertEqual(self.calls, [])
        self.assertEqual(json.loads((loop_two / "sections.json").read_text(encoding="utf-8")), saved)

    def test_the_nearest_earlier_loop_that_has_the_file_is_used(self):
        saved = dict(SECTIONS_DOC, confirmed=True)
        (self.folder(1) / "sections.json").write_text(json.dumps(saved), encoding="utf-8")
        self.folder(2)
        self.assertEqual(self.load(self.folder(3)), saved)
        self.assertEqual(self.calls, [])

    def test_the_first_loop_locates_and_the_loop_after_it_takes_that_file(self):
        self.load(self.folder(1))
        self.load(self.folder(2))
        self.assertEqual(len(self.calls), 1)

    def test_a_loop_with_no_earlier_file_locates(self):
        self.load(self.folder(2))
        self.assertEqual(len(self.calls), 1)


class ContentPassWiringTests(unittest.TestCase):
    """Owner 2026-12-17: a saved report whose uncovered pages were never read by their text gets that question once, and a
    report already asked is left alone."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work, True)
        self.calls = []
        doc = {"headings": [], "items": {"I01": {"status": "ok", "ranges": [], "pages": [1], "title_id": None, "title": "", "page": 1,
                                                  "how": "user"}},
               "uncovered": {"pages": [2], "headings": [], "suggestions": [], "attached": []}}
        self.loop = self.work / "loop-1" / "R01"
        self.loop.mkdir(parents=True)
        (self.loop / "sections.json").write_text(json.dumps(doc), encoding="utf-8")
        patcher = patch("ugs_run.locate_uncovered_pages", lambda found, *args: self.calls.append(1) or dict(
            found, uncovered=dict(found["uncovered"], content_pass=True)))
        patcher.start()
        self.addCleanup(patcher.stop)

    def load(self):
        return load_or_locate_sections(self.loop, "R01", {"items": []}, ["p1", "p2"], lambda prompt, schema: {},
                                       MagicMock(emit=None), [1, 2])

    def test_a_saved_report_without_the_content_pass_gets_it_once(self):
        self.load()
        self.load()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(json.loads((self.loop / "sections.json").read_text(encoding="utf-8"))["uncovered"]["content_pass"])


class HeadingCheckWiringTests(unittest.TestCase):
    """Owner 2026-12-17: the headings are checked against the PDF once, when the sections are located, and the report is kept."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work, True)
        self.loop = self.work / "loop-1" / "R01"
        self.loop.mkdir(parents=True)
        self.calls = []
        import ugs_sections
        fake = lambda rubric, pages, call, ctx, headings=None: {  # noqa: E731 - the locate question itself is not under test
            "headings": ugs_sections.build_headings(pages) if headings is None else headings, "items": {}}
        patcher = patch("ugs_run.locate_sections", fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def check(self, headings, pages):
        self.calls.append((len(headings), len(pages)))
        return [], {"layout": 0, "asked": 1, "dropped": [{"page": 1, "title": "x"}], "added": [], "unplaced": [], "unanswered": 0,
                    "no_text_layer": False}

    def load(self, check):
        return load_or_locate_sections(self.loop, "R01", {"items": []}, ["## 1 Intro\nbody", "body"],
                                       lambda prompt, schema: {}, MagicMock(emit=None), None, check)

    def test_the_checked_headings_are_used_and_the_report_is_saved_once(self):
        found = self.load(self.check)
        self.assertEqual(self.calls, [(1, 2)])
        self.assertEqual(found["headings"], [])  # the check dropped the only heading, so the report has none
        self.assertEqual(found["heading_check"]["dropped"], [{"page": 1, "title": "x"}])
        self.load(self.check)
        self.assertEqual(len(self.calls), 1)  # the saved file is read, the check does not run again

    def test_without_a_check_the_headings_of_the_page_text_stand_and_no_report_is_saved(self):
        found = self.load(None)
        self.assertEqual(len(found["headings"]), 1)
        self.assertNotIn("heading_check", found)


class AtomicStepWriteTest(unittest.TestCase):
    """Plan 30 Task 1: a step's JSON write is atomic; a crash before the replace keeps the previous complete file."""

    def test_a_crash_before_the_replace_keeps_the_previous_file(self):
        import ugs_run
        folder = Path(tempfile.mkdtemp())
        path = folder / "grade.json"
        ugs_run._write_json(path, {"v": 1})
        before = path.read_bytes()
        with patch("os.replace", side_effect=OSError("crash")):
            with self.assertRaises(OSError):
                ugs_run._write_json(path, {"v": 2})
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["grade.json"])



PREVIOUS_ITEM = {"item_id": "I01", "status": "rated", "score": 5, "comment": "ok", "evidence": [], "audit": "agree",
                 "flag": False, "elements": [{"element": "a", "verdict": "present", "effective": "present"},
                                              {"element": "b", "verdict": "absent", "effective": "absent"}]}
REVISED = {"report_id": "R01", "loop": 2, "items": [dict(PREVIOUS_ITEM, score=10, revision="revised")]}


class TestRevisionLoop(TestRunReport):
    """Plan 48 (owner, 2026-12-18): from loop 2 the grade step revises the previous loop, the audit reads the pages the
    reviser read, and the language, figures and review outputs of the previous loop are carried over when they are
    complete and not older than the element list."""

    def setUp(self):
        super().setUp()
        self.previous = self.work_dir / "loop-1" / "R01"
        self.previous.mkdir(parents=True)
        (self.previous / "grade.json").write_text(json.dumps(grade_doc(PREVIOUS_ITEM)), encoding="utf-8")
        self.settings = {"enabled": True, "page_margin": 2, "max_pictures_per_page": 3}

    @contextlib.contextmanager
    def revision(self, enabled=True):
        settings = dict(self.settings, enabled=enabled)
        with patch("ugs_revise.load_settings", return_value=settings), \
                patch("ugs_revise.revise_report", return_value=REVISED) as rev, \
                patch("ugs_revise.describe_pictures", return_value={"notes": {}, "missing": {}}) as pic:
            yield {"revise": rev, "pictures": pic}

    def carried_files(self, with_review=True):
        (self.previous / "language.json").write_text(json.dumps({"pages": {}, "not_run": []}), encoding="utf-8")
        (self.previous / "figures.json").write_text(json.dumps({"report_id": "R01", "figures": [], "report_criteria": {}}),
                                                     encoding="utf-8")
        (self.previous / "figure_check.json").write_text(json.dumps({"complete": True, "counts": {"not_run": 0}}), encoding="utf-8")
        if with_review:
            (self.previous / "review.json").write_text(json.dumps(
                {"counts": {"not_run": 0, "confirmed": 2}, "items": {"I01": {"status": "done", "fingerprint": "loop1"}}}),
                encoding="utf-8")

    def test_loop_2_revises_instead_of_grading_again(self):
        audited = dict(REVISED, items=[dict(REVISED["items"][0], audit="agree")])
        with self.steps(audit=audited) as m, self.revision() as r:
            result = self.run_it(loop=2)
        self.assertEqual(result["status"], "done")
        self.assertEqual(m["grade"].call_count, 0)
        self.assertEqual(r["revise"].call_count, 1)
        self.assertEqual(r["pictures"].call_count, 1)
        self.assertIn("- [x] grade I01", self.ledger())
        saved = json.loads((self.work_dir / "loop-2" / "R01" / "grade.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["items"][0]["revision"], "revised")

    def test_the_reviser_gets_the_batch_in_its_note_and_the_grader_call(self):
        with self.steps(), self.revision() as r:
            self.run_it(loop=2, calibration_note="LOOP NOTE")
        args = r["revise"].call_args.args
        note = next(value for value in args if isinstance(value, str) and "LOOP NOTE" in value)
        self.assertIn("## Batch grades", note)

    def test_loop_1_still_grades_from_zero(self):
        with self.steps() as m, self.revision() as r:
            self.run_it(loop=1)
        self.assertEqual(m["grade"].call_count, 1)
        self.assertEqual(r["revise"].call_count, 0)

    def test_a_disabled_revision_grades_again_in_loop_2(self):
        with self.steps() as m, self.revision(enabled=False) as r:
            self.run_it(loop=2)
        self.assertEqual(m["grade"].call_count, 1)
        self.assertEqual(r["revise"].call_count, 0)

    def test_loop_2_with_no_grade_of_loop_1_grades_from_zero(self):
        (self.previous / "grade.json").unlink()
        with self.steps() as m, self.revision() as r:
            self.run_it(loop=2)
        self.assertEqual(m["grade"].call_count, 1)
        self.assertEqual(r["revise"].call_count, 0)

    def test_the_audit_is_given_the_grade_call_for_its_arbitration(self):
        with self.steps() as m, self.revision():
            self.run_it(loop=2, call={"grade": "GRADER", "audit": "AUDITOR", "language": "L", "figures": "V",
                                      "review": "R", "review_vision": "RV", "review_audit": "RA"})
        self.assertEqual(m["audit"].call_args.kwargs["grade_call"], "GRADER")
        self.assertEqual(m["audit"].call_args.args[3], "AUDITOR")

    def test_complete_outputs_of_loop_1_are_carried_and_make_no_model_call(self):
        self.carried_files()
        with self.steps() as m, self.revision():
            result = self.run_it(loop=2)
        # The review is not carried: it is computed from the grade records, which loop 2 changes (code review 2026-12-18).
        self.assertEqual((m["language"].call_count, m["figures"].call_count, m["review"].call_count), (0, 0, 1))
        self.assertEqual(result["steps"]["language"], "done")
        for name in ("language.json", "figures.json", "figure_check.json", "review.json"):
            self.assertTrue((self.work_dir / "loop-2" / "R01" / name).is_file(), name)
        text = self.ledger()
        self.assertIn("- [x] language - carried", text)
        self.assertIn("- [x] figures - carried", text)
        self.assertNotIn("review - carried", text)
        self.assertIn("- [x] review - problems=0", text)

    def test_the_review_of_loop_1_only_starts_the_review_of_loop_2(self):
        """Its units keep their fingerprints, so an unchanged unit is not asked again and a changed grade record is."""
        self.carried_files()
        with self.steps() as m, self.revision():
            self.run_it(loop=2)
        started_from = m["review"].call_args.args[16]
        self.assertEqual(started_from["items"]["I01"]["fingerprint"], "loop1")

    def test_a_review_already_begun_in_loop_2_is_not_overwritten_by_the_seed(self):
        self.carried_files()
        folder = self.work_dir / "loop-2" / "R01"
        folder.mkdir(parents=True)
        (folder / "review.json").write_text(json.dumps({"items": {"I01": {"status": "done", "fingerprint": "loop2"}}}), encoding="utf-8")
        with self.steps() as m, self.revision():
            self.run_it(loop=2)
        self.assertEqual(m["review"].call_args.args[16]["items"]["I01"]["fingerprint"], "loop2")

    def test_a_preparation_newer_than_the_language_of_loop_1_is_not_carried(self):
        """prepare --only rewrites the page texts and report_meta.json: a language judged on the old pages is judged again."""
        self.carried_files()
        meta = self.work_dir / "R01" / "report_meta.json"
        meta.write_text(json.dumps({"language": "fr", "excluded_pages": [], "front_roles": {"body_start": 1}}), encoding="utf-8")
        newer = (self.previous / "language.json").stat().st_mtime + 100
        os.utime(meta, (newer, newer))
        with self.steps() as m, self.revision():
            self.run_it(loop=2)
        self.assertEqual(m["language"].call_count, 1)
        self.assertEqual(m["figures"].call_count, 0)

    def test_an_element_list_newer_than_the_figures_of_loop_1_is_not_carried(self):
        self.carried_files()
        elements = self.work_dir / "R01" / "elements.json"
        elements.write_text("[]", encoding="utf-8")
        newer = (self.previous / "figures.json").stat().st_mtime + 100
        os.utime(elements, (newer, newer))
        with self.steps() as m, self.revision(), patch("ugs_run._run_figure_check", return_value=None):
            self.run_it(loop=2)
        self.assertEqual(m["figures"].call_count, 1)
        self.assertEqual(m["review"].call_count, 1)
        self.assertEqual(m["language"].call_count, 0)

    def test_an_incomplete_figure_check_is_not_carried(self):
        self.carried_files()
        (self.previous / "figure_check.json").write_text(json.dumps({"complete": False, "counts": {"not_run": 2}}), encoding="utf-8")
        with self.steps() as m, self.revision():
            self.run_it(loop=2)
        self.assertEqual(m["figures"].call_count, 1)

    def figure_records(self, folder, verdict):
        """Two figures of a loop: F1 judged, F2 with the given verdict."""
        records = [{"figure_id": "F1", "criteria": {"title": {"verdict": "pass"}}}, {"figure_id": "F2", "criteria": {"title": {"verdict": verdict}}}]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "figures.json").write_text(json.dumps({"report_id": "R01", "figures": records, "report_criteria": {}}), encoding="utf-8")

    def test_a_figure_not_judged_in_loop_1_is_judged_in_loop_2_and_the_others_are_kept(self):
        # Real report of 2026-12-28: two figures stayed blocked, every try of loop 2 copied the blocked records of loop 1 again.
        self.carried_files()
        self.figure_records(self.previous, "not_run")
        with self.steps() as m, self.revision(), patch("ugs_run._run_figure_check", return_value=None):
            self.run_it(loop=2)
        self.assertEqual(m["figures"].call_count, 1)
        existing = next(value for value in m["figures"].call_args.args if isinstance(value, dict) and "F1" in value)
        self.assertEqual(list(existing), ["F1"])

    def test_the_figures_loop_2_already_has_are_never_copied_over(self):
        self.carried_files()
        self.figure_records(self.previous, "pass")
        self.figure_records(self.work_dir / "loop-2" / "R01", "fail")
        with self.steps() as m, self.revision(), patch("ugs_run._run_figure_check", return_value=None):
            self.run_it(loop=2)
        existing = next(value for value in m["figures"].call_args.args if isinstance(value, dict) and "F2" in value)
        self.assertEqual(existing["F2"]["criteria"]["title"]["verdict"], "fail")

    def test_figures_all_judged_in_loop_1_are_still_carried(self):
        self.carried_files()
        self.figure_records(self.previous, "fail")
        with self.steps() as m, self.revision():
            self.run_it(loop=2)
        self.assertEqual(m["figures"].call_count, 0)
        self.assertIn("- [x] figures - carried", self.ledger())

    def test_nothing_is_carried_in_loop_1_or_when_the_revision_is_off(self):
        self.carried_files()
        with self.steps() as m, self.revision(enabled=False):
            self.run_it(loop=2)
        self.assertEqual((m["language"].call_count, m["figures"].call_count, m["review"].call_count), (1, 1, 1))
        self.assertFalse((self.work_dir / "loop-2" / "R01" / "review.json").is_file())  # no seed either


# TestRevisionLoop reuses the fixtures of TestRunReport; its inherited tests are not run again here.
for _name in dir(TestRunReport):
    if _name.startswith("test_") and _name not in TestRevisionLoop.__dict__:
        setattr(TestRevisionLoop, _name, None)


if __name__ == "__main__":
    unittest.main()
