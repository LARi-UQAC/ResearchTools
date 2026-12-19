# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-18

"""
Offline tests of ugs_revise.py (Issue #126, plans 47 and 48, owner 2026-12-18): loop 2 revises the grade of loop 1 instead
of grading every item again. The settings and the data files of the revision (Task 1), the pure parts (Task 3) and the
parts that call a model (Task 4). The model calls are injected and every report is fictitious (R34), so no model and no
PDF are needed. Failure paths are asserted beside the happy paths (R20).
"""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ugs_config
import ugs_grade
import ugs_revise
from ugs_bridge import NotRun
from ugs_text import PromptError, StepContext, fill

SKILL = Path(__file__).resolve().parent.parent.parent
GRADE_SLOTS = {"LEVELS": "levels", "LANGUAGE_OF_REPORT": "fr", "CALIBRATION_NOTE": "note", "ITEM": "item",
               "SECTIONS": "pages"}


class SettingsTests(unittest.TestCase):
    """The revise.* keys of the configuration (R0, R3, R4)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def config_without(self, key=None, **changes):
        """Copy the real configuration with one revise key removed or changed and return the path."""
        raw = json.loads(ugs_config.default_path().read_text(encoding="utf-8"))
        if key is not None:
            del raw[key]
        for name, value in changes.items():
            raw[name.replace("__", ".")]["value"] = value
        path = self.tmp / "ugs_config.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        return path

    def test_the_settings_are_read_from_the_configuration(self):
        settings = ugs_revise.load_settings()
        self.assertIs(settings["enabled"], True)
        self.assertGreaterEqual(settings["page_margin"], 1)
        self.assertGreaterEqual(settings["max_pictures_per_page"], 1)

    def test_a_missing_key_is_named_with_its_file(self):
        path = self.config_without("revise.page_margin")
        with self.assertRaises(ugs_revise.ReviseError) as raised:
            ugs_revise.load_settings(path)
        self.assertIn("revise.page_margin", str(raised.exception))
        self.assertIn("ugs_config.json", str(raised.exception))

    def test_a_margin_of_zero_or_less_is_refused(self):
        for bad in (0, -1, True, 1.5):
            path = self.config_without(revise__page_margin=bad)
            with self.assertRaises(ugs_revise.ReviseError, msg=repr(bad)):
                ugs_revise.load_settings(path)

    def test_enabled_must_be_a_boolean(self):
        path = self.config_without(revise__enabled="yes")
        with self.assertRaises(ugs_revise.ReviseError):
            ugs_revise.load_settings(path)


class DataFileTests(unittest.TestCase):
    """The two prompts and the schema of the revision."""

    def prompt(self, name):
        return (SKILL / "prompts" / f"{name}.md").read_text(encoding="utf-8")

    def test_the_revise_prompt_fills_with_the_slots_of_the_grade_prompt(self):
        filled = fill(self.prompt("revise_item"), GRADE_SLOTS)
        self.assertNotIn("{{", filled)

    def test_the_revise_prompt_refuses_a_missing_slot(self):
        values = dict(GRADE_SLOTS)
        del values["CALIBRATION_NOTE"]
        with self.assertRaises(PromptError):
            fill(self.prompt("revise_item"), values)

    def test_the_revise_prompt_says_the_other_pages_may_be_read(self):
        text = " ".join(self.prompt("revise_item").lower().split())
        self.assertIn("before and after", text)
        self.assertIn("never by its title", text)

    def test_the_picture_prompt_fills_and_refuses_a_missing_slot(self):
        template = self.prompt("picture_notes")
        self.assertNotIn("{{", fill(template, {"PICTURE_COUNT": "2", "PAGE_NUMBER": "3"}))
        with self.assertRaises(PromptError):
            fill(template, {"PICTURE_COUNT": "2"})

    def test_no_prompt_names_a_model(self):
        for name in ("revise_item", "picture_notes"):
            self.assertIsNone(re.search(r"qwen|gemma|llama|mistral|gpt|claude", self.prompt(name).lower()), name)

    def test_the_picture_schema_asks_for_a_kind_and_a_description(self):
        schemas = json.loads((SKILL / "prompts" / "schemas.json").read_text(encoding="utf-8"))
        entry = schemas["picture_notes"]["properties"]["pictures"]["items"]
        self.assertEqual(entry["required"], ["kind", "description"])
        self.assertIn("block_diagram", entry["properties"]["kind"]["enum"])
        self.assertIn("flowchart", entry["properties"]["kind"]["enum"])


RUBRIC = {"items": [{"id": "I01", "max_points": 8, "elements": []}, {"id": "I02", "max_points": 7, "elements": []},
                    {"id": "I03", "max_points": 65, "elements": []}]}


def _record(item_id, score, verdicts=(), status="rated"):
    """A grade record of loop 1 with one element per verdict (fictitious names)."""
    return {"item_id": item_id, "status": status, "score": score, "comment": "Cette section est courte.",
            "elements": [{"element": f"element {n}", "verdict": v, "effective": v} for n, v in enumerate(verdicts, 1)]}


class NeedsRevisionTests(unittest.TestCase):
    """Rule 1 of plan 47: only an item with a loss is revised."""

    def test_a_full_item_is_kept(self):
        self.assertFalse(ugs_revise.needs_revision(_record("I01", 8, ("present", "present")), RUBRIC["items"][0]))

    def test_an_absent_element_is_revised(self):
        self.assertTrue(ugs_revise.needs_revision(_record("I03", 65, ("present", "absent")), RUBRIC["items"][2]))

    def test_a_partial_element_is_revised(self):
        self.assertTrue(ugs_revise.needs_revision(_record("I03", 65, ("present", "partial")), RUBRIC["items"][2]))

    def test_a_score_under_the_maximum_is_revised_even_when_every_element_is_present(self):
        self.assertTrue(ugs_revise.needs_revision(_record("I01", 6, ("present",)), RUBRIC["items"][0]))

    def test_an_item_that_was_not_run_is_revised(self):
        self.assertTrue(ugs_revise.needs_revision(_record("I01", 0, (), status="not_run"), RUBRIC["items"][0]))

    def test_a_not_applicable_item_is_kept(self):
        self.assertFalse(ugs_revise.needs_revision(_record("I01", 0, (), status="not_applicable"), RUBRIC["items"][0]))


class BatchTableTests(unittest.TestCase):
    """Rule 2 of plan 47: the whole batch in the context, identifiers and numbers only."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        for report_id, scores in (("R01", (8, 7, 65)), ("R02", (4, 7, 16.25)), ("R03", (6, 7, 56.875))):
            folder = self.work / "loop-1" / report_id
            folder.mkdir(parents=True)
            items = [_record(f"I0{n}", score, ("present",)) for n, score in enumerate(scores, 1)]
            (folder / "grade.json").write_text(json.dumps({"report_id": report_id, "loop": 1, "items": items}),
                                               encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.work)

    def test_one_row_per_report_with_score_over_maximum_and_the_report_marked(self):
        table, skipped = ugs_revise.batch_table(self.work, 1, RUBRIC, "R02")
        lines = table.splitlines()
        self.assertEqual(skipped, 0)
        self.assertIn("I01", lines[0])
        self.assertIn("| R01 | 8/8 | 7/7 | 65/65 |", table)
        self.assertIn("| R02 | 4/8 | 7/7 | 16.25/65 |", table)
        self.assertIn("this report", [line for line in lines if line.startswith("| R02")][0])
        self.assertNotIn("this report", [line for line in lines if line.startswith("| R01")][0])

    def test_a_report_with_no_grade_file_is_skipped_and_counted_never_invented(self):
        (self.work / "loop-1" / "R04").mkdir()
        table, skipped = ugs_revise.batch_table(self.work, 1, RUBRIC, "R01")
        self.assertEqual(skipped, 1)
        self.assertNotIn("R04", table)

    def test_an_item_that_was_not_rated_shows_na(self):
        path = self.work / "loop-1" / "R03" / "grade.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["items"][1] = _record("I02", 0, (), status="not_run")
        path.write_text(json.dumps(data), encoding="utf-8")
        table, _ = ugs_revise.batch_table(self.work, 1, RUBRIC, "R01")
        self.assertIn("| R03 | 6/8 | n/a | 56.875/65 |", table)

    def test_the_table_holds_no_text_of_a_report(self):
        table, _ = ugs_revise.batch_table(self.work, 1, RUBRIC, "R01")
        self.assertNotIn("Cette section", table)


