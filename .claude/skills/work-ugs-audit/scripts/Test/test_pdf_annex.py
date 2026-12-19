# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-13

import contextlib
import html
import io
import json
import sys
import unittest
import tempfile
from pathlib import Path

# Add the parent folder of the Test folder to sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

# Add the figure-review Test folder to sys.path for _pdf_fixtures
sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent / "figure-review" / "scripts" / "Test"))

import pdf_annex
from _pdf_fixtures import make_report

class TestPdfAnnex(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.test_dir = Path(self.tmpdir.name)
        self.pdf_path = self.test_dir / "report.pdf"
        
        # Create a simple PDF
        pages = [{"text": "Page 1 content", "font_size": 12}]
        make_report(self.pdf_path, pages)
        
        self.rubric = {
            "items": [
                {"id": "I01", "title": "Item 1", "max_points": 1.0},
                {"id": "I02", "title": "Item 2", "max_points": 1.0}
            ]
        }
        
        self.grade = {
            "items": [
                {"item_id": "I01", "status": "rated", "score": 0.5, "comment": "Good start"},
                {"item_id": "I02", "status": "rated", "score": 1.0, "comment": "Perfect"}
            ]
        }
        
        self.totals = {
            "total": "1.5",
            "by_item": {
                "I01": 0.5,
                "I02": 1.0
            }
        }

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_annex_pages_are_appended_and_text_is_readable(self):
        rows = pdf_annex.render_rows(self.rubric, self.grade, self.totals)
        html = pdf_annex.build_html("Template {{REPORT_ID}} {{LOOP}} {{ROWS}} {{TOTAL}}", rows, "R01", 1, "1.5")
        pages_added = pdf_annex.append_annex(self.pdf_path, html)
        
        self.assertGreater(pages_added, 0)
        
        import fitz
        doc = fitz.open(str(self.pdf_path))
        full_text = ""
        for page in doc:
            full_text += page.get_text()
        
        self.assertIn("Item 1", full_text)
        self.assertIn("0.5 / 1", full_text)
        self.assertIn("1.5", full_text)
        doc.close()

    def test_long_comments_span_pages_without_clipping(self):
        long_comment = "This is a very long comment that should span multiple pages if the layout requires it. " * 50
        self.grade["items"][0]["comment"] = long_comment
        
        rows = pdf_annex.render_rows(self.rubric, self.grade, self.totals)
        html = pdf_annex.build_html("Template {{REPORT_ID}} {{LOOP}} {{ROWS}} {{TOTAL}}", rows, "R01", 1, "1.5")
        pdf_annex.append_annex(self.pdf_path, html)
        
        import fitz
        doc = fitz.open(str(self.pdf_path))
        full_text = ""
        for page in doc:
            full_text += page.get_text()
        
        self.assertIn(" ".join(long_comment.split()), " ".join(full_text.split()))
        doc.close()

    def test_html_special_characters_are_escaped(self):
        self.grade["items"][0]["comment"] = "A < B & C > D"
        rows = pdf_annex.render_rows(self.rubric, self.grade, self.totals)
        
        self.assertIn("&lt;", rows)
        self.assertIn("&amp;", rows)
        self.assertIn("&gt;", rows)
        self.assertNotIn("< B", rows)

    def test_not_run_item_shows_not_run_and_the_total_is_a_dash(self):
        self.grade["items"][0]["status"] = "not_run"
        self.grade["items"][0]["score"] = None
        self.totals["total"] = None
        
        rows = pdf_annex.render_rows(self.rubric, self.grade, self.totals)
        html = pdf_annex.build_html("Template {{REPORT_ID}} {{LOOP}} {{ROWS}} {{TOTAL}}", rows, "R01", 1, None)
        
        self.assertIn("not_run", rows)
        self.assertIn("-", html)

    def test_accents_render(self):
        self.grade["items"][0]["comment"] = "Café au lait"
        rows = pdf_annex.render_rows(self.rubric, self.grade, self.totals)
        html = pdf_annex.build_html("Template {{REPORT_ID}} {{LOOP}} {{ROWS}} {{TOTAL}}", rows, "R01", 1, "1.5")
        
        self.assertIn("Café", rows)

    def test_an_unreplaced_placeholder_raises(self):
        with self.assertRaises(pdf_annex.AnnexError):
            pdf_annex.build_html("Template {{REPORT_ID}} {{LOOP}} {{ROWS}} {{TOTAL}} {{UNKNOWN}}", "rows", "R01", 1, "1.5")

    def test_original_pages_are_unchanged(self):
        import fitz
        doc = fitz.open(str(self.pdf_path))
        original_text = doc[0].get_text()
        doc.close()
        
        rows = pdf_annex.render_rows(self.rubric, self.grade, self.totals)
        html = pdf_annex.build_html("Template {{REPORT_ID}} {{LOOP}} {{ROWS}} {{TOTAL}}", rows, "R01", 1, "1.5")
        pdf_annex.append_annex(self.pdf_path, html)
        
        doc = fitz.open(str(self.pdf_path))
        new_text = doc[0].get_text()
        doc.close()
        
        self.assertEqual(original_text, new_text)

    def _write_inputs(self):
        paths = {}
        for name, data in (("rubric", self.rubric), ("grade", self.grade), ("totals", self.totals)):
            paths[name] = self.test_dir / f"{name}.json"
            paths[name].write_text(json.dumps(data), encoding="utf-8")
        return paths

    def _argv(self, paths, pdf=None):
        return ["--pdf", str(pdf or self.pdf_path), "--rubric", str(paths["rubric"]),
                "--grade", str(paths["grade"]), "--totals", str(paths["totals"]),
                "--report-id", "R01", "--loop", "1"]

    def test_main_with_the_default_template_adds_pages_and_prints_only_a_count(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = pdf_annex.main(self._argv(self._write_inputs()))
        self.assertEqual(code, 0)
        self.assertTrue(buffer.getvalue().strip().isdigit())

    def test_main_refuses_a_missing_input_without_naming_the_path(self):
        paths = self._write_inputs()
        paths["grade"].unlink()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = pdf_annex.main(self._argv(paths))
        self.assertEqual(code, 2)
        self.assertNotIn(self.test_dir.name, err.getvalue())

    def test_main_refuses_a_file_that_is_not_a_pdf_and_leaves_it_unchanged(self):
        fake = self.test_dir / "not_a_pdf.pdf"
        fake.write_bytes(b"plain text, not a pdf")
        with contextlib.redirect_stderr(io.StringIO()):
            code = pdf_annex.main(self._argv(self._write_inputs(), pdf=fake))
        self.assertEqual(code, 2)
        self.assertEqual(fake.read_bytes(), b"plain text, not a pdf")


LABELS_FILE = Path(__file__).parent.parent.parent / "assets" / "annex_labels.json"
MODELS = {"corrector": {"role": "role-a", "model": "tag-a"}, "auditor": {"role": "role-b", "model": "tag-b"}}


def _entry(loop, grade_items, total, models=MODELS):
    """One loop of the history of an annex: its grade, its totals and its models file (fictitious data)."""
    return {"loop": loop, "grade": {"items": grade_items}, "totals": {"total": total}, "models": models}


def _graded(item_id, score, audit_score=None, status="rated"):
    """One grade record of a fictitious item, with the auditor's note when there is one."""
    record = {"item_id": item_id, "status": status, "score": score, "comment": "ok"}
    if audit_score is not None:
        record["audit_score"] = audit_score
    return record


class TestReplaceAnnex(unittest.TestCase):
    """Owner 2026-12-12: the annex can be edited and put back in the annotated report."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.pdf = Path(self.tmpdir.name) / "annotated.pdf"
        make_report(self.pdf, [{"text": "Body page of the report"}])
        self.first = pdf_annex.append_annex(self.pdf, "<html><body><p>First annex text</p></body></html>")

    def text(self):
        import fitz
        with fitz.open(str(self.pdf)) as doc:
            return doc.page_count, "\n".join(page.get_text() for page in doc)

    def test_the_old_annex_is_replaced_by_the_edited_one_and_the_report_pages_are_kept(self):
        count, _ = self.text()
        added = pdf_annex.replace_annex(self.pdf, 2, "<html><body><p>Edited annex text</p></body></html>")
        new_count, text = self.text()
        self.assertEqual((count - self.first, added), (1, new_count - 1))
        self.assertIn("Edited annex text", text)
        self.assertIn("Body page of the report", text)
        self.assertNotIn("First annex text", text)

    def test_a_recorded_annex_that_no_longer_matches_the_pdf_is_refused_and_a_stale_copy_is_cleared(self):
        # review round 1: an annex.json older than the PDF would make the command delete report pages
        count, _ = self.text()
        before = self.pdf.read_bytes()
        with self.assertRaises(pdf_annex.AnnexError):
            pdf_annex.replace_annex(self.pdf, 2, "<html><body><p>x</p></body></html>", expected_pages=self.first + 1)
        self.assertEqual(self.pdf.read_bytes(), before)
        stale = self.pdf.with_name(self.pdf.name + ".new")
        stale.write_bytes(b"left by a crash")
        added = pdf_annex.replace_annex(self.pdf, 2, "<html><body><p>Edited annex text</p></body></html>", expected_pages=self.first)
        self.assertFalse(stale.exists())
        self.assertGreater(added, 0)

    def test_a_first_page_that_would_drop_the_whole_report_or_lies_past_the_end_is_refused_and_the_file_is_untouched(self):
        before = self.pdf.read_bytes()
        for first in (1, 0, 99):
            with self.assertRaises(pdf_annex.AnnexError):
                pdf_annex.replace_annex(self.pdf, first, "<html><body><p>x</p></body></html>")
        self.assertEqual(self.pdf.read_bytes(), before)


class TestAnnexScoreColumns(unittest.TestCase):
    """Plan 36, owner 2026-12-07: two notes per item and per loop, the corrector's and the auditor's, each column
    headed by its role and its model; a later loop adds two revision columns; the professor decides."""

    def setUp(self):
        self.rubric = {"items": [{"id": "I01", "title": "Item one", "max_points": 10},
                                 {"id": "I02", "title": "Item two", "max_points": 5}]}
        self.fr = pdf_annex.load_labels(LABELS_FILE, "fr")
        self.en = pdf_annex.load_labels(LABELS_FILE, "en")
        self.loop1 = _entry(1, [_graded("I01", 8.75, 8.0), _graded("I02", 4.0)], "12.75")
        self.loop2 = _entry(2, [_graded("I01", 9.0, 9.0), _graded("I02", 4.5, 4.0)], "13.5")

    def rows(self, history, labels=None):
        current = history[-1]
        return pdf_annex.render_rows(self.rubric, current["grade"], current["totals"], labels or self.fr,
                                     history=history)

    def test_loop_one_shows_the_corrector_note_then_the_auditor_note(self):
        rows = self.rows([self.loop1])
        first = rows.split("</tr>")[0]
        self.assertIn("<td>8.75</td><td>8</td>", first)

    def test_a_missing_auditor_note_is_a_dash_never_zero(self):
        second = self.rows([self.loop1]).split("</tr>")[1]
        self.assertIn("<td>4</td><td>-</td>", second)

    def test_the_header_names_the_role_and_the_model_in_french(self):
        header = pdf_annex.render_header(self.fr, [self.loop1])
        for text in ("Correcteur", "tag-a", "Auditeur", "tag-b"):
            self.assertIn(text, header)

    def test_the_header_names_the_role_and_the_model_in_english(self):
        header = pdf_annex.render_header(self.en, [self.loop1])
        for text in ("Corrector", "tag-a", "Auditor", "tag-b"):
            self.assertIn(text, header)
        self.assertNotIn("Correcteur", header)

    def test_a_loop_with_no_models_file_shows_the_role_name(self):
        header = pdf_annex.render_header(self.fr, [_entry(1, [], "0", models=None)])
        self.assertIn("Correcteur", header)
        self.assertNotIn("tag-a", header)

    def test_a_model_not_recorded_shows_the_role_of_the_loop_file(self):
        header = pdf_annex.render_header(self.fr, [_entry(1, [], "0", models={
            "corrector": {"role": "role-a", "model": None}, "auditor": {"role": "role-b", "model": None}})])
        self.assertIn("role-a", header)
        self.assertIn("role-b", header)

    def test_loop_two_adds_two_revision_columns_after_the_first_two(self):
        header = pdf_annex.render_header(self.fr, [self.loop1, self.loop2])
        self.assertEqual(header.count("<th"), 1 + 4 + 2)  # item, four notes, status, comment
        self.assertEqual(header.count("Révision 1"), 2)
        self.assertLess(header.index("Correcteur"), header.index("Révision 1"))

    def test_revision_numbers_follow_the_loops(self):
        loop3 = _entry(3, [_graded("I01", 9.5, 9.5)], "14")
        header = pdf_annex.render_header(self.en, [self.loop1, self.loop2, loop3])
        self.assertEqual((header.count("Revision 1"), header.count("Revision 2")), (2, 2))

    def test_loop_two_rows_carry_four_notes_from_the_two_loops(self):
        first = self.rows([self.loop1, self.loop2]).split("</tr>")[0]
        self.assertIn("<td>8.75</td><td>8</td><td>9</td><td>9</td>", first)

    def test_the_total_row_has_a_total_for_each_score_column(self):
        last = self.rows([self.loop1, self.loop2]).strip().split("<tr>")[-1]
        self.assertIn("Total", last)
        self.assertIn("<td>12.75</td>", last)
        self.assertIn("<td>13.5</td>", last)

    def test_the_auditor_total_is_a_dash_when_an_item_has_no_auditor_note(self):
        last = self.rows([self.loop1]).strip().split("<tr>")[-1]
        self.assertIn("<td>12.75</td><td>-</td>", last)

    def test_the_auditor_total_adds_the_notes_when_every_item_has_one(self):
        loop = _entry(1, [_graded("I01", 8.75, 8.0), _graded("I02", 4.0, 3.5)], "12.75")
        last = self.rows([loop]).strip().split("<tr>")[-1]
        self.assertIn("<td>12.75</td><td>11.5</td>", last)

    def test_an_item_the_corrector_did_not_grade_shows_its_status_and_a_dash(self):
        loop = _entry(1, [_graded("I01", None, status="not_run"), _graded("I02", 4.0, 4.0)], "4")
        first = self.rows([loop]).split("</tr>")[0]
        self.assertIn("<td>Non exécuté</td><td>-</td>", first)

    def test_the_comment_of_the_current_loop_is_unchanged(self):
        self.assertIn("ok", self.rows([self.loop1, self.loop2]).split("</tr>")[0])

    def test_widths_add_up_to_one_hundred_and_the_comment_keeps_its_minimum(self):
        minimum = self.fr["comment_min_percent"]
        for loops in (1, 2, 3):
            widths = pdf_annex.column_widths(self.fr, 2 * loops)
            total = widths["item"] + widths["status"] + widths["comment"] + widths["score"] * 2 * loops
            self.assertAlmostEqual(total, 100, delta=0.05, msg="%d loops" % loops)
            self.assertGreaterEqual(widths["comment"], minimum - 0.05, "%d loops" % loops)

    def test_a_single_note_column_keeps_the_widths_of_before(self):
        widths = pdf_annex.column_widths(self.fr, 1)
        fixed = self.fr["column_widths_percent"]
        self.assertEqual((widths["item"], widths["score"], widths["status"]),
                         (fixed["item"], fixed["score"], fixed["status"]))
        self.assertAlmostEqual(widths["comment"], 100 - sum(fixed.values()), delta=0.01)

    def test_a_history_needs_labels(self):
        with self.assertRaises(pdf_annex.AnnexError):
            pdf_annex.render_rows(self.rubric, self.loop1["grade"], self.loop1["totals"], None,
                                  history=[self.loop1])

    def test_without_a_history_the_old_four_cell_row_is_kept(self):
        rows = pdf_annex.render_rows(self.rubric, self.loop1["grade"], self.loop1["totals"], self.fr)
        self.assertEqual(rows.split("</tr>")[0].count("<td>"), 4)

    def test_the_shipped_template_gives_the_html_its_header_and_no_placeholder(self):
        template = (LABELS_FILE.parent / "annex.template.html").read_text(encoding="utf-8")
        html = pdf_annex.build_html(template, self.rows([self.loop1, self.loop2]), "R01", 2, "13.5", self.fr,
                                    history=[self.loop1, self.loop2])
        self.assertNotIn("{{", html)
        self.assertIn("Révision 1", html)

    def test_the_annex_with_two_loops_is_appended_to_a_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "report.pdf"
            make_report(pdf, [{"text": "Page 1 content", "font_size": 12}])
            template = (LABELS_FILE.parent / "annex.template.html").read_text(encoding="utf-8")
            html = pdf_annex.build_html(template, self.rows([self.loop1, self.loop2]), "R01", 2, "13.5", self.fr,
                                        history=[self.loop1, self.loop2])
            self.assertGreater(pdf_annex.append_annex(pdf, html), 0)

    def test_a_label_file_without_the_new_labels_is_named(self):
        data = json.loads(LABELS_FILE.read_text(encoding="utf-8-sig"))
        del data["fr"]["corrector"]
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "labels.json"
            broken.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(pdf_annex.AnnexError) as raised:
                pdf_annex.load_labels(broken, "fr")
        self.assertIn("corrector", str(raised.exception))

    def test_the_corrector_total_is_formatted_like_the_other_figures(self):
        loop = _entry(1, [_graded("I01", 8.75, 8.0), _graded("I02", 4.0, 3.5)], "17.50")
        last = self.rows([loop]).strip().split("<tr>")[-1]
        self.assertIn("<td>17.5</td>", last)

    def test_a_total_with_more_places_than_the_figures_keeps_its_exact_value(self):
        # Review round 2: the annex must not show a total the totals file does not hold.
        loop = _entry(1, [_graded("I01", 8.75, 8.0), _graded("I02", 4.0, 3.5)], "17.1255")
        last = self.rows([loop]).strip().split("<tr>")[-1]
        self.assertIn("<td>17.1255</td>", last)

    def test_the_header_font_comes_from_the_layout_data(self):
        self.assertIn("font-size:%gpt" % self.fr["note_header_font_pt"], pdf_annex.render_header(self.fr, [self.loop1]))
        data = json.loads(LABELS_FILE.read_text(encoding="utf-8-sig"))
        del data["layout"]["note_header_font_pt"]
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "labels.json"
            broken.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(pdf_annex.AnnexError) as raised:
                pdf_annex.load_layout(broken)
        self.assertIn("note_header_font_pt", str(raised.exception))

    def test_a_layout_without_the_comment_minimum_is_named(self):
        data = json.loads(LABELS_FILE.read_text(encoding="utf-8-sig"))
        del data["layout"]["comment_min_percent"]
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "labels.json"
            broken.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(pdf_annex.AnnexError) as raised:
                pdf_annex.load_layout(broken)
        self.assertIn("comment_min_percent", str(raised.exception))


class TestCitationTables(unittest.TestCase):
    """2026-12-08, owner order: the annex prints one validation table per kind of citation. The text column says Oui,
    - (unclear) or Non; Non is reserved for the local model."""

    DOC = {"min_words": 4, "all_adequate": False, "answer": "no", "kinds": {
        "reference": {"rows": [{"number": "1", "count": 2, "text": "yes", "adequate": True},
                               {"number": "2", "count": 0, "text": "unclear", "adequate": False}],
                      "unlisted": ["7"]},
        "figure": {"rows": [{"number": "1", "count": 0, "text": "no", "adequate": False}], "unlisted": []},
        "table": {"rows": [], "unlisted": []}}}

    def _html(self, language="fr", doc=None):
        labels = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, language)
        return pdf_annex.render_citation_tables(doc or self.DOC, labels)

    def test_one_table_per_kind_with_oui_dash_or_non_per_row(self):
        html_text = self._html("fr")
        for heading in ("Références", "Figures", "Tableaux"):
            self.assertIn(heading, html_text)
        self.assertEqual(html_text.count("<table"), 2)  # the empty kind prints a sentence, not a table
        self.assertIn("Rien à valider", html_text)
        self.assertIn("<td>Oui</td>", html_text)
        self.assertIn("<td>-</td>", html_text)
        self.assertIn("<td>Non</td>", html_text)

    def test_the_summary_answer_is_oui_dash_or_non(self):
        self.assertIn("Toutes les citations présentent un texte adéquat : Non", self._html("fr"))
        unclear = dict(self.DOC, answer="unclear")
        self.assertIn("Toutes les citations présentent un texte adéquat : -", self._html("fr", unclear))
        good = {"min_words": 4, "all_adequate": True, "answer": "yes", "kinds": {
            kind: {"rows": [{"number": "1", "count": 1, "text": "yes", "adequate": True}], "unlisted": []}
            for kind in ("reference", "figure", "table")}}
        self.assertIn("Every citation has an adequate text: Yes", self._html("en", good))

    def test_the_unlisted_numbers_are_printed(self):
        self.assertIn("7", self._html("fr").split("absents de la liste")[1][:20])

    def test_nothing_to_validate_prints_no_summary_answer(self):
        empty = {"min_words": 4, "all_adequate": None, "answer": None, "kinds": {
            kind: {"rows": [], "unlisted": []} for kind in ("reference", "figure", "table")}}
        self.assertNotIn("Toutes les citations", self._html("fr", empty))

    def test_no_document_prints_nothing(self):
        labels = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, "fr")
        self.assertEqual(pdf_annex.render_citation_tables(None, labels), "")

    def test_a_kind_without_a_label_is_refused(self):
        labels = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, "en")
        labels["citations_kind_values"] = {"reference": "References"}
        with self.assertRaises(pdf_annex.AnnexError):
            pdf_annex.render_citation_tables(self.DOC, labels)


class TestFigureCheckRowInTheAnnex(unittest.TestCase):
    """Plan 45 Task 3: the row of the figure check prints its numbers with a label in each language."""

    CHECKS = [{"id": "figure_check", "status": "not_ok",
               "detail": {"pages_checked": 8, "visuals_added": 1, "unconfirmed": 3, "pages_not_run": [2]}}]

    def test_the_row_and_its_numbers_are_labelled_in_french_and_in_english(self):
        french = pdf_annex.render_checks(self.CHECKS, pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, "fr"))
        english = pdf_annex.render_checks(self.CHECKS, pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, "en"))
        self.assertIn("Pages vérifiées", french)
        self.assertIn("Pages checked", english)
        self.assertIn("8", french)
        self.assertIn("2", english)


class TestEquationTable(unittest.TestCase):
    """Plan 44 Task 8b (owner, 2026-12-08): the fourth validation table lists every equation, numbered or not, explained
    with its variables or not, text coherent or not; Non in the last two columns is the model's alone."""

    DOC = {"rows": [{"label": "p13 #1", "page": 13, "numbered": "yes", "explained": "yes", "coherent": "yes"},
                    {"label": "p13 #2", "page": 13, "numbered": "no", "explained": "unclear", "coherent": "unclear"},
                    {"label": "p16 #1", "page": 16, "numbered": "yes", "explained": "no", "coherent": "no"}]}

    def _html(self, language="fr", doc=None):
        labels = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, language)
        return pdf_annex.render_equation_table(self.DOC if doc is None else doc, labels)

    def test_one_row_per_equation_with_oui_dash_or_non_in_each_column(self):
        text = self._html("fr")
        self.assertIn("Validation des équations", text)
        self.assertEqual(text.count("<tr>"), 4)  # the header and three equations
        self.assertIn("<td>13</td>", text)
        self.assertIn("Oui", text)
        self.assertIn("Non", text)
        self.assertIn("<td>-</td>", text)

    def test_the_english_labels_are_used_for_an_english_report(self):
        text = self._html("en")
        self.assertIn("Validation of the equations", text)
        self.assertIn("Yes", text)
        self.assertNotIn("Oui", text)

    def test_no_equation_prints_nothing_to_validate_and_no_document_prints_nothing(self):
        self.assertIn("Rien à valider", self._html("fr", {"rows": []}))
        labels = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, "fr")
        self.assertEqual(pdf_annex.render_equation_table(None, labels), "")

    def test_a_value_outside_yes_no_unclear_is_refused(self):
        bad = {"rows": [{"label": "p1 #1", "page": 1, "numbered": "maybe", "explained": "yes", "coherent": "yes"}]}
        with self.assertRaises(pdf_annex.AnnexError):
            self._html("fr", bad)

    def test_a_missing_equation_label_is_named(self):
        labels = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, "fr")
        labels.pop("equations_title")
        with self.assertRaises(pdf_annex.AnnexError) as raised:
            pdf_annex.render_equation_table(self.DOC, labels)
        self.assertIn("equations_title", str(raised.exception))


