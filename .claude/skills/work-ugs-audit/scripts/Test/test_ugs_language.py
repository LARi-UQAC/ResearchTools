# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

# Add parent folder to sys.path to import the module under test
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ugs_language
from ugs_bridge import NotRun
from ugs_text import StepContext


class FakeCall:
    """
    Purpose: Simulate a model call.
    """
    def __init__(self, responses: List[Any]):
        self.responses = responses
        self.calls = []

    def __call__(self, prompt: str, schema: Dict[str, Any], images: Optional[List[str]] = None) -> Any:
        self.calls.append(prompt)
        if not self.responses:
            raise NotRun("unreachable", "No response left")
        resp = self.responses.pop(0)
        if isinstance(resp, Exception):
            raise resp
        return resp


def make_ctx(retries: int = 2) -> StepContext:
    return StepContext(
        prompts={"language": "Prompt {{LANGUAGE_TABLE}} {{SECTION}} {{LANGUAGE_OF_REPORT}}"},
        schemas={"language": {}},
        levels={},
        window_tokens=1000,
        reserve_tokens=100,
        count=lambda x: 1,
        grade_retries=retries,
        audit_retries=0,
        min_word_len=3
    )


class TestLoadTable(unittest.TestCase):
    def setUp(self):
        # A folder of its own per test, never `./tmp_test_data` of the current folder: two copies of this suite run at
        # the same time (the test runner runs suites side by side) shared that folder and deleted each other's file.
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="ugs-language-"))
        self.table_path = self.tmp_dir / "table.json"

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_load_table_keeps_the_undergraduate_scope_entries_only(self):
        # Plan 42 part B: a student report is judged with the six classes O, G, V, S, P, C, never with the codes of the
        # research auditors (scope both or research), which the shared table keeps for them.
        data = {
            "entries": [
                {"code": "SP", "scope": "both", "label_fr": "Ortho", "label_en": "Spelling"},
                {"code": "AV", "scope": "research", "label_fr": "Voix", "label_en": "Voice"},
                {"code": "O", "scope": "undergraduate", "label_fr": "Orthographe d'usage", "label_en": "Usage spelling"},
            ]
        }
        self.table_path.write_text(__import__('json').dumps(data))
        entries = ugs_language.load_table(self.table_path)
        self.assertEqual([e["code"] for e in entries], ["O"])

    def test_load_table_names_a_missing_key(self):
        data = {"wrong_key": []}
        self.table_path.write_text(__import__('json').dumps(data))
        with self.assertRaises(ValueError) as ctx:
            ugs_language.load_table(self.table_path)
        self.assertIn("entries", str(ctx.exception))


class TestTableText(unittest.TestCase):
    def test_table_text_uses_the_report_language(self):
        entries = [
            {"code": "SP", "label_fr": "Ortho", "label_en": "Spelling", "severity": "minor"},
            {"code": "AV", "label_fr": "Voix", "label_en": "Voice", "severity": "major"}
        ]
        text_fr = ugs_language.table_text(entries, "fr")
        self.assertIn("SP - Ortho - minor", text_fr)
        self.assertIn("AV - Voix - major", text_fr)
        
        text_en = ugs_language.table_text(entries, "en")
        self.assertIn("SP - Spelling - minor", text_en)
        self.assertIn("AV - Voice - major", text_en)