class GridSummaryTests(unittest.TestCase):
    def test_every_item_of_the_report_with_its_losses(self):
        items = [_record("I01", 8, ("present",)), _record("I03", 16.25, ("present", "absent"))]
        text = ugs_revise.grid_summary(items, RUBRIC)
        self.assertIn("I01: 8/8", text)
        self.assertIn("I03: 16.25/65", text)
        self.assertIn("element 2 (absent)", text)
        self.assertNotIn("element 1 (", text)


class WindowPagesTests(unittest.TestCase):
    """Rule 3 of plan 47: the pages before and after, then every page that fits, nearest first."""

    def fits_up_to(self, count):
        return lambda pages: len(pages) <= count

    def test_the_margin_is_added_on_each_side(self):
        self.assertEqual(ugs_revise.window_pages(10, [5, 6], self.fits_up_to(99), margin=2), [3, 4, 5, 6, 7, 8])

    def test_the_margin_stops_at_the_edges_of_the_report(self):
        self.assertEqual(ugs_revise.window_pages(5, [1], self.fits_up_to(99), margin=2), [1, 2, 3])
        self.assertEqual(ugs_revise.window_pages(5, [5], self.fits_up_to(99), margin=2), [3, 4, 5])

    def test_a_margin_that_does_not_fit_shrinks_until_it_does(self):
        self.assertEqual(ugs_revise.window_pages(10, [5, 6], self.fits_up_to(4), margin=2), [4, 5, 6, 7])

    def test_the_widest_window_takes_the_nearest_pages_first_until_the_budget(self):
        # at one distance the page before comes first, so the fourth page is the one before the section
        self.assertEqual(ugs_revise.window_pages(10, [5], self.fits_up_to(4)), [3, 4, 5, 6])

    def test_the_widest_window_is_the_whole_report_when_it_fits(self):
        self.assertEqual(ugs_revise.window_pages(4, [2], self.fits_up_to(99)), [1, 2, 3, 4])

    def test_a_base_that_does_not_fit_is_a_refusal_never_fewer_pages(self):
        self.assertIsNone(ugs_revise.window_pages(10, [5, 6, 7], self.fits_up_to(2), margin=2))
        self.assertIsNone(ugs_revise.window_pages(10, [5, 6, 7], self.fits_up_to(2)))

    def test_pages_outside_the_report_in_the_base_are_dropped(self):
        self.assertEqual(ugs_revise.window_pages(3, [2, 9], self.fits_up_to(99), margin=1), [1, 2, 3])


