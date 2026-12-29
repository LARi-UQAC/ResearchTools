# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
Offline tests of ugs_review.py (Issue #126, plan 44 Tasks 2 to 6, owner 2026-12-07): the technical review of an item with
only the checks that apply, the review of a figure, a table or an equation with every passage that cites it, the
verification of every place, the auditor's confirmation of each `wrong` finding, and the general text of 200 to 250 words.
The model calls are injected and the reports are fictitious (R34), so no model and no PDF are needed. Failure paths are
asserted beside the happy paths (R20).
"""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import quote_match
import review_checks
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
PAGES = ["Introduction of the fictitious report.\n\nThe gain is given by the relation a equals b plus c in this section.",
         "The simulation shows a stable response with an overshoot of ten percent at the step.\n\nFigure 3 shows the response."]
ITEM = {"id": "I04", "title": "Theory", "max_points": 10, "elements": [{"id": "E1", "text": "the model"}, {"id": "E2", "text": "the proof"}]}
RECORD = {"elements": [{"id": "E1", "element": "the model", "effective": "present"},
                       {"id": "E2", "element": "the proof", "effective": "partial"}]}


class Call:
    """A scripted model call: the answers are queued, the prompts and images kept."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts, self.images = [], []
        self.one = lambda sentence, wanted: sentence  # answer to a request on one sentence: by default it does not help
        self.ones = 0

    def __call__(self, prompt, schema, images=None):
        single = re.search(r"Rewrite the sentence below .* about (\d+) words(?s:.*)\n(.*)\Z", prompt)
        if single:
            self.ones += 1
            return {"sentences": [self.one(single[2], int(single[1]))]}
        self.prompts.append(prompt)
        self.images.append(images)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def make_ctx(retries=1):
    return StepContext(prompts=dict(PROMPTS), schemas=SCHEMAS, levels={}, window_tokens=100000, reserve_tokens=100,
                       count=lambda s: 10, grade_retries=retries, audit_retries=retries, min_word_len=3)


def finding(verdict="wrong", element="E1", check="coherence", page=1, place="the gain is given by the relation a equals b plus c",
            note="a term is missing", fault=None):
    fault = fault or ("term" if verdict == "wrong" else "none")  # what is wrong: variable, unit, notation, sign, term, ...
    return {"check": check, "verdict": verdict, "element": element, "page": page, "place": place, "note": note, "fault": fault}


def chunk_answer(*findings):
    return {"findings": list(findings), "cohesion": "The text holds together.", "project_management": {"positive": ["a schedule"], "improve": []}}


def words(count):
    return " ".join(["word"] * count)


class SettingsTests(unittest.TestCase):

    def test_the_shipped_settings_load_with_their_numbers(self):
        settings = ugs_review.load_settings()
        self.assertEqual((settings["summary_min_words"], settings["summary_max_words"]), (200, 250))
        self.assertGreater(settings["confirm_batch"], 0)
        self.assertIs(settings["apply_deductions"], False)

    def test_a_missing_key_is_named_with_its_file(self):
        path = Path(self._testMethodName + ".json")
        path.write_text("{}", encoding="utf-8")
        self.addCleanup(path.unlink)
        with self.assertRaises(ugs_review.ReviewError) as caught:
            ugs_review.load_settings(path)
        self.assertIn("review.summary_min_words", str(caught.exception))

    def test_a_range_that_is_reversed_is_refused(self):
        path = Path(self._testMethodName + ".json")
        raw = json.loads(ugs_config.default_path().read_text(encoding="utf-8"))
        raw["review.summary_min_words"]["value"], raw["review.summary_max_words"]["value"] = 300, 200
        path.write_text(json.dumps(raw), encoding="utf-8")
        self.addCleanup(path.unlink)
        with self.assertRaises(ugs_review.ReviewError):
            ugs_review.load_settings(path)


class ElementsTests(unittest.TestCase):

    def test_the_credit_of_an_element_follows_its_verdict(self):
        found = ugs_review.item_elements(ITEM, RECORD, 0.5)
        self.assertEqual([(e["id"], e["credit"]) for e in found], [("E1", 1), ("E2", 0.5)])

    def test_an_item_with_no_element_is_an_empty_list_and_the_prompt_block_says_none(self):
        self.assertEqual(ugs_review.item_elements({"id": "I01"}, {}, 0.5), [])
        self.assertIn("none", ugs_review.elements_block([]))

    def test_the_schema_is_fixed_to_the_elements_and_checks_and_the_original_is_not_changed(self):
        fixed = ugs_review.finding_schema(SCHEMAS["review_chunk"], ["E1", "E2"], ["equation", "coherence"])
        properties = fixed["properties"]["findings"]["items"]["properties"]
        self.assertEqual(properties["element"]["enum"], ["E1", "E2", "none", None])  # a finding on no element in particular says none
        self.assertEqual(properties["element"]["type"], ["string", "null"])
        self.assertEqual(properties["check"]["enum"], ["equation", "coherence"])
        self.assertNotIn("enum", SCHEMAS["review_chunk"]["properties"]["findings"]["items"]["properties"]["element"])
        none = ugs_review.finding_schema(SCHEMAS["review_chunk"], [], ["coherence"])
        # an item with no element: the model may answer "none" or null (R01 2026-12-12: null was refused as invalid, 7 units)
        self.assertEqual(none["properties"]["findings"]["items"]["properties"]["element"], {"type": ["string", "null"], "enum": ["none", None]})

    def test_a_null_element_of_an_item_with_no_element_is_read_as_none(self):
        item = {"id": "I09", "title": "Results", "max_points": 6}
        answer = chunk_answer(dict(finding(verdict="doubtful"), element=None))
        result = ugs_review.review_chunk(item, {"elements": []}, [1, 2], PAGES, Call(answer), make_ctx(), "en", QUOTE, CHECKS, [], 0.5)
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["findings"][0]["element"], "none")
        # R01 2026-12-12: an item that HAS elements got null for a finding on none of them, and the bridge refused it
        general = chunk_answer(dict(finding(verdict="doubtful"), element=None))
        with_elements = ugs_review.review_chunk(ITEM, RECORD, [1, 2], PAGES, Call(general), make_ctx(1), "en", QUOTE, CHECKS, [], 0.5)
        self.assertEqual((with_elements["status"], with_elements["findings"][0]["element"]), ("done", "none"))


