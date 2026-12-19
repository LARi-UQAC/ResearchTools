# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
Tests of reference_table (2026-12-08, owner order after R01 item I11): the reference list is found even when its
heading carries markdown bold, every listed reference is checked against the numbers cited in the text, and the two
reference elements of a rubric are judged by script, with no model and no quote. Fictitious text only (R34).
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import reference_table as rt
import ugs_text
import ref_check

SETTINGS = {"partial_max_share": 0.5, "max_range_span": 50, "min_sentence_words": 4}


def _pages(body: str, refs: list, heading: str = "## **10 Références** ") -> list:
    return [body, heading + "\n" + "\n".join(refs)]


class TestHeadingWithBold(unittest.TestCase):
    def test_a_bold_numbered_heading_is_a_reference_heading(self):
        for line in ("## **10 Références** ", "## 10. Bibliographie", "**Médiagraphie**", "## Références",
                     "# **Mediagraphie**"):
            self.assertTrue(ugs_text.REF_HEADING_RE.match(line.strip()), line)

    def test_a_sentence_that_starts_with_the_word_is_not_a_heading(self):
        for line in ("Références complémentaires dans le texte.", "## **10 Références complémentaires**"):
            self.assertFalse(ugs_text.REF_HEADING_RE.match(line.strip()), line)

    def test_the_list_after_a_bold_heading_is_split_into_entries(self):
        pages = _pages("Un texte [1].", ["[1] Auteur, Titre, 2020.", "[2] Autre, Livre, 2019."])
        body, refs = ugs_text.split_body_and_references(pages)
        self.assertEqual(len(refs), 2)
        self.assertNotIn("Auteur", body)


class TestCitationNumbers(unittest.TestCase):
    def test_single_list_and_range(self):
        text = "a [1]. b [2, 4]. c [6-8]. d [10]–[11]."
        self.assertEqual(rt.citation_numbers(text, 50), {1, 2, 4, 6, 7, 8, 10, 11})

    def test_a_huge_range_keeps_its_two_ends_only(self):
        self.assertEqual(rt.citation_numbers("x [1-9000].", 50), {1, 9000})

    def test_a_bracket_with_words_is_not_a_citation(self):
        self.assertEqual(rt.citation_numbers("voir [Figure 3] et [a].", 50), set())


class TestTable(unittest.TestCase):
    def test_every_listed_reference_has_a_cited_flag(self):
        refs = [{"page": 5, "text": "[1] A"}, {"page": 5, "text": "[2] B"}, {"page": 6, "text": "[3] C"}]
        table = rt.build_table(refs, "texte [1]. autre [3]. ailleurs [7].", 50)
        self.assertEqual([(row["number"], row["cited"]) for row in table["rows"]], [(1, True), (2, False), (3, True)])
        self.assertEqual(table["uncited"], [2])
        self.assertEqual(table["unlisted"], [7])
        self.assertEqual(table["listed"], 3)

    def test_an_entry_with_a_bullet_before_its_number_is_numbered(self):
        self.assertEqual(rt.reference_number("- [12] Auteur, Titre."), 12)
        self.assertEqual(rt.reference_number("3. Auteur, Titre."), 3)
        self.assertIsNone(rt.reference_number("**==> picture 1 <==**"))

    def test_in_a_numbered_list_the_entries_without_number_are_artifacts(self):
        refs = [{"page": 5, "text": "- [1] A"}, {"page": 5, "text": "- [2] B"}, {"page": 5, "text": "- [3] C"},
                {"page": 6, "text": "||pied de page"}]
        table = rt.build_table(refs, "texte [1].", 50)
        self.assertEqual((table["listed"], table["artifacts"], table["unnumbered"]), (3, 1, 0))
        self.assertEqual(table["uncited"], [2, 3])

    def test_a_list_with_no_number_counts_every_entry_as_unnumbered(self):
        refs = [{"page": 5, "text": "Auteur A, 2020"}, {"page": 5, "text": "Auteur B, 2021"}]
        table = rt.build_table(refs, "texte (Auteur A, 2020).", 50)
        self.assertEqual((table["listed"], table["unnumbered"], table["artifacts"]), (2, 2, 0))


