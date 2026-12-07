"""
Offline tests of ugs_sections.py (Issue #126, plan 37, owner 2026-12-07): the heading map of a report, the pages of a
section, and the locate step that names the section of each rubric item. Fictitious text only (R34).
"""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ugs_sections
from ugs_bridge import NotRun
from ugs_text import StepContext

SKILL = Path(__file__).resolve().parent.parent.parent
REAL_PROMPT = (SKILL / "prompts" / "sections.md").read_text(encoding="utf-8")
REAL_SCHEMA = json.loads((SKILL / "prompts" / "schemas.json").read_text(encoding="utf-8"))["sections"]

PAGES = [
    "## **1 Résumé exécutif**\n\nTexte du résumé.",
    "## Table des matières\n\nListe.",
    "## 2 Introduction\n\nTexte.\n\n## 3 Solution\n\nDébut de la solution.",
    "## 3.1 Concept A\n\nTexte.\n\n## Tableau T-i01 (détecté)\n\n| a | b |",
    "Suite du concept A sans titre.",
    "## 3.2 Concept B\n\nTexte.\n\n## Figure 32.  Résultats de simulation\n\nSuite.",
    "## 4 Conclusion\n\nTexte final.",
    "## Annexe A : Tableau des charges\n\nContenu de l'annexe.",
]
RUBRIC = {"items": [
    {"id": "I01", "title": "Résumé du projet", "text": "Le résumé présente le projet. " * 40, "max_points": 1},
    {"id": "I02", "title": "Mise en contexte", "text": "L'introduction pose le contexte.", "max_points": 2},
    {"id": "I03", "title": "Solutions", "text": "Les solutions sont comparées.", "max_points": 10},
]}


def make_ctx(retries=1):
    return StepContext(prompts={"sections": REAL_PROMPT}, schemas={"sections": REAL_SCHEMA}, levels={},
                       window_tokens=1000, reserve_tokens=100, count=lambda s: 10, grade_retries=retries,
                       audit_retries=retries, min_word_len=3)


class ScriptedModel:
    """A model that answers one item per call: the replies of each item are queued, the item read from the prompt."""

    def __init__(self, replies):
        self.replies = {item_id: list(queue) for item_id, queue in replies.items()}
        self.prompts, self.schemas, self.items = [], [], []

    def __call__(self, prompt, schema):
        item_id = re.search(r"^Item \(id[^\n]*\n\n(I\d+) \|", prompt, re.M).group(1)
        self.prompts.append(prompt)
        self.schemas.append(schema)
        self.items.append(item_id)
        reply = self.replies[item_id].pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def starts(*ids):
    return {"starts": list(ids)}


class HeadingMapTests(unittest.TestCase):

    def setUp(self):
        self.headings = ugs_sections.build_headings(PAGES)
        self.by_title = {h["title"]: h for h in self.headings}

    def test_headings_are_in_document_order_with_ids_pages_and_clean_titles(self):
        titles = [h["title"] for h in self.headings]
        self.assertEqual(titles, ["1 Résumé exécutif", "Table des matières", "2 Introduction", "3 Solution",
                                  "3.1 Concept A", "3.2 Concept B", "4 Conclusion", "Annexe A : Tableau des charges"])
        self.assertEqual([h["id"] for h in self.headings], ["S%02d" % n for n in range(1, 9)])
        self.assertEqual([h["page"] for h in self.headings], [1, 2, 3, 3, 4, 6, 7, 8])

    def test_an_extracted_table_and_a_figure_caption_are_not_sections(self):
        titles = " | ".join(h["title"] for h in self.headings)
        self.assertNotIn("Tableau T-i01", titles)
        self.assertNotIn("Figure 32", titles)
        # the annex title that starts with a different word stays a section although it names a table
        self.assertIn("Annexe A : Tableau des charges", titles)

    def test_a_heading_on_the_first_line_of_its_page_is_marked(self):
        self.assertTrue(self.by_title["4 Conclusion"]["first_on_page"])
        self.assertFalse(self.by_title["3 Solution"]["first_on_page"])

    def test_spaces_left_inside_parentheses_by_the_emphasis_marks_are_closed(self):
        # Real report (2026-12-07): "( _Power Conversion System_ )" must read as the PDF prints it, "(Power ...)".
        found = ugs_sections.build_headings(["## 3.1.5 Dimensionnement du PCS ( _Power Conversion System_ )"])
        self.assertEqual(found[0]["title"], "3.1.5 Dimensionnement du PCS (Power Conversion System)")

    def test_a_report_without_headings_gives_an_empty_map(self):
        self.assertEqual(ugs_sections.build_headings(["texte", "autre texte"]), [])


