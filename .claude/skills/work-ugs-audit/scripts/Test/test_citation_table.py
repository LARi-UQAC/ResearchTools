# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
Tests of sentence_split and citation_table (2026-12-08, owner order after R01 item I11): every reference, figure and
table of a report must be cited in the text, and at least one of its citations must stand in a sentence. One
calculation serves the three kinds, and the annex prints one validation table per kind. Fictitious text only (R34).
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sentence_split as ss
import citation_table as ct
import crossref_checks

ABBREVIATIONS = ["et al.", "al.", "etc.", "p.", "fig.", "vol.", "no."]
MARKERS = {"figure_prefixes": ["Figure", "Fig."], "table_prefixes": ["Tableau", "Table"]}


def _element(kind, title):
    return {"element_type": kind, "title": {"text": title}, "page": 1}


class TestSplitSentences(unittest.TestCase):
    def test_a_text_is_cut_at_the_sentence_ends(self):
        out = ss.split_sentences("Le montage est simple. Il fonctionne bien! Pourquoi donc?", ABBREVIATIONS)
        self.assertEqual(len(out), 3)

    def test_a_figure_number_or_an_appendix_letter_before_the_period_ends_the_sentence(self):
        out = ss.split_sentences("Le montage est montré à la Figure 1. Voir aussi l'annexe A. La suite arrive.", ABBREVIATIONS)
        self.assertEqual(len(out), 3)

    def test_an_abbreviation_does_not_end_a_sentence(self):
        out = ss.split_sentences("Selon Dupont et al. le résultat tient [3]. Voir la fig. 2 pour la suite.", ABBREVIATIONS)
        self.assertEqual(len(out), 2)

    def test_a_decimal_number_does_not_end_a_sentence(self):
        self.assertEqual(len(ss.split_sentences("La valeur est 3.5 volts selon le fabricant.", ABBREVIATIONS)), 1)

    def test_a_sentence_needs_the_minimum_of_words(self):
        self.assertFalse(ss.is_adequate("Voir Figure 3", 4))
        self.assertTrue(ss.is_adequate("Le montage est présenté à la Figure 3.", 4))

    def test_body_sentences_skip_table_rows_headings_and_picture_marks(self):
        text = "## **3 Titre**\n|a|b|\n**==> picture 1 <==**\nUn paragraphe sur\ndeux lignes complet.\n\nAutre phrase ici donc."
        out = ss.body_sentences(text, ABBREVIATIONS)
        self.assertEqual(out, ["Un paragraphe sur deux lignes complet.", "Autre phrase ici donc."])


class TestBuild(unittest.TestCase):
    def _build(self, body, refs=None, elements=None, min_words=4):
        pages = [body] + (["## **10 Références**\n" + "\n".join(refs)] if refs else [])
        prepared = crossref_checks.prepared_pages(pages, elements or [], [])
        return ct.build(prepared, elements or [], MARKERS, ABBREVIATIONS, min_words,
                        {"partial_max_share": 0.5, "max_range_span": 50, "max_number": 1000})

    def test_a_reference_in_a_sentence_is_adequate(self):
        doc = self._build("Le modèle suit la loi décrite [1]. Un autre fait est connu [2].", ["[1] A", "[2] B"])
        rows = doc["kinds"]["reference"]["rows"]
        self.assertEqual([(r["number"], r["count"], r["adequate"]) for r in rows], [("1", 1, True), ("2", 1, True)])
        self.assertIs(doc["all_adequate"], True)

    def test_a_reference_never_cited_is_flagged(self):
        doc = self._build("Le modèle suit la loi décrite [1].", ["[1] A", "[2] B"])
        rows = doc["kinds"]["reference"]["rows"]
        self.assertEqual((rows[1]["count"], rows[1]["adequate"]), (0, False))
        self.assertIs(doc["all_adequate"], False)

    def test_a_citation_alone_on_its_line_is_cited_but_has_no_sentence(self):
        doc = self._build("[1]\n\nLe modèle suit la loi décrite.", ["[1] A"])
        row = doc["kinds"]["reference"]["rows"][0]
        self.assertEqual((row["count"], row["adequate"]), (1, False))
        self.assertIs(doc["all_adequate"], False)

    def test_one_good_sentence_is_enough_whichever_it_is(self):
        doc = self._build("Voir [1].\n\nLe modèle suit la loi décrite en détail [1].", ["[1] A"])
        self.assertTrue(doc["kinds"]["reference"]["rows"][0]["adequate"])

    def test_a_cited_number_missing_from_the_list_is_reported(self):
        doc = self._build("Le modèle suit la loi décrite [1]. Un fait de plus est connu [5].", ["[1] A"])
        self.assertEqual(doc["kinds"]["reference"]["unlisted"], ["5"])
        self.assertIs(doc["all_adequate"], False)

    def test_figures_and_tables_are_checked_with_the_same_rule(self):
        elements = [_element("figure", "Figure 1 - Montage"), _element("figure", "Figure 2 - Courbe"),
                    _element("table", "Tableau 1 - Valeurs")]
        body = ("Le montage complet est présenté à la Figure 1. Voir Figure 2\n\n"
                "Figure 1 - Montage\n\nLes valeurs mesurées sont données au Tableau 1.")
        doc = self._build(body, None, elements)
        figures = doc["kinds"]["figure"]["rows"]
        self.assertEqual([(r["number"], r["count"], r["adequate"]) for r in figures], [("1", 1, True), ("2", 1, False)])
        tables = doc["kinds"]["table"]["rows"]
        self.assertEqual([(r["number"], r["adequate"]) for r in tables], [("1", True)])
        self.assertIs(doc["all_adequate"], False)

    def test_the_title_line_is_not_a_citation(self):
        elements = [_element("figure", "Figure 1 - Montage")]
        doc = self._build("Le texte ne parle pas du schéma.\n\nFigure 1 - Montage", None, elements)
        self.assertEqual(doc["kinds"]["figure"]["rows"][0]["count"], 0)

    def test_the_document_holds_numbers_and_flags_never_text(self):
        doc = self._build("Le modèle secret suit la loi décrite [1].", ["[1] Auteur secret"])
        self.assertNotIn("secret", repr(doc))

    def test_nothing_to_validate_gives_no_verdict(self):
        doc = self._build("Un texte sans citation ni liste.")
        self.assertIsNone(doc["all_adequate"])