MARKER = "**==> picture [452 x 250] intentionally omitted <==**"


class PictureTextTests(unittest.TestCase):
    """Rule 4 of plan 47: a description of each picture joins the page text."""

    def test_the_markers_of_a_page_are_counted(self):
        self.assertEqual(ugs_revise.picture_markers(f"Text\n\n{MARKER}\n\n{MARKER}\n"), 2)
        self.assertEqual(ugs_revise.picture_markers("Text with no picture."), 0)

    def test_a_page_with_notes_gets_one_line_per_picture(self):
        pages = ["No picture here.", f"Text\n{MARKER}\n{MARKER}"]
        notes = {2: [{"kind": "block_diagram", "description": "boxes named alpha and beta"},
                     {"kind": "flowchart", "description": "steps with two decision diamonds"}]}
        out = ugs_revise.augment_pages(pages, notes)
        self.assertEqual(out[0], pages[0])
        lines = [line for line in out[1].splitlines() if line.startswith("Picture")]
        self.assertEqual(len(lines), 2)
        self.assertIn("Picture 1 (block_diagram): boxes named alpha and beta", lines[0])
        self.assertIn("Picture 2 (flowchart)", lines[1])

    def test_a_note_for_a_page_with_no_marker_is_ignored(self):
        out = ugs_revise.augment_pages(["Plain page."], {1: [{"kind": "other", "description": "x"}]})
        self.assertEqual(out, ["Plain page."])

    def test_the_input_pages_are_not_changed(self):
        pages = [f"Text\n{MARKER}"]
        ugs_revise.augment_pages(pages, {1: [{"kind": "other", "description": "x"}]})
        self.assertEqual(pages, [f"Text\n{MARKER}"])