class TestElementVerdicts(unittest.TestCase):
    def test_everything_cited_and_well_placed_is_present_for_both(self):
        pages = _pages("Le premier fait est bien établi [1]. Le second fait est aussi connu [2].", ["[1] A", "[2] B"])
        verdicts = rt.element_verdicts(pages, "fr", SETTINGS, ["et al."])
        self.assertEqual(verdicts[rt.CITATION_IN_TEXT]["verdict"], "present")
        self.assertEqual(verdicts[rt.REFERENCE_PRESENTATION]["verdict"], "present")

    def test_one_uncited_of_two_is_partial_and_most_uncited_is_absent(self):
        pages = _pages("Le premier fait est bien établi [1].", ["[1] A", "[2] B"])
        self.assertEqual(rt.element_verdicts(pages, "fr", SETTINGS, [])[rt.CITATION_IN_TEXT]["verdict"], "partial")
        pages = _pages("Le premier fait est bien établi [1].", ["[1] A", "[2] B", "[3] C", "[4] D"])
        self.assertEqual(rt.element_verdicts(pages, "fr", SETTINGS, [])[rt.CITATION_IN_TEXT]["verdict"], "absent")

    def test_a_reference_cited_only_outside_a_sentence_lowers_the_in_text_element(self):
        pages = _pages("Le modèle suit la loi décrite en détail [1].\n\n[2]", ["[1] A", "[2] B"])
        result = rt.element_verdicts(pages, "fr", SETTINGS, [])[rt.CITATION_IN_TEXT]
        self.assertEqual((result["no_sentence"], result["verdict"]), (1, "partial"))

    def test_a_citation_after_the_period_lowers_the_presentation(self):
        pages = _pages("Le premier fait est connu. [1] Le second fait est connu aussi. [2] Fin de la phrase ici.",
                       ["[1] A", "[2] B"])
        result = rt.element_verdicts(pages, "fr", SETTINGS, [])
        self.assertEqual(result[rt.CITATION_IN_TEXT]["verdict"], "present")
        self.assertIn(result[rt.REFERENCE_PRESENTATION]["verdict"], ("partial", "absent"))
        self.assertEqual(result[rt.REFERENCE_PRESENTATION]["misplaced"], 2)

    def test_no_reference_list_gives_no_script_verdict(self):
        self.assertEqual(rt.element_verdicts(["Un texte sans liste [1]."], "fr", SETTINGS, []), {})

    def test_the_verdicts_carry_counts_never_text(self):
        pages = _pages("Le premier fait est bien établi [1].", ["[1] Auteur secret", "[2] Autre"])
        result = rt.element_verdicts(pages, "fr", SETTINGS, [])
        self.assertNotIn("secret", repr(result))


class TestTableDocument(unittest.TestCase):
    def test_the_document_holds_one_row_per_reference_with_its_cited_flag_and_no_text(self):
        pages = _pages("Le premier fait est bien établi [1].", ["[1] Auteur secret", "[2] Autre"])
        doc = rt.table_document(pages, SETTINGS)
        self.assertEqual([(r["number"], r["cited"]) for r in doc["rows"]], [(1, True), (2, False)])
        self.assertNotIn("secret", repr(doc))

    def test_no_list_gives_no_document(self):
        self.assertIsNone(rt.table_document(["Un texte [1]."], SETTINGS))


class TestMatchScriptElement(unittest.TestCase):
    MARKERS = {rt.CITATION_IN_TEXT: ["citation dans le texte"], rt.REFERENCE_PRESENTATION: ["presentation adequate des references"]}

    def test_an_element_name_is_matched_without_case_or_accents(self):
        self.assertEqual(rt.match_script_element("Citation dans le texte adéquate", self.MARKERS), rt.CITATION_IN_TEXT)
        self.assertEqual(rt.match_script_element("Présentation adéquate des références", self.MARKERS),
                         rt.REFERENCE_PRESENTATION)

    def test_another_element_is_not_matched(self):
        self.assertIsNone(rt.match_script_element("Schéma clair", self.MARKERS))
        self.assertIsNone(rt.match_script_element(None, self.MARKERS))

    def test_the_shipped_markers_load_for_both_languages(self):
        for language in ("fr", "en"):
            markers = rt.load_markers(language)
            self.assertTrue(markers[rt.CITATION_IN_TEXT])
            self.assertTrue(markers[rt.REFERENCE_PRESENTATION])

    def test_a_missing_language_is_a_named_error(self):
        with self.assertRaises(rt.ReferenceTableError):
            rt.load_markers("de")


class TestShippedSettings(unittest.TestCase):
    def test_the_settings_load_with_their_provenance(self):
        settings = rt.load_settings()
        self.assertGreater(settings["max_range_span"], 0)
        self.assertGreaterEqual(settings["min_sentence_words"], 1)
        self.assertTrue(0 < settings["partial_max_share"] < 1)


class TestNumberedReferencesAreCitedByNumber(unittest.TestCase):
    def test_a_numbered_entry_is_cited_when_its_number_is_in_the_text(self):
        patterns = []
        results = ref_check.check_all(["[1] Auteur, Titre.", "[2] Autre, Livre."], "Le premier fait est bien établi [1].", patterns, None, 1.0, 0)
        self.assertEqual([item["cited"] for item in results], [True, False])


if __name__ == "__main__":
    unittest.main()