class TestEveryGradeCodeHasALabel(unittest.TestCase):
    """Measured 2026-12-07 on R01: the new code evidence_weak had no label and the assemble step stopped on it."""

    def test_every_code_of_the_one_table_has_a_label_in_both_languages(self):
        import ugs_grade
        for language in ("fr", "en"):
            labels = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, language)
            for code in ugs_grade.GRADE_CODES:
                if code == "ok":
                    continue
                self.assertIn(code, labels["validation_values"], f"{language}: {code}")

    def test_a_code_with_no_label_is_still_refused(self):
        labels = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, "en")
        with self.assertRaises(pdf_annex.AnnexError):
            pdf_annex._validation_text("no_such_code", labels)


class TestLanguageCountTable(unittest.TestCase):
    """Plan 42 part C (owner, 2026-12-07): the annex ends with the table of the language errors by class, their total,
    the pages judged, the average per page and the penalty. Numbers only, fictitious (R34)."""

    CLASS_LABELS = {"fr": {"O": "Orthographe d'usage", "G": "Orthographe grammaticale", "V": "Vocabulaire",
                           "S": "Syntaxe et construction", "P": "Ponctuation", "C": "Cohésion"},
                    "en": {"O": "Usage spelling", "G": "Grammatical spelling", "V": "Vocabulary",
                           "S": "Syntax and construction", "P": "Punctuation", "C": "Cohesion"}}

    def doc(self, **over):
        base = {"by_class": {"O": 2, "G": 3, "V": 0, "S": 1, "P": 4, "C": 0}, "total": 10, "pages_judged": 5,
                "pages_not_run": [], "average": 2.0, "complete": True, "penalty_percent": 5, "penalty_points": "1.23",
                "total_after_penalty": "19.35", "maximum": "24.5"}
        base.update(over)
        return base

    def render(self, doc, language="fr"):
        labels = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, language)
        return pdf_annex.render_language_count(doc, self.CLASS_LABELS[language], labels)

    def test_the_six_classes_are_rows_in_the_order_of_the_table_with_their_counts(self):
        text = self.render(self.doc())
        positions = [text.index(html.escape(label) + " (") for label in self.CLASS_LABELS["fr"].values()]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("Orthographe d&#x27;usage (O)</td><td>2</td>", text)
        self.assertIn("Ponctuation (P)</td><td>4</td>", text)
        self.assertIn("Vocabulaire (V)</td><td>0</td>", text)

    def test_the_total_the_pages_the_average_and_the_penalty_are_shown_in_french(self):
        text = self.render(self.doc())
        for expected in ("Total des erreurs", ">10<", "Pages jugées", ">5<", "Moyenne par page", "2.0",
                         "5 % de la grille (1.23 points)", "Total après pénalité", "19.35"):
            self.assertIn(expected, text)

    def test_the_english_table_has_the_english_labels_and_the_english_penalty_sentence(self):
        text = self.render(self.doc(), "en")
        for expected in ("Language errors by class", "Usage spelling (O)", "Pages judged", "Average per page",
                         "5 percent of the grid (1.23 points)", "Total after penalty"):
            self.assertIn(expected, text)
        self.assertNotIn("Orthographe", text)

    def test_an_incomplete_count_names_the_pages_not_run_and_shows_no_penalty(self):
        text = self.render(self.doc(complete=False, pages_not_run=[3, 4], penalty_percent=None, penalty_points=None,
                                    total_after_penalty=None))
        self.assertIn("3, 4", text)
        self.assertIn("aucune pénalité", text)
        self.assertNotIn("de la grille", text)
        self.assertNotIn("Total après pénalité", text)

    def test_a_count_with_no_page_judged_shows_a_dash_for_the_average(self):
        text = self.render(self.doc(complete=False, pages_judged=0, pages_not_run=[1, 2], average=None, total=0,
                                    by_class={"O": 0, "G": 0, "V": 0, "S": 0, "P": 0, "C": 0}, penalty_percent=None,
                                    penalty_points=None, total_after_penalty=None))
        self.assertIn("<td>-</td>", text)
        self.assertIn("1, 2", text)

    def test_no_document_gives_nothing(self):
        self.assertEqual(self.render(None), "")

    def test_a_zero_penalty_is_shown_as_zero_not_as_missing(self):
        text = self.render(self.doc(penalty_percent=0, penalty_points="0.00", total_after_penalty="20.58"))
        self.assertIn("0 % de la grille (0.00 points)", text)

    def test_a_class_without_a_label_is_refused_by_name(self):
        labels = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, "fr")
        broken = dict(self.CLASS_LABELS["fr"])
        del broken["V"]
        with self.assertRaises(pdf_annex.AnnexError) as caught:
            pdf_annex.render_language_count(self.doc(), broken, labels)
        self.assertIn("V", str(caught.exception))

    def test_every_label_of_the_table_exists_in_both_languages_of_the_labels_file(self):
        data = json.loads(pdf_annex.DEFAULT_LABELS.read_text(encoding="utf-8"))
        for language in ("fr", "en"):
            for key in pdf_annex.LANGUAGE_COUNT_KEYS:
                self.assertTrue(data[language][key].strip(), f"{language}.{key}")
        broken = json.loads(json.dumps(data))
        del broken["fr"]["language_counts_title"]
        path = Path(tempfile.mkdtemp()) / "labels.json"
        path.write_text(json.dumps(broken), encoding="utf-8")
        with self.assertRaises(pdf_annex.AnnexError) as caught:
            pdf_annex.load_labels(path, "fr")
        self.assertIn("language_counts_title", str(caught.exception))