class FakeCall:
    """An injected model call: answers in order, records each prompt and the images it received."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.images = []

    def __call__(self, prompt, schema, images=None):
        self.calls.append(prompt)
        self.images.append(images)
        if not self.responses:
            raise NotRun("unreachable", "no more answers")
        answer = self.responses.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def make_ctx(window=1000):
    """A step context with the revision prompts, short templates and a word counter as the token counter."""
    schemas = json.loads((SKILL / "prompts" / "schemas.json").read_text(encoding="utf-8"))
    return StepContext(
        prompts={"grade_item": "Grade {{ITEM}} on {{SECTIONS}}. Levels: {{LEVELS}}. Lang: {{LANGUAGE_OF_REPORT}}. Note: {{CALIBRATION_NOTE}}",
                 "revise_item": "Revise {{ITEM}} on {{SECTIONS}}. Levels: {{LEVELS}}. Lang: {{LANGUAGE_OF_REPORT}}. Note: {{CALIBRATION_NOTE}}",
                 "picture_notes": (SKILL / "prompts" / "picture_notes.md").read_text(encoding="utf-8"),
                 "retry_grade_item": "## fr_elements\nListe.\n\n## en_elements\nList.\n\n## fr_evidence\nCite.\n\n"
                                     "## en_evidence\nCite.\n\n## fr_exceptional\nNon.\n\n## en_exceptional\nNo.\n\n"
                                     "## fr_not_applicable\nNon.\n\n## en_not_applicable\nNo.\n\n## fr_few\nPeu.\n\n## en_few\nFew.\n"},
        schemas={"grade_item": {"type": "object"}, "picture_notes": schemas["picture_notes"]},
        levels={"absent": 0, "attempted": 0.5, "partial": 0.75, "complete_correct": 0.88, "exemplary": 1.0},
        window_tokens=window, reserve_tokens=100, count=lambda text: len(text.split()),
        grade_retries=1, audit_retries=1, min_word_len=3)


def _answer(elements):
    return {"status": "rated", "elements": elements, "comment": "Cette section est correcte."}


def _verdict(name, verdict, page=None, quote=None):
    entry = {"element": name, "verdict": verdict}
    if verdict != "absent":
        entry.update(page=page, quote=quote)
    return entry


class DescribePicturesTests(unittest.TestCase):
    """Rule 4 of plan 47: one vision call per page with pictures, saved, resumable, never invented."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.ctx = make_ctx()
        self.settings = {"max_pictures_per_page": 3}
        self.pages = ["Plain page.", f"Text\n{MARKER}\n{MARKER}", f"Text\n{MARKER}"]
        self.image = lambda number: self.tmp / f"p{number}.png"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def two(self):
        return {"pictures": [{"kind": "block_diagram", "description": "boxes named alpha and beta"},
                             {"kind": "flowchart", "description": "steps and a decision diamond"}]}

    def one(self):
        return {"pictures": [{"kind": "screenshot", "description": "a terminal that ends with all tests passed"}]}

    def describe(self, call, pages=None, image=None, settings=None):
        return ugs_revise.describe_pictures(self.tmp, pages or self.pages, [1, 2, 3], call, image or self.image,
                                            settings or self.settings, self.ctx)

    def test_one_call_per_page_with_pictures_and_the_image_goes_with_it(self):
        call = FakeCall([self.two(), self.one()])
        result = self.describe(call)
        self.assertEqual(len(call.calls), 2)
        self.assertEqual(call.images[0], [str(self.image(2))])
        self.assertEqual(sorted(result["notes"]), [2, 3])
        self.assertEqual(result["notes"][2][1]["kind"], "flowchart")
        self.assertEqual(result["missing"], {})

    def test_the_prompt_states_the_number_of_pictures_and_the_page(self):
        call = FakeCall([self.two(), self.one()])
        self.describe(call)
        self.assertIn("2 picture markers", call.calls[0].replace("shows 2", "shows 2"))
        self.assertIn("page 2 of the report", call.calls[0])

    def test_the_notes_are_saved_and_a_resume_asks_nothing_again(self):
        self.describe(FakeCall([self.two(), self.one()]))
        self.assertTrue((self.tmp / "picture_notes.json").exists())
        again = FakeCall([])
        result = self.describe(again)
        self.assertEqual(again.calls, [])
        self.assertEqual(sorted(result["notes"]), [2, 3])

    def test_a_wrong_number_of_entries_is_asked_again_with_the_fault(self):
        call = FakeCall([self.one(), self.two(), self.one()])
        result = self.describe(call, pages=["x", f"Text\n{MARKER}\n{MARKER}", "y"])
        self.assertEqual(len(result["notes"][2]), 2)
        self.assertIn("refused", call.calls[1])

    def test_an_answer_that_stays_invalid_is_recorded_missing_and_the_run_goes_on(self):
        call = FakeCall([self.one(), self.one(), self.one(), self.one()])
        result = self.describe(call, pages=["x", f"Text\n{MARKER}\n{MARKER}", "y"])
        self.assertEqual(result["missing"], {2: "invalid"})
        self.assertEqual(result["notes"], {})

    def test_a_page_with_no_image_is_missing_and_no_call_is_made(self):
        call = FakeCall([])
        result = self.describe(call, image=lambda number: None)
        self.assertEqual(call.calls, [])
        self.assertEqual(result["missing"], {2: "no_image", 3: "no_image"})

    def test_a_page_with_more_pictures_than_the_setting_is_missing_too_many(self):
        call = FakeCall([self.one()])
        result = self.describe(call, settings={"max_pictures_per_page": 1})
        self.assertEqual(result["missing"], {2: "too_many"})
        self.assertEqual(len(call.calls), 1)

    def test_an_unreachable_model_stops_the_step(self):
        with self.assertRaises(NotRun):
            self.describe(FakeCall([NotRun("unreachable", "down")]))

    def test_a_model_refusal_that_repeats_is_missing_not_a_stop(self):
        refusal = NotRun("invalid", "the bridge refused the schema")
        result = self.describe(FakeCall([refusal, refusal, refusal, self.one()]), pages=["x", f"Text\n{MARKER}", "y"])
        self.assertEqual(result["missing"], {2: "invalid"})


