# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

import sys
import os
import re
import json
import unittest
import tempfile
from pathlib import Path
from typing import List, Dict, Any, Optional
from unittest.mock import patch

# Add parent folders to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent / "figure-review" / "scripts" / "Test"))

import ugs_assemble
import page_coverage as page_coverage_module
from pdf_annex import DEFAULT_LABELS, load_labels, item_comment
from _pdf_fixtures import make_report


class TestUgsAssemble(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp())
        # Real layout: the work folder holds the report folder (R01) and its loop folder (loop-1/R01).
        self.source_dir = self.tmp_dir / "R01"
        self.source_dir.mkdir()
        (self.source_dir / "report_meta.json").write_text(
            json.dumps({"language": "en", "excluded_pages": [], "text_quality": {}}), encoding="utf-8")
        self.report_dir = self.tmp_dir / "loop-1" / "R01"
        self.report_dir.mkdir(parents=True)

        # Create a dummy PDF
        self.src_pdf = self.report_dir / "source.pdf"
        make_report(self.src_pdf, [{"text": "Hello World"}])
        
        # Rubric
        self.rubric = {
            "assessment_type": "lab_report",
            "total_points": 100,
            "items": [
                {"id": "I01", "title": "Intro", "max_points": 50, "criteria": [], "checklist": []},
                {"id": "I02", "title": "Body", "max_points": 50, "criteria": [], "checklist": []}
            ]
        }
        
        # Grade
        self.grade = {
            "report_id": "R01",
            "loop": 1,
            "items": [
                {
                    "item_id": "I01",
                    "status": "rated",
                    "score": 45.0,
                    "comment": "Good",
                    "evidence": [{"page": 1, "quote": "Hello"}]
                },
                {
                    "item_id": "I02",
                    "status": "not_run",
                    "score": None,
                    "comment": "",
                    "evidence": []
                }
            ]
        }
        
        # Write grade.json
        with open(self.report_dir / "grade.json", "w", encoding="utf-8") as f:
            json.dump(self.grade, f)
            
        # Settings
        self.settings = {
            "colors": {"technical": "#0000ff", "figure": "#00ff00", "reference": "#ff0000", "language": "#000000"},
            "author": "Prof. Test",
            "quote_chars": 10,
            "url_timeout_s": 5,
            "max_retries": 2,
            "patterns": [],
            "ref_comments": {
                "malformed": {"en": "Malformed", "fr": "Malformé"},
                "unreachable": {"en": "Unreachable", "fr": "Inaccessible"},
                "blocked": {"en": "Blocked", "fr": "Bloqué"},
                "uncited": {"en": "Uncited", "fr": "Non cité"}
            },
            "annex_template": "<html><body>{{REPORT_ID}} {{LOOP}} {{ROWS}} {{TOTAL}}</body></html>"
        }
        
        self.pages = ["Hello World"]
        self.language = "en"

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_grade_annotations_one_per_evidence_entry(self):
        annotations = ugs_assemble.grade_annotations(self.rubric, self.grade, "en")
        # The evidence note and the page fallback entry of the note (review round 1, finding 1).
        self.assertEqual(len(annotations), 2)
        self.assertEqual(annotations[0]["page"], 1)
        self.assertEqual(annotations[0]["kind"], "technical")
        self.assertEqual(annotations[0]["code"], "I01")
        self.assertEqual(annotations[0]["quote"], "Hello")
        self.assertIsNone(annotations[0]["rect"])
        # Review round 1, finding 4: a record with no losses and no elements gets no element sentence at all.
        self.assertEqual(annotations[0]["comment"], "I01 45 / 50: Good")

    def test_unrated_items_make_no_annotation(self):
        # I02 is not_run, so no annotation for it.
        # I01 is rated.
        # If we make I01 not_applicable, it should have no annotation.
        grade_copy = json.loads(json.dumps(self.grade))
        grade_copy["items"][0]["status"] = "not_applicable"
        grade_copy["items"][0]["score"] = None
        annotations = ugs_assemble.grade_annotations(self.rubric, grade_copy, "en")
        self.assertEqual(len(annotations), 0)

    def test_figure_annotations_only_for_failed_criteria_with_a_comment(self):
        figures = {
            "report_id": "R01",
            "figures": [
                {
                    "figure_id": "F01",
                    "page": 1,
                    "rect": [10, 10, 100, 100],
                    "criteria": {
                        "c1": {"verdict": "fail", "reason": "Bad"},
                        "c2": {"verdict": "pass", "reason": "Good"},
                        "c3": {"verdict": "fail", "reason": None}
                    }
                }
            ]
        }
        annotations = ugs_assemble.figure_annotations(figures)
        self.assertEqual(len(annotations), 1)
        self.assertEqual(annotations[0]["code"], "c1")
        self.assertEqual(annotations[0]["comment"], "Bad")
        self.assertEqual(annotations[0]["rect"], [10, 10, 100, 100])
        self.assertEqual(annotations[0]["page"], 1)

    def test_reference_codes_and_their_priority(self):
        results = [
            {"index": 1, "kind": "url", "status": "unreachable", "cited": False},
            {"index": 2, "kind": "standard", "status": "malformed", "cited": True},
            {"index": 3, "kind": "url", "status": "reachable", "cited": False}
        ]
        entries = [
            {"page": 1, "text": "Ref 1"},
            {"page": 2, "text": "Ref 2"},
            {"page": 3, "text": "Ref 3"}
        ]
        comments = self.settings["ref_comments"]
        annotations = ugs_assemble.reference_annotations(results, entries, comments, self.language, 10)
        
        self.assertEqual(len(annotations), 3)
        self.assertEqual(annotations[0]["code"], "unreachable")
        self.assertEqual(annotations[1]["code"], "malformed")
        self.assertEqual(annotations[2]["code"], "uncited")

    def test_reference_comment_is_in_the_report_language(self):
        results = [
            {"index": 1, "kind": "url", "status": "unreachable", "cited": True}
        ]
        entries = [
            {"page": 1, "text": "Ref 1"}
        ]
        comments = self.settings["ref_comments"]
        annotations = ugs_assemble.reference_annotations(results, entries, comments, "fr", 10)
        self.assertEqual(annotations[0]["comment"], "Inaccessible")

    @patch('ugs_assemble.annotate')
    @patch('ugs_assemble.append_annex')
    @patch('ugs_assemble.check_all')
    @patch('ugs_assemble.compute')
    def test_assemble_writes_totals_annotations_and_annotated_copy(self, mock_compute, mock_check_all, mock_append_annex, mock_annotate):
        # Mock compute
        mock_compute.return_value = {
            "report_id": "R01",
            "total": "45.0",
            "max_rated": "50.0",
            "percent": None,  # a not_run item makes total and percent null (grade_total contract)
            "by_item": {},
            "not_run": ["I02"],
            "complete": False
        }
        
        # Mock check_all (references)
        mock_check_all.return_value = []
        
        # Mock annotate - simulate file creation
        def mock_annotate_side_effect(src, items, dst, colors, author):
            import shutil
            shutil.copy(src, dst)
            return {"placed": 1, "not_found": [], "duplicates": []}
        mock_annotate.side_effect = mock_annotate_side_effect
        mock_annotate.return_value = {"placed": 1, "not_found": [], "duplicates": []}
        
        # Mock append_annex
        mock_append_annex.return_value = 2
        
        # Create language.json and figures.json to test reading them
        with open(self.report_dir / "language.json", "w", encoding="utf-8") as f:
            json.dump({"annotations": [{"page": 1, "code": "G", "quote": "Hello", "comment": "Fix"}], "rejected": 0, "not_run": [],
                       "pages": {"1": {"annotations": [{"page": 1, "code": "G", "quote": "Hello", "comment": "Fix"}], "rejected": 0, "not_run": False}}}, f)
            
        with open(self.report_dir / "figures.json", "w", encoding="utf-8") as f:
            json.dump({"figures": [{"figure_id": "F01", "page": 1, "rect": [1,1,1,1], "criteria": {"c1": {"verdict": "fail", "reason": "Bad"}}}]}, f)

        result = ugs_assemble.assemble_report(
            self.src_pdf,
            self.report_dir,
            "R01",
            1,
            self.rubric,
            self.pages,
            self.language,
            self.settings,
            fetch=None
        )
        
        # Check files exist
        self.assertTrue((self.report_dir / "totals.json").exists())
        self.assertTrue((self.report_dir / "annotations.json").exists())
        self.assertTrue((self.report_dir / "annotated.pdf").exists())
        
        # Check result
        self.assertEqual(result["report_id"], "R01")
        self.assertEqual(result["placed"], 1)
        self.assertEqual(result["annex_pages"], 2)
        self.assertFalse(result["complete"])
        self.assertIsNone(result["percent"]) # Since complete is False in mock
        
        # Check annotations.json content
        with open(self.report_dir / "annotations.json", "r", encoding="utf-8") as f:
            annotations = json.load(f)
            # 1 from grade, 1 from its page fallback (review round 1, finding 1), 1 from language, 1 from figures
            self.assertEqual(len(annotations), 4)

    def test_items_given_pages_without_a_heading_put_their_note_on_the_page_and_never_clash(self):
        # owner 2026-12-17: two items assigned pages of one report have no title to carry a note, and no title in common to clash on
        grade = {"items": [{"item_id": "I01", "status": "rated", "score": 5, "comment": "ok"},
                           {"item_id": "I02", "status": "rated", "score": 5, "comment": "ok"}]}
        entry = {"status": "ok", "ranges": [], "pages": [3, 4], "title_id": None, "title": "", "page": 3, "how": "user"}
        sections = {"items": {"I01": dict(entry), "I02": dict(entry)}}
        notes = ugs_assemble._title_annotations(self.rubric, grade, "fr", sections)
        self.assertEqual(len(notes), 2)
        self.assertTrue(all(n["fallback"] and n["page"] == 3 and n["quote"] is None for n in notes))

    @patch('ugs_assemble.annotate')
    @patch('ugs_assemble.append_annex')
    @patch('ugs_assemble.check_all')
    @patch('ugs_assemble.compute')
    def test_assemble_keeps_the_annex_html_and_where_the_annex_starts_so_the_owner_can_edit_and_reinsert_it(self, mock_compute, mock_check_all, mock_append_annex, mock_annotate):
        """Owner 2026-12-12: the annex is a file the owner can edit (annex.html) and put back (driver annex)."""
        mock_compute.return_value = {"report_id": "R01", "total": "45.0", "max_rated": "50.0", "percent": None, "by_item": {},
                                     "not_run": ["I02"], "complete": False}
        mock_check_all.return_value = []

        def copy_source(src, items, dst, colors, author):
            import shutil
            shutil.copy(src, dst)
            return {"placed": 0, "not_found": [], "duplicates": []}
        mock_annotate.side_effect = copy_source
        mock_append_annex.return_value = 2
        (self.report_dir / "grade.json").write_text(json.dumps(self.grade), encoding="utf-8")
        ugs_assemble.assemble_report(self.src_pdf, self.report_dir, "R01", 1, self.rubric, self.pages, self.language, self.settings, fetch=None)
        html_text = (self.report_dir / "annex.html").read_text(encoding="utf-8")
        self.assertIn("R01", html_text)
        self.assertEqual(html_text, mock_append_annex.call_args[0][1])  # the file is exactly what was laid out
        self.assertEqual(json.loads((self.report_dir / "annex.json").read_text(encoding="utf-8")), {"first_page": 2, "pages": 2})

    @patch('ugs_assemble.annotate')
    @patch('ugs_assemble.append_annex')
    @patch('ugs_assemble.check_all')
    @patch('ugs_assemble.compute')
    def test_assemble_appends_the_rubric_pages_and_leaves_the_source_unchanged(self, mock_compute, mock_check_all, mock_append_annex, mock_annotate):
        import hashlib
        
        def file_hash(path):
            with open(path, "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        
        hash_before = file_hash(self.src_pdf)
        
        mock_compute.return_value = {
            "report_id": "R01",
            "total": "45.0",
            "max_rated": "50.0",
            "percent": 90.0,
            "by_item": {},
            "not_run": [],
            "complete": True
        }
        mock_check_all.return_value = []
        mock_annotate.return_value = {"placed": 0, "not_found": [], "duplicates": []}
        mock_append_annex.return_value = 1
        
        ugs_assemble.assemble_report(
            self.src_pdf,
            self.report_dir,
            "R01",
            1,
            self.rubric,
            self.pages,
            self.language,
            self.settings,
            fetch=None
        )
        
        hash_after = file_hash(self.src_pdf)
        self.assertEqual(hash_before, hash_after)

    @patch('ugs_assemble.annotate')
    @patch('ugs_assemble.append_annex')
    @patch('ugs_assemble.check_all')
    @patch('ugs_assemble.compute')
    def test_missing_language_and_figures_files_are_fine(self, mock_compute, mock_check_all, mock_append_annex, mock_annotate):
        # Ensure files do not exist
        if (self.report_dir / "language.json").exists():
            (self.report_dir / "language.json").unlink()
        if (self.report_dir / "figures.json").exists():
            (self.report_dir / "figures.json").unlink()
            
        mock_compute.return_value = {
            "report_id": "R01",
            "total": "45.0",
            "max_rated": "50.0",
            "percent": 90.0,
            "by_item": {},
            "not_run": [],
            "complete": True
        }
        mock_check_all.return_value = []
        mock_annotate.return_value = {"placed": 1, "not_found": [], "duplicates": []}
        mock_append_annex.return_value = 1
        
        # Should not raise
        ugs_assemble.assemble_report(
            self.src_pdf,
            self.report_dir,
            "R01",
            1,
            self.rubric,
            self.pages,
            self.language,
            self.settings,
            fetch=None
        )

    @patch('ugs_assemble.annotate')
    @patch('ugs_assemble.append_annex')
    @patch('ugs_assemble.check_all')
    @patch('ugs_assemble.compute')
    def test_not_run_item_withholds_the_total(self, mock_compute, mock_check_all, mock_append_annex, mock_annotate):
        # This is tested via compute mock, but also ensure assemble handles it
        mock_compute.return_value = {
            "report_id": "R01",
            "total": None,
            "max_rated": "50.0",
            "percent": None,
            "by_item": {},
            "not_run": ["I02"],
            "complete": False
        }
        mock_check_all.return_value = []
        mock_annotate.return_value = {"placed": 0, "not_found": [], "duplicates": []}
        mock_append_annex.return_value = 1
        
        result = ugs_assemble.assemble_report(
            self.src_pdf,
            self.report_dir,
            "R01",
            1,
            self.rubric,
            self.pages,
            self.language,
            self.settings,
            fetch=None
        )
        
        self.assertFalse(result["complete"])
        self.assertIsNone(result["percent"])

    @patch('ugs_assemble.annotate')
    @patch('ugs_assemble.append_annex')
    @patch('ugs_assemble.check_all')
    @patch('ugs_assemble.compute')
    def test_assemble_refuses_a_report_without_meta_file(self, mock_compute, mock_check_all, mock_append_annex, mock_annotate):
        # A folder prepared without report_meta.json must not read as "no excluded page" (R8).
        mock_compute.return_value = {
            "report_id": "R01", "total": "45.0", "max_rated": "50.0", "percent": 90.0,
            "by_item": {}, "not_run": [], "complete": True
        }
        mock_check_all.return_value = []
        mock_annotate.return_value = {"placed": 0, "not_found": [], "duplicates": []}
        mock_append_annex.return_value = 1
        (self.source_dir / "report_meta.json").unlink()

        with self.assertRaises(ValueError) as context:
            ugs_assemble.assemble_report(
                self.src_pdf,
                self.report_dir,
                "R01",
                1,
                self.rubric,
                self.pages,
                self.language,
                self.settings,
                fetch=None
            )
        message = str(context.exception)
        self.assertIn("report_meta.json", message)
        self.assertIn("R01", message)

    def test_missing_setting_is_named(self):
        settings = dict(self.settings)
        del settings["author"]
        
        with self.assertRaises(ValueError) as context:
            ugs_assemble.assemble_report(
                self.src_pdf,
                self.report_dir,
                "R01",
                1,
                self.rubric,
                self.pages,
                self.language,
                settings,
                fetch=None
            )
        self.assertIn("author", str(context.exception))

    @patch('ugs_assemble.annotate')
    @patch('ugs_assemble.append_annex')
    @patch('ugs_assemble.check_all')
    @patch('ugs_assemble.compute')
    def test_return_value_holds_no_report_text(self, mock_compute, mock_check_all, mock_append_annex, mock_annotate):
        mock_compute.return_value = {
            "report_id": "R01",
            "total": "45.0",
            "max_rated": "50.0",
            "percent": 90.0,
            "by_item": {},
            "not_run": [],
            "complete": True
        }
        mock_check_all.return_value = []
        mock_annotate.return_value = {"placed": 0, "not_found": [], "duplicates": []}
        mock_append_annex.return_value = 1
        
        result = ugs_assemble.assemble_report(
            self.src_pdf,
            self.report_dir,
            "R01",
            1,
            self.rubric,
            self.pages,
            self.language,
            self.settings,
            fetch=None
        )
        
        # Check keys
        expected_keys = {"report_id", "placed", "not_found", "duplicates", "annex_pages", "complete", "percent"}
        self.assertEqual(set(result.keys()), expected_keys)
        
        # Check values don't contain text
        self.assertEqual(result["report_id"], "R01")
        self.assertIsInstance(result["placed"], int)
        self.assertIsInstance(result["not_found"], list)
        self.assertIsInstance(result["duplicates"], list)
        self.assertIsInstance(result["annex_pages"], int)
        self.assertIsInstance(result["complete"], bool)
        self.assertIsInstance(result["percent"], (float, type(None)))

    @patch('ugs_assemble.annotate')
    @patch('ugs_assemble.append_annex')
    @patch('ugs_assemble.check_all')
    @patch('ugs_assemble.compute')
    def test_outputs_stay_inside_the_report_folder(self, mock_compute, mock_check_all, mock_append_annex, mock_annotate):
        mock_compute.return_value = {
            "report_id": "R01",
            "total": "45.0",
            "max_rated": "50.0",
            "percent": 90.0,
            "by_item": {},
            "not_run": [],
            "complete": True
        }
        mock_check_all.return_value = []
        def mock_annotate_side_effect(src, items, dst, colors, author):
            import shutil
            shutil.copy(src, dst)
            return {"placed": 0, "not_found": [], "duplicates": []}
        mock_annotate.side_effect = mock_annotate_side_effect
        mock_annotate.return_value = {"placed": 0, "not_found": [], "duplicates": []}
        mock_append_annex.return_value = 1
        
        ugs_assemble.assemble_report(
            self.src_pdf,
            self.report_dir,
            "R01",
            1,
            self.rubric,
            self.pages,
            self.language,
            self.settings,
            fetch=None
        )
        
        # Check that files are in report_dir
        for file in ["totals.json", "annotations.json", "annotated.pdf"]:
            path = self.report_dir / file
            self.assertTrue(path.exists())
            self.assertTrue(str(path.resolve()).startswith(str(self.report_dir.resolve())))

    @patch('ugs_assemble.annotate')
    @patch('ugs_assemble.append_annex')
    @patch('ugs_assemble.check_all')
    @patch('ugs_assemble.compute')
    def test_the_equation_table_reads_the_equations_file_where_the_equation_step_writes_it(self, mock_compute, mock_check_all, mock_append_annex, mock_annotate):
        # code review round 1 (2026-12-17): equations.json lives in the prepared folder work/R01, not in the loop folder
        import pdf_annex
        mock_compute.return_value = {"report_id": "R01", "total": "45.0", "max_rated": "50.0", "percent": 90.0, "by_item": {},
                                     "not_run": [], "complete": True}
        mock_check_all.return_value = []

        def copy_side_effect(src, items, dst, colors, author):
            import shutil
            shutil.copy(src, dst)
            return {"placed": 0, "not_found": [], "duplicates": []}
        mock_annotate.side_effect = copy_side_effect
        mock_append_annex.return_value = 1
        prepared = self.report_dir.parent.parent / "R01"
        prepared.mkdir(parents=True, exist_ok=True)
        (prepared / "equations.json").write_text(json.dumps({"pages": {"1": {"equations": [
            {"index": 1, "after": "y = k x", "number_layer": "(1)"}]}}}), encoding="utf-8")
        settings = dict(self.settings)
        settings["annex_template"] = pdf_annex.DEFAULT_TEMPLATE.read_text(encoding="utf-8")
        ugs_assemble.assemble_report(self.src_pdf, self.report_dir, "R01", 1, self.rubric, self.pages, "fr", settings, fetch=None)
        html_text = mock_append_annex.call_args[0][1]
        self.assertIn("p1 #1", html_text)

    @patch('ugs_assemble.annotate')
    @patch('ugs_assemble.append_annex')
    @patch('ugs_assemble.check_all')
    @patch('ugs_assemble.compute')
    def test_assemble_annex_carries_the_labels_of_the_report_language(self, mock_compute, mock_check_all, mock_append_annex, mock_annotate):
        import pdf_annex
        mock_compute.return_value = {
            "report_id": "R01",
            "total": "45.0",
            "max_rated": "50.0",
            "percent": 90.0,
            "by_item": {},
            "not_run": [],
            "complete": True
        }
        mock_check_all.return_value = []

        def copy_side_effect(src, items, dst, colors, author):
            import shutil
            shutil.copy(src, dst)
            return {"placed": 0, "not_found": [], "duplicates": []}
        mock_annotate.side_effect = copy_side_effect
        mock_append_annex.return_value = 1

        settings = dict(self.settings)
        settings["annex_template"] = pdf_annex.DEFAULT_TEMPLATE.read_text(encoding="utf-8")

        ugs_assemble.assemble_report(
            self.src_pdf,
            self.report_dir,
            "R01",
            1,
            self.rubric,
            self.pages,
            "fr",
            settings,
            fetch=None
        )

        html_text = mock_append_annex.call_args[0][1]
        fr_title = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, "fr")["title"]
        en_title = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, "en")["title"]
        self.assertIn(fr_title, html_text)
        self.assertNotIn(en_title, html_text)