class VerifyTests(unittest.TestCase):

    def test_a_wrong_finding_with_a_place_found_is_kept_placed_and_the_page_corrected(self):
        kept, dropped = ugs_review.verify_findings([finding(page=2)], PAGES, QUOTE)
        self.assertEqual((len(kept), dropped), (1, 0))
        self.assertTrue(kept[0]["placed"])
        self.assertEqual(kept[0]["page"], 1)

    def test_a_wrong_finding_whose_place_is_not_on_the_pages_is_dropped_and_counted(self):
        kept, dropped = ugs_review.verify_findings([finding(place="a sentence the student never wrote at all")], PAGES, QUOTE)
        self.assertEqual((kept, dropped), ([], 1))

    def test_a_doubtful_finding_without_a_place_is_kept_as_a_note_not_placed(self):
        kept, dropped = ugs_review.verify_findings([finding(verdict="doubtful", place="nothing like it in the report")], PAGES, QUOTE)
        self.assertEqual((len(kept), dropped), (1, 0))
        self.assertFalse(kept[0]["placed"])

    def test_an_element_finding_may_name_the_label_of_its_element_as_its_place(self):
        kept, dropped = ugs_review.verify_findings([finding(place="Figure 3 has no unit on its axis")], PAGES, QUOTE, ["Figure 3"])
        self.assertEqual((len(kept), dropped), (1, 0))
        self.assertTrue(kept[0]["placed"])
        _, dropped = ugs_review.verify_findings([finding(place="Figure 3 has no unit on its axis")], PAGES, QUOTE, ["Figure 9"])
        self.assertEqual(dropped, 1)


