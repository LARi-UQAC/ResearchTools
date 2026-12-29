# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

import sys
import unittest
from pathlib import Path

# Add parent folder to path
_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_SCRIPTS_DIR))

# Add loop-engineer scripts to path to satisfy ugs_bridge imports
_LOOP_ENGINEER_SCRIPTS = _SCRIPTS_DIR.parent.parent / "loop-engineer" / "scripts"
if _LOOP_ENGINEER_SCRIPTS.exists() and str(_LOOP_ENGINEER_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_LOOP_ENGINEER_SCRIPTS))

from ugs_audit import audit_report, audit_item, audit_fingerprint
from ugs_bridge import NotRun
from ugs_text import StepContext
from ugs_grade import grade_item

class FakeCall:
    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts = []
        
    def __call__(self, prompt, schema, images=None):
        self.prompts.append(prompt)
        if not self.responses:
            raise AssertionError("No more responses in FakeCall")
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

def make_ctx():
    return StepContext(
        prompts={
            "audit_item": "AUDIT {{ITEM}} {{GRADE_RECORD}} {{EVIDENCE_PAGES}}",
            "grade_item": "GRADE {{ITEM}} {{SECTIONS}} {{LEVELS}} {{LANGUAGE_OF_REPORT}} {{CALIBRATION_NOTE}}",
            "arbitrate_item": "ARBITRATE {{ITEM}} {{SECTIONS}} {{LEVELS}} {{LANGUAGE_OF_REPORT}} {{CALIBRATION_NOTE}}",
            # The retry template of a model-named item with too few elements (review round 1, finding 7).
            "retry_grade_item": "## fr_few\nFew.\n\n## en_few\nFew.\n"
        },
        schemas={
            "audit_item": {"type": "object"},
            "grade_item": {"type": "object"}
        },
        levels={"absent": 0, "attempted": 0.5, "partial": 0.75, "complete": 0.88, "exemplary": 1.0},
        window_tokens=10000,
        reserve_tokens=100,
        count=lambda text: len(text) // 4,
        grade_retries=1,
        audit_retries=1,
        min_word_len=3
    )