class DepthAndSpanTests(unittest.TestCase):

    def setUp(self):
        self.headings = ugs_sections.build_headings(PAGES)
        self.by_title = {h["title"]: h for h in self.headings}

    def test_depth_comes_from_the_numbering_and_the_top_level_words(self):
        depth = {h["title"]: h["depth"] for h in self.headings}
        self.assertEqual((depth["1 Résumé exécutif"], depth["3 Solution"], depth["3.1 Concept A"]), (1, 1, 2))
        self.assertEqual(depth["Table des matières"], 1)  # an unnumbered contents heading opens a part by itself
        self.assertEqual(depth["Annexe A : Tableau des charges"], 1)

    def test_any_other_unnumbered_heading_is_one_level_below_the_last_numbered_one(self):
        found = ugs_sections.build_headings(["## 3 Solution\n\n## 3.1 Concept\n\n## Puissance active\n\n## 4 Suite"])
        self.assertEqual([h["depth"] for h in found], [1, 2, 3, 1])

    def test_an_unnumbered_conclusion_inside_a_numbered_chapter_is_a_subsection(self):
        # Real report R02 (2026-12-07): "Conclusion" under 2.1 and 2.2 cut chapter 2 at the first one, so the item graded
        # on chapter 2 saw 5 pages of 14.
        text = "## 2 Calcul" + chr(10) + chr(10) + "## 2.1 Mesures" + chr(10) + chr(10) + "## Conclusion" + chr(10) + chr(10) + "## 2.2 Suite" + chr(10) + chr(10) + "## 3 Plans"
        found = ugs_sections.build_headings([text])
        self.assertEqual([h["depth"] for h in found], [1, 2, 3, 2, 1])
        self.assertEqual(ugs_sections.section_stop(found, 0), found[4]["id"])

    def test_a_list_number_inside_a_chapter_is_not_a_new_chapter(self):
        # Real report (2026-12-07): "1. Les evenements" inside 3.4.3 cut chapter 3 at page 55 because 1 read as a chapter.
        text = "## 3 Solution\n\n## 3.4 Serveur\n\n## 1. Les evenements\n\n## 2. Les donnees\n\n## 4 Suite"
        found = ugs_sections.build_headings([text])
        self.assertEqual([h["depth"] for h in found], [1, 2, 3, 3, 1])

    def test_a_chapter_number_may_skip_but_never_go_back(self):
        text = "## 1 A\n\n## 3 C\n\n## 10 J\n\n## 2. liste"
        found = ugs_sections.build_headings([text])
        self.assertEqual([h["depth"] for h in found], [1, 1, 1, 2])

    def test_an_unnumbered_report_uses_the_markdown_level(self):
        found = ugs_sections.build_headings(["# Intro\n\n## Detail\n\n# Fin"])
        self.assertEqual([h["depth"] for h in found], [1, 2, 1])

    def test_a_section_ends_at_the_next_heading_of_the_same_or_a_shallower_depth(self):
        ids = {h["title"]: h["id"] for h in self.headings}
        solution = self.headings.index(self.by_title["3 Solution"])
        self.assertEqual(ugs_sections.section_stop(self.headings, solution), ids["4 Conclusion"])
        concept = self.headings.index(self.by_title["3.1 Concept A"])
        self.assertEqual(ugs_sections.section_stop(self.headings, concept), ids["3.2 Concept B"])
        annex = self.headings.index(self.by_title["Annexe A : Tableau des charges"])
        self.assertEqual(ugs_sections.section_stop(self.headings, annex), "END")


class PageRangeTests(unittest.TestCase):

    def setUp(self):
        self.headings = ugs_sections.build_headings(PAGES)
        self.id = {h["title"]: h["id"] for h in self.headings}

    def pages(self, start, stop):
        return ugs_sections.pages_for_range(self.headings, self.id[start], self.id.get(stop, stop), len(PAGES))

    def test_the_stop_page_is_kept_when_the_next_title_is_in_the_middle_of_it(self):
        self.assertEqual(self.pages("2 Introduction", "3 Solution"), [3])

    def test_the_stop_page_is_dropped_when_the_next_title_opens_it(self):
        self.assertEqual(self.pages("3 Solution", "4 Conclusion"), [3, 4, 5, 6])

    def test_end_runs_to_the_last_page(self):
        self.assertEqual(self.pages("4 Conclusion", "END"), [7, 8])

    def test_a_stop_before_its_start_is_refused(self):
        with self.assertRaises(ValueError):
            self.pages("4 Conclusion", "2 Introduction")

    def test_an_unknown_heading_id_is_refused(self):
        with self.assertRaises(ValueError):
            ugs_sections.pages_for_range(self.headings, "S99", "END", len(PAGES))


