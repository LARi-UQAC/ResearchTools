# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-17

"""
Offline tests of figure_check.py (Issue #126, plan 45, owner 2026-12-17): the vision model validates the work of PyMuPDF on
every page, so a picture the script missed is added and nothing the script found is ever removed. Fictitious PDFs (R34),
the model is a script, nothing needs Ollama.
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fitz

import figure_check
from ugs_bridge import NotRun

SETTINGS = {"dpi": 60, "crop_dpi": 72, "overlap_max_share": 0.5, "pad_fraction": 0.01, "min_box_share": 0.005, "retries": 1}
FIT = {"max_long_edge": 800, "photo_colors": 256, "jpeg_quality": 80}
BOX = [0.16, 0.37, 0.65, 0.61]  # the picture of the fixture, as fractions of the page


def red_png():
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 80), False)
    pix.set_rect(pix.irect, (200, 30, 30))
    return pix.tobytes("png")


def make_pdf(path: Path, pages=2):
    doc = fitz.open()
    for number in range(pages):
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 100), f"Texte fictif de la page {number + 1} du rapport.", fontsize=11)
        if number == 0:
            page.insert_image(fitz.Rect(100, 300, 400, 480), stream=red_png())
    doc.save(str(path))
    doc.close()


def answer(visuals=(), confirmed=()):
    return {"confirmed": list(confirmed), "visuals": [dict(v) for v in visuals]}


def visual(kind="photo", box=BOX, reason="a picture", caption=""):
    return {"kind": kind, "box": list(box), "reason": reason, "caption": caption}


class Model:
    """A scripted vision call: one answer per call, in order, the last one repeated; the prompts and images are kept."""

    def __init__(self, *answers):
        self.answers, self.prompts, self.images = list(answers), [], []

    def __call__(self, prompt, schema, images=None):
        self.prompts.append(prompt)
        self.images.append(images)
        item = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(item, Exception):
            raise item
        return item


class FigureCheckTests(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.pdf = self.tmp / "report.pdf"
        make_pdf(self.pdf)
        self.figures = self.tmp / "figures"
        self.images = self.tmp / "model_images"

    def run_check(self, model, elements=(), pages=(1, 2), state=None):
        return figure_check.check_report(self.pdf, list(elements), list(pages), model, SETTINGS, FIT, self.images, self.figures,
                                         state=state)

    def test_a_picture_the_script_missed_is_added_as_an_element_found_by_vision(self):
        model = Model(answer([visual()]), answer())
        state = self.run_check(model)
        self.assertTrue(state["complete"])
        self.assertEqual(len(state["added"]), 1)
        record = state["added"][0]
        self.assertEqual((record["element_id"], record["element_type"], record["page"], record["found_by"]),
                         ("F-uv01", "figure", 1, "vision"))
        self.assertIsNone(record["title"])
        self.assertTrue((self.figures / record["file"]).is_file())
        x0, y0, x1, y1 = record["rect"]
        self.assertAlmostEqual(x0 / 612, BOX[0] - SETTINGS["pad_fraction"], places=2)
        self.assertAlmostEqual(y1 / 792, BOX[3] + SETTINGS["pad_fraction"], places=2)
        self.assertEqual(state["counts"]["added"], 1)

    def test_a_visual_on_an_element_the_script_found_is_not_added_twice(self):
        found = {"element_id": "F1", "element_type": "figure", "page": 1, "rect": [100, 300, 400, 480], "title": None}
        state = self.run_check(Model(answer([visual()], confirmed=[1]), answer()), elements=[found])
        self.assertEqual((state["added"], state["counts"]["duplicates"], state["counts"]["unconfirmed"]), ([], 1, 0))

    def test_a_script_element_the_model_does_not_see_is_kept_and_counted_not_removed(self):
        found = {"element_id": "F1", "element_type": "figure", "page": 1, "rect": [100, 300, 400, 480], "title": None}
        state = self.run_check(Model(answer(), answer()), elements=[found])
        self.assertEqual((state["added"], state["counts"]["unconfirmed"]), ([], 1))
        self.assertNotIn("removed", state)

    def test_a_page_with_no_visual_says_so_and_adds_nothing(self):
        state = self.run_check(Model(answer(), answer()))
        self.assertEqual((state["added"], state["counts"]["pages_done"], state["counts"]["not_run"]), ([], 2, 0))

    def test_a_logo_the_model_names_is_ignored_and_counted(self):
        state = self.run_check(Model(answer([visual("logo")]), answer()))
        self.assertEqual((state["added"], state["counts"]["ignored"]), ([], 1))

    def test_a_box_too_small_to_be_a_picture_is_ignored(self):
        state = self.run_check(Model(answer([visual(box=[0.1, 0.1, 0.12, 0.11])]), answer()))
        self.assertEqual((state["added"], state["counts"]["ignored"]), ([], 1))

    def test_an_unreadable_answer_is_asked_again_then_the_page_is_not_run_by_name(self):
        bad = {"confirmed": "none", "visuals": "none"}
        model = Model(bad, bad, answer())
        state = self.run_check(model)
        self.assertFalse(state["complete"])
        self.assertEqual((state["pages"]["1"]["status"], state["pages"]["1"]["code"]), ("not_run", "invalid"))
        self.assertEqual(state["pages"]["2"]["status"], "done")
        self.assertEqual(len(model.prompts), 3)  # one ask, one ask again, then the next page
        self.assertEqual(state["counts"]["not_run"], 1)

    def test_a_page_the_bridge_refuses_every_time_is_not_run_by_name_and_the_check_goes_on(self):
        # Measured 2026-12-18 on a real R05 page: the bridge refused the answer on every attempt (a schema refusal raised as
        # NotRun), the page stopped the whole batch and every resume repeated it. The page is not run, the next one is asked.
        refusing = NotRun("invalid", "visuals: expected type ['array'], got str")
        model = Model(refusing, refusing, answer())
        state = self.run_check(model)
        self.assertFalse(state["complete"])
        self.assertEqual((state["pages"]["1"]["status"], state["pages"]["1"]["code"]), ("not_run", "invalid"))
        self.assertEqual(state["pages"]["2"]["status"], "done")
        self.assertEqual(state["counts"]["not_run"], 1)

    def test_a_refusal_that_is_not_retryable_still_propagates(self):
        with self.assertRaises(NotRun) as caught:
            self.run_check(Model(NotRun("unreachable", "down")))
        self.assertEqual(caught.exception.kind, "unreachable")

    def test_a_box_outside_the_page_is_refused_like_any_invalid_answer(self):
        bad = answer([visual(box=[0.0, 0.0, 2.0, 1.0])])
        state = self.run_check(Model(bad, bad, answer()))
        self.assertEqual(state["pages"]["1"]["status"], "not_run")
        self.assertEqual(state["added"], [])

    def test_a_confirmed_index_outside_the_list_is_refused(self):
        bad = answer(confirmed=[5])
        state = self.run_check(Model(bad, bad, answer()))
        self.assertEqual(state["pages"]["1"]["code"], "invalid")

    def test_the_prompt_holds_the_list_of_the_page_and_the_image_and_no_other_page(self):
        found = {"element_id": "F7", "element_type": "figure", "page": 2, "rect": [10, 10, 100, 100], "title": None}
        model = Model(answer(), answer(confirmed=[1]))
        self.run_check(model, elements=[found])
        self.assertNotIn("F7", model.prompts[0])
        self.assertIn("F7", model.prompts[1])
        self.assertEqual([len(images) for images in model.images], [1, 1])
        self.assertTrue(Path(model.images[0][0]).is_file())

    def test_a_caption_is_kept_only_when_a_line_of_the_page_holds_it(self):
        made_up = visual(caption="Figure 9 : Une legende inventee")
        real = visual(caption="Texte fictif de la page 1 du rapport.")
        first = self.run_check(Model(answer([made_up]), answer()))
        self.assertEqual(first["added"][0]["caption"], "")
        second = self.run_check(Model(answer([real]), answer()))
        self.assertEqual(second["added"][0]["caption"], "Texte fictif de la page 1 du rapport.")

    def test_a_resume_asks_only_the_pages_not_done_and_keeps_the_ids(self):
        first = self.run_check(Model(answer([visual()]), NotRun("unreachable", "down")), pages=(1,))
        self.assertEqual(first["added"][0]["element_id"], "F-uv01")
        model = Model(answer())
        again = self.run_check(model, pages=(1, 2), state=first)
        self.assertEqual(len(model.prompts), 1)  # page 1 was done
        self.assertEqual([r["element_id"] for r in again["added"]], ["F-uv01"])

    def test_the_ids_continue_after_the_ones_already_in_the_element_list(self):
        old = {"element_id": "F-uv01", "element_type": "figure", "page": 2, "rect": [10, 10, 60, 60], "title": None,
               "found_by": "vision"}
        state = self.run_check(Model(answer([visual()]), answer()), elements=[old])
        self.assertEqual(state["added"][0]["element_id"], "F-uv02")

    def test_the_ids_continue_after_a_picture_the_rules_turned_into_a_table_image(self):
        renamed = {"element_id": "T-iv03", "vision_id": "F-uv03", "element_type": "table_image", "page": 2, "rect": [10, 10, 60, 60]}
        state = self.run_check(Model(answer([visual()]), answer()), elements=[renamed])
        self.assertEqual(state["added"][0]["element_id"], "F-uv04")

    def test_a_saved_picture_whose_crop_is_gone_is_asked_again_and_a_classified_one_is_not(self):
        # code review round 2 (2026-12-17): a report prepared again wipes the figures folder, the saved state must not be trusted
        first = self.run_check(Model(answer([visual()]), answer()))
        shutil.rmtree(self.figures)
        model = Model(answer([visual()]), answer())
        again = self.run_check(model, state=first)
        self.assertEqual(len(model.prompts), 1)  # page 1 was asked again, page 2 was not
        self.assertTrue((self.figures / again["added"][0]["file"]).is_file())
        self.assertEqual([r["element_id"] for r in again["added"]], ["F-uv01"])
        classified = {"element_id": "T-iv01", "vision_id": "F-uv01", "element_type": "table_image", "page": 1,
                      "rect": [98, 293, 398, 483], "title": None}
        shutil.rmtree(self.figures)
        quiet = Model(answer())
        kept = self.run_check(quiet, elements=[classified], state=first)
        self.assertEqual(len(quiet.prompts), 0)  # its crop was moved by the rules of the preparation: the page stays done
        self.assertEqual([r["element_id"] for r in kept["added"]], ["F-uv01"])

    def test_the_same_picture_named_twice_in_one_answer_is_added_once(self):
        # code review round 2: the second box lies inside the first one the model named
        twice = answer([visual(), visual(box=[0.18, 0.39, 0.62, 0.58])])
        state = self.run_check(Model(twice, answer()))
        self.assertEqual((len(state["added"]), state["counts"]["duplicates"]), (1, 1))

    def test_a_state_saved_before_the_last_page_is_not_complete_and_the_end_is(self):
        saved = []
        model = Model(answer(), answer())
        figure_check.check_report(self.pdf, [], [1, 2], model, SETTINGS, FIT, self.images, self.figures,
                                  on_page=lambda doc: saved.append(doc["complete"]))
        self.assertEqual(saved, [False, True])

    def test_a_model_that_cannot_be_reached_stops_the_step_and_keeps_what_was_done(self):
        saved = []
        model = Model(answer([visual()]), NotRun("unreachable", "down"))
        with self.assertRaises(NotRun):
            figure_check.check_report(self.pdf, [], [1, 2], model, SETTINGS, FIT, self.images, self.figures,
                                      on_page=lambda doc: saved.append(json.dumps(doc)))
        self.assertEqual(len(saved), 1)
        self.assertEqual(json.loads(saved[0])["pages"]["1"]["status"], "done")

    def test_the_same_answers_give_the_same_state(self):
        one = self.run_check(Model(answer([visual()]), answer()))
        shutil.rmtree(self.figures)
        two = self.run_check(Model(answer([visual()]), answer()))
        self.assertEqual(json.dumps(one, sort_keys=True), json.dumps(two, sort_keys=True))

    def test_a_page_outside_the_pdf_is_refused_by_name(self):
        with self.assertRaises(ValueError) as raised:
            self.run_check(Model(answer()), pages=(9,))
        self.assertIn("9", str(raised.exception))


class SettingsTests(unittest.TestCase):

    def test_the_shipped_settings_read_and_a_missing_key_is_named(self):
        settings = figure_check.read_settings()
        self.assertEqual(set(settings), set(figure_check.SETTING_KEYS))
        shipped = json.loads(figure_check.ugs_config.default_path().read_text(encoding="utf-8"))
        shipped.pop("figure_check.dpi")
        broken = Path(tempfile.mkdtemp()) / "config.json"
        broken.write_text(json.dumps(shipped), encoding="utf-8")
        with self.assertRaises(ValueError) as raised:
            figure_check.read_settings(broken)
        self.assertIn("figure_check.dpi", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
