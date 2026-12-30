# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
Offline tests of ugs_equations.py (Issue #126, plan 44 Task 0b, owner 2026-12-09): the vision role transcribes the
equations of a page, a LaTeX replaces the text-layer string only when it is sane, agrees with it and a second look agrees.
The model call is injected and the page structure is fictitious, so no model and no PDF are needed. Fictitious text (R34).
Written before the module, so every test fails until it exists (R20).
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ugs_equations
from ugs_bridge import NotRun
from ugs_text import StepContext

SKILL = Path(__file__).resolve().parent.parent.parent
PROMPTS = {name: (SKILL / "prompts" / f"{name}.md").read_text(encoding="utf-8")
           for name in ("equation_transcribe", "equation_check", "equation_read")}
SCHEMAS = json.loads((SKILL / "prompts" / "schemas.json").read_text(encoding="utf-8"))
OCR_AGREEMENT = 0.8
SETTINGS = {"ocr_min_agreement": OCR_AGREEMENT, "qwen_min_agreement": OCR_AGREEMENT, "min_confirmations": 1, "math_fonts": ["CambriaMath"], "symbol_fonts": ["Symbol"], "min_math_share": 0.5, "group_gap_pt": 2.0,
            "mark_size_tolerance_pt": 4.0, "right_zone_ratio": 0.8, "max_number": 1000,
            "min_agreement": 0.8, "max_latex_chars": 3000, "max_length_ratio": 2.0, "dpi": 150}
SYMBOLS = ugs_equations.load_symbols()
MARK = "**==> picture [{w} x {h}] intentionally omitted <==**"


def math_line(text, y0, y1, x0=200.0, x1=400.0, font="CambriaMath"):
    return {"bbox": [x0, y0, x1, y1], "spans": [{"text": text, "font": font, "bbox": [x0, y0, x1, y1]}]}


def text_line(text, y0):
    return {"bbox": [90.0, y0, 520.0, y0 + 12], "spans": [{"text": text, "font": "TimesNewRoman", "bbox": [90.0, y0, 520.0, y0 + 12]}]}


def page(lines):
    return {"width": 612.0, "height": 792.0, "blocks": [{"type": 0, "lines": lines}]}


class Call:
    """A scripted vision call: the answers are queued, the prompts and images kept."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts, self.images = [], []

    def __call__(self, prompt, schema, images=None):
        self.prompts.append(prompt)
        self.images.append(images)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def make_ctx(retries=1):
    return StepContext(prompts=dict(PROMPTS), schemas={k: SCHEMAS[k] for k in ("equation_transcribe", "equation_check", "equation_read")}, levels={},
                       window_tokens=1000, reserve_tokens=100, count=lambda s: 10, grade_retries=retries, audit_retries=retries,
                       min_word_len=3)


def transcription(*equations, extra=()):
    return {"equations": [{"index": i, "latex": latex, "number": number} for i, latex, number in equations], "extra": list(extra)}


def checks(*pairs):
    return {"checks": [{"index": i, "matches": m} for i, m in pairs]}


PAGE = page([text_line("The model is given below.", 60), math_line("a = b + c", 100, 113, 200, 288),
             text_line("where a is the gain.", 130), math_line("y = k x", 160, 173, 200, 270)])
MD = ("The model is given below.\n\n" + MARK.format(w=86, h=11) + "\n\nwhere a is the gain.\n\n" + MARK.format(w=68, h=11))


class MeasureTests(unittest.TestCase):

    def test_the_same_equation_agrees_fully_and_a_fraction_agrees_with_its_text_layer_order(self):
        self.assertEqual(ugs_equations.agreement("a = b + c", "a = b + c", SYMBOLS), 1.0)
        self.assertGreater(ugs_equations.agreement("a b", r"\frac{a}{b}", SYMBOLS), 0.9)
        self.assertGreater(ugs_equations.agreement("\u03b1 = \u03b2", r"\alpha = \beta", SYMBOLS), 0.9)

    def test_a_transcription_that_keeps_only_the_last_term_of_a_three_part_equality_disagrees(self):
        self.assertLess(ugs_equations.agreement("a = b + c = d + e", "= d + e", SYMBOLS), 0.8)

    def test_an_empty_or_too_long_or_inflated_transcription_is_not_sane(self):
        self.assertFalse(ugs_equations.sane("a = b", "  ", SETTINGS, SYMBOLS))
        self.assertFalse(ugs_equations.sane("a = b", "x" * 4000, SETTINGS, SYMBOLS))
        self.assertFalse(ugs_equations.sane("a = b", "a = b + c + d + e + f + g", SETTINGS, SYMBOLS))
        self.assertTrue(ugs_equations.sane("a b", r"\frac{a}{b}", SETTINGS, SYMBOLS))

    def test_the_symbol_map_and_settings_ship_with_their_keys(self):
        self.assertEqual(SYMBOLS["alpha"], "\u03b1")
        settings = ugs_equations.load_settings()
        for key in ("min_agreement", "max_latex_chars", "max_length_ratio", "dpi", "math_fonts"):
            self.assertIn(key, settings)


class PageTests(unittest.TestCase):

    def settle(self, call, md=MD, retries=1, dict_page=PAGE):
        return ugs_equations.settle_page(dict_page, 13, md, "image.png", call, make_ctx(retries), "en", SETTINGS, SYMBOLS)

    def test_a_transcription_that_agrees_and_is_confirmed_replaces_the_text_layer_string(self):
        call = Call(transcription((1, "a = b + c", ""), (2, "y = kx", "")), checks((1, True), (2, True)))
        md, record = self.settle(call)
        self.assertIn("[equation p13 #1] a = b + c", md)
        self.assertEqual([e["status"] for e in record["equations"]], ["verified", "verified"])
        self.assertEqual(record["equations"][1]["before"], "y = k x")
        self.assertEqual(record["equations"][1]["after"], "y = kx")
        self.assertEqual(len(call.prompts), 2)

    def test_a_transcription_that_disagrees_keeps_the_text_layer_string_and_is_flagged(self):
        call = Call(transcription((1, "= b + c", ""), (2, "y = kx", "")), checks((2, True)))
        md, record = self.settle(call)
        self.assertIn("[equation p13 #1] a = b + c", md)  # the text layer string
        self.assertEqual(record["equations"][0]["status"], "needs_review")
        self.assertEqual(record["equations"][0]["latex"], "= b + c")
        self.assertEqual(record["equations"][1]["status"], "verified")

    def test_a_second_look_that_disagrees_reverts_the_equation_to_the_text_layer_string(self):
        call = Call(transcription((1, "a = b + c", ""), (2, "y = kx", "")), checks((1, True), (2, False)))
        md, record = self.settle(call)
        self.assertIn("[equation p13 #2] y = k x", md)
        self.assertEqual(record["equations"][1]["status"], "needs_review")

    def test_no_second_look_is_asked_when_nothing_passed_the_first_checks(self):
        call = Call(transcription((1, "zzz", ""), (2, "qqq", "")))
        md, record = self.settle(call)
        self.assertEqual(len(call.prompts), 1)
        self.assertEqual({e["status"] for e in record["equations"]}, {"needs_review"})

    def test_an_equation_seen_only_by_the_model_is_added_after_its_line_and_marked_vision_only(self):
        extra = {"latex": "z = 2", "number": "4", "after_text": "where a is the gain."}
        call = Call(transcription((1, "a = b + c", ""), (2, "y = kx", ""), extra=[extra]), checks((1, True), (2, True)))
        md, record = self.settle(call)
        self.assertIn("where a is the gain.\n[equation p13 #3] z = 2", md)
        self.assertEqual(record["equations"][2]["status"], "vision_only")
        self.assertEqual(record["equations"][2]["number_model"], "4")

    def test_a_number_the_model_reads_and_the_text_layer_lacks_is_reported_apart(self):
        call = Call(transcription((1, "a = b + c", "(2)"), (2, "y = kx", "")), checks((1, True), (2, True)))
        _, record = self.settle(call)
        self.assertEqual((record["equations"][0]["number_layer"], record["equations"][0]["number_model"]), (None, "(2)"))

    def test_the_prompt_lists_the_equations_and_the_page_image_is_sent(self):
        call = Call(transcription((1, "a", ""), (2, "b", "")))
        self.settle(call)
        self.assertIn("1: a = b + c", call.prompts[0])
        self.assertEqual(call.images[0], ["image.png"])

    def test_an_invalid_answer_is_asked_again_with_the_fault_then_the_page_is_not_run_and_unchanged(self):
        call = Call({"equations": "x", "extra": []}, {"equations": [], "extra": 3})
        md, record = self.settle(call)
        self.assertEqual(md, MD)
        self.assertEqual((record["status"], record["code"]), ("not_run", "invalid_answer"))
        self.assertIn("refused", call.prompts[1])

    def test_an_unknown_index_in_the_answer_is_refused(self):
        call = Call(transcription((9, "a", "")), transcription((1, "a = b + c", ""), (2, "y = kx", "")), checks((1, True), (2, True)))
        _, record = self.settle(call)
        self.assertEqual(record["status"], "done")

    def test_a_number_that_is_not_a_text_is_refused_then_the_page_is_not_run_and_never_raises(self):
        # review round 2 of plan 44: a numeric `number` passed the validation and raised AttributeError out of the step
        bad = {"equations": [{"index": 1, "latex": "a = b + c", "number": 5}, {"index": 2, "latex": "y = kx", "number": ""}], "extra": []}
        _, record = self.settle(Call(bad, bad))
        self.assertEqual((record["status"], record["code"]), ("not_run", "invalid_answer"))
        extra = {"equations": [], "extra": [{"latex": "z = 2", "number": 2.1, "after_text": ""}]}
        _, record = self.settle(Call(extra, extra))
        self.assertEqual(record["status"], "not_run")

    def test_a_retryable_refusal_is_asked_again_and_an_unretryable_one_propagates(self):
        call = Call(NotRun("timeout", "slow"), transcription((1, "a = b + c", ""), (2, "y = kx", "")), checks((1, True), (2, True)))
        _, record = self.settle(call)
        self.assertEqual(record["status"], "done")
        with self.assertRaises(NotRun):
            self.settle(Call(NotRun("unreachable", "down")))

    def test_a_retryable_refusal_that_never_ends_raises_it(self):
        with self.assertRaises(NotRun):
            self.settle(Call(NotRun("timeout", "slow"), NotRun("timeout", "slow")))

    def test_a_page_with_no_equation_and_no_candidate_asks_nothing_and_is_unchanged(self):
        call = Call()
        md, record = self.settle(call, md="Only text.", dict_page=page([text_line("Plain.", 10)]))
        self.assertEqual((md, record, call.prompts), ("Only text.", {"status": "done", "equations": [], "candidates": 0}, []))

    def test_a_second_pass_over_the_written_page_changes_nothing(self):
        call = Call(transcription((1, "a = b + c", ""), (2, "y = kx", "")), checks((1, True), (2, True)))
        once, _ = self.settle(call)
        again = Call(transcription((1, "a = b + c", ""), (2, "y = kx", "")), checks((1, True), (2, True)))
        twice, _ = self.settle(again, md=once)
        self.assertEqual(once, twice)

    def test_the_counts_hold_numbers_only(self):
        call = Call(transcription((1, "= b", ""), (2, "y = kx", "")), checks((2, True)))
        _, record = self.settle(call)
        numbers = ugs_equations.counts({"pages": {"13": record}})
        self.assertEqual(numbers, {"pages": 1, "not_run": 0, "equations": 2, "verified": 1, "needs_review": 1, "vision_only": 0})


class OcrValidationTests(unittest.TestCase):
    """Owner 2026-12-12: every equation is validated by an independent specialised model (MinerU2.5), not by the model that
    transcribed it. The OCR reading comes in as a dict index -> LaTeX."""

    def settle(self, call, ocr, md=MD):
        return ugs_equations.settle_page(PAGE, 13, md, "image.png", call, make_ctx(1), "en", SETTINGS, SYMBOLS, ocr=ocr)

    def test_an_equation_the_ocr_reads_like_the_transcription_is_verified_with_the_ocr_latex_and_no_second_look(self):
        call = Call(transcription((1, "a = b + c", ""), (2, "y = kx", "")))
        md, record = self.settle(call, {1: "a = b + c", 2: "y = k x"})
        self.assertEqual([e["status"] for e in record["equations"]], ["verified", "verified"])
        self.assertEqual(record["equations"][0]["ocr_latex"], "a = b + c")
        self.assertIn("[equation p13 #2] y = k x", md)  # the specialised reading is what the page now says
        self.assertEqual(len(call.prompts), 1)  # the same model is no longer asked to confirm itself

    def test_a_page_whose_transcription_is_unusable_is_settled_by_the_independent_readers(self):
        # measured 2026-12-28: 3 dense pages of 19 were dropped although every equation had been read twice
        for answers in (({"equations": "x", "extra": []}, {"equations": [], "extra": 3}), (NotRun("invalid", "bad"), NotRun("invalid", "bad"))):
            md, record = self.settle(Call(*answers), {1: "a = b + c", 2: "q \\sim 7 z"})
            self.assertEqual((record["status"], record["transcription"]), ("done", "invalid_answer"))
            self.assertEqual([e["status"] for e in record["equations"]], ["verified", "needs_review"])
            self.assertIn("[equation p13 #2] y = k x", md)  # not confirmed: the text layer string stays

    def test_a_page_with_no_independent_reading_stays_not_run_and_a_model_out_of_reach_still_stops_the_step(self):
        _, record = self.settle(Call({"equations": "x", "extra": []}, {"equations": [], "extra": 3}), {})
        self.assertEqual(record["status"], "not_run")
        with self.assertRaises(NotRun):
            self.settle(Call(NotRun("unreachable", "down")), {1: "a = b + c"})

    def test_an_ocr_that_agrees_with_the_text_layer_alone_verifies_an_equation_the_model_got_wrong(self):
        call = Call(transcription((1, "totally different", ""), (2, "y = kx", "")))
        _, record = self.settle(call, {1: "a = b + c", 2: "y = k x"})
        self.assertEqual(record["equations"][0]["status"], "verified")
        self.assertEqual(record["equations"][0]["after"], "a = b + c")

    def test_an_ocr_that_agrees_with_neither_leaves_the_equation_for_review_with_the_text_layer_string(self):
        call = Call(transcription((1, "a = b + c", ""), (2, "y = kx", "")))
        md, record = self.settle(call, {1: "q \\sim 7 z", 2: "y = k x"})
        self.assertEqual(record["equations"][0]["status"], "needs_review")
        self.assertIn("[equation p13 #1] a = b + c", md)
        self.assertEqual(record["equations"][0]["ocr_latex"], "q \\sim 7 z")
        self.assertLess(record["equations"][0]["ocr_agreement"], OCR_AGREEMENT)

    def test_an_equation_the_ocr_could_not_read_is_for_review_and_says_so(self):
        call = Call(transcription((1, "a = b + c", ""), (2, "y = kx", "")))
        _, record = self.settle(call, {2: "y = k x"})
        self.assertEqual(record["equations"][0]["status"], "needs_review")
        self.assertIsNone(record["equations"][0]["ocr_latex"])

    def test_without_an_ocr_the_old_second_look_still_runs(self):
        call = Call(transcription((1, "a = b + c", ""), (2, "y = kx", "")), checks((1, True), (2, True)))
        _, record = ugs_equations.settle_page(PAGE, 13, MD, "image.png", call, make_ctx(1), "en", SETTINGS, SYMBOLS)
        self.assertEqual(len(call.prompts), 2)
        self.assertEqual([e["status"] for e in record["equations"]], ["verified", "verified"])


class SecondReaderTests(unittest.TestCase):
    """Owner 2026-12-12: a second independent reader, a Qwen vision model chosen by the resolver, reads each equation crop in
    addition to MinerU. Readers come in as dicts index -> LaTeX; an equation is verified when `min_confirmations` readers agree."""

    def settle(self, ocr, second, settings=None, call=None):
        call = call or Call(transcription((1, "a = b + c", ""), (2, "y = kx", "")))
        return ugs_equations.settle_page(PAGE, 13, MD, "image.png", call, make_ctx(1), "en", settings or SETTINGS, SYMBOLS,
                                         ocr=ocr, second=second)

    def test_both_readers_agreeing_are_recorded_and_the_mineru_reading_is_what_the_page_says(self):
        md, record = self.settle({1: "a = b + c", 2: "y = k x"}, {1: "a=b+c", 2: "y = kx"})
        first = record["equations"][0]
        self.assertEqual(first["status"], "verified")
        self.assertEqual(first["confirmed_by"], ["mineru", "qwen"])
        self.assertEqual(first["qwen_latex"], "a=b+c")
        self.assertGreaterEqual(first["qwen_agreement"], OCR_AGREEMENT)
        self.assertIn("[equation p13 #1] a = b + c", md)

    def test_the_second_reader_verifies_an_equation_mineru_missed_and_its_reading_is_then_what_the_page_says(self):
        md, record = self.settle({1: "q \\sim 7 z", 2: "y = k x"}, {1: "a = b + c", 2: "y = k x"})
        first = record["equations"][0]
        self.assertEqual((first["status"], first["confirmed_by"], first["after"]), ("verified", ["qwen"], "a = b + c"))
        self.assertIn("[equation p13 #1] a = b + c", md)

    def test_two_confirmations_asked_and_only_one_given_leaves_the_equation_for_review_with_the_text_layer_string(self):
        md, record = self.settle({1: "q \\sim 7 z", 2: "y = k x"}, {1: "a = b + c", 2: "y = k x"},
                                 dict(SETTINGS, min_confirmations=2))
        self.assertEqual([e["status"] for e in record["equations"]], ["needs_review", "verified"])
        self.assertEqual(record["equations"][0]["confirmed_by"], ["qwen"])
        self.assertEqual(record["equations"][0]["after"], "a = b + c")  # the text layer string, none of the two readings
        self.assertIn("[equation p13 #1] a = b + c", md)

    def test_an_equation_the_second_reader_could_not_read_is_recorded_without_a_reading_and_mineru_alone_suffices(self):
        _, record = self.settle({1: "a = b + c", 2: "y = k x"}, {2: "y = k x"})
        first = record["equations"][0]
        self.assertEqual((first["status"], first["confirmed_by"], first["qwen_latex"]), ("verified", ["mineru"], None))

    def test_the_required_confirmations_never_exceed_the_readers_given(self):
        _, record = self.settle({1: "a = b + c", 2: "y = k x"}, None, dict(SETTINGS, min_confirmations=2))
        self.assertEqual([e["status"] for e in record["equations"]], ["verified", "verified"])

    def test_the_second_reader_alone_validates_when_there_is_no_ocr(self):
        call = Call(transcription((1, "a = b + c", ""), (2, "y = kx", "")))
        _, record = self.settle(None, {1: "a = b + c", 2: "totally other"}, call=call)
        self.assertEqual([e["status"] for e in record["equations"]], ["verified", "needs_review"])
        self.assertEqual(len(call.prompts), 1)  # no second look by the transcribing model

    def test_a_page_settled_before_the_second_reader_existed_is_asked_again_only_when_a_second_reader_is_in_use(self):
        record = {"equations": [{"index": 1, "rect": [1, 2, 3, 4], "ocr_latex": "x"}]}
        self.assertTrue(ugs_equations.lacks_ocr(record, second=True))
        self.assertFalse(ugs_equations.lacks_ocr(record, second=False))
        self.assertFalse(ugs_equations.lacks_ocr({"equations": [{"index": 1, "rect": [1, 2, 3, 4], "ocr_latex": "x", "qwen_latex": None}]},
                                                 second=True))


class OneLineTests(unittest.TestCase):
    """Measured 2026-12-12 on R01: MinerU answered 62 of 71 equations on several lines, the page then held the first line only
    after its mark and `equations --check` reported them all different. An equation is one line of the page."""

    def test_a_reading_on_several_lines_is_written_as_one_line_and_still_agrees(self):
        call = Call(transcription((1, "a = b + c", ""), (2, "y = kx", "")))
        md, record = ugs_equations.settle_page(PAGE, 13, MD, "image.png", call, make_ctx(1), "en", SETTINGS, SYMBOLS,
                                               ocr={1: "a =\n  b + c", 2: "y = k x"}, second={1: "a = b +\r\nc"})
        self.assertEqual(record["equations"][0]["status"], "verified")
        self.assertEqual(record["equations"][0]["after"], "a = b + c")
        self.assertNotIn("\n", record["equations"][0]["ocr_latex"])
        self.assertNotIn("\n", record["equations"][0]["qwen_latex"])
        self.assertIn("[equation p13 #1] a = b + c\n", md + "\n")

    def test_a_transcription_and_an_extra_equation_on_several_lines_are_one_line_too(self):
        call = Call(transcription((1, "a =\nb + c", ""), (2, "y = kx", ""), extra=[{"latex": "w =\n 5", "number": "", "after_text": ""}]),
                    checks((1, True), (2, True)))
        _, record = ugs_equations.settle_page(PAGE, 13, MD, "image.png", call, make_ctx(1), "en", SETTINGS, SYMBOLS)
        self.assertEqual([e["after"] for e in record["equations"]], ["a = b + c", "y = kx", "w = 5"])
        self.assertTrue(all("\n" not in (e["after"] or "") for e in record["equations"]))

    def test_a_page_settled_with_a_multi_line_equation_is_settled_again(self):
        old = {"equations": [{"index": 1, "rect": [1, 2, 3, 4], "ocr_latex": "x", "qwen_latex": "x", "after": "a =\nb"}]}
        self.assertTrue(ugs_equations.lacks_ocr(old, second=True))
        old["equations"][0]["after"] = "a = b"
        self.assertFalse(ugs_equations.lacks_ocr(old, second=True))


class SecondReaderCallTests(unittest.TestCase):
    """The reader of the second model: one crop and one call per equation, a refusal costs that equation only."""

    def make(self, call, rects=(("1", [10, 20, 100, 40]), ("2", [10, 60, 100, 80]))):
        import shutil
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        self.crops = []

        def crop(pdf, page_number, rect, dst, dpi, pad):
            self.crops.append((page_number, list(rect), dpi, pad))
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(b"png")
            return dst
        reader = ugs_equations.second_reader(call, make_ctx(0), SETTINGS | {"ocr_dpi": 300, "ocr_pad_pt": 4}, Path("r.pdf"), tmp, crop)
        return reader, [{"index": int(i), "rect": r} for i, r in rects]

    def test_each_equation_is_cropped_and_read_with_its_own_image_and_the_answer_is_returned_by_index(self):
        call = Call({"latex": "a = b"}, {"latex": "c = d"})
        reader, equations = self.make(call)
        self.assertEqual(reader(5, equations), {1: "a = b", 2: "c = d"})
        self.assertEqual(len(call.prompts), 2)
        self.assertEqual([c[0] for c in self.crops], [5, 5])
        self.assertTrue(all(i and len(i) == 1 and i[0].endswith(".png") for i in call.images))

    def test_a_refused_equation_is_left_unread_and_the_others_go_on(self):
        call = Call(NotRun("invalid", "bad"), {"latex": "c = d"})
        reader, equations = self.make(call)
        self.assertEqual(reader(5, equations), {2: "c = d"})

    def test_an_unreachable_model_stops_the_step_and_an_equation_without_rectangle_is_not_read(self):
        call = Call(NotRun("unreachable", "down"))
        reader, equations = self.make(call, rects=(("1", [10, 20, 100, 40]),))
        with self.assertRaises(NotRun):
            reader(5, equations)
        call2 = Call()
        reader2, _ = self.make(call2)
        self.assertEqual(reader2(5, [{"index": 1, "rect": None}]), {})
        self.assertEqual(call2.prompts, [])


class CheckMarkdownTests(unittest.TestCase):
    """Owner 2026-12-12: the equations must be adequately transcribed in the markdown, and that is read back, not assumed."""

    def setUp(self):
        import shutil
        import tempfile
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        (self.tmp / "R01" / "pages").mkdir(parents=True)

    def page(self, number, text):
        (self.tmp / "R01" / "pages" / f"p{number:03d}.md").write_text(text, encoding="utf-8")

    def document(self, *equations):
        return {"pages": {"3": {"status": "done", "equations": [
            {"index": index, "after": after, "before": after, "status": status} for index, after, status in equations]}}}

    def test_each_equation_must_be_in_its_page_exactly_once_as_it_was_settled(self):
        self.page(3, "Text.\n\n[equation p3 #1] y = k x\n\n[equation p3 #2] z = 2\n")
        result = ugs_equations.check_markdown(self.tmp, "R01", self.document((1, "y = k x", "verified"), (2, "z = 2", "needs_review")), 3)
        self.assertEqual((result["equations"], result["written"], result["missing"], result["different"], result["marks_left"]), (2, 2, 0, 0, 0))
        self.assertEqual(result["needs_review"], 1)
        self.assertTrue(result["ok"])

    def test_a_missing_a_changed_and_a_duplicated_line_and_a_picture_mark_left_are_reported_by_number(self):
        self.page(3, "Text.\n\n[equation p3 #1] y = k\n\n[equation p3 #3] w = 1\n\n[equation p3 #3] w = 1\n\n"
                     "**==> picture [86 x 11] intentionally omitted <==**\n")
        document = self.document((1, "y = k x", "verified"), (2, "z = 2", "verified"), (3, "w = 1", "verified"))
        result = ugs_equations.check_markdown(self.tmp, "R01", document, 3)
        self.assertEqual((result["written"], result["missing"], result["different"], result["duplicated"], result["marks_left"]), (0, 1, 1, 1, 1))
        self.assertFalse(result["ok"])

    def test_a_page_file_that_is_absent_makes_its_equations_missing_and_a_page_not_run_is_counted(self):
        document = self.document((1, "y = k x", "verified"))
        document["pages"]["4"] = {"status": "not_run", "equations": []}
        result = ugs_equations.check_markdown(self.tmp, "R01", document, 3)
        self.assertEqual((result["missing"], result["pages_not_run"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