class LocateTests(unittest.TestCase):
    """Plan 37, per item: one small question each, the model names the opening heading, the code gives the pages."""

    def setUp(self):
        self.headings = ugs_sections.build_headings(PAGES)
        self.id = {h["title"]: h["id"] for h in self.headings}
        self.intro, self.sol, self.concept = self.id["2 Introduction"], self.id["3 Solution"], self.id["3.1 Concept A"]
        self.summary, self.annex = self.id["1 Résumé exécutif"], self.id["Annexe A : Tableau des charges"]

    def good(self):
        return {"I01": [starts(self.summary)], "I02": [starts(self.intro)], "I03": [starts(self.sol, self.annex)]}

    def run_locate(self, replies, retries=1):
        model = ScriptedModel(replies)
        return ugs_sections.locate_sections(RUBRIC, PAGES, model, make_ctx(retries)), model

    def test_each_item_gets_its_own_section_not_another_items(self):
        # Regression (2026-12-07): the first version paired each item with the previous item's answer.
        result, model = self.run_locate(self.good())
        self.assertEqual(model.items, ["I01", "I02", "I03"])
        i1, i2, i3 = (result["items"][k] for k in ("I01", "I02", "I03"))
        self.assertEqual((i1["status"], i1["title"], i1["pages"]), ("ok", "1 Résumé exécutif", [1]))
        self.assertEqual((i2["title"], i2["pages"], i2["page"]), ("2 Introduction", [3], 3))
        self.assertEqual(i3["title"], "3 Solution")

    def test_the_pages_of_a_section_run_to_its_natural_end_and_an_annex_is_added(self):
        result, _ = self.run_locate(self.good())
        i3 = result["items"]["I03"]
        self.assertEqual(i3["pages"], [3, 4, 5, 6, 8])
        self.assertEqual([r["start"] for r in i3["ranges"]], [self.sol, self.annex])
        self.assertEqual([r["stop"] for r in i3["ranges"]], [self.id["4 Conclusion"], "END"])
        self.assertEqual((i3["title_id"], i3["page"]), (self.sol, 3))
        self.assertEqual(len(result["headings"]), 8)

    def test_the_prompt_shows_the_headings_with_their_page_spans_and_one_item_and_no_page_text(self):
        _, model = self.run_locate(self.good())
        first = model.prompts[0]
        self.assertIn("S04 | p3-6 | 3 Solution :: Début de la solution.", first)
        self.assertIn("S05 | p4-5 |   3.1 Concept A :: Texte.", first)  # indented under its chapter
        self.assertIn("I01 | Résumé du projet |", first)
        self.assertNotIn("I02 |", first.split("Item (id")[1])
        self.assertNotIn("{{", first)

    def test_only_the_start_of_the_first_text_line_under_a_heading_is_shown(self):
        limit = ugs_sections.read_settings()["heading_text_chars"]
        first_line = "Premiere ligne " + "x" * (limit + 50)
        pages = ["## 1 A" + chr(10) + chr(10) + "**" + first_line + "**" + chr(10) + "Deuxieme ligne secrete."]
        found = ugs_sections.build_headings(pages)
        self.assertEqual(len(found[0]["snippet"]), limit)
        self.assertTrue(found[0]["snippet"].startswith("Premiere ligne x"))
        self.assertNotIn("secrete", ugs_sections._heading_block(found, 1))

    def test_a_heading_followed_by_a_heading_has_no_snippet(self):
        found = ugs_sections.build_headings(["## 1 A" + chr(10) + chr(10) + "## 1.1 B" + chr(10) + chr(10) + "Corps."])
        self.assertEqual([h["snippet"] for h in found], ["", "Corps."])

    def test_the_sub_titles_of_the_item_text_are_listed_as_expected_parts(self):
        item = {"id": "I09", "title": "T", "text": "Intro." + chr(10) + "### 3.1 Description" + chr(10) + "x" + chr(10) + "### 3.2 Tableau"}
        block = ugs_sections._item_block(item, 400)
        self.assertIn("expected parts: 3.1 Description; 3.2 Tableau", block)
        self.assertNotIn("expected parts", ugs_sections._item_block({"id": "I1", "title": "T", "text": "Plain."}, 400))

    def test_the_item_text_is_cut_to_the_configured_length(self):
        _, model = self.run_locate(self.good())
        limit = ugs_sections.read_settings()["item_text_chars"]
        text = RUBRIC["items"][0]["text"]
        self.assertIn(text[:limit], model.prompts[0])
        self.assertNotIn(text[:limit + 40], model.prompts[0])

    def test_the_schema_fixes_the_heading_ids(self):
        _, model = self.run_locate(self.good())
        enum = model.schemas[0]["properties"]["starts"]["items"]["enum"]
        self.assertEqual(enum, ["S%02d" % n for n in range(1, 9)])

    def test_an_unknown_heading_is_asked_again_with_the_fault_named(self):
        replies = self.good()
        replies["I01"] = [starts("S99"), starts(self.summary)]
        result, model = self.run_locate(replies)
        self.assertEqual(model.items.count("I01"), 2)
        self.assertIn("S99", model.prompts[1])
        self.assertEqual(result["items"]["I01"]["status"], "ok")

    def test_an_item_that_never_gets_a_valid_answer_is_section_invalid_and_the_others_are_kept(self):
        replies = self.good()
        replies["I01"] = [{"starts": "S01"}, {"starts": "S01"}]
        result, _ = self.run_locate(replies)
        self.assertEqual(result["items"]["I01"]["status"], "section_invalid")
        self.assertEqual(result["items"]["I02"]["status"], "ok")

    def test_an_item_with_no_section_is_not_found_after_one_call(self):
        replies = self.good()
        replies["I02"] = [starts()]
        result, model = self.run_locate(replies)
        self.assertEqual(model.items.count("I02"), 1)
        self.assertEqual(result["items"]["I02"]["status"], "section_not_found")
        self.assertEqual(result["items"]["I01"]["status"], "ok")

    def test_a_heading_already_held_by_an_earlier_item_is_asked_again_naming_that_item(self):
        replies = self.good()
        replies["I03"] = [starts(self.intro), starts(self.sol)]
        result, model = self.run_locate(replies)
        retry = [p for p, item in zip(model.prompts, model.items) if item == "I03"][1]
        self.assertIn("already opens the section of item I02", retry)
        self.assertEqual(result["items"]["I03"]["status"], "ok")
        self.assertEqual(result["items"]["I02"]["title"], "2 Introduction")

    def test_a_clash_that_is_never_fixed_blocks_the_later_item_only(self):
        replies = self.good()
        replies["I03"] = [starts(self.intro), starts(self.intro)]
        result, _ = self.run_locate(replies)
        self.assertEqual(result["items"]["I03"]["status"], "section_conflict")
        self.assertIn("I02", result["items"]["I03"]["reason"])
        self.assertEqual(result["items"]["I02"]["status"], "ok")

    def test_nested_sections_are_allowed(self):
        replies = self.good()
        replies["I03"] = [starts(self.concept)]  # a subsection inside the chapter another item could hold
        replies["I02"] = [starts(self.sol)]
        result, _ = self.run_locate(replies)
        self.assertEqual({v["status"] for v in result["items"].values()}, {"ok"})
        self.assertEqual(result["items"]["I03"]["pages"], [4, 5])

    def test_several_starts_are_ordered_by_the_document_and_the_first_gives_the_title(self):
        replies = self.good()
        replies["I03"] = [starts(self.annex, self.sol)]
        result, _ = self.run_locate(replies)
        self.assertEqual(result["items"]["I03"]["title_id"], self.sol)

    def test_a_heading_whose_title_equals_the_item_title_is_assigned_without_asking_the_model(self):
        # Plan 37 (2026-12-07): the rubric titles often equal the student headings; the model gave nothing for "Conclusion"
        # on a report that has "9 Conclusion". A unique shallowest equal title is taken by the code.
        replies = {"I03": [starts(self.sol)]}
        rubric = {"items": [{"id": "I01", "title": "Résumé exécutif", "text": "x"},
                            {"id": "I02", "title": "Introduction", "text": "x"},
                            {"id": "I03", "title": "Solutions", "text": "x"}]}
        model = ScriptedModel(replies)
        result = ugs_sections.locate_sections(rubric, PAGES, model, make_ctx())
        self.assertEqual(model.items, ["I03"])
        self.assertEqual((result["items"]["I01"]["title"], result["items"]["I01"]["how"]), ("1 Résumé exécutif", "title"))
        self.assertEqual(result["items"]["I02"]["title"], "2 Introduction")
        self.assertEqual(result["items"]["I03"]["how"], "model")

    def test_the_match_ignores_numbers_accents_case_and_punctuation(self):
        found = ugs_sections.build_headings(["## 9. CONCLUSION :" + chr(10) + chr(10) + "Texte."])
        rubric = {"items": [{"id": "I01", "title": "Conclusion", "text": "x"}]}
        result = ugs_sections.locate_sections(rubric, ["## 9. CONCLUSION :" + chr(10) + chr(10) + "Texte."], ScriptedModel({}), make_ctx())
        self.assertEqual(result["items"]["I01"]["how"], "title")
        self.assertTrue(found)

    def test_the_shallowest_equal_title_wins_over_a_subsection_of_the_same_name(self):
        text = "## 2 Calcul" + chr(10) + chr(10) + "## 2.1 Mesures" + chr(10) + chr(10) + "## Conclusion" + chr(10) + chr(10) + "## 9 Conclusion"
        rubric = {"items": [{"id": "I01", "title": "Conclusion", "text": "x"}]}
        result = ugs_sections.locate_sections(rubric, [text], ScriptedModel({}), make_ctx())
        self.assertEqual(result["items"]["I01"]["title"], "9 Conclusion")

    def test_two_equal_shallow_titles_are_left_to_the_model(self):
        text = "## 1 Introduction" + chr(10) + chr(10) + "## 2 Introduction"
        rubric = {"items": [{"id": "I01", "title": "Introduction", "text": "x"}]}
        model = ScriptedModel({"I01": [starts("S02")]})
        result = ugs_sections.locate_sections(rubric, [text], model, make_ctx())
        self.assertEqual(model.items, ["I01"])
        self.assertEqual(result["items"]["I01"]["how"], "model")

    def test_a_title_match_keeps_its_heading_when_another_item_asks_for_it(self):
        rubric = {"items": [{"id": "I01", "title": "Solutions", "text": "x"}, {"id": "I02", "title": "Introduction", "text": "x"}]}
        model = ScriptedModel({"I01": [starts(self.intro), starts(self.sol)]})
        result = ugs_sections.locate_sections(rubric, PAGES, model, make_ctx())
        self.assertEqual(result["items"]["I02"]["title"], "2 Introduction")
        self.assertEqual(result["items"]["I01"]["title"], "3 Solution")
        self.assertIn("already opens the section of item I02", model.prompts[1])

    def test_a_retryable_refusal_is_asked_again_and_an_unretryable_one_propagates(self):
        replies = self.good()
        replies["I01"] = [NotRun("invalid", "bad json"), starts(self.summary)]
        result, model = self.run_locate(replies)
        self.assertEqual(model.items.count("I01"), 2)
        self.assertEqual(result["items"]["I01"]["status"], "ok")
        replies = self.good()
        replies["I01"] = [NotRun("unreachable", "gone")]
        with self.assertRaises(NotRun):
            self.run_locate(replies)

    def test_a_report_with_no_heading_gives_every_item_section_not_found_without_a_model_call(self):
        calls = []
        result = ugs_sections.locate_sections(RUBRIC, ["texte", "autre"], lambda p, s: calls.append(p), make_ctx())
        self.assertEqual(calls, [])
        self.assertEqual({v["status"] for v in result["items"].values()}, {"section_not_found"})

    def test_the_result_is_json(self):
        result, _ = self.run_locate(self.good())
        self.assertEqual(json.loads(json.dumps(result)), result)


class SettingsTests(unittest.TestCase):

    def test_the_shipped_settings_load_and_a_missing_key_is_named(self):
        settings = ugs_sections.read_settings()
        self.assertGreater(settings["item_text_chars"], 0)
        self.assertGreater(settings["heading_text_chars"], 0)
        self.assertTrue(settings["not_section_patterns"])
        import tempfile
        raw = json.loads((SKILL / "assets" / "ugs_config.json").read_text(encoding="utf-8"))
        del raw[ugs_sections.TEXT_CHARS_KEY]
        folder = Path(tempfile.mkdtemp())
        (folder / "config.json").write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            ugs_sections.read_settings(folder / "config.json")
        self.assertIn(ugs_sections.TEXT_CHARS_KEY, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