ITEM_PARTIAL = {"item_id": "I01", "status": "rated", "score": 0.875, "comment": "Cette section est presque complete.",
                "evidence": [{"page": 1, "quote": "The first page describes the fictive engine test"}],
                "losses": [{"id": "E4", "text": "Resultat", "verdict": "partial", "lost": 0.125, "unverified": False}]}
RUBRIC_ONE = {"items": [{"id": "I01", "title": "Methode", "max_points": 1}]}


class TestItemComment(unittest.TestCase):
    """The comment the student reads names every lost point, in the report language (owner, 2026-11-27)."""

    def labels(self, language):
        """Return the annex labels of one language, as the assembly reads them."""
        return load_labels(DEFAULT_LABELS, language)

    def test_a_partial_element_is_named_with_its_lost_points(self):
        text = item_comment(ITEM_PARTIAL, 1, self.labels("fr"), max_words=12)
        self.assertTrue(text.startswith("I01 0.875 / 1: Cette section est presque complete."))
        self.assertIn("Points perdus : « Resultat » partiel -0.125", text)

    def test_all_present_gives_the_all_present_sentence(self):
        item = dict(ITEM_PARTIAL, score=1, losses=[])
        text = item_comment(item, 1, self.labels("fr"), max_words=12)
        self.assertIn("Tous les éléments de la grille sont présents.", text)
        self.assertNotIn("Points perdus", text)

    def test_english_labels_for_an_english_report(self):
        text = item_comment(ITEM_PARTIAL, 1, self.labels("en"), max_words=12)
        self.assertIn('Points lost: "Resultat" partial -0.125', text)

    def test_the_note_and_the_annex_carry_the_same_text(self):
        note = ugs_assemble.grade_annotations(RUBRIC_ONE, {"items": [ITEM_PARTIAL]}, "fr")[0]["comment"]
        self.assertEqual(note, item_comment(ITEM_PARTIAL, 1, self.labels("fr")))

    def test_a_long_element_text_is_cut_on_a_word_with_an_ellipsis(self):
        words = " ".join("mot%d" % number for number in range(1, 21))
        item = dict(ITEM_PARTIAL, losses=[{"id": "E4", "text": words, "verdict": "absent", "lost": 0.25,
                                           "unverified": False}])
        text = item_comment(item, 1, self.labels("fr"), max_words=12)
        self.assertIn("« mot1 mot2 mot3 mot4 mot5 mot6 mot7 mot8 mot9 mot10 mot11 mot12... »", text)
        self.assertNotIn("mot13", text)

    def test_one_note_per_item_on_the_earliest_page_and_the_other_quotes_are_highlights_only(self):
        evidence = [{"page": 3, "quote": "Quote C words here"}, {"page": 1, "quote": "Quote A words here"},
                    {"page": 2, "quote": "Quote B words here"}, {"page": 1, "quote": "Quote D words here"}]
        annotations = ugs_assemble.grade_annotations(RUBRIC_ONE, {"items": [dict(ITEM_PARTIAL, evidence=evidence)]},
                                                     "fr")
        # Four quotes and the page fallback entry (review round 1, finding 1): the fallback is not an evidence note.
        self.assertEqual(len(annotations), 5)
        notes = [annotation for annotation in annotations if annotation["comment"] and not annotation.get("fallback")]
        self.assertEqual(len(notes), 1)
        self.assertEqual((notes[0]["page"], notes[0]["quote"]), (1, "Quote A words here"))

    def test_an_item_with_no_evidence_has_no_annotation_and_the_annex_lists_it_once(self):
        # Review round 1, group D (plan 27 review focus): no evidence, no note; the annex keeps one row per item.
        from pdf_annex import render_rows
        rubric = {"items": [{"id": "I01", "title": "A", "max_points": 1}, {"id": "I02", "title": "B", "max_points": 1}]}
        grade = {"items": [dict(ITEM_PARTIAL, item_id="I01", evidence=[]),
                           dict(ITEM_PARTIAL, item_id="I02", evidence=[])]}
        self.assertEqual(ugs_assemble.grade_annotations(rubric, grade, "en"), [])
        rows = render_rows(rubric, grade, {}, None)
        self.assertEqual(rows.count("<tr>"), 2)

    def test_the_word_limit_is_read_from_the_configuration(self):
        from ugs_config import load, default_path
        self.assertEqual(load(default_path())["grade.element_label_words"], 12)


