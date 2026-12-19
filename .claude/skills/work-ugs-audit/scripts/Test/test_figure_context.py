# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
Offline tests of figure_context.py (Issue #126, plan 44 Tasks 2b to 2d): every passage that cites a figure, a table or an
equation, in document order, with its lead-in; the caption and the list never returned; "below" resolved to the n-th
element of its page. Fictitious text (R34). Written before the module (R20).
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import figure_context as fc

LONG = "Le comportement du réseau est analysé en détail dans cette partie du rapport, " * 2
PAGES = [
    "## Liste des figures\n\nFigure 1. Schéma général ........ 3\n\nFigure 2. Courbe ........ 4",
    "Introduction.\n\n" + LONG + "Voir la Figure 1 pour le schéma.\n\n![x]\n\nFigure 1. Schéma général.",
    "Ce qui suit.\n\nLes Figures 1 et 2 sont comparées.\n\n" + LONG + "\n\nFigure 2: Courbe de mesure.",
    "Court.\n\nLes figures 1 à 3 montrent l'évolution.\n\nLa figure ci-dessous présente la courbe.\n\n**==> picture [1 x 1] intentionally omitted <==**\n\nFigure 3. Courbe.",
]


class CitedNumbersTests(unittest.TestCase):

    def numbers(self, text, kind="figure"):
        return fc.cited_numbers(text, fc.load_words(kind))

    def test_one_number_a_list_and_a_range_are_read(self):
        self.assertEqual(self.numbers("Voir la Figure 3."), ["3"])
        self.assertEqual(self.numbers("Les Figures 3 et 4 montrent."), ["3", "4"])
        self.assertEqual(self.numbers("Figures 3, 4 and 7 are shown."), ["3", "4", "7"])
        self.assertEqual(self.numbers("Les figures 3 à 5 montrent."), ["3", "4", "5"])
        self.assertEqual(self.numbers("Figures 3-5"), ["3", "4", "5"])

    def test_a_dotted_number_is_one_number_and_two_is_not_part_of_2_1(self):
        self.assertEqual(self.numbers("la Figure 2.1 et la Figure 2"), ["2.1", "2"])
        self.assertNotIn("2", self.numbers("la Figure 2.1"))

    def test_tables_and_equations_use_their_own_words(self):
        self.assertEqual(self.numbers("Le Tableau 5 donne", "table"), ["5"])
        self.assertEqual(self.numbers("selon l'équation (3), puis les équations 4 et 5", "equation"), ["3", "4", "5"])
        self.assertEqual(self.numbers("voir Éq. 7", "equation"), ["7"])
        self.assertEqual(self.numbers("Le Tableau 5", "figure"), [])

    def test_an_unknown_kind_is_refused(self):
        with self.assertRaises(fc.FigureContextError):
            fc.load_words("chart")


class PassageTests(unittest.TestCase):

    def passages(self, number, kind="figure", **kw):
        return fc.citing_passages(PAGES, kind, number, first_page=2, **kw)

    def test_every_citation_is_found_in_document_order_with_its_page(self):
        found = self.passages(1)
        self.assertEqual([p["page"] for p in found], [2, 3, 4])
        self.assertIn("Voir la Figure 1", found[0]["text"])
        self.assertIn("Figures 1 et 2", found[1]["text"])

    def test_the_caption_and_the_list_of_figures_are_never_returned(self):
        for number in (1, 2, 3):
            for passage in self.passages(number):
                self.assertFalse(passage["text"].startswith(f"Figure {number}."))
                self.assertNotIn("........", passage["text"])
        self.assertEqual(fc.citing_passages(PAGES, "figure", 2, first_page=1)[0]["page"], 3)  # the list is not a citation either

    def test_a_short_citing_paragraph_takes_the_paragraph_before_as_its_lead_in(self):
        found = self.passages(1, min_words=10)
        self.assertEqual(found[1]["lead_in"], "Ce qui suit.")
        self.assertEqual(found[0]["lead_in"], "")  # a long paragraph needs none

    def test_a_figure_cited_nowhere_gives_no_passage(self):
        self.assertEqual(self.passages(9), [])

    def test_the_pointing_phrase_is_given_to_the_nth_element_of_its_page_only(self):
        first = self.passages(3, own_page=4, rank_on_page=0)
        self.assertTrue(any(p["pointing"] for p in first))
        self.assertTrue(any("ci-dessous" in p["text"] for p in first))
        self.assertFalse(any(p["pointing"] for p in self.passages(2, own_page=3)))

    def test_the_passages_are_the_same_on_two_runs(self):
        self.assertEqual(self.passages(1), self.passages(1))


class EquationTests(unittest.TestCase):

    PAGE = "Le gain est donné ci-dessous.\n\n[equation p5 #1] a = b + c\n\nou a est le gain et b le décalage.\n\n[equation p5 #2] y = kx\n\nFin."

    def test_the_paragraphs_before_and_after_an_equation_are_returned(self):
        found = fc.equation_neighbours([""] * 4 + [self.PAGE], 5, 1)
        self.assertEqual(found["before"], "Le gain est donné ci-dessous.")
        self.assertEqual(found["after"], "ou a est le gain et b le décalage.")
        self.assertEqual(found["line"], "[equation p5 #1] a = b + c")

    def test_an_equation_next_to_another_skips_the_other_equation_line(self):
        found = fc.equation_neighbours([""] * 4 + [self.PAGE], 5, 2)
        self.assertEqual(found["before"], "ou a est le gain et b le décalage.")
        self.assertEqual(found["after"], "Fin.")

    def test_a_missing_equation_or_page_gives_empty_strings(self):
        self.assertEqual(fc.equation_neighbours([self.PAGE], 5, 1), {"before": "", "after": "", "line": ""})
        self.assertEqual(fc.equation_neighbours([self.PAGE], 1, 9)["line"], "")


if __name__ == "__main__":
    unittest.main()