class ChunkTests(unittest.TestCase):

    def run_chunk(self, call, retries=1):
        return ugs_review.review_chunk(ITEM, RECORD, [1, 2], PAGES, call, make_ctx(retries), "en", QUOTE, CHECKS, [], 0.5)

    def test_a_valid_answer_gives_the_findings_verified_and_the_checks_that_applied(self):
        call = Call(chunk_answer(finding(), finding(verdict="sound", place="the response is stable")))
        result = self.run_chunk(call)
        self.assertEqual(result["status"], "done")
        self.assertEqual([f["verdict"] for f in result["findings"]], ["wrong", "sound"])
        self.assertIn("coherence", result["checks"])
        self.assertEqual(result["project_management"]["positive"], ["a schedule"])

    def test_the_prompt_holds_the_pages_the_elements_and_only_the_checks_that_apply(self):
        call = Call(chunk_answer())
        self.run_chunk(call)
        prompt = call.prompts[0]
        self.assertIn("### Page 1", prompt)
        self.assertIn("E2: the proof", prompt)
        self.assertNotIn("Equations:", prompt)  # no equation in these pages, so that check is not offered

    def test_an_element_the_item_lacks_is_refused_asked_again_then_the_chunk_is_not_run(self):
        bad = chunk_answer(finding(element="E9"))
        call = Call(bad, bad)
        result = self.run_chunk(call, retries=1)
        self.assertEqual((result["status"], result["code"]), ("not_run", "invalid_answer"))
        self.assertEqual(len(call.prompts), 2)
        self.assertIn("refused", call.prompts[1])

    def test_a_check_that_did_not_apply_is_refused(self):
        call = Call(chunk_answer(finding(check="equation")), chunk_answer(finding()))
        result = self.run_chunk(call)
        self.assertEqual(result["status"], "done")  # the second answer is valid
        self.assertEqual(len(call.prompts), 2)

    def test_an_answer_the_bridge_refuses_as_invalid_or_unparsable_costs_the_chunk_not_the_run(self):
        # Real R01 2026-12-12: an item whose answer broke the schema stopped the whole review with `invalid`
        for kind in ("invalid", "unparsable"):
            result = self.run_chunk(Call(NotRun(kind, "findings[0].element not in enum"), NotRun(kind, "findings[0].element not in enum")))
            self.assertEqual((result["status"], result["code"]), ("not_run", kind))
            self.assertIn("enum", result["reason"])

    def test_a_model_that_cannot_be_reached_propagates(self):
        with self.assertRaises(NotRun):
            self.run_chunk(Call(NotRun("unreachable", "down")))

    def test_the_chunks_merge_in_page_order_and_one_that_did_not_run_makes_the_item_not_run(self):
        one = {"status": "done", "pages": [1], "findings": [dict(finding(page=2), placed=True)], "dropped": 1, "cohesion": "a",
               "project_management": {"positive": ["p"], "improve": []}}
        two = {"status": "not_run", "code": "invalid_answer", "pages": [2], "findings": [dict(finding(page=1), placed=True)],
               "dropped": 0, "cohesion": "", "project_management": {"positive": [], "improve": ["i"]}}
        merged = ugs_review.merge_chunks([one, two])
        self.assertEqual(merged["status"], "not_run")
        self.assertEqual(merged["pages"], [1, 2])
        self.assertEqual([f["page"] for f in merged["findings"]], [1, 2])
        self.assertEqual((merged["dropped"], merged["cohesion"], merged["not_run"]), (1, ["a"], ["invalid_answer"]))
        self.assertEqual(merged["reasons"], [])  # a chunk with no reason adds none
        two["reason"] = "findings[0].check not in enum"
        self.assertEqual(ugs_review.merge_chunks([one, two])["reasons"], ["findings[0].check not in enum"])
        self.assertEqual(ugs_review.merge_chunks([one])["status"], "done")