class TestPageCoverageRow(unittest.TestCase):
    """Plan 43 task 4 (owner, 2026-12-07): one more row of the checks table: content pages, pages evaluated, pages not
    evaluated, numbers only, in both languages."""

    ROW = {"id": "page_coverage", "status": "not_ok",
           "detail": {"content_pages": 89, "evaluated_pages": 83, "not_evaluated": [90, 91, 92, 93, 94, 95]}}

    def test_the_row_prints_the_three_numbers_in_french_and_in_english(self):
        for language, words in (("fr", ("Pages de contenu", "Pages évaluées", "Pages non évaluées")),
                                ("en", ("Content pages", "Pages evaluated", "Pages not evaluated"))):
            with self.subTest(language=language):
                labels = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, language)
                text = html.unescape(pdf_annex.render_checks([self.ROW], labels))
                for word in words:
                    self.assertIn(word, text)
                self.assertIn("89", text)
                self.assertIn("83", text)
                self.assertIn("90, 91, 92, 93, 94, 95", text)

    def test_a_complete_row_names_no_page(self):
        labels = pdf_annex.load_labels(pdf_annex.DEFAULT_LABELS, "en")
        row = {"id": "page_coverage", "status": "ok",
               "detail": {"content_pages": 89, "evaluated_pages": 89, "not_evaluated": []}}
        text = pdf_annex.render_checks([row], labels)
        self.assertNotIn("Pages not evaluated", text)

    def test_the_label_of_the_row_is_required_in_both_languages(self):
        data = json.loads(pdf_annex.DEFAULT_LABELS.read_text(encoding="utf-8"))
        broken = json.loads(json.dumps(data))
        del broken["en"]["check_values"]["page_coverage"]
        path = Path(tempfile.mkdtemp()) / "labels.json"
        path.write_text(json.dumps(broken), encoding="utf-8")
        with self.assertRaises(pdf_annex.AnnexError) as caught:
            pdf_annex.load_labels(path, "en")
        self.assertIn("page_coverage", str(caught.exception))