class TestCaptionIsNotACitation(unittest.TestCase):
    def test_a_bold_caption_with_a_period_is_not_a_citation(self):
        elements = [_element("figure", "Figure 1 - Montage")]
        pages = ["**Figure 1. Montage du banc complet.**\n\nLe texte ne parle pas du schéma du tout."]
        doc = ct.build(crossref_checks.prepared_pages(pages, elements, []), elements, MARKERS, ABBREVIATIONS, 4,
                       {"partial_max_share": 0.5, "max_range_span": 50, "max_number": 1000})
        self.assertEqual(doc["kinds"]["figure"]["rows"][0]["count"], 0)

    def test_a_body_sentence_that_starts_with_the_figure_is_a_citation(self):
        elements = [_element("figure", "Figure 1 - Montage")]
        pages = ["Figure 1 montre le montage complet du banc d'essai utilisé."]
        doc = ct.build(crossref_checks.prepared_pages(pages, elements, []), elements, MARKERS, ABBREVIATIONS, 4,
                       {"partial_max_share": 0.5, "max_range_span": 50, "max_number": 1000})
        row = doc["kinds"]["figure"]["rows"][0]
        self.assertEqual((row["count"], row["adequate"]), (1, True))


class TestReferencesInCaptionsAndTableCells(unittest.TestCase):
    """2026-12-08, owner validation on R01: a reference cited in a figure caption or in a table cell is cited."""

    def _doc(self, body, refs, elements=None):
        pages = [body, "## **10 Références**\n" + "\n".join(refs)]
        prepared = crossref_checks.prepared_pages(pages, elements or [], [])
        return ct.build(prepared, elements or [], MARKERS, ABBREVIATIONS, 4,
                        {"partial_max_share": 0.5, "max_range_span": 50, "max_number": 1000})

    def test_a_reference_in_a_figure_caption_is_cited(self):
        elements = [_element("figure", "Figure 1. Composantes d'un système complet [1].")]
        body = "**Figure 1. Composantes d'un système complet [1].**\n\nLe texte ne parle de rien d'autre ici."
        row = self._doc(body, ["[1] A"], elements)["kinds"]["reference"]["rows"][0]
        self.assertEqual(row["count"], 1)
        self.assertEqual(row["text"], "yes")

    def test_a_reference_in_a_table_cell_is_cited_but_the_text_is_unclear(self):
        body = "|Durée|Valeur|\n|---|---|\n|Formation|2 h/mois/groupe[12]|"
        row = self._doc(body, ["[12] A"])["kinds"]["reference"]["rows"][0]
        self.assertEqual((row["count"], row["text"]), (1, "unclear"))

    def test_the_figure_rows_still_skip_the_caption_and_the_table_rows(self):
        elements = [_element("figure", "Figure 1. Composantes d'un système complet [1].")]
        body = "**Figure 1. Composantes d'un système complet [1].**\n\n|Voir la Figure 1 en détail dans le texte|x|"
        row = self._doc(body, ["[1] A"], elements)["kinds"]["figure"]["rows"][0]
        self.assertEqual(row["count"], 0)