class ElementReviewTests(unittest.TestCase):

    FIGURE = {"label": "Figure 3", "number": "3", "page": 2, "title": "Step response", "figure_kind": "chart"}
    PASSAGES = [{"page": 2, "lead_in": "", "text": "Figure 3 shows the response."}]

    def review(self, kind, call, element=None, passages=None, retries=1):
        return ugs_review.review_element(kind, element or self.FIGURE, self.PASSAGES if passages is None else passages,
                                         ugs_review.item_elements(ITEM, RECORD, 0.5), "figure.png", call, make_ctx(retries), "en",
                                         QUOTE, PAGES, CHECKS)

    def answer(self, *findings, coherence="sound"):
        return {"findings": list(findings), "coherence": coherence, "explained": True}

    def test_a_figure_is_reviewed_with_its_image_and_its_citing_passage(self):
        call = Call(self.answer(finding(check="figure", verdict="doubtful", place="Figure 3 shows the response")))
        result = self.review("figure", call)
        self.assertEqual((result["status"], result["coherence"], result["cited"]), ("done", "sound", 1))
        self.assertEqual(call.images[0], ["figure.png"])
        self.assertIn("Figure 3 shows the response.", call.prompts[0])

    def test_a_figure_cited_nowhere_says_so_in_the_prompt(self):
        call = Call(self.answer())
        result = self.review("figure", call, passages=[])
        self.assertEqual(result["cited"], 0)
        self.assertIn("No passage", call.prompts[0])

    def test_a_table_and_an_equation_use_their_own_prompts_with_only_their_slots(self):
        table = {"label": "Table 2", "number": "2", "page": 1, "title": "Gains", "content": "| a | b |"}
        self.assertEqual(self.review("table", Call(self.answer()), element=table)["status"], "done")
        equation = {"label": "Equation 4", "number": "4", "page": 1, "content": "y = k x", "status": "needs_review"}
        call = Call(self.answer())
        self.assertEqual(self.review("equation", call, element=equation)["status"], "done")
        self.assertIn("y = k x", call.prompts[0])

    def test_the_printed_number_is_kept_in_the_saved_review_of_an_element(self):
        # plan 45: the annex tables of the citations read the verdict of an element by its printed number
        table = {"label": "Table 2", "number": "2", "page": 1, "title": "Gains", "content": "| a | b |"}
        self.assertEqual(self.review("table", Call(self.answer()), element=table)["number"], "2")
        unnumbered = dict(table, number="", label="Table T01")
        self.assertEqual(self.review("table", Call(self.answer()), element=unnumbered)["number"], "")

    def test_an_element_answer_refused_by_the_bridge_is_not_run_with_its_code(self):
        refusal = NotRun("invalid", "coherence not in enum")
        result = self.review("figure", Call(refusal, refusal))
        self.assertEqual((result["status"], result["code"]), ("not_run", "invalid"))

    def test_a_coherence_outside_the_four_verdicts_is_not_run(self):
        bad = {"findings": [], "coherence": "perfect", "explained": True}
        result = self.review("figure", Call(bad, bad))
        self.assertEqual((result["status"], result["code"], result["coherence"]), ("not_run", "invalid_answer", None))

    def test_a_wrong_finding_must_say_what_is_wrong_variable_unit_notation_and_so_on(self):
        # owner 2026-12-12: every equation that does not conform says what does not work
        vague = self.answer(finding(check="figure", fault="none", place="Figure 3 shows the response"))
        result = self.review("figure", Call(vague, vague))
        self.assertEqual((result["status"], result["code"]), ("not_run", "invalid_answer"))
        precise = self.answer(finding(check="figure", fault="unit", place="Figure 3 shows the response", note="the axis has no unit"))
        result = self.review("figure", Call(precise))
        self.assertEqual((result["status"], result["findings"][0]["fault"]), ("done", "unit"))

    def test_every_element_prompt_asks_for_the_fault_and_the_equation_prompt_for_variables_units_and_notation(self):
        for name in ("review_figure", "review_table", "review_equation"):
            self.assertIn("`fault`", PROMPTS[name])
            for fault in ugs_review.FAULTS[1:]:
                self.assertIn(f"`{fault}`", PROMPTS[name])
        for point in ("Transcription", "Variables and parameters", "Units", "Notation"):
            self.assertIn(point, PROMPTS["review_equation"])
        self.assertIn("never has the fault `none`", PROMPTS["review_equation"])

    def test_a_fault_outside_the_list_is_refused(self):
        wrong_fault = self.answer(finding(check="figure", fault="colour", place="Figure 3 shows the response"))
        self.assertEqual(self.review("figure", Call(wrong_fault, wrong_fault))["status"], "not_run")

    def test_the_rectangle_of_the_element_comes_back_with_its_review(self):
        figure = dict(self.FIGURE, rect=[10.0, 20.0, 110.0, 80.0])
        result = self.review("figure", Call(self.answer()), element=figure)
        self.assertEqual(result["rect"], [10.0, 20.0, 110.0, 80.0])

    def test_a_wrong_finding_not_on_the_pages_nor_naming_the_label_is_dropped(self):
        result = self.review("figure", Call(self.answer(finding(check="figure", place="an invented sentence about the axis"))))
        self.assertEqual((result["findings"], result["dropped"]), ([], 1))