PAGES = ["Alpha one text here.", "Beta two text here.", "Gamma three text here.", "Delta four text here.",
         "Epsilon five text here.", "Zeta six text here."]
ITEM = {"id": "I03", "title": "Method", "max_points": 10}
SETTINGS = {"enabled": True, "page_margin": 1, "max_pictures_per_page": 3}


def _score(verdicts, maximum=10):
    """The points the grade code gives for these verdicts, so a fictitious record agrees with what the code computes."""
    scale = ugs_grade.load_grade_scale()
    step = ugs_grade.read_grade_step(ugs_config.default_path())
    return float(ugs_grade.points_for_elements([{"effective": v, "verdict": v} for v in verdicts], maximum, scale, step))


LOOP1_SCORE = _score(("present", "present", "absent"))


def _loop1_record():
    """The record of loop 1: elements 1 and 2 present on page 2, element 3 absent."""
    record = _record("I03", LOOP1_SCORE, ("present", "present", "absent"))
    record["pages_sent"] = [2]
    record["audit"] = "agree"
    return record


def _answer_for(second, page=None, quote=None, verdict="present"):
    """The answer of the model: elements 1 and 2 present on page 2, element 3 as given."""
    third = _verdict("element 3", verdict, page, quote) if verdict != "absent" else _verdict("element 3", "absent")
    return _answer([_verdict("element 1", "present", 2, "Beta two text here"),
                    _verdict("element 2", "present", 2, "Beta two text"), third])