class TestThreeValuedText(unittest.TestCase):
    """The owner: Non is reserved for a complete absence of presentation, judged by the local model. The script says
    Oui or - (unclear)."""

    def _doc(self, body, model=None):
        elements = [_element("figure", "Figure 1 - Montage"), _element("figure", "Figure 2 - Courbe")]
        pages = crossref_checks.prepared_pages([body], elements, [])
        return ct.build(pages, elements, MARKERS, ABBREVIATIONS, 4,
                        {"partial_max_share": 0.5, "max_range_span": 50, "max_number": 1000}, model)

    def test_a_figure_never_named_in_the_text_is_unclear_not_no(self):
        doc = self._doc("La figure ci-dessous montre le montage complet du banc d'essai.")
        self.assertEqual([r["text"] for r in doc["kinds"]["figure"]["rows"]], ["unclear", "unclear"])
        self.assertEqual(doc["answer"], "unclear")

    def test_the_model_says_no_only_when_it_judged_a_complete_absence(self):
        doc = self._doc("Le texte ne dit rien.", {"figure": {"1": "fail", "2": "pass"}})
        self.assertEqual([r["text"] for r in doc["kinds"]["figure"]["rows"]], ["no", "yes"])
        self.assertEqual(doc["answer"], "no")

    def test_a_numbered_sentence_wins_over_the_model(self):
        doc = self._doc("Le montage complet est présenté à la Figure 1 du rapport.", {"figure": {"1": "fail"}})
        self.assertEqual(doc["kinds"]["figure"]["rows"][0]["text"], "yes")

    def test_a_model_answer_that_is_not_pass_or_fail_is_ignored(self):
        doc = self._doc("Le texte ne dit rien.", {"figure": {"1": "not_run", "2": "not_applicable"}})
        self.assertEqual([r["text"] for r in doc["kinds"]["figure"]["rows"]], ["unclear", "unclear"])

    def test_every_row_yes_gives_the_answer_yes(self):
        doc = self._doc("Le montage complet est présenté à la Figure 1 du rapport. "
                        "La courbe mesurée est donnée à la Figure 2 ici.")
        self.assertEqual(doc["answer"], "yes")
        self.assertIs(doc["all_adequate"], True)


class TestOldCitedCheckUsesTheCaptionRule(unittest.TestCase):
    """The figures_cited check and the annex table must never disagree about a caption."""

    def test_the_cited_numbers_leave_out_the_captions(self):
        pages = ["**Figure 1. Montage du banc complet.**\n\nLe texte parle de la Figure 2 en détail."]
        prefixes = MARKERS["figure_prefixes"]
        self.assertEqual(crossref_checks.cited_numbers(pages, prefixes, 1000), {(1,), (2,)})
        is_caption = crossref_checks.caption_line_test(MARKERS)
        self.assertEqual(crossref_checks.cited_numbers(pages, prefixes, 1000, is_caption), {(2,)})


class TestFrontMatterIsNotCitation(unittest.TestCase):
    """Measured 2026-12-08 on R01: the list of figures, one line of 3000 characters, counted as a citation of every
    figure. The pages before the body are never searched."""

    def test_a_list_of_figures_before_the_body_is_not_a_citation(self):
        import ugs_assemble
        elements = [_element("figure", "Figure 1 - Montage")]
        pages = ["Le sommaire cite la Figure 1 dans une phrase complète.",
                 "Le texte du corps ne parle pas du schéma du tout."]
        before = ugs_assemble.citation_tables_document(pages, elements, [], "fr", 1)
        after = ugs_assemble.citation_tables_document(pages, elements, [], "fr", 2)
        self.assertEqual(before["kinds"]["figure"]["rows"][0]["count"], 1)
        self.assertEqual(after["kinds"]["figure"]["rows"][0]["count"], 0)


class TestShippedSetting(unittest.TestCase):
    def test_the_minimum_of_words_loads_with_its_provenance(self):
        self.assertGreaterEqual(ct.load_min_words(), 1)

    def test_a_bad_value_is_a_named_error(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cfg.json"
            path.write_text(json.dumps({"checks.min_sentence_words": {"value": 0, "provenance": "x"}}), encoding="utf-8")
            with self.assertRaises(ct.CitationTableError):
                ct.load_min_words(path)


if __name__ == "__main__":
    unittest.main()
