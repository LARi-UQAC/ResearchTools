# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-07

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
REAL_SIMILAR_PROMPT = (SKILL / "prompts" / "sections_similar.md").read_text(encoding="utf-8")
REAL_SIMILAR_SCHEMA = json.loads((SKILL / "prompts" / "schemas.json").read_text(encoding="utf-8"))["sections_similar"]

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
    return StepContext(prompts={"sections": REAL_PROMPT, "sections_similar": REAL_SIMILAR_PROMPT},
                       schemas={"sections": REAL_SCHEMA, "sections_similar": REAL_SIMILAR_SCHEMA}, levels={},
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

    def test_a_year_at_the_start_of_a_title_is_not_a_chapter_number(self):
        # Review round 1 (2026-12-07): "2024 Rapport de laboratoire" was read as chapter 2024, so every later chapter
        # became a list item and every boundary after it moved.
        text = "## 1 A\n\nx\n\n## 2 B\n\nx\n\n## 2024 Rapport de laboratoire\n\nx\n\n## 3 C\n\nx\n\n## 4 D\n\nx"
        found = ugs_sections.build_headings([text])
        self.assertEqual([h["depth"] for h in found], [1, 1, 2, 1, 1])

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
        replies["I01"] = [{"starts": "S01"}] * 4  # two attempts of the first question, two of the second
        result, _ = self.run_locate(replies)
        self.assertEqual(result["items"]["I01"]["status"], "section_invalid")
        self.assertEqual(result["items"]["I02"]["status"], "ok")

    def test_an_item_with_no_section_is_asked_once_more_and_stays_not_found_on_a_weak_answer(self):
        replies = self.good()
        replies["I02"] = [starts(), {"starts": [], "match": "weak"}]
        result, model = self.run_locate(replies)
        self.assertEqual(model.items.count("I02"), 2)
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
        replies["I03"] = [starts(self.intro), starts(self.intro), {"starts": [], "match": "weak"}]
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


def similar(match, *ids):
    return {"starts": list(ids), "match": match}


class SimilarTests(unittest.TestCase):
    """Plan 41 (owner, 2026-12-07): an item with no section, or in conflict, is asked once more over the free headings,
    and the closest one is taken by meaning rather than left blocked."""

    def setUp(self):
        self.headings = ugs_sections.build_headings(PAGES)
        self.id = {h["title"]: h["id"] for h in self.headings}
        self.intro, self.sol = self.id["2 Introduction"], self.id["3 Solution"]
        self.summary, self.annex = self.id["1 Résumé exécutif"], self.id["Annexe A : Tableau des charges"]

    def run_locate(self, replies, retries=1):
        model = ScriptedModel(replies)
        return ugs_sections.locate_sections(RUBRIC, PAGES, model, make_ctx(retries)), model

    def test_an_item_left_without_a_section_gets_the_closest_free_heading(self):
        replies = {"I01": [starts(self.summary)], "I02": [starts(), similar("close", self.intro)],
                   "I03": [starts(self.sol)]}
        result, model = self.run_locate(replies)
        entry = result["items"]["I02"]
        self.assertEqual((entry["status"], entry["how"], entry["title"], entry["pages"]), ("ok", "similar", "2 Introduction", [3]))
        self.assertEqual(model.items, ["I01", "I02", "I03", "I02"])  # every first question, then the second one

    def test_the_second_question_lists_only_the_free_headings_and_fixes_their_ids(self):
        replies = {"I01": [starts(self.summary)], "I02": [starts(), similar("close", self.intro)],
                   "I03": [starts(self.sol)]}
        _, model = self.run_locate(replies)
        second = model.prompts[3]
        self.assertIn("2 Introduction", second)
        self.assertNotIn("| 1 Résumé exécutif", second)  # held by I01
        self.assertNotIn("| 3 Solution", second)  # held by I03
        self.assertIn("Mise en contexte", second)
        enum = model.schemas[3]["properties"]["starts"]["items"]["enum"]
        self.assertNotIn(self.summary, enum)
        self.assertIn(self.intro, enum)
        self.assertIn("match", model.schemas[3]["properties"])

    def test_an_item_that_is_resolved_by_the_first_question_never_gets_a_second_one(self):
        replies = {"I01": [starts(self.summary)], "I02": [starts(self.intro)], "I03": [starts(self.sol)]}
        _, model = self.run_locate(replies)
        self.assertEqual(model.items, ["I01", "I02", "I03"])

    def test_a_conflict_is_resolved_by_the_closest_free_heading(self):
        replies = {"I01": [starts(self.summary)], "I02": [starts(self.intro)],
                   "I03": [starts(self.intro), starts(self.intro), similar("close", self.sol)]}
        result, _ = self.run_locate(replies)
        entry = result["items"]["I03"]
        self.assertEqual((entry["status"], entry["how"], entry["title"]), ("ok", "similar", "3 Solution"))
        self.assertNotIn("reason", entry)

    def test_a_weak_answer_assigns_nothing_and_keeps_the_guess_as_a_suggestion(self):
        replies = {"I01": [starts(self.summary)], "I02": [starts(), similar("weak", self.annex)],
                   "I03": [starts(self.sol)]}
        result, _ = self.run_locate(replies)
        entry = result["items"]["I02"]
        self.assertEqual(entry["status"], "section_not_found")
        self.assertNotIn("pages", entry)
        self.assertEqual((entry["suggestion"]["title_id"], entry["suggestion"]["title"], entry["suggestion"]["page"]),
                         (self.annex, "Annexe A : Tableau des charges", 8))

    def test_a_close_answer_with_no_heading_is_treated_as_weak(self):
        replies = {"I01": [starts(self.summary)], "I02": [starts(), similar("close")], "I03": [starts(self.sol)]}
        result, _ = self.run_locate(replies)
        self.assertEqual(result["items"]["I02"]["status"], "section_not_found")
        self.assertNotIn("suggestion", result["items"]["I02"])

    def test_two_unresolved_items_do_not_get_the_same_free_heading(self):
        rubric = {"items": [{"id": "I01", "title": "Mise en contexte", "text": "x"},
                            {"id": "I02", "title": "Cadre", "text": "x"}]}
        model = ScriptedModel({"I01": [starts(), similar("close", self.intro)],
                               "I02": [starts(), similar("close", self.intro), similar("close", self.sol)]})
        result = ugs_sections.locate_sections(rubric, PAGES, model, make_ctx())
        self.assertEqual(result["items"]["I01"]["title"], "2 Introduction")
        self.assertIn(self.intro + " is not in the list of free headings", model.prompts[-1])  # taken, so refused
        self.assertEqual(result["items"]["I02"]["title"], "3 Solution")

    def test_an_invalid_second_answer_is_asked_again_then_leaves_the_status(self):
        replies = {"I01": [starts(self.summary)], "I02": [starts(), {"starts": [self.intro]}, {"match": "close"}],
                   "I03": [starts(self.sol)]}
        result, model = self.run_locate(replies)
        self.assertEqual(model.items.count("I02"), 3)
        self.assertEqual(result["items"]["I02"]["status"], "section_not_found")

    def test_no_free_heading_means_no_second_question(self):
        text = "## 1 Seul chapitre\n\nTexte."
        rubric = {"items": [{"id": "I01", "title": "Seul chapitre", "text": "x"},
                            {"id": "I02", "title": "Autre", "text": "x"}]}
        model = ScriptedModel({"I02": [starts()]})
        result = ugs_sections.locate_sections(rubric, [text], model, make_ctx())
        self.assertEqual(model.items, ["I02"])
        self.assertEqual(result["items"]["I02"]["status"], "section_not_found")

    def test_an_unretryable_refusal_of_the_second_question_propagates(self):
        replies = {"I01": [starts(self.summary)], "I02": [starts(), NotRun("unreachable", "gone")],
                   "I03": [starts(self.sol)]}
        with self.assertRaises(NotRun):
            self.run_locate(replies)

    def test_the_result_with_a_suggestion_is_json(self):
        replies = {"I01": [starts(self.summary)], "I02": [starts(), similar("weak", self.annex)],
                   "I03": [starts(self.sol)]}
        result, _ = self.run_locate(replies)
        self.assertEqual(json.loads(json.dumps(result)), result)


class BoundaryTests(unittest.TestCase):
    """Owner 2026-12-17: a section often starts or ends in the middle of a page; the text sent to the models stops at the heading
    line, and the map says on which line each heading sits."""

    def setUp(self):
        self.headings = ugs_sections.build_headings(PAGES)
        self.id = {h["title"]: h["id"] for h in self.headings}
        self.intro, self.sol = self.id["2 Introduction"], self.id["3 Solution"]
        replies = {"I01": [starts(self.id["1 Résumé exécutif"])], "I02": [starts(self.intro)], "I03": [starts(self.sol)]}
        self.result = ugs_sections.locate_sections(RUBRIC, PAGES, ScriptedModel(replies), make_ctx())

    def test_a_section_ending_in_the_middle_of_a_page_stops_at_the_next_heading_line(self):
        trimmed = ugs_sections.pages_for_item(PAGES, self.result, "I02")
        self.assertEqual(len(trimmed), len(PAGES))
        self.assertIn("Texte.", trimmed[2])
        self.assertNotIn("Début de la solution", trimmed[2])
        self.assertNotIn("## 3 Solution", trimmed[2])

    def test_a_section_starting_in_the_middle_of_a_page_starts_at_its_heading_line_and_says_the_text_above_is_left_out(self):
        trimmed = ugs_sections.pages_for_item(PAGES, self.result, "I03")
        self.assertTrue(trimmed[2].lstrip().startswith(ugs_sections.CUT_MARK))
        self.assertIn("## 3 Solution", trimmed[2])
        self.assertNotIn("L'introduction", trimmed[2])
        self.assertNotIn("## 2 Introduction", trimmed[2])
        self.assertEqual(trimmed[3], PAGES[3])  # a whole page of the section is untouched

    def test_the_pages_outside_the_section_and_a_heading_on_the_first_line_of_its_page_are_not_cut(self):
        trimmed = ugs_sections.pages_for_item(PAGES, self.result, "I01")
        self.assertEqual(trimmed[0], PAGES[0])  # the section is page 1 only; page 2 starts a new section at its first line
        self.assertEqual(ugs_sections.pages_for_item(PAGES, self.result, "I99"), PAGES)  # an unknown item: nothing is cut

    def test_a_section_that_starts_and_ends_on_one_page_keeps_only_its_lines(self):
        pages = ["Avant.\n\n## 1 A\n\nTexte A.\n\n## 2 B\n\nTexte B."]
        headings = ugs_sections.build_headings(pages)
        result = {"headings": headings, "items": {"I01": ugs_sections._ok_entry(headings, {h["id"]: i for i, h in enumerate(headings)},
                                                                              [headings[0]["id"]], 1, "title")}}
        text = ugs_sections.pages_for_item(pages, result, "I01")[0]
        self.assertIn("Texte A.", text)
        self.assertNotIn("Avant", text)
        self.assertNotIn("Texte B", text)

    def test_pages_given_by_the_owner_are_never_cut_and_an_old_result_without_ranges_cuts_nothing(self):
        result = ugs_sections.apply_assignments(self.result, {"I02": "p3"}, len(PAGES))
        self.assertEqual(ugs_sections.pages_for_item(PAGES, result, "I02")[2], PAGES[2])

    def test_the_heading_list_of_the_map_gives_the_line_after_the_page(self):
        lines = ugs_sections.render_headings(self.result).split("\n")
        solution = [line for line in lines if "3 Solution" in line][0]
        self.assertRegex(solution, rf"^{self.sol}\s+p3 l5\s+3 Solution")  # the line is 1-based, as an editor counts
        self.assertRegex([line for line in lines if "4 Conclusion" in line][0], r"p7 l1\s")


class UncoveredPagesTests(unittest.TestCase):
    """Owner 2026-12-17: pages no item holds are read, not only their heading: the model sees the text of the pages and says which
    item they belong to, so a page with no clear heading is recognised by its words. Fictitious text (R34)."""

    CONTENT = [1, 3, 4, 5, 6, 7, 8]  # pages 7 (conclusion) and 8 (annex) are held by no item

    def setUp(self):
        headings = ugs_sections.build_headings(PAGES)
        self.by_title = {h["title"]: h for h in headings}
        model = ScriptedModel({"I01": [starts(self.by_title["1 Résumé exécutif"]["id"])],
                               "I02": [starts(self.by_title["2 Introduction"]["id"])],
                               "I03": [starts(self.by_title["3 Solution"]["id"])]})
        located = ugs_sections.locate_sections(RUBRIC, PAGES, model, make_ctx())
        weak = lambda prompt, schema: {"item": "none", "match": "weak"}  # noqa: E731  the heading question settles nothing
        self.result = ugs_sections.locate_uncovered(located, self.CONTENT, RUBRIC, weak, make_uncovered_ctx(), len(PAGES))

    def calls(self, *replies):
        queue, seen = list(replies), []

        def call(prompt, schema):
            seen.append(prompt)
            return queue.pop(0)
        call.seen = seen
        return call

    def run_pass(self, *replies, result=None):
        call = self.calls(*replies)
        out = ugs_sections.locate_uncovered_pages(result or self.result, self.CONTENT, PAGES, RUBRIC, call, make_uncovered_ctx(), len(PAGES))
        return out, call

    def test_the_prompt_shows_the_text_of_the_pages_and_the_items_not_only_a_heading(self):
        _, call = self.run_pass({"item": "none", "match": "weak"}, {"item": "none", "match": "weak"})
        self.assertEqual(len(call.seen), 2)  # page 7 and page 8 open two headings: two units
        self.assertIn("Texte final.", call.seen[0])
        self.assertIn("Contenu de l'annexe.", call.seen[1])
        self.assertIn("I03 | Solutions", call.seen[0])

    def test_a_close_answer_adds_the_pages_to_the_item_and_they_are_no_longer_uncovered(self):
        out, _ = self.run_pass({"item": "I03", "match": "close"}, {"item": "I03", "match": "close"})
        entry = out["items"]["I03"]
        self.assertTrue({7, 8} <= set(entry["pages"]))
        self.assertEqual(entry["added_pages"], [7, 8])
        self.assertEqual(entry["title_id"], self.result["items"]["I03"]["title_id"])  # the note stays on its own title
        self.assertEqual(ugs_sections.uncovered_pages(out), [])
        self.assertFalse(ugs_sections.needs_review(out))

    def test_a_close_none_settles_the_pages_as_belonging_to_no_item_without_the_owner(self):
        out, _ = self.run_pass({"item": "none", "match": "close"}, {"item": "none", "match": "close"})
        self.assertEqual(out["uncovered"]["none"], [7, 8])
        self.assertEqual(ugs_sections.uncovered_pages(out), [])
        self.assertIn("Settled by the model", ugs_sections.render_map(out, RUBRIC))

    def test_a_weak_answer_is_only_a_suggestion_and_the_pages_stay_for_the_owner(self):
        out, _ = self.run_pass({"item": "I03", "match": "weak"}, {"item": "none", "match": "weak"})
        self.assertEqual(ugs_sections.uncovered_pages(out), [7, 8])
        self.assertIn({"pages": [7], "item": "I03"}, out["uncovered"]["page_suggestions"])
        self.assertTrue(ugs_sections.needs_review(out))

    def test_an_item_with_no_section_takes_the_pages_as_its_section(self):
        result = json.loads(json.dumps(self.result))
        result["items"]["I02"] = {"status": "section_not_found", "reason": "no heading holds this item"}
        out, _ = self.run_pass({"item": "I02", "match": "close"}, {"item": "none", "match": "close"}, result=result)
        entry = out["items"]["I02"]
        self.assertEqual((entry["status"], entry["pages"], entry["title_id"], entry["how"]), ("ok", [7], None, "content"))

    def test_an_item_the_owner_chose_is_never_changed_by_the_model(self):
        result = ugs_sections.apply_assignments(self.result, {"I03": "p3-6"}, len(PAGES), self.CONTENT)
        out, _ = self.run_pass({"item": "I03", "match": "close"}, {"item": "none", "match": "weak"}, result=result)
        self.assertEqual(out["items"]["I03"]["pages"], [3, 4, 5, 6])
        self.assertIn({"pages": [7], "item": "I03"}, out["uncovered"]["page_suggestions"])

    def test_it_runs_once_and_a_second_call_asks_nothing(self):
        out, _ = self.run_pass({"item": "none", "match": "weak"}, {"item": "none", "match": "weak"})
        self.assertTrue(out["uncovered"]["content_pass"])
        again, call = self.run_pass(result=out)
        self.assertEqual(call.seen, [])

    def test_an_invalid_answer_leaves_the_pages_for_the_owner_and_does_not_stop_the_report(self):
        out, _ = self.run_pass({"item": "I99", "match": "close"}, {"item": "I99", "match": "close"},
                               {"item": "I99", "match": "close"}, {"item": "I99", "match": "close"})
        self.assertEqual(ugs_sections.uncovered_pages(out), [7, 8])

    def test_the_text_shown_is_bounded_by_the_configured_characters(self):
        long_pages = PAGES[:6] + ["## 4 Conclusion\n\n" + "mot " * 5000, PAGES[7]]
        _, call = self.run_pass_with(long_pages)
        self.assertLess(len(call.seen[0]), 20000)

    def run_pass_with(self, pages):
        call = self.calls({"item": "none", "match": "weak"}, {"item": "none", "match": "weak"})
        out = ugs_sections.locate_uncovered_pages(self.result, self.CONTENT, pages, RUBRIC, call, make_uncovered_ctx(), len(pages))
        return out, call

    def test_a_confirmation_the_owner_gave_survives_the_pass(self):
        confirmed = dict(self.result, confirmed=True)
        out, _ = self.run_pass({"item": "I03", "match": "close"}, {"item": "none", "match": "weak"}, result=confirmed)
        self.assertTrue(out.get("confirmed"))


class AssignmentTests(unittest.TestCase):
    """Plan 41: the owner assigns a heading to an item, or none, and the section is computed again by the code."""

    def setUp(self):
        self.headings = ugs_sections.build_headings(PAGES)
        self.id = {h["title"]: h["id"] for h in self.headings}
        self.intro, self.sol = self.id["2 Introduction"], self.id["3 Solution"]
        self.summary, self.annex = self.id["1 Résumé exécutif"], self.id["Annexe A : Tableau des charges"]
        replies = {"I01": [starts(self.summary)], "I02": [starts(), similar("weak", self.annex)],
                   "I03": [starts(self.sol)]}
        self.result = ugs_sections.locate_sections(RUBRIC, PAGES, ScriptedModel(replies), make_ctx())

    def test_an_item_is_assigned_pages_directly_and_those_pages_are_its_section(self):
        # owner 2026-12-17: the assignment is on pages, not only on headings (a report with no usable heading for an item)
        new = ugs_sections.apply_assignments(self.result, {"I02": "p3-5"}, len(PAGES))
        entry = new["items"]["I02"]
        self.assertEqual((entry["status"], entry["pages"], entry["how"], entry["page"]), ("ok", [3, 4, 5], "user", 3))
        self.assertEqual((entry["ranges"], entry["title_id"], entry["title"]), ([], None, ""))
        self.assertEqual(ugs_sections.apply_assignments(self.result, {"I02": "7"}, len(PAGES))["items"]["I02"]["pages"], [7])
        self.assertEqual(ugs_sections.apply_assignments(self.result, {"I02": "P3-4,6"}, len(PAGES))["items"]["I02"]["pages"], [3, 4, 6])

    def by_text(self, first, second, content=(1, 2, 3, 4, 5), count=None):
        ctx = make_ctx()
        ctx.count = count or ctx.count
        ctx.prompts["sections_item_pages"] = (SKILL / "prompts" / "sections_item_pages.md").read_text(encoding="utf-8")
        ctx.schemas["sections_item_pages"] = json.loads((SKILL / "prompts" / "schemas.json").read_text(encoding="utf-8"))["sections_item_pages"]
        self.models = [ScriptedModel({"I02": list(first)}), ScriptedModel({"I02": list(second)})]
        return ugs_sections.locate_by_text(self.result, RUBRIC, PAGES, list(content), self.models, ctx)

    def test_an_item_without_a_heading_gets_its_pages_from_the_text_even_when_another_item_holds_them(self):
        held = self.result["items"]["I03"]["pages"]
        new = self.by_text([{"pages": held, "match": "close"}], [], content=range(1, len(PAGES) + 1))
        entry = new["items"]["I02"]
        self.assertEqual((entry["status"], entry["pages"], entry["how"], entry["page"]), ("ok", held, "text", held[0]))
        self.assertEqual(new["items"]["I03"], self.result["items"]["I03"])
        self.assertEqual(self.models[1].prompts, [])  # the second model is asked only when the first is not sure
        self.assertEqual(self.result["items"]["I02"]["status"], "section_not_found")

    def test_a_report_larger_than_the_window_is_shortened_also_when_the_counter_refuses_it(self):
        """The counter of the bridge raises over_budget for a text over the window (Ollama); any other refusal still stops."""
        sizes = []

        def count(text):
            sizes.append(len(text))
            if len(sizes) < 3:
                raise NotRun("over_budget", "larger than the window")
            return 1
        new = self.by_text([{"pages": [2], "match": "close"}], [], count=count)
        self.assertEqual(new["items"]["I02"]["pages"], [2])
        self.assertGreater(sizes[0], sizes[2])

        def unreachable(text):
            raise NotRun("unreachable", "no daemon")
        with self.assertRaises(NotRun):
            self.by_text([{"pages": [2], "match": "close"}], [], count=unreachable)

    def test_the_second_model_is_asked_when_the_first_is_not_sure(self):
        new = self.by_text([{"pages": [2], "match": "weak"}], [{"pages": [4, 3], "match": "close"}])
        self.assertEqual(new["items"]["I02"]["pages"], [3, 4])

    def test_no_sure_answer_leaves_the_item_without_a_section(self):
        new = self.by_text([{"pages": [], "match": "weak"}], [{"pages": [], "match": "close"}, {"pages": [], "match": "weak"}])
        self.assertEqual(new["items"]["I02"]["status"], "section_not_found")

    def test_a_page_that_is_not_a_content_page_is_refused_and_asked_again(self):
        new = self.by_text([{"pages": [99], "match": "close"}, {"pages": [2], "match": "close"}], [])
        self.assertEqual(new["items"]["I02"]["pages"], [2])
        self.assertIn("99", self.models[0].prompts[1])

    def test_no_section_as_chosen_by_the_owner_is_never_changed(self):
        self.result = ugs_sections.apply_assignments(self.result, {"I02": "none"}, len(PAGES))
        self.assertEqual(self.by_text([], [])["items"]["I02"], self.result["items"]["I02"])
        self.assertEqual(ugs_sections.settle_alone(self.result, [1], len(PAGES))["items"]["I02"], self.result["items"]["I02"])

    def test_with_no_owner_an_item_without_a_section_is_read_on_every_content_page(self):
        new = ugs_sections.settle_alone(self.result, [2, 3, 5], len(PAGES))
        entry = new["items"]["I02"]
        self.assertEqual((entry["status"], entry["pages"], entry["how"]), ("ok", [2, 3, 5], "whole_report"))
        self.assertEqual(new["items"]["I01"], self.result["items"]["I01"])
        self.assertFalse(ugs_sections.needs_review(new))
        self.assertEqual(new["settled_by"], "program")
        self.assertNotIn("settled_by", self.result)

    def test_with_no_owner_and_no_content_page_the_report_still_waits(self):
        with self.assertRaises(ValueError):
            ugs_sections.settle_alone(self.result, [], len(PAGES))

    def test_pages_and_a_heading_can_be_given_together_and_the_note_sits_on_the_heading(self):
        new = ugs_sections.apply_assignments(self.result, {"I02": f"{self.intro},p7-8"}, len(PAGES))
        entry = new["items"]["I02"]
        self.assertEqual(entry["title_id"], self.intro)
        self.assertTrue({3, 7, 8} <= set(entry["pages"]))

    def test_pages_outside_the_report_or_backwards_or_with_none_are_refused_naming_the_pages(self):
        for bad in ("p0", "p9", "p5-3", "p1-99", f"none,p3"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ugs_sections.apply_assignments(self.result, {"I02": bad}, len(PAGES))

    def test_pages_given_to_an_item_leave_the_uncovered_list_and_the_map_shows_them(self):
        content = list(range(1, len(PAGES) + 1))
        new = ugs_sections.apply_assignments(self.result, {"I02": "p1-2"}, len(PAGES), content)
        self.assertFalse({1, 2} & set(new["uncovered"]["pages"]))
        self.assertIn("p1-2", ugs_sections.render_map(new, RUBRIC))

    def test_an_item_is_assigned_a_heading_and_its_pages_are_recomputed(self):
        new = ugs_sections.apply_assignments(self.result, {"I02": self.intro}, len(PAGES))
        entry = new["items"]["I02"]
        self.assertEqual((entry["status"], entry["how"], entry["title"], entry["pages"], entry["page"]),
                         ("ok", "user", "2 Introduction", [3], 3))
        self.assertEqual(entry["ranges"], [{"start": self.intro, "stop": self.sol}])
        self.assertNotIn("suggestion", entry)
        self.assertNotIn("reason", entry)

    def test_the_input_is_not_changed(self):
        before = json.dumps(self.result, sort_keys=True)
        ugs_sections.apply_assignments(self.result, {"I02": self.intro}, len(PAGES))
        self.assertEqual(json.dumps(self.result, sort_keys=True), before)

    def test_none_keeps_the_item_without_a_section_and_says_the_owner_chose_it(self):
        new = ugs_sections.apply_assignments(self.result, {"I02": "none"}, len(PAGES))
        entry = new["items"]["I02"]
        self.assertEqual((entry["status"], entry["how"]), ("section_not_found", "user"))
        self.assertIn("owner", entry["reason"])
        self.assertNotIn("suggestion", entry)

    def test_a_resolved_item_can_be_moved_by_the_owner(self):
        new = ugs_sections.apply_assignments(self.result, {"I01": self.intro}, len(PAGES))
        self.assertEqual(new["items"]["I01"]["title"], "2 Introduction")
        self.assertEqual(new["items"]["I01"]["how"], "user")

    def test_a_heading_held_by_another_item_is_refused_naming_that_item(self):
        with self.assertRaises(ValueError) as caught:
            ugs_sections.apply_assignments(self.result, {"I02": self.sol}, len(PAGES))
        self.assertIn("I03", str(caught.exception))

    def test_two_items_assigned_the_same_heading_together_are_refused(self):
        with self.assertRaises(ValueError):
            ugs_sections.apply_assignments(self.result, {"I02": self.intro, "I01": self.intro}, len(PAGES))

    def test_two_items_may_swap_headings_in_one_call(self):
        new = ugs_sections.apply_assignments(self.result, {"I01": self.sol, "I03": self.summary}, len(PAGES))
        self.assertEqual((new["items"]["I01"]["title"], new["items"]["I03"]["title"]), ("3 Solution", "1 Résumé exécutif"))

    def test_an_unknown_item_or_heading_is_refused(self):
        with self.assertRaises(ValueError) as unknown_item:
            ugs_sections.apply_assignments(self.result, {"I99": self.intro}, len(PAGES))
        self.assertIn("I99", str(unknown_item.exception))
        with self.assertRaises(ValueError) as unknown_heading:
            ugs_sections.apply_assignments(self.result, {"I02": "S99"}, len(PAGES))
        self.assertIn("S99", str(unknown_heading.exception))

    def test_the_unresolved_ids_and_the_review_need(self):
        self.assertEqual(ugs_sections.unresolved(self.result), ["I02"])
        self.assertTrue(ugs_sections.needs_review(self.result))
        self.assertFalse(ugs_sections.needs_review(dict(self.result, confirmed=True)))
        fixed = ugs_sections.apply_assignments(self.result, {"I02": self.intro}, len(PAGES))
        self.assertEqual(ugs_sections.unresolved(fixed), [])
        self.assertFalse(ugs_sections.needs_review(fixed))


REAL_PAGES_PROMPT = (SKILL / "prompts" / "sections_pages.md").read_text(encoding="utf-8")
REAL_UNCOVERED_PROMPT = (SKILL / "prompts" / "sections_uncovered.md").read_text(encoding="utf-8")
REAL_UNCOVERED_SCHEMA = json.loads((SKILL / "prompts" / "schemas.json").read_text(encoding="utf-8"))["sections_uncovered"]


def make_uncovered_ctx(retries=1):
    ctx = make_ctx(retries)
    ctx.prompts["sections_uncovered"] = REAL_UNCOVERED_PROMPT
    ctx.prompts["sections_pages"] = REAL_PAGES_PROMPT
    ctx.schemas["sections_uncovered"] = REAL_UNCOVERED_SCHEMA
    return ctx


class UncoveredTests(unittest.TestCase):
    """Plan 43 task 3 (owner, 2026-12-07): the content pages no item section holds are named before the grading, the
    heading that opens them is asked about, and the owner decides what stays. Fictitious text (R34)."""

    # PAGES: page 2 is the table of contents (front), pages 7 and 8 (the conclusion and the annex) are held by no item.
    CONTENT = [1, 3, 4, 5, 6, 7, 8]

    def setUp(self):
        self.headings = ugs_sections.build_headings(PAGES)
        self.by_title = {h["title"]: h for h in self.headings}
        self.conclusion = self.by_title["4 Conclusion"]["id"]
        self.annex = self.by_title["Annexe A : Tableau des charges"]["id"]
        model = ScriptedModel({"I01": [starts(self.by_title["1 Résumé exécutif"]["id"])],
                               "I02": [starts(self.by_title["2 Introduction"]["id"])],
                               "I03": [starts(self.by_title["3 Solution"]["id"])]})
        self.result = ugs_sections.locate_sections(RUBRIC, PAGES, model, make_ctx())

    def answers(self, *replies):
        queue = list(replies)
        prompts = []

        def call(prompt, schema):
            prompts.append((prompt, schema))
            return queue.pop(0)
        call.prompts = prompts
        return call

    def test_the_uncovered_pages_and_the_headings_that_open_them_are_named_never_the_front_pages(self):
        block = ugs_sections.uncovered_block(self.result, self.CONTENT, len(PAGES))
        self.assertEqual(block["pages"], [7, 8])
        self.assertEqual(block["headings"], [self.conclusion, self.annex])
        self.assertNotIn(2, block["pages"])

    def test_a_heading_inside_the_section_of_an_uncovered_heading_is_not_asked_apart(self):
        pages = PAGES[:7] + ["## Annexe A : Tableau des charges\n\nTexte.\n\n### A.1 Détail\n\nTexte."]
        headings = ugs_sections.build_headings(pages)
        result = {"headings": headings, "items": {"I01": {"status": "section_not_found"}}}
        block = ugs_sections.uncovered_block(result, list(range(1, 9)), 8)
        titles = [h["title"] for h in headings if h["id"] in block["headings"]]
        self.assertNotIn("A.1 Détail", titles)

    def test_a_close_answer_adds_the_annex_to_the_item_as_one_more_range(self):
        call = self.answers({"item": "I03", "match": "close"}, {"item": "none", "match": "weak"})
        new = ugs_sections.locate_uncovered(self.result, self.CONTENT, RUBRIC, call, make_uncovered_ctx(), len(PAGES))
        entry = new["items"]["I03"]
        self.assertEqual(entry["status"], "ok")
        self.assertIn(7, entry["pages"])
        self.assertEqual(entry["title_id"], self.by_title["3 Solution"]["id"])  # the title of the note does not move
        self.assertEqual([r["start"] for r in entry["ranges"]][-1], self.conclusion)
        self.assertEqual(new["uncovered"]["pages"], [8])
        self.assertEqual(new["uncovered"]["attached"], [{"heading": self.conclusion, "item": "I03"}])

    def test_a_weak_answer_is_only_a_suggestion_and_changes_no_section(self):
        call = self.answers({"item": "I03", "match": "weak"}, {"item": "I02", "match": "weak"})
        new = ugs_sections.locate_uncovered(self.result, self.CONTENT, RUBRIC, call, make_uncovered_ctx(), len(PAGES))
        self.assertEqual(new["items"], self.result["items"])
        self.assertEqual(new["uncovered"]["pages"], [7, 8])
        self.assertEqual(new["uncovered"]["suggestions"], [{"heading": self.conclusion, "item": "I03"},
                                                          {"heading": self.annex, "item": "I02"}])

    def test_the_question_names_the_heading_the_items_and_no_page_text_and_fixes_the_ids(self):
        call = self.answers({"item": "none", "match": "weak"}, {"item": "none", "match": "weak"})
        ugs_sections.locate_uncovered(self.result, self.CONTENT, RUBRIC, call, make_uncovered_ctx(), len(PAGES))
        prompt, schema = call.prompts[0]
        self.assertIn("4 Conclusion", prompt)
        for item in RUBRIC["items"]:
            self.assertIn(item["id"], prompt)
        self.assertNotIn("Texte final", prompt.split("Items")[0].replace("4 Conclusion :: Texte final.", ""))
        self.assertEqual(sorted(schema["properties"]["item"]["enum"]), ["I01", "I02", "I03", "none"])

    def test_an_unknown_item_in_an_answer_is_asked_again_then_ignored(self):
        call = self.answers({"item": "I99", "match": "close"}, {"item": "I99", "match": "close"},
                            {"item": "none", "match": "weak"}, {"item": "none", "match": "weak"})
        new = ugs_sections.locate_uncovered(self.result, self.CONTENT, RUBRIC, call, make_uncovered_ctx(), len(PAGES))
        self.assertEqual(new["uncovered"]["pages"], [7, 8])

    def test_an_annex_heading_that_sits_mid_page_on_the_last_page_of_an_item_is_still_offered(self):
        # Review round 1 of plan 43: the heading is on a page an item holds, the pages that follow it are held by none.
        pages = ["## 1 Intro\n\nTexte.", "## 2 Corps\n\nTexte.\n\n## Annexe A\n\nContenu.", "Suite de l'annexe.", "Fin de l'annexe."]
        headings = ugs_sections.build_headings(pages)
        by_title = {h["title"]: h["id"] for h in headings}
        result = {"headings": headings, "items": {
            "I01": ugs_sections._ok_entry(headings, {h["id"]: i for i, h in enumerate(headings)}, [by_title["1 Intro"]], 4, "title"),
            "I02": ugs_sections._ok_entry(headings, {h["id"]: i for i, h in enumerate(headings)}, [by_title["2 Corps"]], 4, "title")}}
        # I02 ends at Annexe A, which is of the same depth, so page 2 is held and pages 3 and 4 are held by none
        block = ugs_sections.uncovered_block(result, [1, 2, 3, 4], 4)
        self.assertEqual(block["pages"], [3, 4])
        self.assertEqual(block["headings"], [by_title["Annexe A"]])

    def test_an_item_the_owner_chose_is_never_changed_by_a_close_answer_it_only_gets_a_suggestion(self):
        owner = ugs_sections.apply_assignments(self.result, {"I03": self.by_title["3 Solution"]["id"]}, len(PAGES))
        call = self.answers({"item": "I03", "match": "close"}, {"item": "none", "match": "weak"})
        new = ugs_sections.locate_uncovered(owner, self.CONTENT, RUBRIC, call, make_uncovered_ctx(), len(PAGES))
        self.assertEqual(new["items"]["I03"], owner["items"]["I03"])
        self.assertEqual(new["uncovered"]["suggestions"][0], {"heading": self.conclusion, "item": "I03"})
        self.assertEqual(new["uncovered"]["attached"], [])

    def test_nothing_uncovered_means_no_question(self):
        call = self.answers()
        new = ugs_sections.locate_uncovered(self.result, [1, 3, 4, 5, 6], RUBRIC, call, make_uncovered_ctx(), len(PAGES))
        self.assertEqual(call.prompts, [])
        self.assertEqual(new["uncovered"], {"pages": [], "headings": [], "suggestions": [], "attached": [], "none": [],
                                            "page_suggestions": [], "content_pass": False})

    def test_uncovered_pages_need_the_owner_until_he_confirms(self):
        new = ugs_sections.locate_uncovered(self.result, self.CONTENT, RUBRIC,
                                            self.answers({"item": "none", "match": "weak"}, {"item": "none", "match": "weak"}),
                                            make_uncovered_ctx(), len(PAGES))
        self.assertEqual(ugs_sections.unresolved(new), [])
        self.assertTrue(ugs_sections.needs_review(new))
        new["confirmed"] = True
        self.assertFalse(ugs_sections.needs_review(new))

    def test_the_input_of_locate_uncovered_is_not_changed(self):
        before = json.dumps(self.result, sort_keys=True)
        ugs_sections.locate_uncovered(self.result, self.CONTENT, RUBRIC,
                                      self.answers({"item": "I03", "match": "close"}, {"item": "none", "match": "weak"}),
                                      make_uncovered_ctx(), len(PAGES))
        self.assertEqual(before, json.dumps(self.result, sort_keys=True))

    def test_a_list_of_headings_is_assigned_the_first_gives_the_title_the_others_are_ranges(self):
        new = ugs_sections.apply_assignments(self.result, {"I03": f"{self.by_title['3 Solution']['id']},{self.annex}"},
                                             len(PAGES), self.CONTENT)
        entry = new["items"]["I03"]
        self.assertEqual(entry["title_id"], self.by_title["3 Solution"]["id"])
        self.assertEqual([r["start"] for r in entry["ranges"]], [self.by_title["3 Solution"]["id"], self.annex])
        self.assertIn(8, entry["pages"])
        self.assertEqual(new["uncovered"]["pages"], [7])

    def test_the_first_of_the_list_gives_the_title_even_when_the_annex_comes_later_in_the_document(self):
        new = ugs_sections.apply_assignments(self.result, {"I01": f"{self.annex},{self.by_title['1 Résumé exécutif']['id']}"},
                                             len(PAGES), self.CONTENT)
        self.assertEqual(new["items"]["I01"]["title_id"], self.annex)

    def test_a_heading_of_the_list_held_by_another_item_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            ugs_sections.apply_assignments(self.result, {"I01": f"{self.by_title['2 Introduction']['id']},{self.annex}"},
                                           len(PAGES), self.CONTENT)
        self.assertIn("I02", str(caught.exception))

    def test_an_unknown_heading_in_the_list_is_refused(self):
        with self.assertRaises(ValueError):
            ugs_sections.apply_assignments(self.result, {"I01": f"{self.annex},S99"}, len(PAGES), self.CONTENT)

    def test_assignments_without_the_content_pages_keep_the_older_behaviour(self):
        new = ugs_sections.apply_assignments(self.result, {"I01": self.annex}, len(PAGES))
        self.assertNotIn("uncovered", new)

    def test_the_map_names_the_uncovered_pages_the_headings_and_the_suggestions(self):
        new = ugs_sections.locate_uncovered(self.result, self.CONTENT, RUBRIC,
                                            self.answers({"item": "I03", "match": "weak"}, {"item": "none", "match": "weak"}),
                                            make_uncovered_ctx(), len(PAGES))
        text = ugs_sections.render_map(new, RUBRIC)
        self.assertIn("NOT USED", text)
        self.assertIn("p7-8", text)
        self.assertIn(self.conclusion, text)
        self.assertIn("I03", text.split("NOT USED")[1])


class MapTests(unittest.TestCase):
    """Plan 41: the map the owner reads before the grading: ids, titles and pages, never page text."""

    def setUp(self):
        headings = ugs_sections.build_headings(PAGES)
        id_of = {h["title"]: h["id"] for h in headings}
        replies = {"I01": [starts(id_of["1 Résumé exécutif"])],
                   "I02": [starts(), similar("weak", id_of["2 Introduction"])],
                   "I03": [starts(id_of["3 Solution"], id_of["Annexe A : Tableau des charges"])]}
        self.result = ugs_sections.locate_sections(RUBRIC, PAGES, ScriptedModel(replies), make_ctx())
        self.lines = ugs_sections.render_map(self.result, RUBRIC).split("\n")

    def test_one_line_per_item_in_rubric_order(self):
        self.assertEqual([line.split()[0] for line in self.lines], ["I01", "I02", "I03"])

    def test_a_resolved_line_names_the_item_the_section_title_the_pages_and_how(self):
        self.assertIn("Résumé du projet", self.lines[0])
        self.assertIn("1 Résumé exécutif", self.lines[0])
        self.assertIn("p1", self.lines[0])
        self.assertIn("[model]", self.lines[0])  # how the section was found: title, model, similar or user
        self.assertIn("p3-6, p8", self.lines[2])

    def test_an_unresolved_line_says_why_and_shows_the_guess(self):
        line = self.lines[1]
        self.assertIn("NOT FOUND", line)
        self.assertIn("no heading holds this item", line)
        self.assertIn("guess: 2 Introduction (S", line)

    def test_a_conflict_is_named_with_the_other_item(self):
        result = json.loads(json.dumps(self.result))
        result["items"]["I02"] = {"status": "section_conflict", "reason": "another item (I01) opens at the same heading"}
        line = ugs_sections.render_map(result, RUBRIC).split("\n")[1]
        self.assertIn("CONFLICT", line)
        self.assertIn("I01", line)

    def test_the_heading_list_gives_each_id_its_page_and_its_depth_and_no_text(self):
        lines = ugs_sections.render_headings(self.result).split("\n")
        self.assertEqual(len(lines), len(self.result["headings"]))
        self.assertIn("S04  p3 l5  3 Solution", lines[3])
        self.assertIn("S05  p4 l1    3.1 Concept A", lines[4])  # indented under its chapter
        self.assertNotIn("Début de la solution", "\n".join(lines))

    def test_no_text_of_a_page_is_in_the_map(self):
        text = ugs_sections.render_map(self.result, RUBRIC)
        self.assertNotIn("Début de la solution", text)
        self.assertNotIn("Contenu de l'annexe", text)


class HeadingCheckInMapTests(unittest.TestCase):
    """Owner 2026-12-17: a heading list edited by the heading check is renumbered, used as given, and its report is shown."""

    def test_renumber_sorts_by_page_and_line_and_gives_ids_and_depths_again(self):
        headings = ugs_sections.build_headings(PAGES)
        kept = [headings[3], headings[0], headings[1]]
        out = ugs_sections.renumber(kept)
        self.assertEqual([h["id"] for h in out], ["S01", "S02", "S03"])
        self.assertEqual([h["page"] for h in out], sorted(h["page"] for h in out))
        self.assertTrue(all("depth" in h for h in out))

    def test_locate_uses_the_headings_it_is_given_and_not_the_page_markdown(self):
        headings = ugs_sections.renumber(ugs_sections.build_headings(PAGES)[:2])
        model = ScriptedModel({"I01": [starts("S01")], "I02": [starts("S02")], "I03": [starts()]})
        result = ugs_sections.locate_sections(RUBRIC, PAGES, model, make_ctx(), headings)
        self.assertEqual(len(result["headings"]), 2)
        self.assertEqual(result["items"]["I02"]["title_id"], "S02")

    def test_the_map_names_what_the_check_dropped_and_added_and_a_missing_pdf(self):
        report = {"layout": 5, "asked": 2, "dropped": [{"page": 3, "title": "A sentence"}], "added": [{"page": 4, "title": "4.1 New"}],
                  "unplaced": [], "unanswered": 0, "no_text_layer": False}
        text = "\n".join(ugs_sections._check_lines(report))
        self.assertIn("5 confirmed by the layout", text)
        self.assertIn("dropped (not a title on the page): p3 A sentence", text)
        self.assertIn("added (a title the converter missed): p4 4.1 New", text)
        self.assertIn("NOT checked", ugs_sections._check_lines({"no_pdf": True})[0])
        self.assertEqual(ugs_sections._check_lines(None), [])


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