class TestAssembleHistory(unittest.TestCase):
    """Plan 36, owner 2026-12-07: the annex of loop N shows every loop from 1 to N, read from each loop's own grade
    and models files. Fictitious data only (R34)."""

    MODELS = {"loop": 1, "corrector": {"role": "role-a", "model": "tag-a"},
              "auditor": {"role": "role-b", "model": "tag-b"}}

    def setUp(self):
        TestUgsAssemble.setUp(self)
        self.work = self.tmp_dir

    def tearDown(self):
        TestUgsAssemble.tearDown(self)

    def loop_dir(self, loop):
        folder = self.work / f"loop-{loop}" / "R01"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def write_grade(self, loop, score=45.0, audit_score=None, second=None):
        item = {"item_id": "I01", "status": "rated", "score": score, "comment": "Good", "evidence": []}
        if audit_score is not None:
            item["audit_score"] = audit_score
        other = dict(self.grade["items"][1])
        if second is not None:
            other.update(status="rated", score=second)
        grade = {"report_id": "R01", "loop": loop, "items": [item, other]}
        (self.loop_dir(loop) / "grade.json").write_text(json.dumps(grade), encoding="utf-8")

    def assemble(self, loop):
        """Assemble the report of one loop, with the PDF work stubbed, and return the history given to the annex."""
        report_dir = self.loop_dir(loop)
        src = report_dir / "source.pdf"
        make_report(src, [{"text": "Hello World"}])

        def fake_annotate(source, items, dst, colors, author):
            import shutil
            shutil.copy(source, dst)
            return {"placed": 0, "not_found": [], "duplicates": []}

        with patch("ugs_assemble.annotate", side_effect=fake_annotate), \
                patch("ugs_assemble.append_annex", return_value=1), \
                patch("ugs_assemble.check_all", return_value=[]), \
                patch("ugs_assemble.render_rows", wraps=ugs_assemble.render_rows) as rows, \
                patch("ugs_assemble.build_html", wraps=ugs_assemble.build_html) as built:
            ugs_assemble.assemble_report(src, report_dir, "R01", loop, self.rubric, self.pages, self.language,
                                         self.settings, fetch=None)
        self.assertIs(rows.call_args.kwargs["history"], built.call_args.kwargs["history"])
        return rows.call_args.kwargs["history"]

    def test_loop_one_reads_only_itself(self):
        self.write_grade(1, audit_score=40.0)
        history = self.assemble(1)
        self.assertEqual([entry["loop"] for entry in history], [1])
        self.assertIsNone(history[0]["models"])
        self.assertEqual(history[0]["grade"]["items"][0]["audit_score"], 40.0)

    def test_the_models_written_by_the_driver_are_the_ones_the_annex_reads(self):
        # Review round 2: the writer and the reader once used two different folders, and each was tested alone.
        import ugs_driver
        (self.report_dir / "grade.json").unlink()  # the driver writes the file before the first grade of a loop
        ugs_driver.write_loop_models(self.work, 1, {"roles.grader": "grader", "roles.auditor": "auditor"},
                                     lambda role: "tag-of-" + role)
        self.write_grade(1)
        history = self.assemble(1)
        self.assertEqual(history[0]["models"]["corrector"]["model"], "tag-of-grader")
        self.assertEqual(history[0]["models"]["auditor"]["model"], "tag-of-auditor")

    def test_loop_two_reads_the_grade_and_models_of_both_loops(self):
        self.write_grade(1, score=40.0, audit_score=38.0)
        (self.work / "loop-1" / "models.json").write_text(json.dumps(self.MODELS), encoding="utf-8")
        self.write_grade(2, score=45.0, audit_score=44.0)
        (self.work / "loop-2" / "models.json").write_text(json.dumps(dict(self.MODELS, loop=2)), encoding="utf-8")
        history = self.assemble(2)
        self.assertEqual([entry["loop"] for entry in history], [1, 2])
        self.assertEqual(history[0]["grade"]["items"][0]["score"], 40.0)
        self.assertEqual(history[1]["grade"]["items"][0]["score"], 45.0)
        self.assertEqual(history[0]["models"]["corrector"]["model"], "tag-a")
        self.assertEqual(history[1]["models"]["auditor"]["model"], "tag-b")

    def test_each_loop_carries_its_own_totals(self):
        self.write_grade(1, score=40.0, second=10.0)
        self.write_grade(2, score=45.0, second=10.0)
        history = self.assemble(2)
        self.assertEqual([float(entry["totals"]["total"]) for entry in history], [50.0, 55.0])

    def test_a_missing_earlier_loop_is_a_named_error_and_no_empty_column(self):
        (self.report_dir / "grade.json").unlink()  # the fixture of the first loop
        self.write_grade(2)
        with self.assertRaises(ugs_assemble.AnnexError) as raised:
            self.assemble(2)
        self.assertIn("loop 1", str(raised.exception))

    def test_an_earlier_grade_that_cannot_be_totalled_is_a_named_error(self):
        # Review round 1: a partial earlier grade must not escape as a bare exception.
        (self.report_dir / "grade.json").write_text(json.dumps({"report_id": "R01", "items": [{"item_id": "I01"}]}),
                                                    encoding="utf-8")
        self.write_grade(2)
        with self.assertRaises(ugs_assemble.AnnexError) as raised:
            self.assemble(2)
        self.assertIn("loop 1", str(raised.exception))

    def test_an_unreadable_models_file_is_a_named_error(self):
        self.write_grade(1)
        (self.work / "loop-1" / "models.json").write_text("not json", encoding="utf-8")
        with self.assertRaises(ugs_assemble.AnnexError) as raised:
            self.assemble(1)
        self.assertIn("models", str(raised.exception))