class ReviseItemTests(unittest.TestCase):
    """Rules 3, 5 and 6 of plan 47: the wider pages, the minimum, the record of the revision."""

    def revise(self, call, record=None, section=(2,), ctx=None, note="BATCH TABLE here"):
        return ugs_revise.revise_item(ITEM, record or _loop1_record(), PAGES, list(section), call, ctx or make_ctx(), "en",
                                      note, SETTINGS, "R01")

    def test_a_verdict_found_on_a_page_outside_the_section_revises_the_record(self):
        call = FakeCall([_answer_for(None, 3, "Gamma three text here")])
        result = self.revise(call)
        self.assertEqual(result["revision"], "revised")
        self.assertEqual(result["revision_pass"], 1)
        self.assertEqual(result["revised_from"]["score"], LOOP1_SCORE)
        self.assertGreater(result["score"], LOOP1_SCORE)
        self.assertEqual(result["pages_sent"], [1, 2, 3])
        self.assertEqual(len(call.calls), 1)

    def test_the_revised_from_record_does_not_nest(self):
        first = _loop1_record()
        first["revised_from"] = {"score": 1}
        result = self.revise(FakeCall([_answer_for(None, 3, "Gamma three text here")]), record=first)
        self.assertNotIn("revised_from", result["revised_from"])

    def test_the_revise_prompt_is_sent_with_the_batch_note_and_the_earlier_verdicts(self):
        call = FakeCall([_answer_for(None, 3, "Gamma three text here")])
        self.revise(call)
        self.assertTrue(call.calls[0].startswith("Revise "))
        self.assertIn("BATCH TABLE here", call.calls[0])
        self.assertIn("element 3: absent", call.calls[0])

    def test_an_element_still_absent_is_looked_for_again_on_the_widest_pages(self):
        call = FakeCall([_answer_for(None, verdict="absent"), _answer_for(None, 5, "Epsilon five text here")])
        result = self.revise(call)
        self.assertEqual(result["revision_pass"], 2)
        self.assertNotIn("Epsilon five", call.calls[0])
        self.assertIn("Epsilon five", call.calls[1])

    def test_unchanged_verdicts_keep_the_record_of_loop_1(self):
        call = FakeCall([_answer_for(None, verdict="absent"), _answer_for(None, verdict="absent")])
        result = self.revise(call)
        self.assertEqual(result["revision"], "unchanged")
        self.assertNotIn("revised_from", result)
        self.assertEqual(result["score"], LOOP1_SCORE)
        self.assertEqual(result["audit"], "agree")

    def test_the_second_pass_is_dropped_when_it_scores_lower_than_the_first(self):
        call = FakeCall([_answer_for(None, 3, "Gamma three text here", verdict="partial"),
                         _answer_for(None, verdict="absent")])
        result = self.revise(call)
        self.assertEqual(result["revision_pass"], 1)
        self.assertEqual(len(call.calls), 2)

    def test_a_section_that_does_not_fit_keeps_the_record_and_makes_no_call(self):
        pages = ["word " * 400] * 3
        call = FakeCall([_answer_for(None, verdict="absent")])
        result = ugs_revise.revise_item(ITEM, _loop1_record(), pages, [2], call, make_ctx(500), "en", "note", SETTINGS, "R01")
        self.assertEqual((result["revision"], result["revision_skipped"]), ("skipped", "section_too_large"))
        self.assertEqual(call.calls, [])
        self.assertEqual(result["score"], LOOP1_SCORE)

    def test_a_model_that_never_gives_a_usable_answer_keeps_the_record_and_names_the_code(self):
        refusal = NotRun("invalid", "bad schema")
        result = self.revise(FakeCall([refusal, refusal]))
        self.assertEqual(result["revision"], "skipped")
        self.assertTrue(result["revision_skipped"])
        self.assertEqual(result["score"], LOOP1_SCORE)

    def test_an_unreachable_model_still_stops_the_step(self):
        with self.assertRaises(NotRun):
            self.revise(FakeCall([NotRun("unreachable", "down")]))

    def test_an_unknown_prompt_in_the_context_is_a_named_error(self):
        ctx = make_ctx()
        del ctx.prompts["revise_item"]
        with self.assertRaises(PromptError):
            self.revise(FakeCall([]), ctx=ctx)


