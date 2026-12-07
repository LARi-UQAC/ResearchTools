"""
Offline tests of ugs_sections.py (Issue #126, plan 37, owner 2026-12-07): the heading map of a report, the pages of a
section, and the locate step that names the section of each rubric item. Fictitious text only (R34).
"""
import json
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
    {"id": "I01", "title": "Résumé exécutif", "text": "Le résumé présente le projet. " * 40, "max_points": 1},
    {"id": "I02", "title": "Introduction", "text": "L'introduction pose le contexte.", "max_points": 2},
    {"id": "I03", "title": "Solutions", "text": "Les solutions sont comparées.", "max_points": 10},
]}


def make_ctx(retries=1):
    return StepContext(prompts={"sections": REAL_PROMPT}, schemas={"sections": REAL_SCHEMA}, levels={},
                       window_tokens=1000, reserve_tokens=100, count=lambda s: 10, grade_retries=retries,
                       audit_retries=retries, min_word_len=3)


def answer(**ranges):
    """A model answer: keyword id -> list of (start, stop) pairs."""
    return {"items": [{"id": item_id, "ranges": [{"start": a, "stop": b} for a, b in pairs]}
                      for item_id, pairs in ranges.items()]}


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

    def setUp(self):
        self.headings = ugs_sections.build_headings(PAGES)
        self.id = {h["title"]: h["id"] for h in self.headings}

    def good(self):
        i = self.id
        return answer(I01=[(i["1 Résumé exécutif"], i["Table des matières"])],
                      I02=[(i["2 Introduction"], i["3 Solution"])],
                      I03=[(i["3 Solution"], i["4 Conclusion"]), (i["Annexe A : Tableau des charges"], "END")])

    def run_locate(self, replies, retries=1):
        prompts, schemas = [], []

        def call(prompt, schema):
            prompts.append(prompt)
            schemas.append(schema)
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        result = ugs_sections.locate_sections(RUBRIC, PAGES, call, make_ctx(retries))
        return result, prompts, schemas

    def test_a_valid_answer_gives_the_pages_and_the_title_of_each_item(self):
        result, prompts, _ = self.run_locate([self.good()])
        self.assertEqual(len(prompts), 1)
        i1, i3 = result["items"]["I01"], result["items"]["I03"]
        self.assertEqual((i1["status"], i1["pages"], i1["page"], i1["title"]), ("ok", [1], 1, "1 Résumé exécutif"))
        self.assertEqual(i3["pages"], [3, 4, 5, 6, 8])
        self.assertEqual((i3["title_id"], i3["page"]), (self.id["3 Solution"], 3))
        self.assertEqual(len(result["headings"]), 8)

    def test_the_prompt_lists_the_headings_and_the_items_and_no_page_text(self):
        _, prompts, _ = self.run_locate([self.good()])
        self.assertIn("S04 | p3 | 3 Solution", prompts[0])
        self.assertIn("I03", prompts[0])
        self.assertNotIn("Début de la solution", prompts[0])
        self.assertNotIn("{{", prompts[0])

    def test_the_item_text_is_cut_to_the_configured_length(self):
        _, prompts, _ = self.run_locate([self.good()])
        limit = ugs_sections.read_settings()["item_text_chars"]
        text = RUBRIC["items"][0]["text"]
        self.assertIn(text[:limit], prompts[0])
        self.assertNotIn(text[:limit + 40], prompts[0])

    def test_the_schema_fixes_the_item_ids_and_the_heading_ids(self):
        _, _, schemas = self.run_locate([self.good()])
        item = schemas[0]["properties"]["items"]
        self.assertEqual(item["minItems"], 3)
        self.assertEqual(item["maxItems"], 3)
        ranges = item["items"]["properties"]["ranges"]["items"]["properties"]
        self.assertIn("S01", ranges["start"]["enum"])
        self.assertIn("END", ranges["stop"]["enum"])
        self.assertNotIn("END", ranges["start"]["enum"])

    def test_an_unknown_heading_is_asked_again(self):
        bad = answer(I01=[("S99", "END")], I02=[("S03", "S04")], I03=[("S04", "S07")])
        result, prompts, _ = self.run_locate([bad, self.good()])
        self.assertEqual(len(prompts), 2)
        self.assertIn("S99", prompts[1])
        self.assertEqual(result["items"]["I01"]["status"], "ok")

    def test_a_stop_before_its_start_is_asked_again(self):
        bad = answer(I01=[("S07", "S03")], I02=[("S03", "S04")], I03=[("S04", "S07")])
        result, prompts, _ = self.run_locate([bad, self.good()])
        self.assertEqual(len(prompts), 2)
        self.assertEqual(result["items"]["I02"]["status"], "ok")

    def test_an_item_with_no_section_is_not_found_and_the_others_are_kept_without_asking_again(self):
        reply = answer(I01=[("S01", "S02")], I02=[], I03=[("S04", "S07")])
        result, prompts, _ = self.run_locate([reply])
        self.assertEqual(len(prompts), 1)
        self.assertEqual(result["items"]["I02"]["status"], "section_not_found")
        self.assertEqual(result["items"]["I01"]["status"], "ok")
        self.assertEqual(result["items"]["I03"]["status"], "ok")

    def test_two_items_on_one_title_are_asked_again_naming_both(self):
        clash = answer(I01=[("S01", "S02")], I02=[("S03", "S04")], I03=[("S03", "S07")])
        result, prompts, _ = self.run_locate([clash, self.good()])
        self.assertEqual(len(prompts), 2)
        self.assertIn("I02", prompts[1])
        self.assertIn("I03", prompts[1])
        self.assertEqual(result["items"]["I03"]["status"], "ok")

    def test_a_clash_that_is_never_fixed_blocks_both_items_and_keeps_the_third(self):
        clash = answer(I01=[("S01", "S02")], I02=[("S03", "S04")], I03=[("S03", "S07")])
        result, prompts, _ = self.run_locate([clash, clash])
        self.assertEqual(len(prompts), 2)
        self.assertEqual(result["items"]["I02"]["status"], "section_conflict")
        self.assertEqual(result["items"]["I03"]["status"], "section_conflict")
        self.assertEqual(result["items"]["I01"]["status"], "ok")

    def test_nested_sections_are_allowed(self):
        # I03 opens at S04 inside the page range of I02 (S03 to S04 stops there), a chapter and its own subsection
        reply = answer(I01=[("S01", "S02")], I02=[("S03", "S07")], I03=[("S05", "S06")])
        result, _, _ = self.run_locate([reply])
        self.assertEqual({v["status"] for v in result["items"].values()}, {"ok"})
        self.assertEqual(result["items"]["I03"]["pages"], [4, 5])

    def test_a_retryable_refusal_is_asked_again_and_an_unretryable_one_propagates(self):
        result, prompts, _ = self.run_locate([NotRun("invalid", "bad json"), self.good()])
        self.assertEqual(len(prompts), 2)
        self.assertEqual(result["items"]["I01"]["status"], "ok")
        with self.assertRaises(NotRun):
            self.run_locate([NotRun("unreachable", "gone")])

    def test_a_report_with_no_heading_gives_every_item_section_not_found_without_a_model_call(self):
        calls = []
        result = ugs_sections.locate_sections(RUBRIC, ["texte", "autre"], lambda p, s: calls.append(p), make_ctx())
        self.assertEqual(calls, [])
        self.assertEqual({v["status"] for v in result["items"].values()}, {"section_not_found"})

    def test_the_result_is_json_and_resumes_by_its_own_content(self):
        result, _, _ = self.run_locate([self.good()])
        self.assertEqual(json.loads(json.dumps(result)), result)


class SettingsTests(unittest.TestCase):

    def test_the_shipped_settings_load_and_a_missing_key_is_named(self):
        settings = ugs_sections.read_settings()
        self.assertGreater(settings["item_text_chars"], 0)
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