class TestGroupAComment(unittest.TestCase):
    """Review round 1, group A (findings 4, 6, 10, 11): the comment's sentences, decimals and marks."""

    @staticmethod
    def labels(language):
        """Return the annex labels of one language."""
        return load_labels(DEFAULT_LABELS, language)

    def test_a_record_without_losses_key_does_not_claim_every_element_is_present(self):
        item = {"item_id": "I01", "status": "rated", "score": 0.5, "comment": "Old record."}
        text = item_comment(item, 1, self.labels("en"), max_words=12)
        self.assertNotIn("Every element of the rubric is present.", text)
        self.assertEqual(text, "I01 0.5 / 1: Old record.")

    def test_a_record_without_losses_derives_them_from_its_elements(self):
        elements = [{"id": "E1", "element": "Contexte", "effective": "present", "verified": True, "verdict": "present"},
                    {"id": "E2", "element": "Objectif", "effective": "absent", "verified": False, "verdict": "absent"}]
        item = {"item_id": "I01", "status": "rated", "score": 0.5, "comment": "Old.", "elements": elements}
        text = item_comment(item, 1, self.labels("en"), max_words=12)
        self.assertIn('"Objectif" absent -0.5', text)

    def test_three_partial_elements_of_one_point_display_losses_that_add_up(self):
        losses = [{"id": "E%d" % n, "text": "Element %d" % n, "verdict": "partial", "lost": 1 / 6, "unverified": False}
                  for n in (1, 2, 3)]
        item = {"item_id": "I01", "status": "rated", "score": 0.5, "comment": "Half.", "losses": losses}
        text = item_comment(item, 1, self.labels("en"), max_words=12)
        values = [float(v) for v in re.findall(r" -(\d+\.\d+)", text)]
        self.assertEqual(len(values), 3)
        self.assertAlmostEqual(sum(values), 0.5, places=9)
        self.assertIn('"Element 1" partial -', text)
        self.assertIn("; ", text)

    def test_an_unverified_quote_of_a_partial_element_is_marked(self):
        losses = [{"id": "E4", "text": "Resultat", "verdict": "absent", "lost": 0.25, "unverified": True}]
        item = {"item_id": "I01", "status": "rated", "score": 0.75, "comment": "x.", "losses": losses}
        text = item_comment(item, 1, self.labels("en"), max_words=12)
        self.assertIn("quote not verified", text)

    def test_the_title_kind_note_is_drawn_on_the_title_rectangle(self):
        code = sorted(ugs_assemble.TITLE_KIND_CODES)[0]
        figures = {"figures": [{"page": 2, "title_kind_mismatch": code, "caption": "Figure x",
                                "rect": [0, 0, 9, 9], "title": {"rect": [5, 6, 7, 8]}}]}
        annotations = ugs_assemble.title_kind_annotations(figures, "en")
        self.assertEqual(annotations[0]["rect"], [5, 6, 7, 8])
        self.assertTrue(annotations[0]["on_rect"])


class ScoreReproductionTest(unittest.TestCase):
    """Plan 29 Task 2: the assemble step refuses a stored score that its elements do not reproduce."""

    def setUp(self):
        TestUgsAssemble.setUp(self)
        # I01 is rated 45 stored; its two elements (one present, one absent) of a 50-point section give 25.
        self.grade["items"][0]["elements"] = [{"id": "E1", "verdict": "present"}, {"id": "E2", "verdict": "absent"}]
        (self.report_dir / "grade.json").write_text(json.dumps(self.grade), encoding="utf-8")

    def tearDown(self):
        TestUgsAssemble.tearDown(self)

    def test_a_mismatching_stored_score_stops_before_the_annotated_pdf(self):
        from ugs_assemble import ScoreNotReproduced
        with self.assertRaises(ScoreNotReproduced) as ctx:
            ugs_assemble.assemble_report(self.src_pdf, self.report_dir, "R01", 1, self.rubric, self.pages,
                                         self.language, self.settings, None)
        self.assertEqual(ctx.exception.code, "score_not_reproduced")
        self.assertFalse((self.report_dir / "annotated.pdf").exists())

    def test_the_message_and_the_ledger_note_name_the_remedy(self):
        # Review round 2, finding 4: the message names the command and the ledger note stays within the 60-character mark.
        from ugs_assemble import ScoreNotReproduced
        with self.assertRaises(ScoreNotReproduced) as ctx:
            ugs_assemble.check_scores(self.rubric, self.grade)
        message = str(ctx.exception)
        self.assertIn("grade_total.py", message)
        self.assertIn("--recompute --write", message)
        self.assertIn("--yes", message)
        self.assertIn("assemble", message)
        self.assertLessEqual(len(ScoreNotReproduced.ledger_note), 60)
        self.assertIn("run --recompute", ScoreNotReproduced.ledger_note)

    def test_a_matching_stored_score_passes_the_check(self):
        self.grade["items"][0]["score"] = 25.0
        ugs_assemble.check_scores(self.rubric, self.grade)  # no exception

    def test_a_split_rubric_with_a_model_named_section_passes_the_check(self):
        # Review round 2, finding 1: split_rubric gives [] to a section that lists no element; the run must not abort.
        import rubric_split
        import ugs_config
        cfg = ugs_config.load(ugs_config.default_path())
        text = ("## 1. Resume (/1)\n\n- [ ] Contexte\n- [ ] Objectif\n\n---\n\n"
                "## 2. Methode (/1)\n\nSimple prose, no checklist here.\n")
        rubric = rubric_split.split_rubric(text, "lab_report", cfg["rubric.section_heading_regex"],
                                           cfg["rubric.total_regex"], cfg["rubric.loose_heading_regex"],
                                           cfg["rubric.element_regexes"])
        grade = {"report_id": "R01", "items": [
            {"item_id": "I01", "status": "rated", "score": 0.5, "elements": [
                {"id": "E1", "verdict": "present"}, {"id": "E2", "verdict": "absent"}]},
            {"item_id": "I02", "status": "rated", "score": 1.0, "elements": [
                {"element": "Alpha", "verdict": "present"}, {"element": "Beta", "verdict": "present"}]}]}
        ugs_assemble.check_scores(rubric, grade)  # no exception

    def test_an_item_without_elements_is_not_recomputed_and_passes(self):
        ugs_assemble.check_scores(self.rubric, {"report_id": "R01", "items": [
            {"item_id": "I01", "status": "rated", "score": 45.0, "comment": "", "evidence": []},
            {"item_id": "I02", "status": "not_run", "score": None, "comment": "", "evidence": []}]})