class TestLanguageReport(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()
        self.entries = [
            {"code": "SP", "label_fr": "Ortho", "label_en": "Spelling", "severity": "minor"}
        ]
        self.pages = [
            "The cat sat on the mat.",
            "A page with an error: recieve is wrong."
        ]

    def test_a_valid_finding_becomes_a_language_annotation(self):
        response = {
            "findings": [
                {
                    "code": "SP",
                    "quote": "recieve",
                    "proposed": "receive",
                    "reason": "Spelling"
                }
            ]
        }
        call = FakeCall([response])
        
        # The call is made for each non-blank page. 
        # Page 1: no finding. Page 2: finding.
        # We need to provide responses for both pages if the code calls for both.
        # The plan says "one grader call per page whose text is not blank".
        # So we need 2 responses.
        call.responses.insert(0, {"findings": []}) 
        
        result = ugs_language.language_report(self.pages, call, self.ctx, self.entries, "en")
        
        self.assertEqual(len(result["annotations"]), 1)
        ann = result["annotations"][0]
        self.assertEqual(ann["page"], 2)
        self.assertEqual(ann["code"], "SP")
        self.assertEqual(ann["quote"], "recieve")
        self.assertEqual(ann["comment"], "receive - Spelling")
        self.assertEqual(result["rejected"], 0)
        self.assertEqual(result["not_run"], [])

    def test_unknown_code_is_rejected_and_counted(self):
        response_page1 = {"findings": []}
        response_page2 = {
            "findings": [
                {
                    "code": "UNKNOWN",
                    "quote": "recieve",
                    "proposed": "receive",
                    "reason": "Bad code"
                }
            ]
        }
        call = FakeCall([response_page2, response_page1])
        result = ugs_language.language_report(self.pages, call, self.ctx, self.entries, "en")
        self.assertEqual(result["rejected"], 1)
        self.assertEqual(len(result["annotations"]), 0)

    def test_quote_not_on_the_page_is_rejected_and_counted(self):
        response_page1 = {"findings": []}
        response_page2 = {
            "findings": [
                {
                    "code": "SP",
                    "quote": "not_in_text",
                    "proposed": "fix",
                    "reason": "Missing"
                }
            ]
        }
        call = FakeCall([response_page2, response_page1])
        result = ugs_language.language_report(self.pages, call, self.ctx, self.entries, "en")
        self.assertEqual(result["rejected"], 1)
        self.assertEqual(len(result["annotations"]), 0)

    def test_accented_quote_with_a_typographic_apostrophe_is_accepted(self):
        # The page has a straight apostrophe, the quote a typographic one, in the same case
        pages = ["Voici l'erreur dans le texte."]
        response = {
            "findings": [
                {
                    "code": "SP",
                    "quote": "l’erreur", # Typographic apostrophe
                    "proposed": "la faute",
                    "reason": "Typo"
                }
            ]
        }
        call = FakeCall([response])
        result = ugs_language.language_report(pages, call, self.ctx, self.entries, "fr")
        self.assertEqual(len(result["annotations"]), 1)
        self.assertEqual(result["rejected"], 0)

    def test_blank_page_makes_no_call(self):
        pages = ["", "Valid page"]
        response_valid = {"findings": []}
        call = FakeCall([response_valid])
        result = ugs_language.language_report(pages, call, self.ctx, self.entries, "en")
        self.assertEqual(len(call.calls), 1) # Only one call for the non-blank page

    def test_a_failed_page_is_listed_and_the_others_still_run(self):
        pages = ["Page 1", "Page 2"]
        # Page 1 fails with unreachable (not retryable)
        # Page 2 succeeds
        call = FakeCall([
            NotRun("unreachable", "Server down"),
            {"findings": []}
        ])
        with self.assertRaises(NotRun):
            ugs_language.language_report(pages, call, self.ctx, self.entries, "en")
            
        # Now test retryable failure
        call2 = FakeCall([
            NotRun("unparsable", "Bad JSON"),
            NotRun("unparsable", "Bad JSON"),
            NotRun("unparsable", "Bad JSON"), # 3 attempts (1 + 2 retries)
            {"findings": []}
        ])
        result = ugs_language.language_report(pages, call2, self.ctx, self.entries, "en")
        self.assertIn(1, result["not_run"])
        self.assertEqual(len(result["annotations"]), 0)
        # Page 2 should still have run
        self.assertEqual(len(call2.calls), 4) # 3 for page 1, 1 for page 2

    def test_duplicate_finding_is_kept_once(self):
        pages = ["Error here"]
        response = {
            "findings": [
                {"code": "SP", "quote": "Error", "proposed": "Err", "reason": "1"},
                {"code": "SP", "quote": "Error", "proposed": "Err", "reason": "2"}
            ]
        }
        call = FakeCall([response])
        result = ugs_language.language_report(pages, call, self.ctx, self.entries, "en")
        self.assertEqual(len(result["annotations"]), 1)

    def test_unreachable_propagates(self):
        pages = ["Page"]
        call = FakeCall([NotRun("unreachable", "Down")])
        with self.assertRaises(NotRun):
            ugs_language.language_report(pages, call, self.ctx, self.entries, "en")

    def test_comment_without_a_proposal_is_the_reason_alone(self):
        pages = ["Error"]
        response = {
            "findings": [
                {"code": "SP", "quote": "Error", "proposed": "", "reason": "Just reason"}
            ]
        }
        call = FakeCall([response])
        result = ugs_language.language_report(pages, call, self.ctx, self.entries, "en")
        self.assertEqual(result["annotations"][0]["comment"], "Just reason")


class TestPageModes(unittest.TestCase):
    """Issue 126 plan 16 N3: a front page is judged by its mode (none, spelling_only, full); fictitious text (R34)."""

    def setUp(self):
        self.ctx = make_ctx()
        self.entries = [
            {"code": "SP", "label_fr": "Ortho", "label_en": "Spelling", "severity": "minor"},
            {"code": "G", "label_fr": "Gram", "label_en": "Grammar", "severity": "minor"},
        ]
        self.pages = [
            "Cover text with a cover word.",
            "A page with an error: recieve is wrong, the cat sat.",
        ]
        self.spelling = {"code": "SP", "quote": "recieve", "proposed": "receive", "reason": "Spelling"}
        self.grammar = {"code": "G", "quote": "is wrong", "proposed": "is incorrect", "reason": "Grammar"}

    def test_page_of_mode_none_is_not_sent(self):
        call = FakeCall([{"findings": [self.spelling]}])
        result = ugs_language.language_report(self.pages, call, self.ctx, self.entries, "en", page_modes={1: "none"})
        self.assertEqual(len(call.calls), 1)
        self.assertFalse(any("Cover text" in prompt for prompt in call.calls))
        self.assertEqual([a["page"] for a in result["annotations"]], [2])

    def test_spelling_only_page_keeps_only_spelling(self):
        call = FakeCall([{"findings": []}, {"findings": [self.spelling, self.grammar]}])
        result = ugs_language.language_report(self.pages, call, self.ctx, self.entries, "en",
                                              page_modes={2: "spelling_only"})
        self.assertEqual([a["code"] for a in result["annotations"]], ["SP"])

    def test_dropped_scope_counts_the_non_spelling_findings(self):
        """Review round 1 M1 (Issue 126): the findings dropped on a spelling-only page are counted in the result."""
        call = FakeCall([{"findings": []}, {"findings": [self.spelling, self.grammar]}])
        result = ugs_language.language_report(self.pages, call, self.ctx, self.entries, "en",
                                              page_modes={2: "spelling_only"})
        self.assertEqual(result["dropped_scope"], 1)
        self.assertEqual([a["code"] for a in result["annotations"]], ["SP"])

    def test_no_map_is_unchanged(self):
        call = FakeCall([{"findings": []}, {"findings": [self.spelling, self.grammar]}])
        result = ugs_language.language_report(self.pages, call, self.ctx, self.entries, "en")
        self.assertEqual(sorted(a["code"] for a in result["annotations"]), ["G", "SP"])

    def test_unknown_mode_is_named_error_before_any_call(self):
        call = FakeCall([])
        with self.assertRaises(ValueError) as ctx:
            ugs_language.language_report(self.pages, call, self.ctx, self.entries, "en", page_modes={2: "judge"})
        self.assertIn("judge", str(ctx.exception))
        self.assertEqual(call.calls, [])


class TestSpellingGuard(unittest.TestCase):
    """N1 cause b: a spelling finding of a correct word (both reform spellings, or quote equal to proposal) is refused."""

    CODES = {"SP", "AG"}

    def _record(self, findings, page_text, accepted=None):
        from ugs_language import _answer_record
        accepted_set = {"règlementation", "réglementation"} if accepted is None else accepted
        return _answer_record({"findings": findings}, 1, page_text, self.CODES, "SP", accepted_set)

    def test_finding_equal_to_its_quote_is_rejected(self):
        finding = {"code": "SP", "quote": "Normes", "proposed": "normes", "reason": "fictitious"}
        rec = self._record([dict(finding, proposed="Normes")], "Normes, standards and rules.", accepted=set())
        self.assertEqual(rec["annotations"], [])
        self.assertEqual(rec["rejected_correct"], 1)

    def test_accepted_variant_is_not_a_spelling_fault(self):
        finding = {"code": "SP", "quote": "règlementation", "proposed": "réglementation", "reason": "fictitious"}
        rec = self._record([finding], "2.2.3 Normes et règlementation, fictitious page.")
        self.assertEqual(rec["annotations"], [])
        self.assertEqual(rec["rejected_correct"], 1)

    def test_real_fault_still_reported(self):
        finding = {"code": "SP", "quote": "la chevaux", "proposed": "les chevaux", "reason": "fictitious"}
        rec = self._record([finding], "Il y a la chevaux dans le champ.")
        self.assertEqual(len(rec["annotations"]), 1)
        self.assertEqual(rec["rejected_correct"], 0)

    def test_rejected_correct_is_counted_and_summed(self):
        from ugs_language import _result
        bad = {"code": "SP", "quote": "règlementation", "proposed": "réglementation", "reason": "fictitious"}
        rec = self._record([bad, bad], "Une règlementation fictive.")
        self.assertEqual(rec["rejected_correct"], 2)
        result = _result({1: rec, 2: dict(rec, rejected_correct=3)})
        self.assertEqual(result["rejected_correct"], 5)

    def test_accepted_list_comes_with_provenance(self):
        from ugs_language import load_accepted, ACCEPTED_SPELLINGS_PATH
        accepted = load_accepted("fr", ACCEPTED_SPELLINGS_PATH)
        self.assertIn("règlementation", accepted)
        self.assertIn("réglementation", accepted)

    def test_real_fault_in_an_accepted_word_quote_is_reported(self):
        """N1: an accepted word in the quote does not hide a real fault next to it (obligatoir is not a reform pair)."""
        finding = {"code": "SP", "quote": "règlementation obligatoir", "proposed": "réglementation obligatoire",
                   "reason": "fictitious"}
        rec = self._record([finding], "Une règlementation obligatoir fictive.")
        self.assertEqual(len(rec["annotations"]), 1)
        self.assertEqual(rec["rejected_correct"], 0)

    def test_capitalised_accepted_word_is_refused(self):
        """F3: a capitalised accepted spelling at the start of a sentence is the same word."""
        finding = {"code": "SP", "quote": "Règlementation", "proposed": "Réglementation", "reason": "fictitious"}
        rec = self._record([finding], "Règlementation des fictives règles.")
        self.assertEqual(rec["annotations"], [])
        self.assertEqual(rec["rejected_correct"], 1)

    def test_accepted_word_inside_a_multi_word_quote_is_refused(self):
        """F3: an accepted word of a multi-word quote is recognised (la règlementation)."""
        finding = {"code": "SP", "quote": "la règlementation", "proposed": "la réglementation", "reason": "fictitious"}
        rec = self._record([finding], "Voir la règlementation fictive.")
        self.assertEqual(rec["annotations"], [])
        self.assertEqual(rec["rejected_correct"], 1)

    def test_plural_accepted_forms_are_data(self):
        from ugs_language import load_accepted, ACCEPTED_SPELLINGS_PATH
        accepted = load_accepted("fr", ACCEPTED_SPELLINGS_PATH)
        self.assertIn("règlementations", accepted)
        self.assertIn("réglementations", accepted)

    def test_missing_language_in_accepted_file_is_named(self):
        from ugs_language import load_accepted, LanguageDataError
        path = Path(tempfile.mkdtemp()) / "accepted_spellings.json"
        path.write_text('{"fr": {"value": [], "provenance": "t"}}', encoding="utf-8")
        with self.assertRaises(LanguageDataError) as ctx:
            load_accepted("en", path)
        self.assertIn("en", str(ctx.exception))
        self.assertIn("accepted_spellings.json", str(ctx.exception))

    def test_spelling_code_is_read_from_the_categories(self):
        from ugs_language import spelling_code
        self.assertEqual(spelling_code(), "SP")


class TestCommentLanguage(unittest.TestCase):
    """Plan 22 task 1 (R01 case 3): a comment written in another language than the report is replaced by the label of
    its code in the report language; a short or undecidable comment is kept as written. Fictitious text only (R34)."""

    CODES = {"SP"}
    LABELS = {"SP": "Orthographe"}
    PAGE = "Le chat dort sur le tapis de la maison. Le chien mange."

    @classmethod
    def setUpClass(cls):
        from ugs_text import load_hints
        cls.hints = load_hints(ugs_language.ASSETS_DIR / "language_hints.json")

    def _record(self, findings, report="fr", min_words=6, hints=None):
        return ugs_language._answer_record({"findings": findings}, 1, self.PAGE, self.CODES, None, None,
                                           report_language=report, labels=self.LABELS,
                                           hints=hints or self.hints, min_words=min_words)

    @staticmethod
    def _finding(quote, proposed, reason):
        return {"code": "SP", "quote": quote, "proposed": proposed, "reason": reason}

    def test_an_english_comment_in_a_french_report_is_replaced_by_the_label(self):
        record = self._record([self._finding("chat", "chats",
                                             "The plural form is wrong in this sentence of the report.")])
        self.assertEqual(record["annotations"][0]["comment"], "Orthographe")
        self.assertEqual(record["comment_language_replaced"], 1)

    def test_a_french_comment_is_kept(self):
        reason = "Le pluriel est faux dans cette phrase du rapport."
        record = self._record([self._finding("chat", "chats", reason)])
        self.assertEqual(record["annotations"][0]["comment"], f"chats - {reason}")
        self.assertEqual(record["comment_language_replaced"], 0)

    def test_a_short_comment_is_kept(self):
        record = self._record([self._finding("chat", "chats", "Wrong plural form")], min_words=6)
        self.assertEqual(record["annotations"][0]["comment"], "chats - Wrong plural form")
        self.assertEqual(record["comment_language_replaced"], 0)

    def test_an_undecidable_comment_is_kept(self):
        record = self._record([self._finding("chat", "chats", "xq zv wk pj tn bb cc dd")])
        self.assertEqual(record["annotations"][0]["comment"], "chats - xq zv wk pj tn bb cc dd")
        self.assertEqual(record["comment_language_replaced"], 0)

    def test_the_replacements_are_counted(self):
        record = self._record([
            self._finding("chat", "chats", "The plural form is wrong in this sentence of the report."),
            self._finding("dort", "dorment", "The verb agreement is wrong in this sentence of the report."),
        ])
        self.assertEqual(record["comment_language_replaced"], 2)
        self.assertEqual([a["comment"] for a in record["annotations"]], ["Orthographe", "Orthographe"])

    def test_without_a_report_language_nothing_is_checked(self):
        record = ugs_language._answer_record(
            {"findings": [self._finding("chat", "chats", "The plural form is wrong in this sentence.")]},
            1, self.PAGE, self.CODES, None, None)
        self.assertEqual(record["annotations"][0]["comment"],
                         "chats - The plural form is wrong in this sentence.")
        self.assertEqual(record["comment_language_replaced"], 0)


SIX = ["O", "G", "V", "S", "P", "C"]
OWNER_LABELS_FR = {"O": "Orthographe d'usage", "G": "Orthographe grammaticale", "V": "Vocabulaire",
                   "S": "Syntaxe et construction", "P": "Ponctuation", "C": "Cohésion"}
OWNER_LEVELS = {"O": "word", "G": "word", "V": "word", "S": "sentence", "P": "sentence", "C": "text"}
SKILLS = Path(__file__).resolve().parent.parent.parent.parent


class TestSixClasses(unittest.TestCase):
    """Plan 42 part B (owner, 2026-12-07): the errors of a student report are classed O, G, V, S, P, C, forced on the
    model by the table it receives and by the enum of its answer. Written before the code, so these fail until it exists."""

    def setUp(self):
        self.entries = ugs_language.load_table(ugs_language.CATEGORIES_PATH)

    def test_the_shared_table_gives_the_six_classes_in_the_owners_order_with_his_names(self):
        self.assertEqual([e["code"] for e in self.entries], SIX)
        self.assertEqual({e["code"]: e["label_fr"] for e in self.entries}, OWNER_LABELS_FR)
        self.assertEqual({e["code"]: e["level"] for e in self.entries}, OWNER_LEVELS)
        for entry in self.entries:
            self.assertTrue(entry["label_en"] and entry["definition_fr"] and entry["definition_en"], entry["code"])

    def test_the_model_is_shown_the_six_classes_by_level_and_no_old_code(self):
        text = ugs_language.table_text(self.entries, "fr")
        for code, label in OWNER_LABELS_FR.items():
            self.assertIn(f"{code} - {label}", text)
        for old in ("SP", "AG", "PN", "SST", "TERM", "TYPO", "REG"):
            self.assertNotIn(f"{old} - ", text)
        self.assertLess(text.index("Orthographe d'usage"), text.index("Syntaxe et construction"))
        self.assertLess(text.index("Syntaxe et construction"), text.index("Cohésion"))

    def test_the_answer_schema_allows_only_the_six_codes_and_equals_the_table(self):
        schemas = json.loads((SKILLS / "work-ugs-audit" / "prompts" / "schemas.json").read_text(encoding="utf-8"))
        enum = schemas["language"]["properties"]["findings"]["items"]["properties"]["code"]["enum"]
        self.assertEqual(enum, [e["code"] for e in self.entries])

    def test_the_prompt_asks_for_one_class_per_finding(self):
        prompt = (SKILLS / "work-ugs-audit" / "prompts" / "language.md").read_text(encoding="utf-8")
        self.assertIn("exactly one class", prompt)
        for code in SIX:
            self.assertNotIn("{{" + code + "}}", prompt)  # no placeholder named after a class

    def test_a_code_of_the_old_table_in_an_answer_is_rejected_and_counted(self):
        ctx = make_ctx()
        call = FakeCall([{"findings": [{"code": "SP", "quote": "chat", "proposed": "chats", "reason": "Raison."},
                                       {"code": "G", "quote": "dort", "proposed": "dorment", "reason": "Accord."}]}])
        result = ugs_language.language_report(["Le chat dort."], call, ctx, self.entries, "fr")
        self.assertEqual([a["code"] for a in result["annotations"]], ["G"])
        self.assertEqual(result["rejected"], 1)

    def test_the_prompt_of_a_page_carries_the_six_classes_of_the_report_language(self):
        ctx = make_ctx()
        ctx.prompts["language"] = "{{LANGUAGE_TABLE}}|{{SECTION}}|{{LANGUAGE_OF_REPORT}}"
        call = FakeCall([{"findings": []}])
        ugs_language.language_report(["Le chat dort."], call, ctx, self.entries, "en")
        for entry in self.entries:
            self.assertIn(f"{entry['code']} - {entry['label_en']}", call.calls[0])


CUT_FOOTER = "| Rapport fictif | Page %d |"
CUT_PAGES = [
    "## 1 Introduction\n\nLe système retenu fonctionne avec une puissance de\n\n" + CUT_FOOTER % 1,
    "800 kW pendant la nuit. Il recharge ensuite le stockage avec une errur.\n\n" + CUT_FOOTER % 2,
    "Un autre paragraphe complet se termine ici.\n\n" + CUT_FOOTER % 3,
    "Un dernier paragraphe sans faute.\n\n" + CUT_FOOTER % 4,
]


class TestPageCuts(unittest.TestCase):
    """Plan 42 (owner, 2026-12-07): a sentence cut by a page break is completed at the bottom of its page and ignored
    at the top of the next one, so it is judged whole and once. Fictitious text only (R34)."""

    def setUp(self):
        self.ctx = make_ctx()
        self.entries = [{"code": "SP", "label_fr": "Ortho", "label_en": "Spelling", "severity": "minor"}]

    def run_report(self, answers, **extra):
        call = FakeCall(list(answers))
        result = ugs_language.language_report(list(CUT_PAGES), call, self.ctx, self.entries, "fr", **extra)
        return result, call

    def finding(self, quote, proposed="x"):
        return {"findings": [{"code": "SP", "quote": quote, "proposed": proposed, "reason": "Raison."}]}

    def test_the_page_that_ends_mid_sentence_is_sent_with_the_end_of_its_sentence(self):
        _, call = self.run_report([{"findings": []}] * 4)
        self.assertIn("avec une puissance de 800 kW pendant la nuit.", call.calls[0])
        self.assertIn("Page 1 |", call.calls[0])  # the footer stays below the completed line

    def test_the_next_page_no_longer_shows_the_fragment_it_opens_with(self):
        _, call = self.run_report([{"findings": []}] * 4)
        self.assertNotIn("800 kW pendant la nuit.", call.calls[1])
        self.assertIn("Il recharge ensuite le stockage avec une errur.", call.calls[1])

    def test_a_page_with_no_cut_is_sent_as_it_is(self):
        _, call = self.run_report([{"findings": []}] * 4)
        self.assertIn(CUT_PAGES[2], call.calls[2])
        self.assertIn(CUT_PAGES[3], call.calls[3])

    def test_an_error_in_the_completed_part_is_reported_once_on_the_next_page(self):
        result, _ = self.run_report([self.finding("800 kW pendant la nuit"), {"findings": []}, {"findings": []}, {"findings": []}])
        self.assertEqual([(a["page"], a["quote"]) for a in result["annotations"]], [(2, "800 kW pendant la nuit")])
        self.assertEqual(result["rejected"], 0)

    def test_a_quote_across_the_break_is_cut_to_the_part_on_its_own_page(self):
        result, _ = self.run_report([self.finding("puissance de 800 kW"), {"findings": []}, {"findings": []}, {"findings": []}])
        self.assertEqual([(a["page"], a["quote"]) for a in result["annotations"]], [(1, "puissance de")])

    def test_an_error_in_the_own_text_of_the_cut_page_stays_on_its_page(self):
        result, _ = self.run_report([self.finding("retenu fonctionne"), {"findings": []}, {"findings": []}, {"findings": []}])
        self.assertEqual([(a["page"], a["quote"]) for a in result["annotations"]], [(1, "retenu fonctionne")])

    def test_a_quote_in_the_fragment_the_next_page_no_longer_shows_is_refused(self):
        result, _ = self.run_report([{"findings": []}, self.finding("800 kW pendant la nuit"), {"findings": []}, {"findings": []}])
        self.assertEqual(result["annotations"], [])
        self.assertEqual(result["rejected"], 1)

    def test_an_error_after_the_fragment_is_found_on_the_next_page(self):
        result, _ = self.run_report([{"findings": []}, self.finding("errur", "erreur"), {"findings": []}, {"findings": []}])
        self.assertEqual([(a["page"], a["quote"]) for a in result["annotations"]], [(2, "errur")])

    def test_a_page_that_is_never_judged_takes_no_part_in_a_cut(self):
        _, call = self.run_report([{"findings": []}] * 3, page_modes={2: "none"})
        self.assertNotIn("800 kW", call.calls[0])
        self.assertEqual(len(call.calls), 3)

    def test_a_resumed_run_cuts_the_pages_it_still_sends_the_same_way(self):
        saved = {1: {"annotations": [], "rejected": 0, "not_run": False}}
        _, call = self.run_report([{"findings": []}] * 3, existing=saved)
        self.assertEqual(len(call.calls), 3)
        self.assertNotIn("800 kW pendant la nuit.", call.calls[0])

    def test_a_page_whose_neighbour_did_not_run_is_sent_whole_so_its_fragment_is_judged(self):
        # review round 1 of plan 44: page 1 not run left the fragment dropped from page 2 and judged nowhere
        refusals = [NotRun("timeout", "t")] * 3
        _, call = self.run_report(refusals + [{"findings": []}] * 3)
        self.assertIn("800 kW pendant la nuit.", call.calls[-3])  # the call of page 2 shows its first sentence again
        saved = {1: {"annotations": [], "rejected": 0, "not_run": True}}
        _, call = self.run_report([{"findings": []}] * 3, existing=saved)
        self.assertIn("800 kW pendant la nuit.", call.calls[0])

    def test_the_pages_given_to_the_function_are_not_changed(self):
        pages = list(CUT_PAGES)
        ugs_language.language_report(pages, FakeCall([{"findings": []}] * 4), self.ctx, self.entries, "fr")
        self.assertEqual(pages, CUT_PAGES)

    def test_the_prompt_tells_the_model_about_the_page_break(self):
        prompt = (Path(__file__).resolve().parent.parent.parent / "prompts" / "language.md").read_text(encoding="utf-8")
        self.assertIn("page break", prompt)


class TestFinalResultKeepsPages(unittest.TestCase):
    """The final result of a language run carries `pages`, so --retry-blocked can remove only the pages not run."""

    def test_final_result_has_every_page_and_marks_the_failed_one(self):
        """
        Purpose: a run where page 1 fails and page 2 answers returns `pages` with both records; only page 1 is not_run.
        Inputs: fictitious pages, a fake model failing page 1 three times (retryable) and answering page 2.
        Outputs: asserts the `pages` keys and their not_run flags on the function's own return value.
        Raises: AssertionError when the final result lacks `pages` or flags the wrong page.
        """
        ctx = make_ctx(retries=2)
        entries = [{"code": "SP", "label_fr": "Ortho", "label_en": "Spelling", "severity": "minor"}]
        call = FakeCall([
            NotRun("unparsable", "Bad JSON"),
            NotRun("unparsable", "Bad JSON"),
            NotRun("unparsable", "Bad JSON"),
            {"findings": []},
        ])
        result = ugs_language.language_report(["Page 1", "Page 2"], call, ctx, entries, "en")
        self.assertEqual(sorted(result["pages"]), ["1", "2"])
        self.assertTrue(result["pages"]["1"]["not_run"])
        self.assertFalse(result["pages"]["2"]["not_run"])
        self.assertEqual(result["not_run"], [1])


if __name__ == "__main__":
    unittest.main()