class ConfirmTests(unittest.TestCase):

    def placed(self, **kw):
        return dict(finding(**kw), placed=True)

    def test_no_finding_makes_no_call(self):
        call = Call()
        result = ugs_review.confirm_findings([], PAGES, call, make_ctx(), "en")
        self.assertEqual((result["status"], result["confirmed"], call.prompts), ("done", [], []))

    def test_wrong_findings_are_the_placed_wrong_ones_only(self):
        found = [self.placed(), dict(finding(), placed=False), self.placed(verdict="doubtful")]
        self.assertEqual(len(ugs_review.wrong_findings(found)), 1)

    def test_the_auditor_splits_the_findings_into_confirmed_and_notes_and_flags_a_disagreement(self):
        findings = [self.placed(), self.placed(note="another")]
        answer = {"verdicts": [{"verdict": "agree", "reason": "r1"}, {"verdict": "disagree", "reason": "r2"}]}
        result = ugs_review.confirm_findings(findings, PAGES, Call(answer), make_ctx(), "en")
        self.assertEqual((len(result["confirmed"]), len(result["notes"]), result["flag"]), (1, 1, True))
        self.assertEqual(result["notes"][0]["auditor_reason"], "r2")

    def test_the_auditor_reads_the_paragraphs_around_an_equation_not_only_its_line(self):
        pages = ["The gain of the loop is k.\n\n[equation p1 #1] y = k x\n\nwhere y is the output and k the gain in volts per ampere."]
        found = dict(self.placed(place="[equation p1 #1] y = k x", page=1, check="equation"), origin="Equation p1 #1")
        call = Call({"verdicts": [{"verdict": "agree", "reason": "r"}]})
        ugs_review.confirm_findings([found], pages, call, make_ctx(), "en")
        self.assertIn("The gain of the loop is k.", call.prompts[0])
        self.assertIn("where y is the output", call.prompts[0])

    def test_a_confirmation_refused_by_the_bridge_is_not_run_and_confirms_nothing(self):
        refusal = NotRun("unparsable", "bad json")
        result = ugs_review.confirm_findings([self.placed()], PAGES, Call(refusal, refusal), make_ctx(1), "en")
        self.assertEqual((result["status"], result["code"], result["confirmed"]), ("not_run", "unparsable", []))

    def test_many_findings_are_confirmed_in_batches_and_merged_in_order(self):
        # R01 2026-12-12: 65 verdicts in one answer were cut and unparsable
        findings = [self.placed(note=f"n{index}") for index in range(5)]
        batch = lambda count, verdict: {"verdicts": [{"verdict": verdict, "reason": "r"}] * count}  # noqa: E731
        call = Call(batch(2, "agree"), batch(2, "disagree"), batch(1, "agree"))
        result = ugs_review.confirm_findings(findings, PAGES, call, make_ctx(), "en", batch_size=2)
        self.assertEqual(len(call.prompts), 3)
        self.assertEqual([f["note"] for f in result["confirmed"]], ["n0", "n1", "n4"])
        self.assertEqual([f["note"] for f in result["notes"]], ["n2", "n3"])
        self.assertTrue(result["flag"])

    def test_one_batch_that_cannot_be_read_makes_the_whole_confirmation_not_run(self):
        findings = [self.placed(note=f"n{index}") for index in range(3)]
        good = {"verdicts": [{"verdict": "agree", "reason": "r"}] * 2}
        refusal = NotRun("unparsable", "cut")
        result = ugs_review.confirm_findings(findings, PAGES, Call(good, refusal, refusal), make_ctx(1), "en", batch_size=2)
        self.assertEqual((result["status"], result["confirmed"]), ("not_run", []))

    def test_a_wrong_number_of_verdicts_is_asked_again_then_nothing_is_confirmed(self):
        findings = [self.placed(), self.placed(note="another")]
        short = {"verdicts": [{"verdict": "agree", "reason": "r"}]}
        call = Call(short, short)
        result = ugs_review.confirm_findings(findings, PAGES, call, make_ctx(1), "en")
        self.assertEqual((result["status"], result["confirmed"]), ("not_run", []))
        self.assertEqual(len(call.prompts), 2)

    def test_the_schema_fixes_the_number_of_verdicts_and_the_prompt_carries_the_paragraph_of_the_place(self):
        call = Call({"verdicts": [{"verdict": "agree", "reason": "r"}]})
        ugs_review.confirm_findings([self.placed()], PAGES, call, make_ctx(), "en")
        self.assertIn("The gain is given by the relation", call.prompts[0])