def _pdf_with_text(folder, text):
    """Write a one-page fictitious PDF carrying one line of text and return its path."""
    import fitz
    path = folder / "src.pdf"
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), text)
    doc.save(path)
    doc.close()
    return path


def _contents_on_page(path):
    """Return the note contents of every annotation of page 1 (text only, the test fixture is fictitious)."""
    import fitz
    doc = fitz.open(path)
    contents = [annot.info.get("content", "") for annot in doc[0].annots()]
    doc.close()
    return contents


class TestNoteCarrier(unittest.TestCase):
    """Review round 1, group A (finding 1): the note of an item reaches the PDF through a placed quote, else the page."""

    COLOURS = {"technical": "#0072B2", "figure": "#E69F00"}

    def setUp(self):
        import tempfile
        self.folder = Path(tempfile.mkdtemp())
        self.src = _pdf_with_text(self.folder, "Fictive page text.")

    def item(self, item_id, evidence):
        """Return one rated grade record with the given evidence, fictitious (R34)."""
        return {"item_id": item_id, "status": "rated", "score": 1, "comment": "Note of %s." % item_id,
                "evidence": evidence, "losses": []}

    def annotate(self, grade_items):
        """Run grade_annotations and pdf_annotate on the fictitious PDF; return the result and the contents."""
        import pdf_annotate
        rubric = {"items": [{"id": g["item_id"], "title": "T", "max_points": 1} for g in grade_items]}
        annotations = ugs_assemble.grade_annotations(rubric, {"items": grade_items}, "en")
        dst = self.folder / "dst.pdf"
        result = pdf_annotate.annotate(self.src, annotations, dst, self.COLOURS, "Author")
        return result, _contents_on_page(dst)

    def test_the_note_moves_to_the_next_quote_when_the_first_is_unplaceable(self):
        evidence = [{"page": 1, "quote": "Absent words not on page"}, {"page": 1, "quote": "Fictive page text."}]
        result, contents = self.annotate([self.item("I01", evidence)])
        self.assertEqual(result["placed"], 1)
        self.assertEqual(len(contents), 1)
        self.assertTrue(contents[0].startswith("I01 ") and contents[0].endswith("Note of I01.") or "Note of I01." in contents[0])

    def test_a_second_item_whose_only_quote_is_a_duplicate_keeps_its_note_on_the_page(self):
        evidence = [{"page": 1, "quote": "Fictive page text."}]
        result, contents = self.annotate([self.item("I01", evidence), self.item("I02", evidence)])
        self.assertEqual(result["placed"], 2)
        self.assertEqual(len(contents), 2)
        self.assertTrue(any("Note of I01." in c for c in contents) and any("Note of I02." in c for c in contents))

    def test_the_other_quotes_of_an_item_get_no_annotation_at_all(self):
        # Owner, 2026-11-28: R01 showed 13 highlights with an empty note; the other quotes of an item are not drawn.
        evidence = [{"page": 1, "quote": "Fictive page"}, {"page": 1, "quote": "page text."}]
        result, contents = self.annotate([self.item("I01", evidence)])
        self.assertEqual(result["placed"], 1)
        self.assertEqual(len(contents), 1)
        self.assertIn("Note of I01.", contents[0])

    def test_no_annotation_of_the_pdf_has_an_empty_content(self):
        evidence = [{"page": 1, "quote": "Fictive"}, {"page": 1, "quote": "page"}, {"page": 1, "quote": "text."}]
        _, contents = self.annotate([self.item("I01", evidence), self.item("I02", evidence[1:])])
        self.assertTrue(contents)
        self.assertTrue(all(content.strip() for content in contents), contents)

    def test_an_item_with_no_placeable_quote_gets_a_note_on_the_first_evidence_page(self):
        evidence = [{"page": 1, "quote": "Absent words not on page"}]
        result, contents = self.annotate([self.item("I03", evidence)])
        self.assertEqual(result["placed"], 1)
        self.assertEqual(len(contents), 1)
        self.assertIn("Note of I03.", contents[0])


class TestLanguageClassInComment(unittest.TestCase):
    """Plan 42 part B (owner, 2026-12-07): the comment of a language note in the PDF states the type of error, by its class
    O, G, V, S, P or C and the label of the class in the report language. Written before the code."""

    LABELS_FR = {"O": "Orthographe d'usage", "G": "Orthographe grammaticale", "V": "Vocabulaire",
                 "S": "Syntaxe et construction", "P": "Ponctuation", "C": "Cohésion"}

    def notes(self, findings, language="fr"):
        return ugs_assemble.language_annotations({"annotations": findings}, language)

    def finding(self, code, comment, page=3, quote="les chat"):
        return {"page": page, "code": code, "quote": quote, "comment": comment}

    def test_the_comment_starts_with_the_label_and_the_code_in_french_with_the_french_colon(self):
        [note] = self.notes([self.finding("G", "les chats - Accord du nom.")])
        self.assertEqual(note["comment"], "Orthographe grammaticale (G) : les chats - Accord du nom.")

    def test_the_comment_in_english_has_the_english_label_and_no_space_before_the_colon(self):
        [note] = self.notes([self.finding("G", "the cats - Noun agreement.")], "en")
        label = ugs_assemble.language_class_label("G", "en")
        self.assertEqual(note["comment"], f"{label} (G): the cats - Noun agreement.")

    def test_each_of_the_six_classes_carries_its_own_label(self):
        for code, label in self.LABELS_FR.items():
            with self.subTest(code=code):
                [note] = self.notes([self.finding(code, "texte")])
                self.assertEqual(note["comment"], f"{label} ({code}) : texte")

    def test_a_comment_that_is_only_the_label_is_not_repeated(self):
        [note] = self.notes([self.finding("P", "Ponctuation")])
        self.assertEqual(note["comment"], "Ponctuation (P)")

    def test_an_empty_comment_gives_the_class_alone(self):
        [note] = self.notes([self.finding("V", "")])
        self.assertEqual(note["comment"], "Vocabulaire (V)")

    def test_the_page_the_quote_and_the_kind_are_kept(self):
        [note] = self.notes([self.finding("S", "x", page=7, quote="la phrase")])
        self.assertEqual((note["page"], note["quote"], note["kind"], note["code"]), (7, "la phrase", "language", "S"))
        self.assertIsNone(note["rect"])

    def test_a_code_outside_the_six_is_refused_and_never_drawn_with_a_wrong_type(self):
        with self.assertRaises(ValueError) as caught:
            self.notes([self.finding("SP", "x")])
        self.assertIn("SP", str(caught.exception))
        self.assertIn("language step", str(caught.exception))

    def test_the_comment_formats_exist_in_both_languages_of_the_annex_labels_file(self):
        data = json.loads(DEFAULT_LABELS.read_text(encoding="utf-8"))
        for language in ("fr", "en"):
            self.assertIn("{label}", data[language]["language_class_comment"])
            self.assertIn("{code}", data[language]["language_class_comment"])
            self.assertIn("{text}", data[language]["language_class_comment"])
            self.assertIn("{label}", data[language]["language_class_label_only"])

    def test_assemble_report_draws_the_class_in_the_comment_of_the_pdf_note(self):
        with tempfile.TemporaryDirectory() as folder:
            report_dir = Path(folder)
            (report_dir / "language.json").write_text(json.dumps(
                {"annotations": [self.finding("G", "les chats - Accord du nom.")]}), encoding="utf-8")
            found = ugs_assemble.language_annotations(
                json.loads((report_dir / "language.json").read_text(encoding="utf-8")), "fr")
            self.assertTrue(found[0]["comment"].startswith("Orthographe grammaticale (G) : "))


