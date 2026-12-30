# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-12

"""
Offline tests of review_step.py (Issue #126, plan 44 Tasks 5 and 7): the review of one whole report drives the unit functions
of ugs_review in phases, saves its state after each unit, charges a confirmed problem to the element it names and takes the
points by script. The model calls are scripted and the report is fictitious (R34). Failure paths asserted beside the
happy ones (R20).
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import quote_match
import review_checks
import review_step
import ugs_config
import ugs_review
from ugs_bridge import NotRun
from ugs_text import StepContext

SKILL = Path(__file__).resolve().parent.parent.parent
NAMES = ("review_chunk", "review_figure", "review_equation", "review_table", "review_confirm", "review_summary",
         "review_audit", "review_rework")
PROMPTS = {name: (SKILL / "prompts" / f"{name}.md").read_text(encoding="utf-8") for name in NAMES}
SCHEMAS = json.loads((SKILL / "prompts" / "schemas.json").read_text(encoding="utf-8"))
QUOTE = quote_match.read_quote_settings(ugs_config.default_path())
CHECKS = review_checks.load_checks()
SETTINGS = dict(ugs_review.load_settings(), apply_deductions=False)
PAGES = ["Introduction of the fictitious report.\n\nThe gain is given by the relation a equals b plus c in this section.",
         "The simulation shows a stable response with an overshoot of ten percent at the step.\n\nFigure 3 shows the response of the loop."]
RUBRIC = {"items": [{"id": "I01", "title": "Theory", "max_points": 10, "elements": [{"id": "E1", "text": "the model"}, {"id": "E2", "text": "the proof"}]},
                    {"id": "I02", "title": "Results", "max_points": 6}]}
GRADE = {"items": [{"item_id": "I01", "status": "rated", "elements": [{"id": "E1", "element": "the model", "effective": "present"},
                                                                      {"id": "E2", "element": "the proof", "effective": "present"}]},
                   {"item_id": "I02", "status": "rated", "elements": []}]}
SECTIONS = {"headings": [], "items": {"I01": {"status": "ok", "pages": [1], "title_id": "S1"},
                                      "I02": {"status": "ok", "pages": [2], "title_id": "S2"}}}
FIGURES = {"figures": [{"figure_id": "F1", "page": 2, "caption": "Figure 3 Step response", "printed_number": "3", "kind": "chart",
                        "model_image": "F1.jpg"}]}
WRONG = {"check": "coherence", "verdict": "wrong", "element": "E1", "page": 1, "place": "the gain is given by the relation a equals b plus c",
         "note": "a term is missing"}


class Calls:
    """One scripted call per role, answering by the schema it is given; the prompts are kept per role."""

    def __init__(self, chunk=None, element=None, confirm=None, fail=None, refuse_chunks=False, unreadable_elements=False):
        self.chunk, self.element, self.confirm, self.fail = chunk or [], element, confirm, fail
        self.unreadable_elements = unreadable_elements  # the vision answer never becomes readable JSON (cut at the reply reserve)
        self.refuse_chunks = refuse_chunks  # the bridge refuses every item answer as invalid
        self.log = []

    def role(self, name):
        def call(prompt, schema, images=None):
            self.log.append(name)
            if self.fail == name:
                raise NotRun("unreachable", "down")
            props = set(schema.get("properties", {}))
            if {"findings", "cohesion"} <= props:
                if self.refuse_chunks:
                    raise NotRun("invalid", "findings[0].check not in enum")
                findings = self.chunk.pop(0) if self.chunk else []
                return {"findings": findings, "cohesion": "ok", "project_management": {"positive": [], "improve": []}}
            if {"findings", "coherence"} <= props:
                if self.unreadable_elements:
                    raise NotRun("unparsable", "Failed to parse JSON")
                return self.element or {"findings": [], "coherence": "sound", "explained": True}
            if props == {"verdicts"}:
                return self.confirm or {"verdicts": [{"verdict": "agree", "reason": "r"}]}
            if props == {"text"}:
                return {"text": " ".join(["word"] * 220)}
            if props == {"sentences"}:
                # 220 words in all, spread over the number of sentences asked.
                count = schema["properties"]["sentences"]["minItems"]
                return {"sentences": [" ".join(["word"] * (220 // count + (i < 220 % count))) for i in range(count)]}
            return {"notes": "n"}
        return call

    @property
    def map(self):
        return {"grader": self.role("grader"), "vision": self.role("vision"), "auditor": self.role("auditor")}


def make_ctx(window=100000):
    return StepContext(prompts=dict(PROMPTS), schemas=SCHEMAS, levels={}, window_tokens=window, reserve_tokens=100,
                       count=lambda text: len(text.split()), grade_retries=1, audit_retries=1, min_word_len=3)


class ReviewStepTests(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.saved = []

    def run_review(self, calls, state=None, sections=SECTIONS, figures=FIGURES, ctx=None, pages=PAGES, equations=None):
        return review_step.review_report(RUBRIC, pages, GRADE, sections, figures, None, equations, self.tmp, calls.map, ctx or make_ctx(), "en",
                                         SETTINGS, QUOTE, CHECKS, 0.5, "0.001", state, lambda current: self.saved.append(json.dumps(current)))

    def test_the_model_roles_change_in_the_order_of_the_phases_and_five_times_at_most(self):
        # Plan 44 Task 7 asked for at most three role changes per report. The general text needs the confirmed reviews,
        # then an audit and a rework, so the measured order is chunks (grader), elements (vision), confirmation (auditor),
        # text (grader), audit (auditor), rework (grader): 5 changes, ruled 2026-12-17 (about two more model loads per report).
        calls = Calls(chunk=[[WRONG]])
        self.run_review(calls)
        order = [role for position, role in enumerate(calls.log) if position == 0 or calls.log[position - 1] != role]
        self.assertEqual(order, ["grader", "vision", "auditor", "grader", "auditor", "grader"])
        self.assertLessEqual(len(order) - 1, 5)

    def test_a_confirmed_problem_takes_a_fifth_of_its_element_and_is_not_applied_in_report_only(self):
        calls = Calls(chunk=[[WRONG]])
        state = self.run_review(calls)
        self.assertEqual(state["counts"]["confirmed"], 1)
        # I01 is worth 10, two elements of 5, one problem takes 20 percent of 5
        self.assertEqual(state["deductions"]["I01"]["points"], "1.000")
        self.assertEqual(state["deductions"]["I01"]["score_after"], "9.000")
        self.assertTrue(state["complete"])
        self.assertEqual(len(state["summary"]["text"].split()), 220)

    def test_a_problem_the_auditor_disagrees_with_costs_nothing_and_is_a_note(self):
        calls = Calls(chunk=[[WRONG]], confirm={"verdicts": [{"verdict": "disagree", "reason": "fine"}]})
        state = self.run_review(calls)
        self.assertEqual((state["counts"]["confirmed"], state["counts"]["disagreed"]), (0, 1))
        self.assertEqual(state["deductions"], {})

    def test_an_item_with_no_element_confirms_a_problem_but_takes_no_points(self):
        none = dict(WRONG, element="none", page=2, place="the simulation shows a stable response with an overshoot of ten percent")
        calls = Calls(chunk=[[], [none]])
        state = self.run_review(calls)
        self.assertEqual(state["counts"]["confirmed"], 1)
        self.assertNotIn("I02", state["deductions"])

    def test_a_figure_is_reviewed_by_the_vision_role_with_its_citing_passage(self):
        state = self.run_review(Calls())
        self.assertEqual(state["elements"]["Figure 3"]["status"], "done")
        self.assertEqual(state["elements"]["Figure 3"]["item_id"], "I02")
        self.assertEqual(state["elements"]["Figure 3"]["cited"], 1)

    def test_each_element_keeps_the_rectangle_the_highlight_will_use(self):
        # owner 2026-12-12: a non conforming equation is highlighted with its comment
        equations = {"pages": {"1": {"equations": [{"index": 1, "after": "a = b", "status": "verified", "rect": [1.0, 2.0, 3.0, 4.0]}]}}}
        figures = {"figures": [dict(FIGURES["figures"][0], rect=[5.0, 6.0, 7.0, 8.0])]}
        tables = [{"element_type": "table", "markdown": "| a |", "caption": "Table 2 Gains", "page": 1, "rect": [9.0, 9.5, 10.0, 11.0], "element_id": "T1"}]
        jobs = review_step.element_jobs(PAGES, figures, tables, equations, self.tmp, 10, 1)
        self.assertEqual({job["kind"]: job["rect"] for job in jobs},
                         {"figure": [5.0, 6.0, 7.0, 8.0], "table": [9.0, 9.5, 10.0, 11.0], "equation": [1.0, 2.0, 3.0, 4.0]})

    def test_the_state_of_an_element_carries_its_rectangle_for_the_annex_and_the_pdf(self):
        figures = {"figures": [dict(FIGURES["figures"][0], rect=[5.0, 6.0, 7.0, 8.0])]}
        state = self.run_review(Calls(), figures=figures)
        self.assertEqual(state["elements"]["Figure 3"]["rect"], [5.0, 6.0, 7.0, 8.0])

    def test_elements_on_pages_the_owner_excluded_are_not_reviewed(self):
        # owner 2026-12-12: the annexes hold nothing to evaluate
        figures = {"figures": [dict(FIGURES["figures"][0], page=2)]}
        state = review_step.review_report(RUBRIC, PAGES, GRADE, SECTIONS, figures, None, None, self.tmp, Calls().map, make_ctx(), "en",
                                          SETTINGS, QUOTE, CHECKS, 0.5, "0.001", None, lambda current: None, skip_pages={2})
        self.assertEqual(state["elements"], {})

    def test_an_equation_is_sent_with_the_image_of_its_page_when_the_equation_step_made_one(self):
        # R01 2026-12-12: the prompt says "from its image" and no image was sent, and 56 of 70 equations came back wrong
        (self.tmp / "model_images").mkdir()
        (self.tmp / "model_images" / "equations_p001_raw.png").write_bytes(b"png")
        equations = {"pages": {"1": {"equations": [{"index": 1, "after": "a = b + c", "status": "verified", "number_layer": "1"}]}}}
        jobs = review_step.element_jobs(PAGES, None, None, equations, self.tmp, 10, 1)
        self.assertEqual(Path(jobs[0]["image"]).name, "equations_p001_raw.png")
        none = review_step.element_jobs(PAGES, None, None, equations, self.tmp / "other", 10, 1)
        self.assertIsNone(none[0]["image"])

    def equation_review(self, status, fault):
        pages = [PAGES[0] + "\n\n[equation p1 #1] a = b + c", PAGES[1]]
        equations = {"pages": {"1": {"equations": [{"index": 1, "after": "a = b + c", "status": status, "number_layer": "1",
                                                      "rect": [1, 2, 3, 4]}]}}}
        finding = {"check": "coherence", "verdict": "wrong", "element": "E1", "page": 1, "place": "[equation p1 #1]", "note": "n",
                   "fault": fault}
        calls = Calls(element={"findings": [finding], "coherence": "sound", "explained": True})
        return self.run_review(calls, pages=pages, equations=equations, figures=None)

    def test_a_transcription_fault_on_an_equation_two_independent_readers_verified_is_overruled_not_charged(self):
        # R01 2026-12-12: 5 of the 29 problems shown on the report were `transcription` faults on equations that MinerU and Qwen read alike
        state = self.equation_review("verified", "transcription")
        self.assertEqual(state["counts"]["confirmed"], 0)
        self.assertEqual(state["overruled"], 1)

    def test_a_transcription_fault_on_an_equation_left_for_review_and_other_faults_on_a_verified_one_are_kept(self):
        for status, fault in (("needs_review", "transcription"), ("verified", "unit")):
            with self.subTest(status=status, fault=fault):
                state = self.equation_review(status, fault)
                self.assertEqual(state["counts"]["confirmed"], 1)
                self.assertEqual(state["overruled"], 0)

    def test_an_element_whose_answer_never_becomes_readable_is_named_and_does_not_block_the_report(self):
        # R01 2026-12-12: one equation made the vision model write 4096 tokens of a string that never ends, on every retry; the
        # whole review stayed blocked and the general text was never written
        state = self.run_review(Calls(unreadable_elements=True))
        self.assertEqual((state["counts"]["not_run"], state["counts"]["unreadable"]), (0, 1))
        self.assertTrue(state["complete"])
        self.assertIn("summary", state)
        self.assertEqual({u["code"] for u in state["elements"].values()}, {"unparsable"})  # named, never hidden

    def test_an_element_the_model_refuses_as_invalid_still_blocks_the_review(self):
        calls = Calls(element={"findings": [], "coherence": "weird"})
        state = self.run_review(calls)
        self.assertEqual((state["counts"]["not_run"], state["counts"]["unreadable"]), (1, 0))
        self.assertFalse(state["complete"])

    def test_a_confirmation_made_before_new_findings_arrived_is_asked_again(self):
        # R01 2026-12-12: items rerun after a refusal kept a confirmation made on no findings
        state = self.run_review(Calls())
        self.assertEqual(state["counts"]["confirmed"], 0)
        state["items"]["I01"] = {"status": "not_run", "not_run": ["invalid"], "pages": [1], "findings": []}
        again = Calls(chunk=[[WRONG]])
        state = self.run_review(again, state=state)
        self.assertEqual(state["counts"]["confirmed"], 1)
        self.assertIn("auditor", again.log)

    def test_the_general_text_is_written_only_when_every_unit_ran_and_is_not_kept_stale(self):
        # review round 1 of plan 44: a text written over an incomplete review stayed after the resume
        partial = self.run_review(Calls(refuse_chunks=True))  # the bridge refuses the item answers: units are left
        self.assertGreater(partial["counts"]["not_run"], 0)
        self.assertNotIn("summary", partial)
        full = self.run_review(Calls(), state=partial)
        self.assertEqual(full["counts"]["not_run"], 0)
        self.assertEqual(len(full["summary"]["text"].split()), 220)
        later = self.run_review(Calls(chunk=[[WRONG]]), state=json.loads(json.dumps(full)))  # nothing asked again
        self.assertEqual(later["summary"]["text"], full["summary"]["text"])

    def test_a_section_too_large_is_skipped_and_named_not_a_block_for_ever(self):
        state = self.run_review(Calls(), ctx=make_ctx(window=60))
        self.assertEqual(state["items"]["I01"]["not_run"], ["section_too_large"])
        self.assertEqual(state["counts"]["skipped"], 2)
        self.assertEqual(state["counts"]["not_run"], 0)  # nothing a retry can change

    def test_a_unit_done_on_other_inputs_is_reviewed_again(self):
        state = self.run_review(Calls())
        grade = json.loads(json.dumps(GRADE))
        grade["items"][0]["elements"][0]["effective"] = "absent"  # the grade changed under the review
        again = Calls()
        review_step.review_report(RUBRIC, PAGES, grade, SECTIONS, FIGURES, None, None, self.tmp, again.map, make_ctx(), "en",
                                  SETTINGS, QUOTE, CHECKS, 0.5, "0.001", state, lambda current: None)
        self.assertGreaterEqual(again.log.count("grader"), 1)

    def test_a_unit_is_reviewed_again_when_its_prompt_or_the_checks_changed(self):
        # owner 2026-12-12: the equation prompt now asks for variables, units and notation, so its old verdicts do not stand
        state = self.run_review(Calls())
        ctx = make_ctx()
        ctx.prompts["review_figure"] = ctx.prompts["review_figure"] + "\nA new instruction."
        again = Calls()
        review_step.review_report(RUBRIC, PAGES, GRADE, SECTIONS, FIGURES, None, None, self.tmp, again.map, ctx, "en", SETTINGS, QUOTE,
                                  CHECKS, 0.5, "0.001", state, lambda current: None)
        self.assertEqual(again.log, ["vision"])  # the figure only: the items and the confirmations did not change
        changed = [dict(check, instruction={"fr": "x", "en": "A new instruction on units."}) for check in CHECKS]
        again = Calls()
        review_step.review_report(RUBRIC, PAGES, GRADE, SECTIONS, FIGURES, None, None, self.tmp, again.map, make_ctx(), "en", SETTINGS, QUOTE,
                                  changed, 0.5, "0.001", state, lambda current: None)
        self.assertIn("grader", again.log)

    def test_an_item_whose_page_text_changed_is_reviewed_again(self):
        # review round 2 of plan 44: a page repaired by the equation or OCR step kept its old findings
        state = self.run_review(Calls())
        again = Calls()
        review_step.review_report(RUBRIC, ["Introduction repaired.\n\nThe gain is given by a new relation here."] + PAGES[1:], GRADE, SECTIONS,
                                  FIGURES, None, None, self.tmp, again.map, make_ctx(), "en", SETTINGS, QUOTE, CHECKS, 0.5, "0.001",
                                  state, lambda current: None)
        self.assertIn("grader", again.log)

    def test_two_elements_with_the_same_printed_number_are_both_reviewed(self):
        figures = {"figures": [dict(FIGURES["figures"][0]), dict(FIGURES["figures"][0], figure_id="F2", page=1)]}
        state = self.run_review(Calls(), figures=figures)
        self.assertEqual(len([k for k in state["elements"] if k.startswith("Figure 3")]), 2)

    def test_the_items_are_taken_in_natural_order_so_i2_comes_before_i10(self):
        self.assertEqual(sorted(["I10", "I2", "I1"], key=review_step.natural), ["I1", "I2", "I10"])

    def test_a_resume_asks_only_what_is_left(self):
        first = Calls(fail="auditor")
        with self.assertRaises(NotRun):
            self.run_review(Calls(chunk=[[WRONG]], fail="auditor"))
        saved = json.loads(self.saved[-1])
        again = Calls(chunk=[[WRONG]])
        state = self.run_review(again, state=saved)
        self.assertEqual(again.log.count("grader"), 2)  # the two chunks were saved, only the general text asks the grader again
        self.assertEqual(state["counts"]["confirmed"], 1)
        del first

    def test_an_entry_of_a_seeded_state_that_this_grade_no_longer_produces_is_dropped(self):
        # code review round 2 (2026-12-18): loop 2 starts from the review state of loop 1; an item the grade does not rate any more
        # or an element no page offers any more must not keep charging its findings to the report
        stale = {"items": {"I99": {"status": "done", "findings": [dict(WRONG)], "fingerprint": "old"}},
                 "elements": {"p9-old": {"status": "done", "item_id": "I99", "findings": [dict(WRONG)], "fingerprint": "old", "rect": None}},
                 "confirmation": {"I99": {"status": "done", "confirmed": [dict(WRONG)], "fingerprint": "old"}}}
        state = self.run_review(Calls(), state=stale)
        self.assertNotIn("I99", state["items"])
        self.assertNotIn("p9-old", state["elements"])
        self.assertNotIn("I99", state["confirmation"])
        self.assertEqual(state["counts"]["confirmed"], 0)

    def test_a_section_too_large_for_the_window_is_not_run_with_its_code_and_blocks_the_count(self):
        state = self.run_review(Calls(), ctx=make_ctx(window=60))
        self.assertEqual(state["items"]["I01"]["status"], "not_run")
        self.assertEqual(state["items"]["I01"]["not_run"], ["section_too_large"])
        self.assertGreater(state["counts"]["skipped"], 0)  # named, not a block: nothing a retry can change

    def test_an_item_with_no_section_is_left_out_and_nothing_is_invented(self):
        sections = {"headings": [], "items": {"I01": {"status": "ok", "pages": [1], "title_id": "S1"}, "I02": {"status": "missing", "pages": []}}}
        state = self.run_review(Calls(), sections=sections, figures=None)
        self.assertNotIn("I02", state["items"])

    def test_a_model_that_cannot_be_reached_propagates_and_the_state_is_saved_before(self):
        with self.assertRaises(NotRun):
            self.run_review(Calls(fail="vision"))
        self.assertTrue(self.saved)  # the items reviewed before the figure were saved


if __name__ == "__main__":
    unittest.main()
