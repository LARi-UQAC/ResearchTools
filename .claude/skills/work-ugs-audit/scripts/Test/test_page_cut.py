# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-07

"""
Offline tests of page_cut.py (Issue #126, plan 42, owner 2026-12-07): a sentence cut by a page break is completed at the
bottom of its page and ignored at the top of the next one, so the language step judges it once and whole. Fictitious
text only (R34).
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import page_cut

SKILL = Path(__file__).resolve().parent.parent.parent
FOOTER = "| Rapport fictif | Page %d |"
P1 = "## 1 Introduction\n\nLe système retenu fonctionne avec une puissance de\n\n" + FOOTER % 1
P2 = "800 kW pendant la nuit. Il recharge ensuite le stockage.\n\n" + FOOTER % 2
P3 = "Un autre paragraphe complet se termine ici.\n\n" + FOOTER % 3
P4 = "Le dernier paragraphe commence par une majuscule.\n\n" + FOOTER % 4
PAGES = [P1, P2, P3, P4]


def page_with(first, last="Un texte qui se termine."):
    """A fictitious page: a first body line, a middle line, a last body line and the running footer."""
    return f"{first}\n\n{last}\n\n" + FOOTER % 9


def plan(pages, skip=frozenset()):
    settings = page_cut.load_settings()
    return page_cut.plan_cuts(pages, settings, skip), settings


class RunningLinesTests(unittest.TestCase):

    def test_a_line_that_repeats_on_many_pages_with_another_number_is_running(self):
        settings = page_cut.load_settings()
        running = page_cut.running_lines(PAGES, settings)
        self.assertIn(page_cut.line_key(FOOTER % 7), running)
        self.assertNotIn(page_cut.line_key("## 1 Introduction"), running)

    def test_a_line_found_on_one_page_only_is_not_running(self):
        settings = page_cut.load_settings()
        self.assertEqual(page_cut.running_lines([P1, P3], dict(settings, running_min_pages=3)), set())

    def test_only_the_edge_lines_count(self):
        settings = page_cut.load_settings()
        middle = "\n".join(["t%d" % n for n in range(4)] + ["Ligne du milieu repetee"] + ["b%d" % n for n in range(4)])
        running = page_cut.running_lines([middle] * 4, settings)
        self.assertNotIn(page_cut.line_key("Ligne du milieu repetee"), running)


class PlanTests(unittest.TestCase):

    def test_a_page_ending_in_the_middle_of_a_sentence_is_completed_and_the_next_one_drops_the_fragment(self):
        cuts, _ = plan(PAGES)
        self.assertEqual(cuts[0]["append"], "800 kW pendant la nuit.")
        self.assertEqual(cuts[0]["append_line"], 2)  # the body line, never the footer below it
        self.assertEqual(cuts[1]["drop"], "800 kW pendant la nuit.")
        self.assertEqual(cuts[1]["drop_line"], 0)

    def test_the_other_pages_have_no_cut(self):
        cuts, _ = plan(PAGES)
        for index in (2, 3):
            self.assertEqual((cuts[index]["append"], cuts[index]["drop"]), ("", ""), index)
        self.assertEqual(cuts[0]["drop"], "")
        self.assertEqual(cuts[1]["append"], "")

    def test_the_appended_and_the_dropped_text_are_always_the_same_string(self):
        starts = ["sont lus en continu. Suite.", "800 kW de pointe. Fin.", "(F.P.) est calculé. Suite.", "économie réalisée sur la période. A."]
        for start in starts:
            with self.subTest(start=start):
                cuts, _ = plan([page_with("Titre", "Le texte coupé au milieu de"), page_with(start), P3, P4])
                self.assertTrue(cuts[0]["append"])
                self.assertEqual(cuts[0]["append"], cuts[1]["drop"])

    def test_the_fragment_stops_at_the_first_sentence_end_and_not_at_an_abbreviation(self):
        cuts, _ = plan([page_with("Titre", "Le texte coupé au milieu de"),
                        page_with("ou le facteur F. de puissance est lu. Suite du texte."), P3, P4])
        self.assertEqual(cuts[0]["append"], "ou le facteur F. de puissance est lu.")

    def test_a_decimal_number_does_not_end_the_fragment(self):
        cuts, _ = plan([page_with("Titre", "Le texte coupé au milieu de"), page_with("2.5 kW sont lus. Suite."), P3, P4])
        self.assertEqual(cuts[0]["append"], "2.5 kW sont lus.")

    def test_a_fragment_with_no_sentence_end_is_cut_at_the_configured_size_on_a_word(self):
        settings = page_cut.load_settings()
        cap = settings["continuation_max_chars"]
        long_line = " ".join(["mot"] * (cap // 2))
        cuts, _ = plan([page_with("Titre", "Le texte coupé au milieu de"), page_with(long_line), P3, P4])
        appended = cuts[0]["append"]
        self.assertLessEqual(len(appended), cap)
        self.assertTrue(appended.endswith("mot"))
        self.assertEqual(cuts[0]["append"], cuts[1]["drop"])

    def test_a_page_whose_last_body_line_ends_a_sentence_has_no_cut(self):
        for end in (".", "!", "?", ":", ".**", "."):
            with self.subTest(end=end):
                cuts, _ = plan([page_with("Titre", "Le texte coupé au milieu" + end), page_with("suite en minuscule. Fin."), P3, P4])
                self.assertEqual(cuts[0]["append"], "")

    def test_an_emphasis_mark_after_the_last_word_is_not_a_sentence_end(self):
        cuts, _ = plan([page_with("Titre", "**Le texte coupé au milieu de**"), page_with("suite en minuscule. Fin."), P3, P4])
        self.assertEqual(cuts[0]["append"], "suite en minuscule.")

    def test_a_structural_last_line_has_no_cut(self):
        for last in ("## Un titre sans fin", "| a | b |", "**==> picture [10 x 10] intentionally omitted <==**",
                     "- un élément de liste sans fin", "![figure](x.png)"):
            with self.subTest(last=last):
                cuts, _ = plan([page_with("Titre", last), page_with("suite en minuscule. Fin."), P3, P4])
                self.assertEqual(cuts[0]["append"], "")

    def test_a_next_page_that_starts_a_new_sentence_or_a_structure_is_no_continuation(self):
        for first in ("Une nouvelle phrase commence ici.", "## Un titre", "| a | b |", "- un élément", "**Un titre en gras**"):
            with self.subTest(first=first):
                cuts, _ = plan([page_with("Titre", "Le texte coupé au milieu de"), page_with(first), P3, P4])
                self.assertEqual((cuts[0]["append"], cuts[1]["drop"]), ("", ""))

    def test_a_continuation_may_start_with_a_digit_a_sign_or_an_accented_lower_case_letter(self):
        for first in ("800 kW de pointe. Fin.", ") et la suite. Fin.", "économie réalisée. Fin.", ", puis la suite. Fin."):
            with self.subTest(first=first):
                cuts, _ = plan([page_with("Titre", "Le texte coupé au milieu de"), page_with(first), P3, P4])
                self.assertTrue(cuts[0]["append"])

    def test_a_blank_page_or_a_page_to_skip_takes_no_part_in_a_cut(self):
        blank, _ = plan([page_with("Titre", "Le texte coupé au milieu de"), "", P3, P4])
        self.assertEqual(blank[0]["append"], "")
        skipped, _ = plan([page_with("Titre", "Le texte coupé au milieu de"), page_with("suite. Fin."), P3, P4], skip={2})
        self.assertEqual((skipped[0]["append"], skipped[1]["drop"]), ("", ""))
        skipped_first, _ = plan([page_with("Titre", "Le texte coupé au milieu de"), page_with("suite. Fin."), P3, P4], skip={1})
        self.assertEqual((skipped_first[0]["append"], skipped_first[1]["drop"]), ("", ""))

    def test_a_page_with_only_a_footer_has_no_body_and_no_cut(self):
        cuts, _ = plan([FOOTER % 1, page_with("suite en minuscule. Fin."), P3, P4])
        self.assertEqual((cuts[0]["append"], cuts[1]["drop"]), ("", ""))

    def test_a_page_with_no_footer_works_the_same(self):
        cuts, _ = plan(["Le texte coupé au milieu de", "suite en minuscule. Fin."])
        self.assertEqual(cuts[0]["append"], "suite en minuscule.")
        self.assertEqual((cuts[0]["append_line"], cuts[1]["drop_line"]), (0, 0))

    def test_one_page_per_page(self):
        cuts, _ = plan(PAGES)
        self.assertEqual(len(cuts), len(PAGES))
        self.assertEqual(page_cut.plan_cuts([], page_cut.load_settings()), [])


class ApplyTests(unittest.TestCase):

    def test_the_completed_sentence_sits_on_its_body_line_above_the_footer(self):
        cuts, settings = plan(PAGES)
        sent, appended = page_cut.apply_cut(P1, cuts[0])
        lines = sent.split("\n")
        self.assertEqual(lines[2], "Le système retenu fonctionne avec une puissance de 800 kW pendant la nuit.")
        self.assertEqual(lines[4], FOOTER % 1)
        self.assertEqual(appended, "800 kW pendant la nuit.")

    def test_the_top_fragment_is_removed_and_the_rest_of_the_line_stays(self):
        cuts, _ = plan(PAGES)
        sent, appended = page_cut.apply_cut(P2, cuts[1])
        self.assertEqual(sent.split("\n")[0], "Il recharge ensuite le stockage.")
        self.assertEqual(appended, "")
        self.assertNotIn("800 kW", sent)

    def test_a_line_that_is_only_the_fragment_leaves_an_empty_line(self):
        cuts, _ = plan([page_with("Titre", "Le texte coupé au milieu de"), page_with("suite en minuscule."), P3, P4])
        sent, _ = page_cut.apply_cut(page_with("suite en minuscule."), cuts[1])
        self.assertEqual(sent.split("\n")[0], "")

    def test_a_page_without_a_cut_is_returned_byte_for_byte(self):
        cuts, _ = plan(PAGES)
        for index in (2, 3):
            self.assertEqual(page_cut.apply_cut(PAGES[index], cuts[index]), (PAGES[index], ""))

    def test_the_input_page_is_not_changed(self):
        cuts, _ = plan(PAGES)
        before = P1
        page_cut.apply_cut(P1, cuts[0])
        self.assertEqual(P1, before)


class SettingsTests(unittest.TestCase):

    def test_the_shipped_settings_load_with_positive_numbers_and_patterns(self):
        settings = page_cut.load_settings()
        for key in ("continuation_max_chars", "running_edge_lines", "running_min_pages"):
            self.assertGreater(settings[key], 0, key)
        self.assertTrue(0 < settings["running_share"] <= 1)
        self.assertTrue(settings["terminal"].search("fin."))

    def test_a_missing_key_is_named_with_its_file(self):
        raw = json.loads((SKILL / "assets" / "ugs_config.json").read_text(encoding="utf-8"))
        del raw["language.cut_continuation_max_chars"]
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "config.json").write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            page_cut.load_settings(folder / "config.json")
        self.assertIn("language.cut_continuation_max_chars", str(caught.exception))

    def test_a_value_that_is_not_a_positive_number_is_refused(self):
        raw = json.loads((SKILL / "assets" / "ugs_config.json").read_text(encoding="utf-8"))
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        for bad in (0, -3, "400", True, 2.5):
            with self.subTest(bad=bad):
                raw["language.cut_continuation_max_chars"]["value"] = bad
                (folder / "config.json").write_text(json.dumps(raw), encoding="utf-8")
                with self.assertRaises(ValueError):
                    page_cut.load_settings(folder / "config.json")

    def test_a_pattern_file_without_a_pattern_is_named(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "cut.json").write_text(json.dumps({"terminal": "[.]$"}), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            page_cut.load_settings(data_path=folder / "cut.json")
        self.assertIn("structural", str(caught.exception))
        self.assertIn("cut.json", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