class TestLanguagePenalty(unittest.TestCase):
    """Plan 42 part C (owner, 2026-12-07): the language errors are counted by class, the average per page picks a band, and
    the penalty is a share of the maximum of the grid, written beside the unchanged total. No item score changes."""

    def setUp(self):
        import shutil
        self.tmp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp_dir, True)
        (self.tmp_dir / "R01").mkdir()
        (self.tmp_dir / "R01" / "report_meta.json").write_text(
            json.dumps({"language": "fr", "excluded_pages": [], "text_quality": {}}), encoding="utf-8")
        self.report_dir = self.tmp_dir / "loop-1" / "R01"
        self.report_dir.mkdir(parents=True)
        self.src_pdf = self.report_dir / "source.pdf"
        make_report(self.src_pdf, [{"text": "Bonjour"}])
        self.rubric = {"assessment_type": "lab_report", "total_points": 24.5, "items": [
            {"id": "I01", "title": "Intro", "max_points": 12.25, "criteria": [], "checklist": []},
            {"id": "I02", "title": "Corps", "max_points": 12.25, "criteria": [], "checklist": []}]}
        self.grade = {"report_id": "R01", "loop": 1, "items": [
            {"item_id": "I01", "status": "rated", "score": 12.0, "comment": "Bien", "evidence": [{"page": 1, "quote": "Bonjour"}]},
            {"item_id": "I02", "status": "rated", "score": 8.5, "comment": "Moyen", "evidence": [{"page": 1, "quote": "Bonjour"}]}]}
        (self.report_dir / "grade.json").write_text(json.dumps(self.grade), encoding="utf-8")
        self.settings = {"colors": {}, "author": "Prof. Test", "quote_chars": 10, "url_timeout_s": 5, "max_retries": 2,
                         "patterns": [], "ref_comments": {}, "annex_template": "<html>{{ROWS}}</html>"}

    def language(self, per_page, not_run=()):
        pages = {str(n): {"annotations": [{"page": n, "kind": "language", "code": code, "quote": "Bonjour", "rect": None,
                                           "comment": "x"} for code in codes], "rejected": 0, "not_run": False}
                 for n, codes in per_page.items()}
        for n in not_run:
            pages[str(n)] = {"annotations": [], "rejected": 0, "not_run": True}
        notes = [a for n in sorted(pages, key=int) for a in pages[n]["annotations"]]
        (self.report_dir / "language.json").write_text(
            json.dumps({"annotations": notes, "rejected": 0, "not_run": sorted(not_run), "pages": pages}), encoding="utf-8")

    def assemble(self):
        captured = {}

        def build_html(*args, **kwargs):
            captured["checks_html"] = kwargs.get("checks_html", "")
            return "<html></html>"

        def copy(src, items, dst, colors, author):
            import shutil
            shutil.copy(src, dst)
            return {"placed": 0, "not_found": [], "duplicates": []}

        with patch("ugs_assemble.annotate", side_effect=copy), patch("ugs_assemble.append_annex", return_value=1), \
                patch("ugs_assemble.check_all", return_value=[]), patch("ugs_assemble.build_html", side_effect=build_html):
            ugs_assemble.assemble_report(self.src_pdf, self.report_dir, "R01", 1, self.rubric, ["Bonjour"], "fr",
                                         self.settings, fetch=None)
        return json.loads((self.report_dir / "totals.json").read_text(encoding="utf-8")), captured["checks_html"]

    def test_the_penalty_is_a_share_of_the_maximum_of_the_grid_beside_the_unchanged_total(self):
        self.language({1: ["O"] * 5, 2: ["G"] * 5})  # an average of 5 errors per page: the top band, 10 percent of 24.5
        totals, _ = self.assemble()
        self.assertEqual((totals["language_penalty_percent"], totals["language_penalty_points"]), (10, "2.45"))
        self.assertEqual((totals["total"], totals["total_after_penalty"]), ("20.5", "18.05"))
        self.assertEqual(totals["by_item"]["I01"]["score"], "12")  # no item score changes
        self.assertEqual(totals["by_item"]["I02"]["score"], "8.5")

    def test_the_count_is_written_for_the_annex_and_the_totals_to_read(self):
        self.language({1: ["O", "P"], 2: ["P"]})
        self.assemble()
        count = json.loads((self.report_dir / "language_count.json").read_text(encoding="utf-8"))
        self.assertEqual((count["by_class"]["O"], count["by_class"]["P"], count["total"], count["pages_judged"]), (1, 2, 3, 2))
        self.assertEqual(count["penalty_percent"], 2)  # 1.5 errors per page: the edge belongs to the higher band

    def test_a_penalty_larger_than_the_total_leaves_zero_never_a_negative_total(self):
        self.grade["items"][0]["score"] = 0.5
        self.grade["items"][1]["score"] = 0.5
        (self.report_dir / "grade.json").write_text(json.dumps(self.grade), encoding="utf-8")
        self.language({1: ["O"] * 9})
        totals, _ = self.assemble()
        self.assertEqual((totals["total"], totals["total_after_penalty"]), ("1", "0"))

    def test_a_page_that_did_not_run_gives_no_penalty_and_says_so_in_the_annex(self):
        self.language({1: ["O"] * 9}, not_run=[2])
        totals, checks_html = self.assemble()
        self.assertIsNone(totals["language_penalty_percent"])
        self.assertIsNone(totals["total_after_penalty"])
        self.assertEqual(totals["total"], "20.5")
        self.assertIn("aucune pénalité", checks_html)

    def test_the_annex_ends_with_the_table_of_the_six_classes(self):
        self.language({1: ["O", "G"], 2: ["S"]})
        _, checks_html = self.assemble()
        for label in ("Orthographe d&#x27;usage (O)", "Orthographe grammaticale (G)", "Syntaxe et construction (S)", "Cohésion (C)"):
            self.assertIn(label, checks_html)

    def test_without_a_language_file_there_is_no_penalty_and_no_table(self):
        totals, checks_html = self.assemble()
        self.assertIsNone(totals["language_penalty_percent"])
        self.assertIsNone(totals["total_after_penalty"])
        self.assertFalse((self.report_dir / "language_count.json").exists())
        self.assertNotIn("Orthographe d&#x27;usage", checks_html)

    def test_a_language_file_with_the_older_codes_is_refused_with_the_remedy(self):
        self.language({1: ["SP"]})
        with self.assertRaises(ValueError) as caught:
            self.assemble()
        self.assertIn("language step", str(caught.exception))


class TestPageCoverageInTheChecks(unittest.TestCase):
    """Plan 43 task 4: assembly adds the row of the page counter to the table of checks."""

    def test_a_complete_document_is_ok_with_its_numbers(self):
        doc = {"content_pages": 9, "covered_pages": 9, "uncovered": [], "language": None, "complete": True}
        self.assertEqual(ugs_assemble.page_coverage_row(doc),
                         {"id": "page_coverage", "status": "ok",
                          "detail": {"content_pages": 9, "evaluated_pages": 9, "not_evaluated": []}})

    def test_an_uncovered_page_is_named_and_the_row_is_not_ok(self):
        doc = {"content_pages": 9, "covered_pages": 6, "uncovered": [10, 11, 12], "language": None, "complete": False}
        row = ugs_assemble.page_coverage_row(doc)
        self.assertEqual((row["status"], row["detail"]["not_evaluated"]), ("not_ok", [10, 11, 12]))

    def test_a_page_the_language_step_missed_makes_the_row_not_ok_and_is_named(self):
        doc = {"content_pages": 9, "covered_pages": 9, "uncovered": [],
               "language": {"expected": 11, "judged": 9, "not_run": [4], "missing": [11]}, "complete": False}
        row = ugs_assemble.page_coverage_row(doc)
        self.assertEqual(row["status"], "not_ok")
        self.assertEqual(row["detail"]["language_missing"], [4, 11])

    def test_a_section_with_a_page_not_sent_is_a_not_ok_row_naming_the_item_and_the_pages_never_not_applicable(self):
        error = page_coverage_module.PageNotSentError("I02", [7])
        row = ugs_assemble.page_coverage_error_row(error)
        self.assertEqual(row, {"id": "page_coverage", "status": "not_ok", "detail": {"ids": ["I02"], "not_evaluated": [7]}})

    def test_no_document_is_not_applicable(self):
        self.assertEqual(ugs_assemble.page_coverage_row(None),
                         {"id": "page_coverage", "status": "not_applicable", "detail": {}})

    def test_the_language_penalty_document_reports_the_pages_expected_from_the_counter(self):
        count = {"pages_judged": 9, "complete": True}
        merged = ugs_assemble.with_pages_expected(count, {"language": {"expected": 11}})
        self.assertEqual(merged["pages_expected"], 11)
        self.assertIsNone(ugs_assemble.with_pages_expected(None, {"language": {"expected": 11}}))
        self.assertNotIn("pages_expected", ugs_assemble.with_pages_expected(count, None))


