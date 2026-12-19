# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
Offline tests of review_checks.py (Issue #126, plan 44 Task 1): which checks of the technical review apply to a chunk,
their instructions in the owner's order and both languages, and the cut of a section at its sub-headings. No model.
Fictitious text (R34). Written before the module (R20).
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import review_checks as rc

CHECKS = rc.load_checks()


def ids(chosen):
    return [check["id"] for check in chosen]


class ApplyTests(unittest.TestCase):

    def apply(self, text, kinds=(), scope="chunk"):
        return ids(rc.applicable_checks(text, kinds, CHECKS, scope))

    def test_a_page_with_an_equation_line_gets_the_equation_check(self):
        self.assertIn("equation", self.apply("[equation p13 #1] a = b + c"))
        self.assertIn("equation", self.apply("Comme le montre l'équation (3), le gain est fixé."))
        self.assertIn("equation", self.apply("As equation 4 shows, the gain is fixed."))

    def test_a_page_with_values_and_units_gets_the_numerical_check(self):
        self.assertIn("numerical", self.apply("The transformer is rated 25 kVA at 600 V and 60 Hz."))

    def test_a_simulation_caption_gets_the_simulation_check(self):
        self.assertIn("simulation", self.apply("Résultats de simulation harmonique du réseau."))
        self.assertIn("simulation", self.apply("Plain text.", kinds=["chart"]))

    def test_a_project_management_page_gets_that_check(self):
        self.assertIn("project_management", self.apply("Le budget et l'échéancier du projet comptent trois jalons."))

    def test_the_theory_check_follows_a_theory_word(self):
        self.assertIn("theory", self.apply("Selon la loi de Kirchhoff, la somme des courants est nulle."))

    def test_a_page_with_nothing_to_check_keeps_only_the_general_check(self):
        self.assertEqual(self.apply("Le groupe s'est réuni mardi pour discuter."), ["coherence"])

    def test_the_figure_check_is_for_the_figure_scope_only(self):
        self.assertNotIn("figure", self.apply("Figure 3.", kinds=["figure"]))
        self.assertEqual(self.apply("Figure 3.", kinds=["figure"], scope="figure"), ["figure"])

    def test_the_checks_come_in_the_owners_order(self):
        text = "[equation p1 #1] a = b. La loi de Kirchhoff. Simulation de 12 V. Le budget du projet."
        chosen = self.apply(text)
        self.assertEqual(chosen, ["equation", "theory", "numerical", "simulation", "coherence", "project_management"])
        self.assertEqual(chosen, sorted(chosen, key=lambda i: next(c["order"] for c in CHECKS if c["id"] == i)))


class InstructionTests(unittest.TestCase):

    def test_only_the_instructions_that_apply_are_written_numbered_in_order_in_each_language(self):
        chosen = rc.applicable_checks("[equation p1 #1] a = b", [], CHECKS)
        fr, en = rc.instructions_text(chosen, "fr"), rc.instructions_text(chosen, "en")
        self.assertTrue(fr.startswith("1. Équations"))
        self.assertTrue(en.startswith("1. Equations"))
        self.assertIn("2. Commentaires généraux", fr)
        self.assertNotIn("Théorie", fr)
        self.assertNotIn("Project management", en)

    def test_an_unknown_language_is_refused(self):
        with self.assertRaises(rc.ReviewChecksError):
            rc.instructions_text(CHECKS, "de")


class FileTests(unittest.TestCase):

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.data = json.loads(rc.CHECKS_PATH.read_text(encoding="utf-8"))

    def load(self, data):
        path = self.folder / "checks.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return rc.load_checks(path)

    def test_the_shipped_file_has_the_seven_checks_with_both_instructions_and_a_provenance(self):
        self.assertTrue(self.data["provenance"])
        self.assertEqual(ids(CHECKS), ["equation", "figure", "theory", "numerical", "simulation", "coherence", "project_management"])
        for check in CHECKS:
            self.assertTrue(check["instruction"]["fr"] and check["instruction"]["en"], check["id"])

    def test_a_missing_key_a_missing_language_a_repeated_id_and_a_bad_pattern_are_each_named(self):
        broken = json.loads(json.dumps(self.data))
        del broken["checks"][0]["scope"]
        with self.assertRaises(rc.ReviewChecksError) as caught:
            self.load(broken)
        self.assertIn("scope", str(caught.exception))
        broken = json.loads(json.dumps(self.data))
        broken["checks"][1]["instruction"].pop("en")
        with self.assertRaises(rc.ReviewChecksError) as caught:
            self.load(broken)
        self.assertIn("'en'", str(caught.exception))
        broken = json.loads(json.dumps(self.data))
        broken["checks"][1]["id"] = broken["checks"][0]["id"]
        with self.assertRaises(rc.ReviewChecksError):
            self.load(broken)
        broken = json.loads(json.dumps(self.data))
        broken["checks"][0]["patterns"] = ["(unclosed"]
        with self.assertRaises(rc.ReviewChecksError) as caught:
            self.load(broken)
        self.assertIn("compile", str(caught.exception))


def heading(page, depth, hid=None):
    return {"id": hid or f"S{page:02d}", "page": page, "depth": depth}


class CutTests(unittest.TestCase):

    def test_a_section_that_fits_is_one_chunk(self):
        self.assertEqual(rc.cut_chunks([3, 4, 5], [heading(3, 1)], 1, lambda pages: True), [[3, 4, 5]])

    def test_a_large_section_is_cut_at_its_sub_headings_and_never_inside_a_subsection(self):
        headings = [heading(1, 1), heading(1, 2), heading(3, 2), heading(6, 2)]
        chunks = rc.cut_chunks(list(range(1, 9)), headings, 1, lambda pages: len(pages) <= 3)
        # the units are pages 1-2, 3-5 and 6-8: 1-2 stays alone because 1-2 plus 3-5 is 5 pages, and each unit holds 3 or fewer
        self.assertEqual(chunks, [[1, 2], [3, 4, 5], [6, 7, 8]])

    def test_small_units_are_packed_together_while_they_fit(self):
        headings = [heading(1, 1), heading(2, 2), heading(3, 2), heading(4, 2)]
        chunks = rc.cut_chunks([1, 2, 3, 4], headings, 1, lambda pages: len(pages) <= 2)
        self.assertEqual(chunks, [[1, 2], [3, 4]])

    def test_every_page_of_the_section_is_in_exactly_one_chunk_in_order(self):
        headings = [heading(10, 1), heading(12, 2), heading(15, 2)]
        pages = list(range(10, 20))
        chunks = rc.cut_chunks(pages, headings, 1, lambda part: len(part) <= 5)
        self.assertEqual([page for chunk in chunks for page in chunk], pages)

    def test_a_section_with_no_sub_heading_that_is_too_large_is_refused_naming_its_pages(self):
        with self.assertRaises(rc.SectionTooLarge) as caught:
            rc.cut_chunks([5, 6, 7, 8], [heading(5, 1)], 1, lambda pages: len(pages) <= 2)
        self.assertEqual(caught.exception.pages, [5, 6, 7, 8])
        self.assertIn("5-8", str(caught.exception))

    def test_pages_that_are_not_consecutive_never_form_one_unit(self):
        # review round 2 of plan 44: an item with the ranges 3-5 and 20-22 is two units, not pages 3 to 22
        def fits(pages):
            return len(pages) <= 3 and pages == list(range(pages[0], pages[-1] + 1))  # a chunk of distant pages is no chunk
        self.assertEqual(rc.cut_chunks([3, 4, 5, 20, 21, 22], [], 0, fits), [[3, 4, 5], [20, 21, 22]])

    def test_a_unit_that_does_not_fit_alone_is_refused_even_when_the_rest_could_be_cut(self):
        headings = [heading(1, 1), heading(2, 2)]
        with self.assertRaises(rc.SectionTooLarge) as caught:
            rc.cut_chunks([1, 2, 3, 4, 5], headings, 1, lambda pages: len(pages) <= 2)
        self.assertEqual(caught.exception.pages, [2, 3, 4, 5])

    def test_headings_of_the_same_depth_or_above_are_not_cut_points_and_no_page_gives_no_chunk(self):
        self.assertEqual(rc.cut_chunks([], [], 1, lambda pages: True), [])
        with self.assertRaises(rc.SectionTooLarge):
            rc.cut_chunks([1, 2, 3], [heading(2, 1)], 1, lambda pages: len(pages) <= 1)


if __name__ == "__main__":
    unittest.main()