class SummaryTests(unittest.TestCase):
    REVIEWS = [{"item_id": "I04", "cohesion": ["holds together"], "findings": [dict(finding(), placed=True)],
                "project_management": {"positive": ["a schedule"], "improve": ["risks"]}}]

    def settings(self, rewrites=2):
        return dict(ugs_review.load_settings(), max_rewrites=rewrites, count_by_spaces=False, words_per_sentence=0, sentence_list=False, edit_to_length=False, leave_out_sentence=False)

    def test_the_text_in_range_is_written_audited_and_reworked(self):
        grader = Call({"text": words(220)}, {"text": words(230)})
        auditor = Call({"notes": "name the risks"})
        result = ugs_review.write_summary(self.REVIEWS, grader, auditor, make_ctx(), "en", self.settings())
        self.assertEqual((result["words"], result["first_words"], result["notes"], result["rewrites"]), (230, 220, "name the risks", 0))
        self.assertIn("name the risks", grader.prompts[1])

    def test_a_text_out_of_range_is_asked_again_with_its_count_named(self):
        grader = Call({"text": words(120)}, {"text": words(210)}, {"text": words(215)})
        result = ugs_review.write_summary(self.REVIEWS, grader, Call({"notes": "n"}), make_ctx(), "en", self.settings())
        self.assertEqual((result["first_words"], result["rewrites"]), (210, 1))
        self.assertIn("120 words", grader.prompts[1])

    def test_with_the_option_the_next_ask_is_scaled_by_the_length_received(self):
        # Measured 2026-12-27 on real reviews: naming the count gave 382, 385, 384, 413 words; the scaled ask gave 382, 225.
        grader = Call({"text": words(450)}, {"text": words(210)}, {"text": words(215)})
        result = ugs_review.write_summary(self.REVIEWS, grader, Call({"notes": "n"}), make_ctx(), "en", dict(self.settings(), words_per_sentence=25))
        self.assertEqual((result["first_words"], result["rewrites"]), (210, 1))
        self.assertIn("100 to 125 words", grader.prompts[1])  # half of 200 to 250, because the text was twice too long
        self.assertIn("Write exactly 4 sentences", grader.prompts[1])
        self.assertIn("200 to 250 words", grader.prompts[2])  # the next text starts from the real range again

    def sentence_settings(self, rewrites=2):
        return dict(self.settings(rewrites), words_per_sentence=25, sentence_list=True)

    def test_with_the_list_the_number_of_sentences_follows_the_length_received(self):
        # Measured 2026-12-27 on the 8 real reviews: a list of sentences whose number is corrected ended in range 8 times of 8.
        grader = Call({"sentences": [words(40)] * 9}, {"sentences": [words(42)] * 5}, {"sentences": [words(25)] * 9})
        result = ugs_review.write_summary(self.REVIEWS, grader, Call({"notes": "n"}), make_ctx(), "en", self.sentence_settings())
        self.assertEqual((result["first_words"], result["words"], result["rewrites"]), (210, 225, 1))
        self.assertIn("exactly 9 strings", grader.prompts[0])
        self.assertIn("exactly 6 strings", grader.prompts[1])  # 9 sentences of 40 words give 360: 225 needs 6
        self.assertIn("40 words on average", grader.prompts[1])
        self.assertIsInstance(result["text"], str)

    def test_with_the_list_a_text_that_stays_out_of_range_still_blocks(self):
        grader = Call(*[{"sentences": [words(60)] * 9}] * 3)
        with self.assertRaises(ugs_review.ReviewError) as caught:
            ugs_review.write_summary(self.REVIEWS, grader, Call(), make_ctx(), "en", self.sentence_settings())
        self.assertEqual(caught.exception.code, "summary_out_of_range")

    def test_the_closest_text_is_corrected_instead_of_written_again(self):
        # 4 general texts of 18 were blocked on 2026-12-27: a new text at each try went from one side of the range to the other.
        settings = dict(self.sentence_settings(3), edit_to_length=True, count_by_spaces=True)
        far, near, good = [words(60)] * 9, ["near " + words(29)] * 9, [words(25)] * 9
        grader = Call({"sentences": far}, {"sentences": near}, {"sentences": good}, {"sentences": good})
        result = ugs_review.write_summary(self.REVIEWS, grader, Call({"notes": "n"}), make_ctx(), "en", settings)
        self.assertEqual((result["words"], result["rewrites"]), (225, 2))
        self.assertNotIn("already written", grader.prompts[0])
        self.assertIn("540 words in all", grader.prompts[1])
        self.assertIn("remove about 45 words", grader.prompts[2])  # 270 words, 225 wanted
        self.assertIn("(30 words, must have 25) near", grader.prompts[2])
        self.assertNotIn("already written", grader.prompts[3])  # the second text starts from nothing

    def test_each_sentence_keeps_the_version_nearest_to_the_length(self):
        # One report stayed at 284 words on 2026-12-27: the model shortened some sentences and lengthened the others.
        settings = dict(self.sentence_settings(1), edit_to_length=True, count_by_spaces=True)
        good = [words(25)] * 9
        grader = Call({"sentences": [words(32)] * 9}, {"sentences": [words(22), words(22), words(52)] * 3}, {"sentences": good})
        result = ugs_review.write_summary(self.REVIEWS, grader, Call({"notes": "n"}), make_ctx(), "en", settings)
        self.assertEqual((result["first_words"], result["rewrites"]), (228, 1))  # 6 corrected sentences of 22, 3 kept at 32
        before = ["a b c", "d e f"]
        self.assertEqual(ugs_review._best_versions(before, ["a b c d", ""], 4), before)  # longer or empty: the first text stays

    def test_after_a_correction_that_does_not_help_a_new_text_is_asked(self):
        # Three reports stayed blocked three times on 2026-12-27: the model gave back the same length at each correction.
        settings = dict(self.sentence_settings(4), edit_to_length=True, count_by_spaces=True)
        long, good = [words(40)] * 9, [words(25)] * 9
        grader = Call({"sentences": long}, {"sentences": long}, {"sentences": [words(45)] * 6}, {"sentences": good}, {"sentences": good})
        result = ugs_review.write_summary(self.REVIEWS, grader, Call({"notes": "n"}), make_ctx(), "en", settings)
        self.assertEqual((result["words"], result["rewrites"]), (225, 3))
        self.assertIn("already written", grader.prompts[1])
        self.assertNotIn("already written", grader.prompts[2])
        self.assertIn("exactly 6 strings", grader.prompts[2])  # 9 sentences gave 360 words
        self.assertIn("270 words in all", grader.prompts[3])  # the new text is the closest one: it is corrected in its turn

    def test_a_correction_too_slow_to_reach_the_range_is_replaced_by_a_new_text(self):
        # Two reports of nine stopped at 267 and 285 words on 2026-12-28 after gains of 5, 1 and 4 words.
        settings = dict(self.sentence_settings(4), edit_to_length=True, count_by_spaces=True)
        for length, slow, fast in ((33, 32, 29), (16, 17, 19)):  # too long, then too short
            grader = Call({"sentences": [words(length)] * 9}, {"sentences": [words(slow)] * 9}, {"sentences": [words(25)] * 9}, {"sentences": [words(25)] * 9})
            grader.one = lambda sentence, wanted: sentence
            result = ugs_review.write_summary(self.REVIEWS, grader, Call({"notes": "n"}), make_ctx(), "en", settings)
            self.assertEqual((result["words"], result["rewrites"]), (225, 2))
            self.assertIn("already written", grader.prompts[1])
            self.assertNotIn("already written", grader.prompts[2])
            grader = Call({"sentences": [words(length)] * 9}, {"sentences": [words(fast)] * 9}, {"sentences": [words(25)] * 9}, {"sentences": [words(25)] * 9})
            grader.one = lambda sentence, wanted: sentence
            ugs_review.write_summary(self.REVIEWS, grader, Call({"notes": "n"}), make_ctx(), "en", settings)
            self.assertIn("already written", grader.prompts[2])  # a pace that reaches the range goes on

    def test_a_text_that_keeps_its_length_is_corrected_one_sentence_at_a_time(self):
        # One report stayed at 255 to 326 words for a limit of 250 after three passes on 2026-12-27.
        settings = dict(self.sentence_settings(1), edit_to_length=True, count_by_spaces=True)
        for length, ones in ((29, 2), (20, 1)):  # 261 words: too long; 180 words: too short
            stays, good = [words(length)] * 9, [words(25)] * 9
            grader = Call({"sentences": stays}, {"sentences": stays}, {"sentences": good})
            grader.one = lambda sentence, wanted: words(wanted)
            result = ugs_review.write_summary(self.REVIEWS, grader, Call({"notes": "n"}), make_ctx(), "en", settings)
            self.assertTrue(200 <= result["first_words"] <= 250, result["first_words"])
            self.assertLessEqual(grader.ones, ones)  # it stops as soon as the text is in range

    def test_one_sentence_never_moves_the_text_away_from_its_range(self):
        settings = dict(self.sentence_settings(1), edit_to_length=True, count_by_spaces=True)
        stays = [words(29)] * 9
        for bad in (lambda s, n: words(40), lambda s, n: ""):  # longer, or empty
            grader = Call({"sentences": stays}, {"sentences": stays})
            grader.one = bad
            with self.assertRaises(ugs_review.ReviewError) as caught:
                ugs_review.write_summary(self.REVIEWS, grader, Call(), make_ctx(), "en", settings)
            self.assertEqual((caught.exception.code, grader.ones), ("summary_out_of_range", 9))

    def test_a_text_too_short_is_lengthened_and_a_text_never_in_range_is_refused(self):
        settings = dict(self.sentence_settings(1), edit_to_length=True, count_by_spaces=True)
        grader = Call(*[{"sentences": [words(20)] * 9}] * 2)
        with self.assertRaises(ugs_review.ReviewError) as caught:
            ugs_review.write_summary(self.REVIEWS, grader, Call(), make_ctx(), "en", settings)
        self.assertEqual(caught.exception.code, "summary_out_of_range")
        self.assertIn("add about 45 words", grader.prompts[1])

    def test_a_text_still_too_long_after_the_tries_loses_the_sentence_the_model_chooses(self):
        # Real report of 2026-12-28: 335, 307, 294, 283, 277, 265, 252 words for a limit of 250, and no annex.
        settings = dict(self.sentence_settings(0), edit_to_length=True, count_by_spaces=True, leave_out_sentence=True)
        text = [f"s{i} " + words(27) for i in range(1, 10)]  # 9 sentences of 28 words: 252
        grader = Call({"sentences": text}, {"sentence": 4}, {"sentences": [words(25)] * 9})
        result = ugs_review.write_summary(self.REVIEWS, grader, Call({"notes": "n"}), make_ctx(), "en", settings)
        self.assertEqual(result["first_words"], 224)
        self.assertIn("among the numbers 1, 2, 3, 4, 5, 6, 7, 8, 9 only", grader.prompts[1])
        kept = ugs_review._leave_out(text, 200, 250, Call({"sentence": 4}), make_ctx())
        self.assertEqual(kept, text[:3] + text[4:])  # the others are unchanged and in order

    def test_a_much_longer_text_loses_several_sentences_and_a_wrong_number_is_asked_again(self):
        text = [words(35)] * 9  # 315 words: two sentences go
        call = Call({"sentence": 12}, {"sentence": 1}, {"sentence": 2})
        self.assertEqual(ugs_review._leave_out(text, 200, 250, call, make_ctx()), [words(35)] * 7)
        self.assertEqual(len(call.prompts), 3)

    def test_no_sentence_is_left_out_when_the_text_would_be_too_short_or_none_is_named(self):
        self.assertIsNone(ugs_review._leave_out([words(90)] * 3, 200, 250, Call(), make_ctx()))
        self.assertIsNone(ugs_review._leave_out([words(28)] * 9, 200, 250, Call({"sentence": 0}, {"sentence": "4"}), make_ctx()))
        settings = dict(self.sentence_settings(0), edit_to_length=True, count_by_spaces=True, leave_out_sentence=True)
        with self.assertRaises(ugs_review.ReviewError) as caught:  # a text too short has nothing to leave out
            ugs_review.write_summary(self.REVIEWS, Call({"sentences": [words(15)] * 9}), Call(), make_ctx(), "en", settings)
        self.assertEqual(caught.exception.code, "summary_out_of_range")

    def test_with_the_list_an_answer_without_sentences_is_not_a_text(self):
        grader = Call({"text": words(225)}, {"sentences": [words(25)] * 9}, {"sentences": [words(25)] * 9})
        result = ugs_review.write_summary(self.REVIEWS, grader, Call({"notes": "n"}), make_ctx(), "en", self.sentence_settings())
        self.assertEqual(result["words"], 225)

    def test_the_list_needs_the_words_per_sentence(self):
        with self.assertRaises(ugs_review.ReviewError):
            ugs_review.write_summary(self.REVIEWS, Call(), Call(), make_ctx(), "en", dict(self.sentence_settings(), words_per_sentence=0))

    def test_with_the_option_the_accepted_range_does_not_move(self):
        grader = Call({"text": words(450)}, {"text": words(110)}, {"text": words(300)})
        with self.assertRaises(ugs_review.ReviewError):  # 110 words answer the scaled ask, not the range of the professor
            ugs_review.write_summary(self.REVIEWS, grader, Call(), make_ctx(), "en", dict(self.settings(2), words_per_sentence=25))

    def test_with_the_option_an_empty_text_is_asked_again_with_the_real_range(self):
        grader = Call({"text": ""}, {"text": words(210)}, {"text": words(215)})
        ugs_review.write_summary(self.REVIEWS, grader, Call({"notes": "n"}), make_ctx(), "en", dict(self.settings(), words_per_sentence=25))
        self.assertIn("200 to 250 words", grader.prompts[1])

    def test_a_text_that_stays_out_of_range_blocks_with_its_code_and_is_never_cut(self):
        grader = Call(*[{"text": words(300)}] * 3)
        with self.assertRaises(ugs_review.ReviewError) as caught:
            ugs_review.write_summary(self.REVIEWS, grader, Call(), make_ctx(), "en", self.settings(2))
        self.assertEqual(caught.exception.code, "summary_out_of_range")

    def test_a_french_elision_is_one_word_when_words_are_counted_by_spaces(self):
        text = " ".join(["l'analyse"] * 220)
        kept = ugs_review.write_summary(self.REVIEWS, Call({"text": text}, {"text": text}), Call({"notes": "n"}), make_ctx(), "fr",
                                        dict(self.settings(), count_by_spaces=True))
        self.assertEqual((kept["words"], kept["rewrites"]), (220, 0))
        with self.assertRaises(ugs_review.ReviewError):  # the former count: 440 words
            ugs_review.write_summary(self.REVIEWS, Call(*[{"text": text}] * 3), Call(), make_ctx(), "fr", self.settings())

    def test_punctuation_alone_is_not_a_word_when_words_are_counted_by_spaces(self):
        text = " ".join(["mot :"] * 220)
        kept = ugs_review.write_summary(self.REVIEWS, Call({"text": text}, {"text": text}), Call({"notes": "n"}), make_ctx(), "fr",
                                        dict(self.settings(), count_by_spaces=True))
        self.assertEqual(kept["words"], 220)

    def test_no_page_of_the_report_is_in_any_prompt(self):
        grader = Call({"text": words(220)}, {"text": words(230)})
        auditor = Call({"notes": "n"})
        ugs_review.write_summary(self.REVIEWS, grader, auditor, make_ctx(), "en", self.settings())
        for prompt in grader.prompts + auditor.prompts:
            self.assertNotIn("### Page", prompt)
            self.assertIn("a schedule", prompt)

    def test_the_reviews_block_lists_cohesion_findings_and_project_management_by_item(self):
        block = ugs_review.reviews_block(self.REVIEWS)
        for expected in ("Item I04:", "cohesion: holds together", "wrong (coherence, p1)", "to improve: risks"):
            self.assertIn(expected, block)


if __name__ == "__main__":
    unittest.main()