class RenderReviewTests(unittest.TestCase):
    """Plan 44 Task 8: the deductions table, the counts and the general text at the end of the annex."""

    STATE = {"deductions": {"I01": {"points": "1.000", "uncharged": 1, "deductions": [{"element": "E1", "problems": 1, "requested": "1", "points": "1.000"}]}},
             "counts": {"disagreed": 2, "not_run": 0}, "summary": {"text": "A <general> text."}}

    def setUp(self):
        self.fr = pdf_annex.load_labels(LABELS_FILE, "fr")
        self.en = pdf_annex.load_labels(LABELS_FILE, "en")

    def test_a_review_with_deductions_shows_the_table_the_report_only_sentence_and_the_text_escaped(self):
        out = pdf_annex.render_review(self.STATE, False, self.en)
        self.assertIn("<td>I01</td><td>E1</td><td>1</td><td>1.000</td>", out)
        self.assertIn(self.en["review_report_only"], out)
        self.assertIn("A &lt;general&gt; text.", out)
        self.assertIn("did not confirm (notes only): 2", out)
        self.assertIn("no element to charge: 1", out)

    def test_applied_says_so_and_a_french_review_uses_the_french_labels(self):
        self.assertIn(self.fr["review_applied"], pdf_annex.render_review(self.STATE, True, self.fr))
        self.assertNotIn(self.en["review_report_only"], pdf_annex.render_review(self.STATE, True, self.en))

    def test_no_deduction_says_none_and_an_incomplete_review_names_its_count(self):
        state = {"deductions": {}, "counts": {"disagreed": 0, "not_run": 3}}
        out = pdf_annex.render_review(state, False, self.en)
        self.assertIn(self.en["review_none"], out)
        self.assertIn("3 units were not reviewed", out)

    def test_items_too_large_for_the_window_are_named_apart_from_the_units_not_run(self):
        state = {"deductions": {}, "counts": {"disagreed": 0, "not_run": 0, "skipped": 2}}
        self.assertIn("2 items", pdf_annex.render_review(state, False, self.en))
        self.assertIn("2", pdf_annex.render_review(state, False, self.fr))
        self.assertNotIn("not reviewed", pdf_annex.render_review(state, False, self.en))

    def test_elements_whose_reply_stayed_unreadable_are_named_in_both_languages(self):
        state = {"deductions": {}, "counts": {"disagreed": 0, "not_run": 0, "skipped": 0, "unreadable": 1}}
        self.assertIn("unreadable", pdf_annex.render_review(state, False, self.en))
        self.assertIn("illisible", pdf_annex.render_review(state, False, self.fr))
        self.assertNotIn("unreadable", pdf_annex.render_review({"deductions": {}, "counts": {"disagreed": 0, "not_run": 0}}, False, self.en))

    def test_no_state_renders_nothing(self):
        self.assertEqual(pdf_annex.render_review(None, False, self.en), "")


if __name__ == "__main__":
    unittest.main()