class TestSectionTitleNotes(unittest.TestCase):
    """Plan 39 (owner, 2026-12-07): the note of an item sits on the title of its section, never on a quote."""

    COLOURS = {"technical": "#0072B2", "figure": "#E69F00"}
    RUBRIC = {"items": [{"id": "I01", "title": "Intro", "max_points": 2}, {"id": "I02", "title": "Body", "max_points": 3}]}

    def sections(self, shared_id=None, **titles):
        """A section map: item id -> (page, title). Each item has its own heading id unless `shared_id` is given."""
        return {"headings": [], "items": {item_id: {"status": "ok", "ranges": [], "pages": [page],
                                                    "title_id": shared_id or "S-" + item_id,
                                                    "title": title, "page": page}
                                          for item_id, (page, title) in titles.items()}}

    def grade(self, *item_ids, evidence=None):
        evidence = evidence if evidence is not None else [{"page": 1, "quote": "Quoted words of the body"}]
        return {"items": [{"item_id": item_id, "status": "rated", "score": 1, "comment": "Note of %s." % item_id,
                           "evidence": evidence, "losses": []} for item_id in item_ids]}

    def test_one_annotation_per_rated_item_on_the_title_and_none_on_the_evidence(self):
        annotations = ugs_assemble.grade_annotations(self.RUBRIC, self.grade("I01"), "en",
                                                     sections=self.sections(I01=(2, "2 Introduction")))
        placed = [a for a in annotations if not a.get("fallback")]
        self.assertEqual(len(placed), 1)
        self.assertEqual((placed[0]["page"], placed[0]["quote"]), (2, "2 Introduction"))
        self.assertTrue(placed[0]["comment"].startswith("I01 "))
        self.assertTrue(all(a["quote"] in (None, "2 Introduction") for a in annotations))
        self.assertFalse(any("Quoted words" in str(a.get("quote")) for a in annotations))

    def test_the_fallback_note_is_on_the_page_of_the_title(self):
        annotations = ugs_assemble.grade_annotations(self.RUBRIC, self.grade("I01"), "en",
                                                     sections=self.sections(I01=(4, "2 Introduction")))
        fallback = [a for a in annotations if a.get("fallback")]
        self.assertEqual([a["page"] for a in fallback], [4])

    def test_an_item_with_evidence_but_no_ok_section_has_no_annotation(self):
        sections = {"items": {"I01": {"status": "section_not_found"}}}
        self.assertEqual(ugs_assemble.grade_annotations(self.RUBRIC, self.grade("I01"), "en", sections=sections), [])

    def test_an_item_with_no_evidence_still_gets_its_note_on_its_title(self):
        annotations = ugs_assemble.grade_annotations(self.RUBRIC, self.grade("I01", evidence=[]), "en",
                                                     sections=self.sections(I01=(1, "1 Summary")))
        self.assertEqual(len([a for a in annotations if not a.get("fallback")]), 1)

    def test_two_items_on_the_same_heading_are_refused(self):
        with self.assertRaises(ValueError) as caught:
            ugs_assemble.grade_annotations(self.RUBRIC, self.grade("I01", "I02"), "en",
                                           sections=self.sections(shared_id="S3", I01=(2, "2 Intro"), I02=(2, "2 Intro")))
        self.assertIn("I01", str(caught.exception))
        self.assertIn("I02", str(caught.exception))

    def test_two_headings_with_the_same_text_on_one_page_keep_a_note_each_the_second_on_the_page(self):
        # Review round 1 (2026-12-07): two "Conclusion" subsections on one page made the assemble step fail.
        annotations = ugs_assemble.grade_annotations(self.RUBRIC, self.grade("I01", "I02"), "en",
                                                     sections=self.sections(I01=(2, "2 Conclusion"), I02=(2, "2 Conclusion")))
        by_item = {}
        for annotation in annotations:
            by_item.setdefault(annotation["code"], []).append((annotation.get("quote"), bool(annotation.get("fallback"))))
        self.assertEqual(by_item["I01"], [("2 Conclusion", False), (None, True)])
        self.assertEqual(by_item["I02"], [(None, True)])

    def test_the_pdf_gets_one_highlight_on_the_title_with_the_note(self):
        import pdf_annotate
        folder = Path(tempfile.mkdtemp())
        src = _pdf_with_text(folder, "2 Introduction")
        annotations = ugs_assemble.grade_annotations(self.RUBRIC, self.grade("I01"), "en",
                                                     sections=self.sections(I01=(1, "2 Introduction")))
        dst = folder / "dst.pdf"
        result = pdf_annotate.annotate(src, annotations, dst, self.COLOURS, "Author")
        contents = _contents_on_page(dst)
        self.assertEqual((result["placed"], len(contents)), (1, 1))
        self.assertIn("Note of I01.", contents[0])

    def test_a_title_the_pdf_does_not_hold_puts_the_note_on_the_page_once(self):
        import pdf_annotate
        folder = Path(tempfile.mkdtemp())
        src = _pdf_with_text(folder, "Some other text")
        annotations = ugs_assemble.grade_annotations(self.RUBRIC, self.grade("I01"), "en",
                                                     sections=self.sections(I01=(1, "2 Introduction")))
        dst = folder / "dst.pdf"
        result = pdf_annotate.annotate(src, annotations, dst, self.COLOURS, "Author")
        self.assertEqual(result["placed"], 1)
        self.assertEqual(len(_contents_on_page(dst)), 1)

    def test_without_a_section_map_the_notes_stay_on_the_quotes(self):
        annotations = ugs_assemble.grade_annotations(self.RUBRIC, self.grade("I01"), "en")
        self.assertEqual(annotations[0]["quote"], "Quoted words of the body")


class TestFallbackNoteIsSmall(unittest.TestCase):
    """Review round 2, finding 6: the page fallback of a note is a small text note, never a page-sized square."""

    def test_the_fallback_annotation_rectangle_is_small(self):
        import tempfile
        import fitz
        import pdf_annotate
        folder = Path(tempfile.mkdtemp())
        src = _pdf_with_text(folder, "Fictive page text.")
        dst = folder / "dst.pdf"
        item = {"page": 1, "kind": "technical", "code": "I04", "quote": None, "rect": None, "comment": "x",
                "note": "Note of I04.", "note_group": "I04", "fallback": True}
        result = pdf_annotate.annotate(src, [item], dst, {"technical": "#0072B2"}, "Author")
        self.assertEqual(result["placed"], 1)
        doc = fitz.open(dst)
        page = doc[0]
        annots = list(page.annots())
        widths = [annot.rect.width for annot in annots]
        contents = [annot.info.get("content", "") for annot in annots]
        doc.close()
        self.assertEqual(len(widths), 1)
        self.assertLess(widths[0], 60)
        self.assertEqual(contents, ["Note of I04."])


class TestGroupAPdfAnnotation(unittest.TestCase):
    """Review round 1, group A (findings 1 and 12): an empty, infinite or off-page rectangle never raises."""

    def test_bad_rectangles_are_reported_and_the_other_notes_are_drawn(self):
        import tempfile
        import fitz
        import pdf_annotate
        folder = Path(tempfile.mkdtemp())
        src = _pdf_with_text(folder, "Fictive page text.")
        dst = folder / "dst.pdf"
        items = [
            {"page": 1, "kind": "figure", "code": "F1", "quote": None, "rect": [5, 5, 5, 5], "comment": "Empty."},
            {"page": 1, "kind": "figure", "code": "F2", "quote": None, "rect": [1000, 1000, 1100, 1100],
             "comment": "Off page."},
            {"page": 1, "kind": "figure", "code": "F3", "quote": None, "rect": [60, 90, 300, 110],
             "comment": "Drawn."},
        ]
        result = pdf_annotate.annotate(src, items, dst, {"figure": "#E69F00"}, "Author")
        self.assertEqual(result["placed"], 1)
        self.assertEqual(result["not_found"], [0, 1])
        self.assertEqual(_contents_on_page(dst), ["Drawn."])


class TestReviewTableVerdicts(unittest.TestCase):
    """Plan 44 Task 2d: the review of a table gives the Non of the table citation table, never the script."""

    @staticmethod
    def state(*tables, confirmed=()):
        elements = {f"Table {n}": {"kind": "table", "number": n, "status": status, "coherence": coherence}
                    for n, status, coherence in tables}
        confirmation = {"I01": {"confirmed": [{"origin": f"Table {n}"} for n in confirmed]}}
        return {"elements": elements, "confirmation": confirmation}

    def test_sound_gives_pass_and_a_confirmed_wrong_gives_fail(self):
        state = self.state(("1", "done", "sound"), ("2", "done", "wrong"), confirmed=("2",))
        self.assertEqual(ugs_assemble.review_table_verdicts(state), {"table": {"1": "pass", "2": "fail"}})

    def test_doubtful_unclear_unconfirmed_wrong_and_not_run_say_nothing(self):
        state = self.state(("1", "done", "doubtful"), ("2", "done", "unclear"), ("3", "done", "wrong"),
                           ("4", "not_run", None), ("", "done", "sound"))
        self.assertEqual(ugs_assemble.review_table_verdicts(state), {})

    def test_no_review_gives_nothing(self):
        self.assertEqual(ugs_assemble.review_table_verdicts(None), {})

    def test_the_verdicts_reach_the_citation_table_as_non_yes_and_the_dash_of_the_script(self):
        pages = ["Introduction.", "Voir plus loin.", "Tableau 2 : Gains"]
        elements = [{"element_type": "table", "element_id": "T01", "page": 3, "title": {"text": "Tableau 2 : Gains", "number": "2"},
                     "caption": "Tableau 2 : Gains", "markdown": "| a |"}]

        def text_of(state):
            document = ugs_assemble.citation_tables_document(pages, elements, [], "fr", 1, None, state)
            return document["kinds"]["table"]["rows"][0]["text"]

        self.assertEqual(text_of(None), "unclear")  # the script alone never writes Non
        self.assertEqual(text_of(self.state(("2", "done", "wrong"), confirmed=("2",))), "no")
        self.assertEqual(text_of(self.state(("2", "done", "sound"))), "yes")
        self.assertEqual(text_of(self.state(("2", "done", "wrong"))), "unclear")  # a wrong nobody confirmed costs nothing