class TestAuditItem(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()
        self.item = {"id": "I01", "title": "Intro", "max_points": 10}
        self.record = {
            "item_id": "I01",
            "status": "rated",
            "level": "complete_correct",
            "score": 8.0,
            "comment": "Good",
            "evidence": [{"page": 1, "quote": "text"}],
            "audit": "not_run",
            "flag": False
        }
        self.pages = ["text on page 1", "text on page 2"]

    def test_agree_marks_the_item(self):
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        result = audit_item(self.item, self.record, self.pages, call, self.ctx)
        self.assertEqual(result["verdict"], "agree")
        self.assertEqual(result["reason"], "ok")

    def test_disagree_returns_disagree(self):
        call = FakeCall([{"verdict": "disagree", "reason": "bad"}])
        result = audit_item(self.item, self.record, self.pages, call, self.ctx)
        self.assertEqual(result["verdict"], "disagree")
        self.assertEqual(result["reason"], "bad")

    def test_the_fault_of_a_refused_answer_goes_back_with_the_next_ask(self):
        # The model server is seeded: audits of 4 reports of 5 stayed not run after 3 complete tries of the same prompt (2026-12-28).
        for refused, words in ((NotRun("unparsable", "err"), "could not be read as JSON"), (NotRun("invalid", "$.elements: array"), "$.elements: array"),
                               ({"verdict": "maybe"}, "Unknown verdict: maybe")):
            call = FakeCall([refused, {"verdict": "agree", "reason": "ok"}])
            self.assertEqual(audit_item(self.item, self.record, self.pages, call, self.ctx)["verdict"], "agree")
            self.assertNotIn(words, call.prompts[0])
            self.assertIn(words, call.prompts[1])
            self.assertTrue(call.prompts[1].startswith(call.prompts[0]))

    def test_an_audit_that_never_ran_names_its_code_and_a_timeout_repeats_the_prompt(self):
        call = FakeCall([NotRun("timeout", "err"), NotRun("timeout", "err")])
        with self.assertLogs("ugs_audit", "WARNING") as logged:
            self.assertEqual(audit_item(self.item, self.record, self.pages, call, self.ctx)["verdict"], "not_run")
        self.assertIn("not audited: timeout", logged.output[0])
        self.assertEqual(call.prompts[0], call.prompts[1])

    def test_retryable_notrun_retries(self):
        call = FakeCall([
            NotRun("unparsable", "err"),
            {"verdict": "agree", "reason": "ok"}
        ])
        result = audit_item(self.item, self.record, self.pages, call, self.ctx)
        self.assertEqual(result["verdict"], "agree")

    def test_unreachable_propagates(self):
        call = FakeCall([NotRun("unreachable", "err")])
        with self.assertRaises(NotRun) as ctx:
            audit_item(self.item, self.record, self.pages, call, self.ctx)
        self.assertEqual(ctx.exception.kind, "unreachable")

    def test_the_prompt_carries_the_level_and_the_element_verdicts(self):
        # Review round 1, decision 4: the auditor checks the level and the verdicts, not a summary of them.
        record = dict(self.record, level="partial", model_score="present 1, partial 0, absent 1",
                      elements=[{"element": "a", "verdict": "present", "page": 1},
                                {"element": "b", "verdict": "absent", "page": None}])
        call = FakeCall([{"verdict": "agree", "reason": "ok", "elements": ["present", "absent"]}])
        audit_item(self.item, record, self.pages, call, self.ctx)
        prompt = call.prompts[0]
        self.assertIn('"level": "partial"', prompt)
        self.assertIn('"verdict": "absent"', prompt)
        self.assertNotIn("present 1, partial 0", prompt)

    def test_a_reason_kept_from_an_earlier_audit_never_reaches_the_next_prompt(self):
        # 2026-12-06: audit_reason and audit_regrade_reason are for the professor; an auditor that read the reason of
        # the previous audit would no longer judge the grade on its own.
        record = dict(self.record, audit_reason="REASON_ONE", audit_regrade_reason="REASON_TWO",
                      audit_fingerprint="abc")
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        audit_item(self.item, record, self.pages, call, self.ctx)
        self.assertNotIn("REASON_ONE", call.prompts[0])
        self.assertNotIn("REASON_TWO", call.prompts[0])

    def test_the_cited_pages_are_always_sent(self):
        # Review round 2, item 5: the cited pages are joined with the selection, so the cited page is always there.
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        audit_item(self.item, self.record, self.pages, call, self.ctx)
        self.assertIn("text on page 1", call.prompts[0])

    def test_each_quote_is_paired_with_its_element_name(self):
        record = dict(self.record, evidence=[{"element": "Method named", "page": 1, "quote": "text on page one"}])
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        audit_item(self.item, record, self.pages, call, self.ctx)
        self.assertIn("- Method named (page 1): text on page one", call.prompts[0])

    def test_audit_item_skips_an_evidence_page_that_is_not_an_int(self):
        bad_records = [
            dict(self.record, evidence=[{"page": None, "quote": "text"}]),
            dict(self.record, evidence=[{"page": True, "quote": "text"}]),
            dict(self.record, evidence=[None, "text", {"page": "1", "quote": "text"}]),
        ]
        for record in bad_records:
            call = FakeCall([{"verdict": "agree", "reason": "ok"}])
            result = audit_item(self.item, record, self.pages, call, self.ctx)
            self.assertEqual(result["verdict"], "agree")
            # No usable page left: the audit falls back to the selected pages, as for a record with no evidence.
            self.assertIn("text on page 1", call.prompts[0])

class TestAuditReport(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()
        self.rubric = {
            "assessment_type": "lab_report",
            "total_points": 10,
            "items": [{"id": "I01", "title": "Intro", "max_points": 10}]
        }
        self.pages = ["text on page 1", "text on page 2"]
        self.grade = {
            "report_id": "R01",
            "loop": 1,
            "items": [
                {
                    "item_id": "I01",
                    "status": "rated",
                    "level": "complete_correct",
                    "score": 8.0,
                    "comment": "Good",
                    "evidence": [{"page": 1, "quote": "text"}],
                    "audit": "not_run",
                    "flag": False
                }
            ]
        }

    def test_agree_marks_the_item(self):
        # Auditor agrees
        call = FakeCall([
            {"verdict": "agree", "reason": "ok"}
        ])
        result = audit_report(self.rubric, self.pages, self.grade, call, self.ctx, "en", "")
        self.assertEqual(result["items"][0]["audit"], "agree")
        self.assertFalse(result["items"][0]["flag"])

    def test_an_agreement_carries_no_reason(self):
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        item = audit_report(self.rubric, self.pages, self.grade, call, self.ctx, "en", "")["items"][0]
        self.assertNotIn("audit_reason", item)
        self.assertNotIn("audit_regrade_reason", item)

    def test_a_disagreement_with_its_reason_is_not_audited_again(self):
        record = dict(self.grade["items"][0], audit="disagree", flag=True, audit_reason="bad")
        record["audit_fingerprint"] = audit_fingerprint(record)
        grade = dict(self.grade, items=[record])
        item = audit_report(self.rubric, self.pages, grade, FakeCall([]), self.ctx, "en", "")["items"][0]
        self.assertEqual(item["audit_reason"], "bad")

    def test_a_disagreement_saved_without_its_reason_is_audited_again(self):
        # A grade written before the reason was kept: the item is audited again once and the reason lands in the record.
        record = dict(self.grade["items"][0], audit="disagree", flag=True)
        record["audit_fingerprint"] = audit_fingerprint(record)
        grade = dict(self.grade, items=[record])
        call = FakeCall([
            {"verdict": "disagree", "reason": "found now"},
            {"status": "rated", "elements": [{"element": "x", "verdict": "present", "page": 1, "quote": "text on page 1"}], "comment": "Better"},
        ])
        item = audit_report(self.rubric, self.pages, grade, call, self.ctx, "en", "")["items"][0]
        self.assertEqual(item["audit_reason"], "found now")
        self.assertEqual(item["audit"], "disagree")
    def test_not_applicable_and_not_run_items_are_not_audited(self):
        grade_na = {
            "report_id": "R01",
            "loop": 1,
            "items": [
                {
                    "item_id": "I01",
                    "status": "not_applicable",
                    "score": None,
                    "comment": "",
                    "evidence": [],
                    "audit": "not_run",
                    "flag": False
                }
            ]
        }
        call = FakeCall([])
        result = audit_report(self.rubric, self.pages, grade_na, call, self.ctx, "en", "")
        self.assertEqual(result["items"][0]["audit"], "not_run")
        self.assertEqual(len(call.prompts), 0)

    def test_auditor_failure_is_not_run_without_flag(self):
        # Auditor fails with retryable error, exhausts retries
        call = FakeCall([
            NotRun("unparsable", "err1"),
            NotRun("unparsable", "err2")
        ])
        result = audit_report(self.rubric, self.pages, self.grade, call, self.ctx, "en", "")
        item = result["items"][0]
        self.assertEqual(item["audit"], "not_run")
        self.assertFalse(item["flag"])

    def test_unreachable_propagates(self):
        call = FakeCall([NotRun("unreachable", "err")])
        with self.assertRaises(NotRun):
            audit_report(self.rubric, self.pages, self.grade, call, self.ctx, "en", "")

    def test_the_input_record_is_not_changed(self):
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        original_grade = self.grade
        # Deep copy for comparison? Or just check reference
        audit_report(self.rubric, self.pages, self.grade, call, self.ctx, "en", "")
        self.assertEqual(self.grade["items"][0]["audit"], "not_run")
        self.assertFalse(self.grade["items"][0]["flag"])

    def test_on_item_is_called_per_audited_item(self):
        calls = []
        def on_item(item_id, record):
            calls.append(item_id)
            
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        audit_report(self.rubric, self.pages, self.grade, call, self.ctx, "en", "", on_item=on_item)
        self.assertEqual(calls, ["I01"])

    def test_regrade_prompt_carries_the_auditor_reason(self):
        # Disagree -> Regrade -> Agree
        call = FakeCall([
            {"verdict": "disagree", "reason": "specific_reason"},
            {"status": "rated", "elements": [{"element": "x", "verdict": "present", "page": 1, "quote": "text on page 1"}], "comment": "Better"},
            {"verdict": "agree", "reason": "ok", "elements": ["present"]}
        ])
        audit_report(self.rubric, self.pages, self.grade, call, self.ctx, "en", "calibration_note")
        
        # Check prompt of the regrade (second call)
        regrade_prompt = call.prompts[1]
        self.assertIn("specific_reason", regrade_prompt)
        self.assertIn("calibration_note", regrade_prompt)


def _points(verdicts, maximum=10):
    """The points the grade code gives for these verdicts, so a fictitious record agrees with what the code computes."""
    import ugs_config
    import ugs_grade
    scale = ugs_grade.load_grade_scale()
    step = ugs_grade.read_grade_step(ugs_config.default_path())
    return float(ugs_grade.points_for_elements([{"effective": v, "verdict": v} for v in verdicts], maximum, scale, step))


ARB_PAGES = ["Alpha one text here.", "Beta two text here.", "Gamma three text here."]
ARB_RUBRIC = {"assessment_type": "lab_report", "total_points": 10, "items": [{"id": "I01", "title": "Intro", "max_points": 10}]}


def _graded(verdicts=("present", "present", "absent"), item_id="I01"):
    """A grade record of three elements, as the corrector writes them (fictitious names, R34)."""
    elements = [{"id": None, "element": f"element {n}", "verdict": v, "effective": v}
                for n, v in enumerate(verdicts, start=1)]
    return {"item_id": item_id, "status": "rated", "level": "partial", "score": _points(verdicts), "comment": "Cette section est courte.",
            "evidence": [], "audit": "not_run", "flag": False, "elements": elements, "pages_sent": [1, 2, 3]}


def _decision(third, page=3, quote="Gamma three text here"):
    """The final answer of the grader: elements 1 and 2 present, element 3 as given."""
    last = {"element": "element 3", "verdict": third}
    if third != "absent":
        last.update(page=page, quote=quote)
    return {"status": "rated", "comment": "Cette section est complete.", "elements": [
        {"element": "element 1", "verdict": "present", "page": 1, "quote": "Alpha one text here"},
        {"element": "element 2", "verdict": "present", "page": 2, "quote": "Beta two text here"}, last]}


DISAGREE = {"verdict": "disagree", "reason": "the third element is on page 3", "elements": ["present", "present", "present"]}


class TestArbitration(unittest.TestCase):
    """Owner, 2026-12-18: when the auditor disagrees, ONE call to the grader carries the disagreement and the grader decides
    the final grade. There is no second audit. Fictitious text only (R34)."""

    def run_audit(self, auditor, grader, grade=None, **kwargs):
        grade = grade or {"report_id": "R01", "loop": 1, "items": [_graded()]}
        return audit_report(ARB_RUBRIC, ARB_PAGES, grade, auditor, make_ctx(), "en", "NOTE", grade_call=grader, **kwargs)

    def test_an_agreement_never_calls_the_grader(self):
        grader = FakeCall([])
        result = self.run_audit(FakeCall([{"verdict": "agree", "reason": "ok", "elements": ["present", "present", "absent"]}]),
                                grader)
        self.assertEqual(result["items"][0]["audit"], "agree")
        self.assertEqual(grader.prompts, [])
        self.assertNotIn("arbitration", result["items"][0])

    def test_a_grader_that_gives_way_to_the_auditor_ends_the_disagreement(self):
        item = self.run_audit(FakeCall([DISAGREE]), FakeCall([_decision("present")]))["items"][0]
        self.assertEqual((item["audit"], item["flag"], item["arbitration"]), ("agree", False, "changed"))
        self.assertEqual(item["score"], 10)
        self.assertEqual(item["audit_elements"], ["present", "present", "present"])
        self.assertNotIn("audit_reason", item)
        self.assertTrue(item["audit_fingerprint"])

    def test_a_grader_that_keeps_its_verdicts_keeps_the_flag_and_both_notes(self):
        item = self.run_audit(FakeCall([DISAGREE]), FakeCall([_decision("absent")]))["items"][0]
        self.assertEqual((item["audit"], item["flag"], item["arbitration"]), ("disagree", True, "maintained"))
        self.assertEqual(item["score"], _points(("present", "present", "absent")))
        self.assertEqual(item["audit_reason"], "the third element is on page 3")
        self.assertEqual(item["audit_elements"], ["present", "present", "present"])

    def test_a_grader_that_changes_but_still_differs_from_the_auditor_keeps_the_flag(self):
        item = self.run_audit(FakeCall([DISAGREE]), FakeCall([_decision("partial")]))["items"][0]
        self.assertEqual((item["audit"], item["flag"], item["arbitration"]), ("disagree", True, "changed"))
        self.assertEqual(item["score"], _points(("present", "present", "partial")))

    def test_the_grader_prompt_carries_the_disagreement_and_the_name_of_the_arbitration_prompt(self):
        grader = FakeCall([_decision("present")])
        self.run_audit(FakeCall([DISAGREE]), grader)
        prompt = grader.prompts[0]
        self.assertTrue(prompt.startswith("ARBITRATE"))
        self.assertIn("the third element is on page 3", prompt)
        self.assertIn("element 3: you absent, auditor present", prompt)
        self.assertIn("element 1: you present, auditor present", prompt)
        self.assertIn("NOTE", prompt)

    def test_the_grader_call_is_the_grade_role_and_not_the_audit_call(self):
        auditor, grader = FakeCall([DISAGREE]), FakeCall([_decision("present")])
        self.run_audit(auditor, grader)
        self.assertEqual(len(auditor.prompts), 1)
        self.assertEqual(len(grader.prompts), 1)
        self.assertTrue(auditor.prompts[0].startswith("AUDIT"))

    def test_without_a_grade_call_the_audit_call_is_used_as_before(self):
        call = FakeCall([DISAGREE, _decision("present")])
        grade = {"report_id": "R01", "loop": 1, "items": [_graded()]}
        item = audit_report(ARB_RUBRIC, ARB_PAGES, grade, call, make_ctx(), "en", "")["items"][0]
        self.assertEqual(item["arbitration"], "changed")

    def test_a_grader_call_that_cannot_run_leaves_the_record_not_run_and_unflagged(self):
        refusal = NotRun("invalid", "bad schema")
        item = self.run_audit(FakeCall([DISAGREE]), FakeCall([refusal, refusal, refusal]))["items"][0]
        self.assertEqual((item["audit"], item["flag"]), ("not_run", False))
        self.assertEqual(item["score"], _points(("present", "present", "absent")))
        self.assertNotIn("audit_reason", item)
        self.assertNotIn("audit_fingerprint", item)

    def test_an_unreachable_grader_stops_the_step(self):
        with self.assertRaises(NotRun):
            self.run_audit(FakeCall([DISAGREE]), FakeCall([NotRun("unreachable", "down")]))

    def test_a_revised_record_is_audited_and_arbitrated_on_the_pages_the_reviser_read(self):
        pages = [f"Page {n} text of the fictitious report here." for n in range(1, 7)]
        record = _graded()
        record.update(revision="revised", revision_pass=1, revised_from={"score": 1}, pages_sent=[5, 6])
        record["elements"][2].update(verdict="present", effective="present", page=6, quote="Page 6 text of the fictitious")
        sections = {"items": {"I01": {"status": "ok", "pages": [1]}}}
        decision = {"status": "rated", "comment": "Cette section est complete.", "elements": [
            {"element": "element 1", "verdict": "present", "page": 5, "quote": "Page 5 text of the fictitious"},
            {"element": "element 2", "verdict": "present", "page": 6, "quote": "Page 6 text of the fictitious"},
            {"element": "element 3", "verdict": "absent"}]}
        auditor, grader = FakeCall([DISAGREE]), FakeCall([decision])
        grade = {"report_id": "R01", "loop": 2, "items": [record]}
        item = audit_report(ARB_RUBRIC, pages, grade, auditor, make_ctx(), "en", "", sections=sections,
                            grade_call=grader)["items"][0]
        self.assertIn("Page 6 text", auditor.prompts[0])
        self.assertNotIn("Page 1 text", auditor.prompts[0])
        self.assertIn("Page 5 text", grader.prompts[0])
        self.assertEqual(item["revision"], "revised")
        self.assertEqual(item["revised_from"], {"score": 1})

    def test_the_real_prompt_says_the_auditor_is_not_perfect_and_the_check_must_be_serious(self):
        text = " ".join((Path(__file__).resolve().parent.parent.parent / "prompts" / "arbitrate_item.md")
                        .read_text(encoding="utf-8").lower().split())
        for phrase in ("not perfect", "challenge it", "check it seriously", "never on who said it", "you decide"):
            self.assertIn(phrase, text)

    def test_the_arbitration_call_is_recorded_with_the_report_id_of_the_grade(self):
        records = []
        ctx = make_ctx()
        ctx.emit = lambda action, target, report_id=None, detail=None: records.append((action, target, report_id))
        grade = {"report_id": "R07", "loop": 1, "items": [_graded()]}
        audit_report(ARB_RUBRIC, ARB_PAGES, grade, FakeCall([DISAGREE]), ctx, "en", "", grade_call=FakeCall([_decision("present")]))
        self.assertIn(("call", "I01", "R07"), records)


class TestAuditTimeoutIsOneItem(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()
        self.rubric = {
            "assessment_type": "lab_report",
            "total_points": 20,
            "items": [
                {"id": "I01", "title": "Intro", "max_points": 10},
                {"id": "I02", "title": "Body", "max_points": 10},
            ]
        }
        self.pages = ["text on page 1", "text on page 2"]

        def rated(item_id):
            return {
                "item_id": item_id,
                "status": "rated",
                "level": "complete_correct",
                "score": 8.0,
                "comment": "Good",
                "evidence": [{"page": 1, "quote": "text"}],
                "audit": "not_run",
                "flag": False,
            }

        self.grade = {"report_id": "R01", "loop": 1, "items": [rated("I01"), rated("I02")]}

    def test_audit_timeout_does_not_stop_the_batch(self):
        # Item 1's audit times out on its call and on its retry (audit_retries=1); item 2 is still audited.
        call = FakeCall([
            NotRun("timeout", "post timed out"),
            NotRun("timeout", "post timed out"),
            {"verdict": "agree", "reason": "ok"},
        ])
        result = audit_report(self.rubric, self.pages, self.grade, call, self.ctx, "en", "")
        by_id = {record["item_id"]: record for record in result["items"]}
        self.assertEqual(by_id["I01"]["audit"], "not_run")
        self.assertEqual(by_id["I02"]["audit"], "agree")
        self.assertEqual(len(result["items"]), 2)


class TestMissingInTheAudit(unittest.TestCase):
    """`missing` follows the rule of `comment`: the auditor is shown it, and the saved record keeps it."""

    def setUp(self):
        self.ctx = make_ctx()
        self.item = {"id": "I01", "title": "Intro", "max_points": 10}
        self.pages = ["text on page 1", "text on page 2"]
        self.record = {
            "item_id": "I01", "status": "rated", "level": "attempted", "score": 5, "comment": "CMT_ONE",
            "evidence": [{"page": 1, "quote": "text"}], "missing": "MISS_ONE", "audit": "not_run", "flag": False,
        }

    def test_auditor_is_shown_missing_as_it_is_shown_comment(self):
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        audit_item(self.item, self.record, self.pages, call, self.ctx)
        self.assertIn("CMT_ONE", call.prompts[0])
        self.assertIn("MISS_ONE", call.prompts[0])

    def test_saved_audit_record_keeps_missing(self):
        grade = {"report_id": "R01", "loop": 1, "items": [dict(self.record)]}
        rubric = {"assessment_type": "lab_report", "total_points": 10, "items": [self.item]}
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        result = audit_report(rubric, self.pages, grade, call, self.ctx, "en", "")
        self.assertEqual(result["items"][0]["missing"], "MISS_ONE")
        self.assertEqual(result["items"][0]["comment"], "CMT_ONE")


from unittest import mock as _mock

_MIN_ELEMENTS = _mock.patch("ugs_grade.read_min_model_elements", return_value=1)


def setUpModule():
    """Pin the minimum of model-named elements to 1: these tests pin the audit rules (review round 1, finding 7)."""
    _MIN_ELEMENTS.start()


def tearDownModule():
    _MIN_ELEMENTS.stop()


class Killed(Exception):
    """Stands for a process killed in the middle of the audit (fictitious, R21)."""


def _rated(item_id, score=8.0):
    """Return one fictitious rated grade record that is not audited yet."""
    return {"item_id": item_id, "status": "rated", "level": "complete_correct", "score": score, "comment": "Good",
            "evidence": [{"page": 1, "quote": "text"}], "audit": "not_run", "flag": False}


class AuditResumeTest(unittest.TestCase):
    """Plan 30 Task 1: the audit resumes at the first item not audited; an agree is kept, a not_run is retried."""

    def setUp(self):
        self.ctx = make_ctx()
        self.rubric = {"assessment_type": "lab_report", "total_points": 11,
                       "items": [{"id": "I%02d" % n, "title": "T", "max_points": 1} for n in range(1, 12)]}
        self.pages = ["text on page 1", "text on page 2"]

    def test_a_run_killed_after_four_of_eleven_items_audits_seven_on_the_rerun(self):
        grade = {"report_id": "R01", "loop": 1, "items": [_rated("I%02d" % n, 1.0) for n in range(1, 12)]}
        saved = {}

        def on_item(item_id, record):
            saved[item_id] = record

        # First run: four agree, then the process is killed during the fifth audit.
        first = FakeCall([{"verdict": "agree", "reason": "ok"}] * 4 + [Killed()])
        with self.assertRaises(Killed):
            audit_report(self.rubric, self.pages, grade, first, self.ctx, "en", "", on_item)
        self.assertEqual(len(saved), 4)
        # The file as the run left it: the four audited records, the others as they were graded.
        resumed = {"report_id": "R01", "loop": 1,
                   "items": [saved.get(item["item_id"], item) for item in grade["items"]]}
        second = FakeCall([{"verdict": "agree", "reason": "ok"}] * 7)
        result = audit_report(self.rubric, self.pages, resumed, second, self.ctx, "en", "")
        self.assertEqual(len(second.prompts), 7)
        self.assertEqual([item["audit"] for item in result["items"]], ["agree"] * 11)

    def test_an_agree_is_kept_and_a_not_run_is_retried(self):
        agreed = dict(_rated("I01"), audit="agree", audit_fingerprint=audit_fingerprint(_rated("I01")))
        retry = dict(_rated("I02"), audit="not_run")
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        result = audit_report({"assessment_type": "lab_report", "total_points": 2, "items": [
            {"id": "I01", "title": "T", "max_points": 1}, {"id": "I02", "title": "T", "max_points": 1}]},
            self.pages, {"report_id": "R01", "loop": 1, "items": [agreed, retry]}, call, self.ctx, "en", "")
        self.assertEqual(len(call.prompts), 1)
        self.assertEqual([item["audit"] for item in result["items"]], ["agree", "agree"])

    def test_a_record_whose_grade_changed_since_its_audit_is_audited_again(self):
        audited = dict(_rated("I01", 8.0), audit="agree", audit_fingerprint=audit_fingerprint(_rated("I01", 8.0)))
        edited = dict(audited, score=9.0)
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        audit_report({"assessment_type": "lab_report", "total_points": 1, "items": [
            {"id": "I01", "title": "T", "max_points": 1}]},
            self.pages, {"report_id": "R01", "loop": 1, "items": [edited]}, call, self.ctx, "en", "")
        self.assertEqual(len(call.prompts), 1)


class TestAuditItemOverBudgetFallThrough(unittest.TestCase):
    """audit_item reaches select_pages, whose whole-report count raises the real NotRun("over_budget")."""

    def test_audit_item_completes_when_the_whole_report_is_over_budget(self):
        from dataclasses import replace

        def count(text):
            # A whole report (several page markers) is over budget; a single page counts normally.
            if text.count("### Page") > 1:
                raise NotRun("over_budget", "x")
            return len(text.split())

        ctx = replace(make_ctx(), count=count)
        item = {"id": "I01", "title": "Intro", "max_points": 10}
        record = {"item_id": "I01", "status": "rated", "level": "complete_correct", "score": 8.0,
                  "comment": "Good", "evidence": [{"page": 1, "quote": "text"}],
                  "audit": "not_run", "flag": False}
        pages = ["text on page 1", "text on page 2"]
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        result = audit_item(item, record, pages, call, ctx)
        self.assertEqual(result["verdict"], "agree")
        self.assertEqual(len(call.prompts), 1)


class TestAuditItemBudgetsItsWholePrompt(unittest.TestCase):
    """2026-12-06 (plan 34): the audit of a report larger than the window budgets the template, the record JSON, the
    quotes and the cited pages together, not the pages alone. Fictitious text only (R34)."""

    @staticmethod
    def _large_report(count_pages=10):
        # Each page is 300 characters, 75 tokens with len // 4: ten pages are far over a 380-token budget.
        # A heading that holds the item keyword ("Intro") makes every page a keyword match, so the keyword fill runs.
        return [f"# Intro section {n}\n" + ("lorem ipsum dolor " * 17) for n in range(1, count_pages + 1)]

    @staticmethod
    def _small_ctx():
        from dataclasses import replace
        return replace(make_ctx(), window_tokens=400, reserve_tokens=20)

    @staticmethod
    def _record(cited_pages, quote="a fictitious quote of the grade"):
        return {"item_id": "I01", "status": "rated", "level": "complete_correct", "score": 8.0,
                "comment": "Good", "audit": "not_run", "flag": False,
                "evidence": [{"element": "Method", "page": n, "quote": quote} for n in cited_pages]}

    def test_the_audit_prompt_of_a_large_report_stays_within_the_window_minus_reserve(self):
        ctx = self._small_ctx()
        item = {"id": "I01", "title": "Intro", "max_points": 10}
        pages = self._large_report()
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        audit_item(item, self._record([2, 7]), pages, call, ctx)
        self.assertLessEqual(ctx.count(call.prompts[0]), ctx.window_tokens - ctx.reserve_tokens)

    def test_the_cited_pages_are_in_the_prompt_in_ascending_page_order(self):
        import re
        ctx = self._small_ctx()
        item = {"id": "I01", "title": "Intro", "max_points": 10}
        pages = self._large_report()
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        audit_item(item, self._record([7, 2]), pages, call, ctx)
        shown = [int(n) for n in re.findall(r"### Page (\d+)", call.prompts[0])]
        self.assertIn(2, shown)
        self.assertIn(7, shown)
        self.assertEqual(shown, sorted(shown))

    def test_a_report_that_fits_whole_is_still_sent_whole(self):
        # Control: the early path must not change for a report that fits with its template and record.
        import re
        ctx = self._small_ctx()
        item = {"id": "I01", "title": "Intro", "max_points": 10}
        pages = ["short page one", "short page two"]
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        audit_item(item, self._record([1]), pages, call, ctx)
        shown = [int(n) for n in re.findall(r"### Page (\d+)", call.prompts[0])]
        self.assertEqual(shown, [1, 2])

    def test_cited_pages_alone_over_budget_are_bounded_and_the_first_are_kept(self):
        # Ten evidence entries make the record and the quotes about 400 tokens, so this window leaves room for the
        # cited pages that come first (about eight of ten), and the rest is dropped.
        import re
        from dataclasses import replace
        ctx = replace(make_ctx(), window_tokens=1000, reserve_tokens=20)
        item = {"id": "I01", "title": "Intro", "max_points": 10}
        pages = self._large_report()
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        audit_item(item, self._record(list(range(1, 11))), pages, call, ctx)
        prompt = call.prompts[0]
        self.assertLessEqual(ctx.count(prompt), ctx.window_tokens - ctx.reserve_tokens)
        shown = [int(n) for n in re.findall(r"### Page (\d+)", prompt)]
        self.assertIn(1, shown)
        self.assertEqual(shown, list(range(1, len(shown) + 1)))
        self.assertLess(len(shown), 10)

    def test_a_prompt_that_cannot_fit_degrades_to_not_run_without_a_call(self):
        # The template and the record alone exceed the window: no page can help, so the item is not run
        # (over_budget), and no model call is made with a prompt the window cannot hold.
        from dataclasses import replace
        ctx = replace(make_ctx(), window_tokens=40, reserve_tokens=0)
        item = {"id": "I01", "title": "Intro", "max_points": 10}
        record = self._record([1], quote="fictitious words " * 60)
        call = FakeCall([])
        result = audit_item(item, record, self._large_report(2), call, ctx)
        self.assertEqual(result["verdict"], "not_run")
        self.assertEqual(call.prompts, [])

    def test_a_call_refused_as_over_budget_degrades_and_the_run_goes_on(self):
        # The live failure of 2026-12-06: the bridge refused the prompt as over_budget, which is not retryable and
        # stopped the whole run. The item is now recorded not_run and the next item is audited.
        rubric = {"assessment_type": "lab_report", "total_points": 20,
                  "items": [{"id": "I01", "title": "Intro", "max_points": 10},
                            {"id": "I02", "title": "Body", "max_points": 10}]}
        rated = lambda i: {"item_id": i, "status": "rated", "level": "complete_correct", "score": 8.0,
                           "comment": "Good", "evidence": [{"page": 1, "quote": "text"}],
                           "audit": "not_run", "flag": False}
        grade = {"report_id": "R01", "loop": 1, "items": [rated("I01"), rated("I02")]}
        call = FakeCall([NotRun("over_budget", "prompt exceeds the window"),
                         {"verdict": "agree", "reason": "ok"}])
        result = audit_report(rubric, ["text on page 1"], grade, call, make_ctx(), "en", "")
        by_id = {record["item_id"]: record for record in result["items"]}
        self.assertEqual(by_id["I01"]["audit"], "not_run")
        self.assertEqual(by_id["I02"]["audit"], "agree")



class TestRegradeNamesItsReport(unittest.TestCase):
    """Owner, 2026-12-06: the regrade of a disagreement printed "None  audit  I03" because its model call carried no
    report id. Fictitious text only (R34)."""

    def test_the_regrade_call_is_recorded_with_the_report_id_of_the_grade(self):
        grade = {"report_id": "R07", "loop": 1, "items": [{
            "item_id": "I01", "status": "rated", "level": "complete_correct", "score": 8.0, "comment": "Good",
            "evidence": [{"page": 1, "quote": "text"}], "audit": "not_run", "flag": False}]}
        rubric = {"assessment_type": "lab_report", "total_points": 10,
                  "items": [{"id": "I01", "title": "Intro", "max_points": 10}]}
        records = []
        ctx = make_ctx()
        ctx.emit = lambda action, target, report_id=None, detail=None: records.append((action, target, report_id))
        call = FakeCall([
            {"verdict": "disagree", "reason": "bad"},
            {"status": "rated", "elements": [{"element": "x", "verdict": "present", "page": 1,
                                              "quote": "text on page 1"}], "comment": "Better"},
            {"verdict": "agree", "reason": "", "elements": ["present"]}])
        audit_report(rubric, ["text on page 1"], grade, call, ctx, "en", "")
        calls = [record for record in records if record[0] == "call"]
        self.assertTrue(calls, records)
        self.assertEqual({record[2] for record in calls}, {"R07"})


class TestReauditedRecordDropsStaleFlag(unittest.TestCase):
    """Review round 1 of plan 31: a record saved flagged with no reason (written before the reasons were kept) is
    audited again, and its new verdict replaces the old flag. Fictitious text only (R34)."""

    def _grade(self):
        return {"report_id": "R01", "loop": 1, "items": [{
            "item_id": "I01", "status": "rated", "level": "complete_correct", "score": 8.0, "comment": "Good",
            "evidence": [{"page": 1, "quote": "text"}], "audit": "disagree", "flag": True}]}

    def _rubric(self):
        return {"assessment_type": "lab_report", "total_points": 10,
                "items": [{"id": "I01", "title": "Intro", "max_points": 10}]}

    def _run(self, answers):
        return audit_report(self._rubric(), ["text on page 1"], self._grade(), FakeCall(answers),
                            make_ctx(), "en", "")["items"][0]

    def test_an_auditor_that_now_agrees_clears_the_flag(self):
        item = self._run([{"verdict": "agree", "reason": ""}])
        self.assertEqual(item["audit"], "agree")
        self.assertFalse(item["flag"])

    def test_an_audit_that_did_not_run_clears_the_flag_and_keeps_no_reason(self):
        item = self._run([NotRun("over_budget", "prompt exceeds the window")])
        self.assertEqual(item["audit"], "not_run")
        self.assertFalse(item["flag"])
        self.assertNotIn("audit_reason", item)

    def test_an_audit_that_did_not_run_drops_the_fingerprint_of_the_earlier_audit(self):
        grade = self._grade()
        grade["items"][0]["audit_fingerprint"] = "0123456789abcdef"
        item = audit_report(self._rubric(), ["text on page 1"], grade,
                            FakeCall([NotRun("over_budget", "prompt exceeds the window")]),
                            make_ctx(), "en", "")["items"][0]
        self.assertNotIn("audit_fingerprint", item)

    def test_an_arbitration_that_did_not_run_clears_the_flag(self):
        refusal = NotRun("invalid", "bad schema")
        item = self._run([{"verdict": "disagree", "reason": "bad"}, refusal, refusal])
        self.assertEqual(item["audit"], "not_run")
        self.assertFalse(item["flag"])
    def test_a_disagreement_the_grader_keeps_flags_with_the_fresh_reason(self):
        # Control: a real disagreement flags again, with the new reason of the auditor.
        item = self._run([
            {"verdict": "disagree", "reason": "bad"},
            {"status": "rated", "elements": [{"element": "x", "verdict": "present", "page": 1,
                                              "quote": "text on page 1"}], "comment": "Better"}])
        self.assertTrue(item["flag"])
        self.assertEqual(item["audit_reason"], "bad")
        self.assertNotIn("audit_regrade_reason", item)

class TestAuditSchemaFixesTheCount(unittest.TestCase):
    """Review round 1 of plans 35 and 36: the schema sent to the auditor fixes the number of verdicts to the number of
    elements of the grade, so a constrained decoder cannot return one too many or too few. Fictitious text only."""

    def test_the_schema_of_an_item_with_elements_fixes_the_count(self):
        ctx = make_ctx()
        ctx.schemas["audit_item"] = {"type": "object", "properties": {"verdict": {"type": "string"},
                                     "elements": {"type": "array", "items": {"type": "string"}}}}
        record = {"item_id": "I01", "status": "rated", "score": 8.0, "comment": "ok",
                  "evidence": [{"page": 1, "quote": "text"}], "audit": "not_run", "flag": False,
                  "elements": [{"element": "a", "verdict": "present", "page": 1},
                               {"element": "b", "verdict": "absent", "page": None},
                               {"element": "c", "verdict": "present", "page": 1}]}
        seen = []

        def call(prompt, schema, images=None):
            seen.append(schema)
            return {"verdict": "agree", "reason": "ok", "elements": ["present", "absent", "present"]}

        audit_item({"id": "I01", "title": "Intro", "max_points": 10}, record, ["text on page 1"], call, ctx)
        self.assertEqual((seen[0]["properties"]["elements"]["minItems"],
                          seen[0]["properties"]["elements"]["maxItems"]), (3, 3))
        self.assertNotIn("minItems", ctx.schemas["audit_item"]["properties"]["elements"])  # the shared schema is kept

    def test_the_shipped_schema_still_has_no_fixed_count(self):
        import json as _json
        shipped = _json.loads((_SCRIPTS_DIR.parent / "prompts" / "schemas.json").read_text(encoding="utf-8"))
        self.assertNotIn("minItems", shipped["audit_item"]["properties"]["elements"])


class TestAuditorNote(unittest.TestCase):
    """Plan 35, owner 2026-12-07: the auditor gives a verdict for each element of the grade and the code computes its
    own note from them, with the scale of the corrector. A model never writes a score. Fictitious text only (R34)."""

    RUBRIC = {"assessment_type": "lab_report", "total_points": 10,
              "items": [{"id": "I01", "title": "Intro", "max_points": 10}]}
    PAGES = ["text on page 1", "text on page 2"]

    def _record(self, **extra):
        record = {"item_id": "I01", "status": "rated", "level": "complete_correct", "score": 10.0, "comment": "Good",
                  "evidence": [{"page": 1, "quote": "text on page 1"}], "audit": "not_run", "flag": False,
                  "elements": [{"element": "a", "verdict": "present", "effective": "present", "page": 1},
                               {"element": "b", "verdict": "present", "effective": "present", "page": 1}]}
        record.update(extra)
        return record

    def _audit(self, answers, record=None):
        grade = {"report_id": "R01", "loop": 1, "items": [record or self._record()]}
        call = FakeCall(answers)
        result = audit_report(self.RUBRIC, self.PAGES, grade, call, make_ctx(), "en", "")
        return result["items"][0], call

    def test_the_note_of_the_auditor_follows_its_verdicts_with_the_scale_of_the_corrector(self):
        item, _ = self._audit([{"verdict": "agree", "reason": "ok", "elements": ["present", "present"]}])
        self.assertEqual((item["audit_score"], item["audit_level"]), (10.0, "complete_correct"))
        self.assertEqual(item["audit_elements"], ["present", "present"])

    def test_an_auditor_that_finds_every_element_absent_gives_zero(self):
        item, _ = self._audit([{"verdict": "disagree", "reason": "no", "elements": ["absent", "absent"]},
                               {"status": "rated", "elements": [{"element": "x", "verdict": "absent", "page": None,
                                                                 "quote": ""}], "missing": "all", "comment": "c"}])
        self.assertEqual(item["audit_elements"], ["absent", "absent"])
        self.assertEqual((item["audit_score"], item["audit_level"]), (0.0, "absent"))

    def test_the_corrector_score_is_not_touched_by_the_note_of_the_auditor(self):
        item, _ = self._audit([{"verdict": "agree", "reason": "ok", "elements": ["present", "absent"]}])
        self.assertEqual(item["score"], 10.0)
        self.assertLess(item["audit_score"], 10.0)

    def test_a_disagreement_after_the_arbitration_carries_the_note_of_the_auditor(self):
        decision = {"status": "rated", "elements": [{"element": "x", "verdict": "present", "page": 1,
                                                     "quote": "text on page 1"}], "comment": "Better"}
        item, _ = self._audit([{"verdict": "disagree", "reason": "bad", "elements": ["present", "absent"]}, decision])
        self.assertTrue(item["flag"])
        self.assertEqual(item["audit_elements"], ["present", "absent"])

    def test_an_answer_with_the_wrong_number_of_verdicts_is_asked_again(self):
        item, call = self._audit([{"verdict": "agree", "reason": "ok", "elements": ["present"]},
                                  {"verdict": "agree", "reason": "ok", "elements": ["present", "present"]}])
        self.assertEqual(len(call.prompts), 2)
        self.assertEqual(item["audit_elements"], ["present", "present"])

    def test_a_verdict_outside_present_partial_absent_is_asked_again(self):
        item, call = self._audit([{"verdict": "agree", "reason": "ok", "elements": ["present", "maybe"]},
                                  {"verdict": "agree", "reason": "ok", "elements": ["present", "partial"]}])
        self.assertEqual(len(call.prompts), 2)
        self.assertEqual(item["audit_elements"], ["present", "partial"])

    def test_an_answer_with_no_verdicts_is_asked_again(self):
        item, call = self._audit([{"verdict": "agree", "reason": "ok"},
                                  {"verdict": "agree", "reason": "ok", "elements": ["present", "present"]}])
        self.assertEqual(len(call.prompts), 2)

    def test_two_wrong_answers_in_a_row_leave_the_item_not_audited_and_say_so(self):
        item, _ = self._audit([{"verdict": "agree", "reason": "ok", "elements": ["present"]},
                               {"verdict": "agree", "reason": "ok", "elements": ["present"]}])
        self.assertEqual(item["audit"], "not_run")
        self.assertNotIn("audit_score", item)

    def test_a_grade_with_no_elements_gets_a_verdict_and_no_note(self):
        record = self._record()
        del record["elements"]
        item, _ = self._audit([{"verdict": "agree", "reason": "ok"}], record)
        self.assertEqual(item["audit"], "agree")
        self.assertNotIn("audit_score", item)

    def test_a_record_audited_before_the_note_existed_is_audited_once_more(self):
        record = self._record(audit="agree")
        from ugs_audit import audit_fingerprint as fingerprint
        record["audit_fingerprint"] = fingerprint(record)
        item, call = self._audit([{"verdict": "agree", "reason": "ok", "elements": ["present", "present"]}], record)
        self.assertEqual(len(call.prompts), 1)
        self.assertEqual(item["audit_score"], 10.0)

    def test_a_record_that_already_has_its_note_is_not_audited_again(self):
        from ugs_audit import audit_fingerprint as fingerprint
        record = self._record(audit="agree", audit_score=10.0, audit_level="complete_correct",
                              audit_elements=["present", "present"])
        record["audit_fingerprint"] = fingerprint(record)
        item, call = self._audit([], record)
        self.assertEqual(call.prompts, [])
        self.assertEqual(item["audit_score"], 10.0)

    def test_the_note_of_an_earlier_audit_never_reaches_the_next_prompt(self):
        record = self._record(audit="not_run", audit_score=3.0, audit_level="partial", audit_elements=["partial", "absent"])
        _, call = self._audit([{"verdict": "agree", "reason": "ok", "elements": ["present", "present"]}], record)
        for key in ("audit_score", "audit_level", "audit_elements"):
            self.assertNotIn(key, call.prompts[0])

    def test_the_prompt_asks_for_the_verdicts_and_the_shipped_schema_requires_them(self):
        import json
        schemas = json.loads((_SCRIPTS_DIR.parent / "prompts" / "schemas.json").read_text(encoding="utf-8"))
        schema = schemas["audit_item"]
        self.assertIn("elements", schema["required"])
        self.assertEqual(schema["properties"]["elements"]["items"]["enum"], ["present", "partial", "absent"])
        prompt = (_SCRIPTS_DIR.parent / "prompts" / "audit_item.md").read_text(encoding="utf-8")
        self.assertIn("elements", prompt)

class TestAuditFitsItsWindow(unittest.TestCase):
    """2026-12-28: 7 items of 2 real reports were not audited, the pages of the grader plus its quotes were over the window."""

    def setUp(self):
        from dataclasses import replace
        self.ctx = replace(make_ctx(), window_tokens=1000, reserve_tokens=0, audit_max_left_out=0.25)
        self.item = {"id": "I01", "title": "Intro", "max_points": 10}
        self.record = {"item_id": "I01", "status": "rated", "level": "complete_correct", "score": 8.0, "comment": "Good",
                       "evidence": [{"page": 9, "quote": "beta quote"}], "audit": "not_run", "flag": False}
        self.pages = [f"text{n} " + "w" * 390 for n in range(1, 11)]  # about 100 tokens a page, 10 pages

    def _audit(self, ctx=None, **values):
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        return audit_item(self.item, self.record, self.pages, call, ctx or self.ctx, section_pages=list(range(1, 11)),
                          **dict({"anchor_pages": [2, 3]}, **values)), call

    def test_the_farthest_pages_are_left_out_and_named(self):
        result, call = self._audit()
        self.assertEqual(result["verdict"], "agree")
        self.assertEqual(result["pages_sent"], [1, 2, 3, 4, 7, 8, 9, 10])  # 5 and 6 are the farthest from 2, 3 and the quoted 9
        self.assertIn("Pages not shown here for lack of room: 5, 6.", call.prompts[0])
        self.assertEqual(call.prompts[0].count("beta quote"), 1)  # the quote is no longer given twice
        self.assertLessEqual(self.ctx.count(call.prompts[0]), 1000)

    def test_the_section_and_the_quoted_pages_are_never_left_out(self):
        result, call = self._audit(anchor_pages=list(range(1, 11)))
        self.assertEqual(result, {"verdict": "not_run", "reason": "over_budget"})
        self.assertEqual(call.prompts, [])

    def test_no_more_than_the_share_is_left_out_and_zero_keeps_the_former_rule(self):
        from dataclasses import replace
        for ctx in (replace(self.ctx, window_tokens=700), replace(self.ctx, audit_max_left_out=0.0)):
            result, call = self._audit(ctx)
            self.assertEqual((result["verdict"], call.prompts), ("not_run", []))

    def test_a_prompt_that_fits_is_unchanged(self):
        from dataclasses import replace
        wide = replace(self.ctx, window_tokens=5000)
        _, new = self._audit(wide)
        _, old = self._audit(replace(wide, audit_max_left_out=0.0))
        self.assertEqual(new.prompts, old.prompts)
        self.assertNotIn("not shown here", new.prompts[0])

    def test_the_prompt_is_counted_with_the_model_of_the_auditor(self):
        # 4 items of a real report passed the count of the grader's model and were refused by the bridge, which counts with the auditor's.
        from dataclasses import replace
        ctx = replace(self.ctx, window_tokens=1300, audit_count=lambda text: len(text) // 3)
        result, call = self._audit(ctx)
        self.assertEqual(result["verdict"], "agree")
        self.assertLess(len(result["pages_sent"]), 10)
        self.assertLessEqual(ctx.audit_count(call.prompts[0]), 1300)

    def test_the_decision_after_a_disagreement_reads_the_same_pages(self):
        sections = {"items": {"I01": {"status": "ok", "pages": [2, 3]}}}
        record = dict(self.record, revised_from=1, pages_sent=list(range(1, 11)))
        proof = "the measured value of the motor speed is given here"
        self.pages[8] = proof + " " + "w" * 340
        decision = {"status": "rated", "elements": [{"element": "e", "verdict": "present", "page": 9, "quote": proof}], "comment": "ok"}
        call = FakeCall([{"verdict": "disagree", "reason": "no"}, decision])
        audit_report({"items": [self.item]}, self.pages, {"report_id": "R01", "loop": 2, "items": [record]}, call, self.ctx, "en", "", None,
                     sections=sections)
        self.assertEqual(len(call.prompts), 2)
        self.assertNotIn("### Page 5\n", call.prompts[1])
        self.assertIn("### Page 9\n", call.prompts[1])


class TestAuditSectionPages(unittest.TestCase):
    """Plan 38 (owner, 2026-12-07): the auditor sees the exact pages the grader saw, and no other."""

    def setUp(self):
        self.ctx = make_ctx()
        self.item = {"id": "I01", "title": "Intro", "max_points": 10}
        self.record = {"item_id": "I01", "status": "rated", "level": "complete_correct", "score": 8.0, "comment": "Good",
                       "evidence": [{"page": 2, "quote": "beta quote"}], "audit": "not_run", "flag": False}
        self.pages = ["alpha one page", "beta two page", "gamma three page"]

    def test_the_audit_prompt_holds_the_section_pages_and_no_other(self):
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        audit_item(self.item, self.record, self.pages, call, self.ctx, section_pages=[2])
        self.assertIn("beta two page", call.prompts[0])
        self.assertNotIn("alpha one", call.prompts[0])
        self.assertNotIn("gamma three", call.prompts[0])

    def test_section_pages_outside_the_report_are_a_named_not_run_and_not_over_budget(self):
        # Review round 1 (2026-12-07): pages that are not in the report said over_budget, which points to a wrong remedy.
        for numbers in ([7, 9], []):
            with self.subTest(numbers=numbers):
                call = FakeCall([{"verdict": "agree", "reason": "ok"}])
                result = audit_item(self.item, self.record, self.pages, call, self.ctx, section_pages=numbers)
                self.assertEqual(result, {"verdict": "not_run", "reason": "section_pages_missing"})
                self.assertEqual(call.prompts, [])

    def test_a_section_that_does_not_fit_is_not_run_and_never_cut(self):
        pages = ["word " * 20000, "word " * 20000]
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        result = audit_item(self.item, self.record, pages, call, self.ctx, section_pages=[1, 2])
        self.assertEqual(result, {"verdict": "not_run", "reason": "over_budget"})
        self.assertEqual(call.prompts, [])

    def test_a_report_audit_uses_the_section_pages_of_the_item_and_of_its_arbitration(self):
        rubric = {"items": [self.item]}
        grade = {"report_id": "R01", "loop": 1, "items": [self.record]}
        sections = {"items": {"I01": {"status": "ok", "pages": [2]}}}
        decision = {"status": "rated", "elements": [{"element": "e", "verdict": "present", "page": 2,
                                                     "quote": "beta two page"}], "comment": "ok"}
        call = FakeCall([{"verdict": "disagree", "reason": "no"}, decision])
        result = audit_report(rubric, self.pages, grade, call, self.ctx, "en", "", None, sections=sections)
        self.assertEqual(len(call.prompts), 2)
        for prompt in call.prompts:
            self.assertNotIn("alpha one", prompt)
            self.assertNotIn("gamma three", prompt)
        self.assertIn("arbitration", result["items"][0])
    def test_a_rated_item_with_no_ok_section_is_not_audited(self):
        rubric = {"items": [self.item]}
        grade = {"report_id": "R01", "loop": 1, "items": [self.record]}
        call = FakeCall([])
        result = audit_report(rubric, self.pages, grade, call, self.ctx, "en", "", None,
                              sections={"items": {"I01": {"status": "section_conflict"}}})
        self.assertEqual(result["items"][0]["audit"], "not_run")
        self.assertEqual(call.prompts, [])


class TestAuditPagesSent(unittest.TestCase):
    """Plan 43 task 1: the audit names the pages it was shown, in its result and in the audited record, and the grade
    record's own `pages_sent` never reaches the audit prompt."""

    def setUp(self):
        self.ctx = make_ctx()
        self.item = {"id": "I01", "title": "Intro", "max_points": 10}
        self.record = {"item_id": "I01", "status": "rated", "level": "complete_correct", "score": 8.0, "comment": "Good",
                       "evidence": [{"page": 2, "quote": "beta quote"}], "audit": "not_run", "flag": False,
                       "pages_sent": [2]}
        self.pages = ["alpha one page", "beta two page", "gamma three page"]

    def test_the_audit_result_names_the_pages_shown_for_a_section(self):
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        result = audit_item(self.item, self.record, self.pages, call, self.ctx, section_pages=[3, 2])
        self.assertEqual(result["pages_sent"], [2, 3])

    def test_the_audit_result_names_every_page_when_the_report_fits_and_there_is_no_section(self):
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        result = audit_item(self.item, self.record, self.pages, call, self.ctx)
        self.assertEqual(result["pages_sent"], [1, 2, 3])

    def test_the_grade_pages_sent_never_reach_the_audit_prompt(self):
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        audit_item(self.item, dict(self.record, audit_pages_sent=[1]), self.pages, call, self.ctx, section_pages=[2])
        self.assertNotIn("pages_sent", call.prompts[0])

    def test_an_audited_record_keeps_the_pages_the_auditor_was_shown(self):
        rubric = {"items": [self.item]}
        grade = {"report_id": "R01", "loop": 1, "items": [self.record]}
        call = FakeCall([{"verdict": "agree", "reason": "ok"}])
        result = audit_report(rubric, self.pages, grade, call, self.ctx, "en", "", None,
                              sections={"items": {"I01": {"status": "ok", "pages": [2]}}})
        self.assertEqual(result["items"][0]["audit_pages_sent"], [2])
        self.assertEqual(result["items"][0]["pages_sent"], [2])  # the grader's own record is kept

    def test_an_audit_that_did_not_run_records_no_page(self):
        result = audit_item(self.item, self.record, self.pages, FakeCall([]), self.ctx, section_pages=[7])
        self.assertNotIn("pages_sent", result)


if __name__ == '__main__':
    unittest.main()