class ReviseReportTests(unittest.TestCase):
    """Rule 1 of plan 47: only an item with a loss is revised; a resume skips what is saved."""

    def setUp(self):
        self.rubric = {"items": [{"id": "I01", "title": "A", "max_points": 8}, {"id": "I02", "title": "B", "max_points": 7},
                                 ITEM]}
        self.previous = {"report_id": "R01", "loop": 1,
                         "items": [_record("I01", 8, ("present",)), _record("I02", 7, ("present",)), _loop1_record()]}
        self.sections = {"items": {"I01": {"status": "ok", "pages": [1]}, "I02": {"status": "ok", "pages": [1]},
                                   "I03": {"status": "ok", "pages": [2]}}}

    def run_report(self, call, existing=None, previous=None, sections=None):
        seen = []
        result = ugs_revise.revise_report(self.rubric, PAGES, previous or self.previous, "R01", 2, call, make_ctx(), "en",
                                          "note", SETTINGS, sections or self.sections, existing,
                                          lambda item_id, record: seen.append(item_id))
        return result, seen

    def test_full_items_are_kept_and_only_the_lossy_item_costs_a_call(self):
        call = FakeCall([_answer_for(None, 3, "Gamma three text here")])
        result, seen = self.run_report(call)
        self.assertEqual([r["revision"] for r in result["items"]], ["kept", "kept", "revised"])
        self.assertEqual(len(call.calls), 1)
        self.assertEqual(seen, ["I01", "I02", "I03"])
        self.assertEqual((result["report_id"], result["loop"]), ("R01", 2))

    def test_a_kept_item_keeps_its_audit_fields(self):
        previous = json.loads(json.dumps(self.previous))
        previous["items"][0]["audit"] = "agree"
        previous["items"][0]["audit_fingerprint"] = "abc"
        result, _ = self.run_report(FakeCall([_answer_for(None, 3, "Gamma three text here")]), previous=previous)
        self.assertEqual(result["items"][0]["audit_fingerprint"], "abc")

    def test_a_resume_skips_the_items_already_saved(self):
        saved = {"items": [dict(_record("I01", 8, ("present",)), revision="kept")]}
        call = FakeCall([_answer_for(None, 3, "Gamma three text here")])
        result, seen = self.run_report(call, existing=saved)
        self.assertEqual(seen, ["I02", "I03"])
        self.assertEqual(len(result["items"]), 3)

    def test_an_item_missing_from_the_previous_grade_is_revised_from_an_empty_record(self):
        previous = {"report_id": "R01", "loop": 1, "items": self.previous["items"][:2]}
        result, _ = self.run_report(FakeCall([_answer_for(None, 3, "Gamma three text here")]), previous=previous)
        self.assertEqual(result["items"][2]["item_id"], "I03")
        self.assertEqual(result["items"][2]["revision"], "revised")

    def test_an_item_with_no_section_is_skipped_with_the_status_of_the_map(self):
        sections = {"items": {"I01": {"status": "ok", "pages": [1]}, "I02": {"status": "ok", "pages": [1]},
                              "I03": {"status": "section_not_found"}}}
        call = FakeCall([])
        result, _ = self.run_report(call, sections=sections)
        self.assertEqual((result["items"][2]["revision"], result["items"][2]["revision_skipped"]),
                         ("skipped", "section_not_found"))
        self.assertEqual(call.calls, [])


class RunHelpersTests(unittest.TestCase):
    """The small helpers the run step needs: the page image, the saved descriptions, the note of the batch."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_the_page_image_is_the_one_the_figure_check_wrote(self):
        folder = self.tmp / "model_images"
        folder.mkdir()
        (folder / "figure_check_p002_raw.png").write_bytes(b"x")
        self.assertEqual(ugs_revise.page_image_path(self.tmp, 2), folder / "figure_check_p002_raw.png")

    def test_a_page_with_no_image_gives_none(self):
        self.assertIsNone(ugs_revise.page_image_path(self.tmp, 3))

    def test_the_saved_descriptions_join_the_pages_and_a_missing_page_does_not(self):
        pages = ["Plain.", f"Text\n{MARKER}", f"Text\n{MARKER}"]
        (self.tmp / "picture_notes.json").write_text(json.dumps({"pages": {
            "2": {"pictures": [{"kind": "flowchart", "description": "steps and a diamond"}]},
            "3": {"missing": "invalid"}}}), encoding="utf-8")
        out = ugs_revise.load_augmented_pages(self.tmp, pages)
        self.assertIn("Picture 1 (flowchart): steps and a diamond", out[1])
        self.assertEqual(out[2], pages[2])

    def test_no_saved_descriptions_leave_the_pages_as_they_are(self):
        self.assertEqual(ugs_revise.load_augmented_pages(self.tmp, ["a", "b"]), ["a", "b"])

    def test_the_context_note_holds_the_loop_note_the_batch_table_and_the_grid_of_the_report(self):
        folder = self.tmp / "loop-1" / "R01"
        folder.mkdir(parents=True)
        previous = {"report_id": "R01", "loop": 1, "items": [_record("I01", 8, ("present",)), _record("I02", 3, ("absent",)),
                                                              _record("I03", 65, ("present",))]}
        (folder / "grade.json").write_text(json.dumps(previous), encoding="utf-8")
        text = ugs_revise.context_note(self.tmp, 1, RUBRIC, "R01", previous, "LOOP NOTE")
        self.assertTrue(text.startswith("LOOP NOTE"))
        self.assertIn("| R01 | 8/8 | 3/7 | 65/65 | <- this report", text)
        self.assertIn("I02: 3/7, missing: element 1 (absent)", text)

    def test_the_context_note_without_a_loop_note_has_no_leading_blank(self):
        previous = {"report_id": "R01", "loop": 1, "items": [_record("I01", 8, ("present",))]}
        text = ugs_revise.context_note(self.tmp, 1, RUBRIC, "R01", previous, "")
        self.assertTrue(text.startswith("## Batch"))


if __name__ == "__main__":
    unittest.main()