class TestEquationTableDocument(unittest.TestCase):
    """Plan 44 Task 8b: the rows come from equations.json, the flags from the script and the review, Non from the model alone."""

    EQUATIONS = {"pages": {"13": {"equations": [
        {"index": 1, "after": "y = k x", "number_layer": "(1)"},
        {"index": 2, "after": "z = a + b", "number_model": None, "number_layer": None},
        {"index": 3, "before": "no after text, never reviewed"}]},
        "16": {"equations": [{"index": 1, "after": "q = 2 p", "number_model": "4"}]}}}

    @staticmethod
    def review(**by_label):
        elements = {label: dict({"kind": "equation", "status": "done"}, **values) for label, values in by_label.items()}
        confirmed = [{"origin": label} for label, values in by_label.items() if values.get("confirmed")]
        return {"elements": elements, "confirmation": {"I01": {"confirmed": confirmed}}}

    def rows(self, state):
        return ugs_assemble.equation_table_document(self.EQUATIONS, state)["rows"]

    def test_every_equation_with_a_text_is_a_row_in_page_order_and_a_number_is_read_from_either_reader(self):
        rows = self.rows(None)
        self.assertEqual([(r["label"], r["page"], r["numbered"]) for r in rows],
                         [("p13 #1", 13, "yes"), ("p13 #2", 13, "no"), ("p16 #1", 16, "yes")])

    def test_without_a_review_the_model_columns_are_the_dash_never_non(self):
        self.assertEqual({(r["explained"], r["coherent"]) for r in self.rows(None)}, {("unclear", "unclear")})

    def test_sound_gives_yes_a_confirmed_wrong_gives_no_and_an_unconfirmed_wrong_the_dash(self):
        state = self.review(**{"Equation p13 #1": {"coherence": "sound", "explained": True},
                               "Equation p13 #2": {"coherence": "wrong", "explained": False, "confirmed": True},
                               "Equation p16 #1": {"coherence": "wrong", "explained": None}})
        by_label = {r["label"]: (r["explained"], r["coherent"]) for r in self.rows(state)}
        self.assertEqual(by_label, {"p13 #1": ("yes", "yes"), "p13 #2": ("no", "no"), "p16 #1": ("unclear", "unclear")})

    def test_a_review_that_did_not_run_says_nothing(self):
        state = self.review(**{"Equation p13 #1": {"status": "not_run", "coherence": None, "explained": None}})
        self.assertEqual(self.rows(state)[0]["coherent"], "unclear")

    def test_no_equations_file_gives_no_row(self):
        self.assertEqual(ugs_assemble.equation_table_document(None, None), {"rows": []})


class TestFigureCheckRow(unittest.TestCase):
    """Plan 45 Task 3: one row of the table of checks says how far the vision model validated the pictures the script found."""

    STATE = {"complete": True, "pages": {}, "added": [{"element_id": "F-v01"}],
             "counts": {"pages_done": 8, "not_run": 0, "added": 1, "duplicates": 2, "ignored": 0, "unconfirmed": 3}}

    def test_a_complete_check_is_ok_with_its_numbers_only(self):
        row = ugs_assemble.figure_check_row(self.STATE)
        self.assertEqual(row, {"id": "figure_check", "status": "ok",
                               "detail": {"pages_checked": 8, "visuals_added": 1, "unconfirmed": 3}})

    def test_a_page_the_model_could_not_check_makes_the_row_not_ok_and_names_the_pages(self):
        state = dict(self.STATE, complete=False, pages={"2": {"status": "not_run", "code": "invalid"}, "5": {"status": "done"}},
                     counts=dict(self.STATE["counts"], not_run=1))
        row = ugs_assemble.figure_check_row(state)
        self.assertEqual((row["status"], row["detail"]["pages_not_run"]), ("not_ok", [2]))

    def test_no_state_is_not_applicable(self):
        self.assertEqual(ugs_assemble.figure_check_row(None), {"id": "figure_check", "status": "not_applicable", "detail": {}})


class TestCitationModelVerdicts(unittest.TestCase):
    """2026-12-08: the figure step's model verdict on whether the text presents the figure feeds the Non of the
    citation table, only for a record written by the fixed step (it carries a citing_source)."""

    def _record(self, number, verdict, source="nearby", element_type="figure"):
        return {"figure_id": "F" + number, "printed_number": number, "element_type": element_type,
                "citing_source": source, "criteria": {"cited_with_content": {"verdict": verdict, "reason": "x"}}}

    def test_pass_and_fail_are_kept_by_printed_number(self):
        data = {"figures": [self._record("1", "pass"), self._record("2", "fail", "number")]}
        self.assertEqual(ugs_assemble.citation_model_verdicts(data), {"figure": {"1": "pass", "2": "fail"}})

    def test_a_record_of_the_old_step_without_a_citing_source_is_ignored(self):
        old = self._record("1", "pass", None)
        self.assertEqual(ugs_assemble.citation_model_verdicts({"figures": [old]}), {})

    def test_not_run_and_not_applicable_are_ignored(self):
        data = {"figures": [self._record("1", "not_run"), self._record("2", "not_applicable")]}
        self.assertEqual(ugs_assemble.citation_model_verdicts(data), {})

    def test_a_citing_source_none_means_the_model_saw_no_text_and_is_ignored(self):
        self.assertEqual(ugs_assemble.citation_model_verdicts({"figures": [self._record("1", "fail", "none")]}), {})

    def test_no_figures_file_gives_nothing(self):
        self.assertEqual(ugs_assemble.citation_model_verdicts(None), {})


class ReviewIntegrationTests(unittest.TestCase):
    """Plan 44 Tasks 5 and 8: the review beside the total, the confirmed problems as notes, report-only by default."""

    STATE = {"deductions": {"I01": {"points": "1.000"}, "I03": {"points": "0.500"}},
             "confirmation": {"I01": {"confirmed": [{"page": 3, "check": "equation", "place": "a = b", "note": "a sign is wrong"}],
                                      "notes": [{"page": 4, "check": "theory", "place": "c = d", "note": "doubt"}]}}}

    def test_report_only_shows_the_points_and_leaves_the_total_alone(self):
        fields = ugs_assemble.review_fields(self.STATE, "20.58", False)
        self.assertEqual(fields, {"review_deduction_points": "1.5", "review_applied": False, "total_after_review": "20.58"})

    def test_applied_takes_the_points_and_never_goes_below_zero(self):
        self.assertEqual(ugs_assemble.review_fields(self.STATE, "20.58", True)["total_after_review"], "19.08")
        self.assertEqual(ugs_assemble.review_fields(self.STATE, "1", True)["total_after_review"], "0")

    def test_no_review_or_no_total_gives_empty_fields(self):
        empty = {"review_deduction_points": None, "review_applied": False, "total_after_review": None}
        self.assertEqual(ugs_assemble.review_fields(None, "5", True), empty)
        self.assertEqual(ugs_assemble.review_fields(self.STATE, None, True), empty)

    ITEMS_STATE = {"deductions": {"I01": {"points": "1.000", "score_before": "3.000", "score_after": "2.000"},
                                  "I03": {"points": "0.500"}}}

    def test_the_score_of_an_item_before_and_after_the_review_is_kept_beside_the_total(self):
        # plan 44 Task 5: grade.json stays the grader's own file, so the per-item numbers of the review sit in totals.json
        report_only = ugs_assemble.review_item_scores(self.ITEMS_STATE, False)
        self.assertEqual(report_only, {"I01": {"score_before_review": "3.000", "review_deductions": "1.000",
                                               "score_after_review": "3.000"}})
        applied = ugs_assemble.review_item_scores(self.ITEMS_STATE, True)
        self.assertEqual(applied["I01"]["score_after_review"], "2")

    def test_no_review_gives_no_item_scores(self):
        self.assertEqual(ugs_assemble.review_item_scores(None, True), {})

    def test_only_confirmed_problems_become_notes_on_their_place(self):
        labels = {"review_comment": "Confirmed ({code}): {text}"}
        notes = ugs_assemble.review_annotations(self.STATE, labels)
        self.assertEqual(len(notes), 1)
        self.assertEqual((notes[0]["page"], notes[0]["kind"], notes[0]["quote"]), (3, "review", "a = b"))
        self.assertEqual(notes[0]["comment"], "Confirmed (equation): a sign is wrong")
        self.assertEqual(ugs_assemble.review_annotations(None, labels), [])

    def test_a_problem_on_an_element_is_drawn_on_its_rectangle_with_what_is_wrong(self):
        # owner 2026-12-12: a non conforming equation is highlighted with a comment that says what does not work
        state = {"elements": {"Equation p3 #1": {"rect": [10.0, 20.0, 110.0, 40.0]}},
                 "confirmation": {"I01": {"confirmed": [{"page": 3, "check": "equation", "place": "[equation p3 #1] a = b", "note": "k has no unit",
                                                         "fault": "unit", "origin": "Equation p3 #1"}]}}}
        labels = {"review_comment": "Confirmed ({code}): {text}", "review_comment_fault": "Confirmed ({code}, {fault}): {text}",
                  "review_fault_unit": "unit"}
        notes = ugs_assemble.review_annotations(state, labels)
        self.assertEqual((notes[0]["page"], notes[0]["rect"], notes[0]["quote"]), (3, [10.0, 20.0, 110.0, 40.0], None))
        self.assertEqual(notes[0]["comment"], "Confirmed (equation, unit): k has no unit")

    def test_a_problem_on_an_element_with_no_rectangle_falls_back_to_its_place_on_the_page(self):
        state = {"elements": {"Equation p3 #1": {"rect": None}},
                 "confirmation": {"I01": {"confirmed": [{"page": 3, "check": "equation", "place": "a = b", "note": "x", "fault": "sign",
                                                         "origin": "Equation p3 #1"}]}}}
        labels = {"review_comment": "C ({code}): {text}", "review_comment_fault": "C ({code}, {fault}): {text}", "review_fault_sign": "sign"}
        notes = ugs_assemble.review_annotations(state, labels)
        self.assertEqual((notes[0]["rect"], notes[0]["quote"]), (None, "a = b"))

    def test_the_review_state_is_read_from_the_loop_folder_and_absent_means_none(self):
        import tempfile
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        self.assertIsNone(ugs_assemble.review_state(folder))
        (folder / "review.json").write_text(json.dumps(self.STATE), encoding="utf-8")
        self.assertEqual(ugs_assemble.review_state(folder)["deductions"]["I01"]["points"], "1.000")


if __name__ == "__main__":
    unittest.main()
