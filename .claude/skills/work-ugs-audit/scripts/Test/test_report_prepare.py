# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-08

"""
Offline tests of report_prepare.py. The reports are fictitious PDFs built in a temporary folder.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS.parent.parent / "figure-review" / "scripts" / "Test"))

import fitz  # noqa: E402
import report_prepare  # noqa: E402
import table_image  # noqa: E402
import ugs_tables  # noqa: E402
import ugs_config  # noqa: E402
from report_prepare import PrepareError, main, prepare, skipped_count  # noqa: E402
from text_quality import OcrUnavailable  # noqa: E402
from _pdf_fixtures import make_report  # noqa: E402

ARGUMENTS = ("--reports", "--work")

# Fictitious texts (R34). The cover holds the cover markers, the signature page the signature markers.
COVER_TEXT = "Université du Québec Rapport présenté Département d'informatique"
BODY_TEXT = "Le réseau est une structure dans laquelle les noeuds sont reliés entre eux."
SIGNATURE_TEXT = "Signature Approuvé Approbation"
TABLE_BODY_TEXT = "Le tableau présente les résultats obtenus."
# The real OCR call, captured before setUpModule replaces it for the existing tests.
REAL_OCR_PAGE = getattr(report_prepare, "_run_ocr_page", None)


def _no_ocr(pdf, page_number, tesseract_language, dpi=None):
    """Fail when the OCR runs: a sound page must never be sent to it."""
    raise AssertionError("OCR must not run for this page")


def _snapshot(root):
    """Return the bytes of every file under a folder, keyed by relative path."""
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def setUpModule():
    """
    Purpose: Replace the OCR preflight and the OCR call for the existing tests, which build no Tesseract
        installation. The new tests inject their own hooks and the optional real-OCR test calls the real call.
    Inputs: None.
    Outputs: None. Patches are started and stopped in tearDownModule.
    """
    global _PATCHES
    _PATCHES = [
        patch.object(report_prepare, "_run_preflight", lambda languages: None, create=True),
        patch.object(report_prepare, "_run_ocr_page", _no_ocr, create=True),
    ]
    for patcher in _PATCHES:
        patcher.start()


def tearDownModule():
    """Stop the patches started by setUpModule."""
    for patcher in _PATCHES:
        patcher.stop()


class ReportPrepareTests(unittest.TestCase):
    """Ids, pages, refusals and what is printed."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.reports = self.tmp / "reports"
        self.reports.mkdir()
        self.work = self.reports / "_correction"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_main(self, *extra):
        """Run main with the two folders and return (exit code, stdout)."""
        out = io.StringIO()
        with redirect_stdout(out):
            code = main([ARGUMENTS[0], str(self.reports), ARGUMENTS[1], str(self.work), *extra])
        return code, out.getvalue()

    def test_ids_follow_sorted_names_and_are_stable_on_rerun(self):
        make_report(self.reports / "report_b.pdf", [{"text": "Page 1"}])
        make_report(self.reports / "report_a.pdf", [{"text": "Page 1"}])
        first = prepare(self.reports, self.work)
        self.assertEqual([item["report_id"] for item in first], ["R01", "R02"])
        ids = json.loads((self.work / "ids.json").read_text(encoding="utf-8"))
        self.assertEqual(ids, {"R01": "report_a.pdf", "R02": "report_b.pdf"})
        second = prepare(self.reports, self.work)
        self.assertEqual([item["report_id"] for item in second], ["R01", "R02"])

    def test_a_report_added_later_gets_the_next_id_and_keeps_the_old_ones(self):
        make_report(self.reports / "report_b.pdf", [{"text": "Page 1"}])
        prepare(self.reports, self.work)
        make_report(self.reports / "report_a.pdf", [{"text": "Page 1"}])
        result = prepare(self.reports, self.work)
        by_id = {item["report_id"] for item in result}
        self.assertEqual(by_id, {"R01", "R02"})
        ids = json.loads((self.work / "ids.json").read_text(encoding="utf-8"))
        self.assertEqual(ids["R01"], "report_b.pdf")
        self.assertEqual(ids["R02"], "report_a.pdf")

    def test_non_pdf_files_are_skipped_and_counted(self):
        make_report(self.reports / "report.pdf", [{"text": "Page 1"}])
        (self.reports / "notes.txt").touch()
        (self.reports / "image.png").touch()
        result = prepare(self.reports, self.work)
        self.assertEqual(len(result), 1)
        self.assertEqual(skipped_count(self.reports), 2)

    def test_one_markdown_file_per_page_with_accents_kept(self):
        make_report(self.reports / "report.pdf", [{"text": "Étude des réseaux électriques"}])
        result = prepare(self.reports, self.work)
        self.assertEqual(result[0]["pages"], 1)
        page = self.work / "R01" / "pages" / "p001.md"
        self.assertIn("Étude des réseaux électriques", page.read_text(encoding="utf-8"))

    def test_an_empty_page_is_flagged_and_its_file_is_empty(self):
        make_report(self.reports / "report.pdf", [{"text": "Le réseau des noeuds"}, {}])
        with patch.object(report_prepare, "_run_ocr_page", lambda *args, **kwargs: ""):
            result = prepare(self.reports, self.work)
        self.assertEqual(result[0]["empty_pages"], [2])
        self.assertEqual((self.work / "R01" / "pages" / "p002.md").read_text(encoding="utf-8").strip(), "")

    def test_a_work_folder_directly_inside_the_reports_folder_is_accepted_and_is_not_a_report(self):
        make_report(self.reports / "report.pdf", [{"text": "Page 1"}])
        inside = self.reports / "_correction"
        first = prepare(self.reports, inside)
        second = prepare(self.reports, inside)
        self.assertEqual([r["report_id"] for r in first], ["R01"])
        self.assertEqual([r["report_id"] for r in second], ["R01"])

    def test_a_work_folder_deeper_than_one_level_is_refused(self):
        make_report(self.reports / "report.pdf", [{"text": "Page 1"}])
        with self.assertRaises(PrepareError):
            prepare(self.reports, self.reports / "a" / "_correction")

    def test_the_reports_folder_itself_is_refused_as_work_folder(self):
        make_report(self.reports / "report.pdf", [{"text": "Page 1"}])
        with self.assertRaises(PrepareError):
            prepare(self.reports, self.reports)
        self.assertEqual([path.name for path in self.reports.iterdir()], ["report.pdf"])

    def test_a_work_folder_beside_the_reports_folder_is_now_refused(self):
        make_report(self.reports / "report.pdf", [{"text": "Page 1"}])
        with self.assertRaises(PrepareError):
            prepare(self.reports, self.tmp / "other" / "_correction")
        with self.assertRaises(PrepareError):
            prepare(self.reports, self.reports.parent / "_correction")

    def test_an_unreadable_id_map_is_refused_without_naming_a_file(self):
        make_report(self.reports / "report.pdf", [{"text": "Page 1"}])
        self.work.mkdir()
        (self.work / "ids.json").write_text("not json", encoding="utf-8")
        with self.assertRaises(PrepareError) as raised:
            prepare(self.reports, self.work)
        self.assertNotIn("ids.json", str(raised.exception))

    def test_a_missing_configuration_key_is_named(self):
        make_report(self.reports / "report.pdf", [{"text": "Page 1"}])
        with patch("report_prepare.ugs_config.load", return_value={}):
            with self.assertRaises(PrepareError) as raised:
                prepare(self.reports, self.work)
        self.assertIn("reports.id_prefix", str(raised.exception))

    def test_stdout_never_carries_a_file_name(self):
        make_report(self.reports / "invented_student_name.pdf", [{"text": "Page 1"}])
        code, output = self.run_main()
        self.assertEqual(code, 0)
        self.assertNotIn("invented_student_name", output)
        self.assertEqual(json.loads(output)["ids"], ["R01"])

    def test_dry_run_writes_nothing(self):
        make_report(self.reports / "report.pdf", [{"text": "Page 1"}])
        code, output = self.run_main("--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output), {"reports": 1, "skipped": 0})
        self.assertFalse(self.work.exists())

    def test_a_missing_reports_folder_exits_2(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main([ARGUMENTS[0], str(self.tmp / "absent"), ARGUMENTS[1], str(self.work)])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out.getvalue())["status"], "refused")

    def test_a_refusal_prints_no_file_name_or_path(self):
        make_report(self.reports / "secret_report.pdf", [{"text": "Page 1"}])
        error = PrepareError(f"failed on {self.reports}/secret_report.pdf")
        with patch.object(report_prepare, "prepare", side_effect=error):
            code, output = self.run_main()
        self.assertEqual(code, 2)
        self.assertNotIn("secret_report", output)
        self.assertNotIn(str(self.reports), output)

    def test_an_unexpected_failure_prints_the_type_and_no_path(self):
        make_report(self.reports / "report.pdf", [{"text": "Page 1"}])
        error = FileNotFoundError(f"No such file: '{self.reports}/report.pdf'")
        with patch.object(report_prepare, "prepare", side_effect=error):
            code, output = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(output)["error_type"], "FileNotFoundError")
        self.assertNotIn(str(self.reports), output)


def _hooks(preflight=None, ocr_page=None, find_elements=None):
    """
    Purpose: Build the injected hooks of a preparation run; each argument defaults to the offline behaviour.
    Inputs:
        preflight (callable | None): OCR preflight over the list of Tesseract codes; None accepts every language.
        ocr_page (callable | None): OCR of one page; None fails when called.
        find_elements (callable | None): element finder; None runs the real extraction.
    Outputs:
        PrepHooks: the hooks to pass to prepare.
    Raises:
        None.
    """
    return report_prepare.PrepHooks(
        preflight=preflight or (lambda languages: None),
        ocr_page=ocr_page or _no_ocr,
        find_elements=find_elements or report_prepare._run_find_elements,
    )


def test_module_starts_without_a_byte_order_mark():
    """Review round 1 M2 (Issue 126): report_prepare.py carries no stray BOM before its first line."""
    head = (SCRIPTS / "report_prepare.py").read_bytes()[:3]
    assert head != b"\xef\xbb\xbf", "report_prepare.py starts with a byte-order mark"


class PreparationTests(unittest.TestCase):
    """Language, excluded pages, text repair, elements, table text and rerun of the preparation (R5 to R7, R10)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.reports = self.tmp / "reports"
        self.reports.mkdir()
        self.work = self.reports / "_correction"
        self.pdf = self.reports / "report.pdf"
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": BODY_TEXT}, {"text": SIGNATURE_TEXT}])

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def report_file(self, *parts):
        """Return a file of the first report in the work folder."""
        return self.work.joinpath("R01", *parts)

    def test_meta_file_has_language_excluded_pages_and_quality(self):
        prepare(self.reports, self.work, hooks=_hooks())
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["language"], "fr")
        self.assertEqual(meta["excluded_pages"], [{"page": 1, "reason": "cover"},
                                                  {"page": 3, "reason": "signature_table"}])
        self.assertEqual([entry["page"] for entry in meta["text_quality"]], [1, 2, 3])
        for entry in meta["text_quality"]:
            self.assertIn("replacement_chars", entry)
            self.assertIn("ocr", entry)

    def test_excluded_page_is_replaced_by_a_marker_and_its_text_is_kept_aside(self):
        prepare(self.reports, self.work, hooks=_hooks())
        self.assertEqual(self.report_file("pages", "p001.md").read_text(encoding="utf-8").strip(),
                         "[page excluded: cover]")
        self.assertEqual(self.report_file("pages", "p003.md").read_text(encoding="utf-8").strip(),
                         "[page excluded: signature_table]")
        self.assertIn("Université", self.report_file("excluded", "p001.md").read_text(encoding="utf-8"))
        self.assertIn("Le réseau", self.report_file("pages", "p002.md").read_text(encoding="utf-8"))
        self.assertFalse(self.report_file("excluded", "p002.md").exists())

    def test_a_page_whose_markdown_is_far_longer_than_its_pdf_text_is_warned_and_recorded(self):
        # Owner, 2026-12-06: a table of 3417 PDF characters became 178541 Markdown characters on a real report.
        with patch.object(report_prepare, "enrich_page_text", side_effect=lambda text, *a, **k: text * 400):
            results = prepare(self.reports, self.work, hooks=_hooks())
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertEqual([w["page"] for w in meta["page_warnings"]], [2])
        self.assertEqual(meta["page_warnings"][0]["kind"], "too_long")
        self.assertEqual(results[0]["warnings"], meta["page_warnings"])

    def test_ordinary_pages_give_no_character_warning(self):
        results = prepare(self.reports, self.work, hooks=_hooks())
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["page_warnings"], [])
        self.assertEqual(results[0]["warnings"], [])

    def test_the_excluded_pages_are_not_compared(self):
        # The cover and the signature page hold a marker in place of their text: the ratio would be near zero.
        prepare(self.reports, self.work, hooks=_hooks())
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertNotIn(1, [w["page"] for w in meta["page_warnings"]])
        self.assertNotIn(3, [w["page"] for w in meta["page_warnings"]])

    def test_a_header_cell_copied_into_every_column_by_the_converter_is_kept_once(self):
        # Owner, 2026-12-06: the table of contents of a page appeared four times, in four columns, in the Markdown.
        toc = "Chapter one 1 Chapter two 5"
        bad = "|" + "|".join([toc] * 4) + "|\n|---|---|---|---|\n|a|b|c|d|"
        with patch("pymupdf4llm.to_markdown", return_value=[{"text": bad}, {"text": "Plain page"}]):
            pages = report_prepare._extract_page_text(self.pdf)
        self.assertEqual(pages[0].count(toc), 1)
        self.assertEqual(pages[0].splitlines()[1:], bad.splitlines()[1:])
        self.assertEqual(pages[1], "Plain page")

    def test_a_page_ocr_goes_through_the_same_repair(self):
        toc = "Chapter one 1 Chapter two 5"
        bad = "|" + "|".join([toc] * 3) + "|\n|---|---|---|\n|a|b|c|"
        with patch("pymupdf4llm.to_markdown", return_value=[{"text": bad}]):
            text = REAL_OCR_PAGE(self.pdf, 1, "eng", 300)  # the real call, captured before the stubs
        self.assertEqual(text.count(toc), 1)

    def test_front_roles_written_to_meta(self):
        """Issue 126 plan 10 F1: the front-matter pages are recorded in report_meta.json (fictitious list page)."""
        list_text = "Liste des figures\nFigure 1 Schema du montage ........ 4\nFigure 2 Courbe mesuree ........ 6\nFigure 3 Bloc ........ 8"
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": list_text}, {"text": BODY_TEXT}])
        prepare(self.reports, self.work, hooks=_hooks())
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["front_roles"]["list_of_figures"], [2])
        self.assertEqual(meta["front_roles"]["body_start"], 3)
    def test_front_pages_are_skipped_by_extraction(self):
        """Issue 126 plan 16 N3: a list page is not sent to the element finder as content (fictitious report)."""
        list_text = "Liste des figures\nFigure 1 Schema ........ 4\nFigure 2 Courbe ........ 6\nFigure 3 Bloc ........ 8"
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": list_text}, {"text": BODY_TEXT}])
        seen = {}

        def finder(pdf, figures_dir, skip_pages, overrides=None):
            seen["skip"] = list(skip_pages)
            return []

        prepare(self.reports, self.work, hooks=_hooks(find_elements=finder))
        self.assertEqual(seen["skip"], [1, 2])

    def test_cover_logo_gives_no_element(self):
        """Issue 126 plan 16 N3: a finder that would take the cover logo writes no element, the cover being skipped."""
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": BODY_TEXT}])

        def finder(pdf, figures_dir, skip_pages, overrides=None):
            if 1 in skip_pages:
                return []
            return [{"element_id": "F01", "element_type": "figure", "page": 1, "file": "F01.png"}]

        prepare(self.reports, self.work, hooks=_hooks(find_elements=finder))
        self.assertEqual(json.loads(self.report_file("elements.json").read_text(encoding="utf-8")), [])

    def _two_figures_declared(self):
        """Give the fictitious report a list of figures declaring two figures (plan 12 Task 3)."""
        list_text = "Liste des figures\nFigure 1 Schema ........ 4\nFigure 2 Courbe ........ 6"
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": list_text}, {"text": BODY_TEXT}])

    def test_preparation_records_attempts_and_status(self):
        """Plan 12 Task 3: the first attempt gives three figures, the re-run gives the two declared ones."""
        self._two_figures_declared()
        calls = []

        def finder(pdf, figures_dir, skip_pages, overrides=None):
            calls.append(overrides)
            count = 2 if overrides else 3
            figures_dir.mkdir(parents=True, exist_ok=True)
            records = []
            for number in range(1, count + 1):
                (figures_dir / f"F{number:02d}.png").write_bytes(b"png")
                records.append({"element_id": f"F{number:02d}", "element_type": "figure", "page": 2,
                                "file": f"F{number:02d}.png",
                                "title": {"text": f"Figure {number}: Schema"}})
            return records

        prepare(self.reports, self.work, hooks=_hooks(find_elements=finder))
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertEqual([attempt["extracted"] for attempt in meta["figure_attempts"]], [3, 2])
        self.assertEqual([attempt["status"] for attempt in meta["figure_attempts"]], ["mismatch", "ok"])
        self.assertEqual(meta["figure_count_status"], "ok")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], None)

    def test_rejected_attempt_leaves_no_file(self):
        """Plan 12 Task 3: the files of a rejected attempt never reach the figures folder."""
        self._two_figures_declared()

        def finder(pdf, figures_dir, skip_pages, overrides=None):
            count = 2 if overrides else 3
            figures_dir.mkdir(parents=True, exist_ok=True)
            records = []
            for number in range(1, count + 1):
                (figures_dir / f"F{number:02d}.png").write_bytes(b"png")
                records.append({"element_id": f"F{number:02d}", "element_type": "figure", "page": 2,
                                "file": f"F{number:02d}.png",
                                "title": {"text": f"Figure {number}: Schema"}})
            return records

        prepare(self.reports, self.work, hooks=_hooks(find_elements=finder))
        figures = sorted(path.name for path in self.report_file("figures").glob("*.png"))
        self.assertEqual(figures, ["F01.png", "F02.png"])
        self.assertFalse(self.report_file(".attempts").exists())

    def _untitled_region_finder(self):
        """Finder giving one untitled figure record that its folder holds as a PNG (plan 11 Task 2)."""
        def finder(pdf, figures_dir, skip_pages, overrides=None):
            figures_dir.mkdir(parents=True, exist_ok=True)
            (figures_dir / "F-u01.png").write_bytes(b"png")
            return [{"element_id": "F-u01", "element_type": "figure", "page": 2, "file": "F-u01.png",
                     "rect": [100, 300, 400, 500], "title": None, "drawing_area_ratio": 1.0}]
        return finder

    @staticmethod
    def _grid_words(rows, cols):
        """Fictitious OCR word boxes laid out as a grid (plan 11 Task 2)."""
        return [(100 + c * 100, 300 + r * 15, 140 + c * 100, 310 + r * 15, f"w{r}{c}", 0, 0, 0)
                for r in range(rows) for c in range(cols)]

    def _prepare_with_ocr(self, words_hook):
        """Prepare the fictitious report with an untitled region and the given word-box OCR hook."""
        hooks = report_prepare.PrepHooks(preflight=lambda languages: None, ocr_page=_no_ocr,
                                         find_elements=self._untitled_region_finder(), ocr_words=words_hook)
        prepare(self.reports, self.work, hooks=hooks)

    def test_untitled_grid_region_becomes_table_image(self):
        """Plan 11 Task 2: an untitled region whose OCR rebuilds a 3 by 3 grid is a table_image T-u01."""
        self._prepare_with_ocr(lambda pdf, page, rect, lang: self._grid_words(3, 3))
        elements = json.loads(self.report_file("elements.json").read_text(encoding="utf-8"))
        self.assertEqual([(e["element_type"], e["element_id"], e["file"]) for e in elements],
                         [("table_image", "T-i01", "untitled/T-i01.png")])
        self.assertTrue(self.report_file("figures", "untitled", "T-i01.png").exists())
        self.assertFalse(self.report_file("figures", "F-u01.png").exists())

    def test_a_page_whose_table_was_read_from_an_image_is_not_compared_with_the_pdf_text(self):
        # Owner, 2026-12-06: page 82 of a real report is a scanned table. Its text layer holds 14 words and the table
        # read by OCR holds 4894 characters, which is expected, not a conversion fault.
        words = lambda pdf, page, rect, lang: self._grid_words(3, 3)
        hooks = report_prepare.PrepHooks(preflight=lambda languages: None, ocr_page=_no_ocr,
                                         find_elements=self._untitled_region_finder(), ocr_words=words)
        with patch.object(report_prepare, "enrich_page_text", side_effect=lambda text, *a, **k: text * 400):
            prepare(self.reports, self.work, hooks=hooks)
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        elements = json.loads(self.report_file("elements.json").read_text(encoding="utf-8"))
        self.assertEqual([(e["element_type"], e["page"]) for e in elements], [("table_image", 2)])
        self.assertNotIn(2, [w["page"] for w in meta["page_warnings"]])

    def test_count_match_with_wrong_numbers_is_rerun(self):
        """Review I2: two figures numbered 1 and 3 against a declared 1 and 2 is a mismatch, so the loop re-runs."""
        self._two_figures_declared()
        calls = []

        def finder(pdf, figures_dir, skip_pages, overrides=None):
            calls.append(overrides)
            numbers = [1, 3] if not overrides else [1, 2]
            figures_dir.mkdir(parents=True, exist_ok=True)
            records = []
            for number in numbers:
                (figures_dir / f"F{number}.png").write_bytes(b"png")
                records.append({"element_id": f"F{number}", "element_type": "figure", "page": 2,
                                "file": f"F{number}.png", "title": {"text": f"Figure {number}: Schema"}})
            return records

        prepare(self.reports, self.work, hooks=_hooks(find_elements=finder))
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertEqual([a["status"] for a in meta["figure_attempts"]], ["mismatch", "ok"])
        self.assertEqual(meta["figure_attempts"][0]["missing"], ["2"])
        self.assertEqual(meta["figure_attempts"][0]["extra"], ["3"])
        self.assertEqual(meta["figure_count_status"], "ok")

    def test_renamed_table_image_never_collides_with_a_ruled_table_id(self):
        """Review I1: an untitled ruled table T-u01 and an untitled figure turned table image keep distinct ids."""
        def finder(pdf, figures_dir, skip_pages, overrides=None):
            figures_dir.mkdir(parents=True, exist_ok=True)
            (figures_dir / "F-u01.png").write_bytes(b"png")
            return [{"element_id": "T-u01", "element_type": "table", "page": 1, "file": None,
                     "rect": [60, 60, 500, 200], "title": None, "markdown": "| a |"},
                    {"element_id": "F-u01", "element_type": "figure", "page": 2, "file": "F-u01.png",
                     "rect": [100, 300, 400, 500], "title": None, "drawing_area_ratio": 1.0}]

        hooks = report_prepare.PrepHooks(preflight=lambda languages: None, ocr_page=_no_ocr,
                                         find_elements=finder, ocr_words=lambda pdf, page, rect, lang: self._grid_words(3, 3))
        prepare(self.reports, self.work, hooks=hooks)
        elements = json.loads(self.report_file("elements.json").read_text(encoding="utf-8"))
        ids = [e["element_id"] for e in elements]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("T-u01", ids)
        files = [e["file"] for e in elements if e.get("file")]
        self.assertEqual(len(files), len(set(files)))

    def test_ocr_failure_keeps_figure_with_reason(self):
        """Plan 11 Task 2: when OCR cannot run, the untitled region stays a figure with a fixed status."""
        def failing(pdf, page, rect, lang):
            raise PrepareError("tesseract_missing")

        self._prepare_with_ocr(failing)
        elements = json.loads(self.report_file("elements.json").read_text(encoding="utf-8"))
        self.assertEqual(elements[0]["element_type"], "figure")
        self.assertEqual(elements[0]["status"], "untitled_ocr_unavailable")

    def test_ocr_called_once_per_region(self):
        """Plan 11 Task 2: the classification and the table reading share one OCR call per region."""
        calls = []

        def counting(pdf, page, rect, lang):
            calls.append((page, tuple(rect)))
            return self._grid_words(3, 3)

        self._prepare_with_ocr(counting)
        self.assertEqual(len(calls), 1)

    def test_unknown_tesseract_language_is_not_an_ocr_status(self):
        """Review minor: a configuration error of the Tesseract codes raises; it is not untitled_ocr_unavailable."""
        from text_quality import QualityConfigError
        with patch.object(report_prepare.text_quality, "tesseract_codes", side_effect=QualityConfigError("no codes")):
            with self.assertRaises((PrepareError, report_prepare.text_quality.TextQualityError)):
                self._prepare_with_ocr(lambda pdf, page, rect, lang: self._grid_words(3, 3))

    def test_attempts_folder_removed_when_an_attempt_fails(self):
        """Review minor: a failing attempt leaves no .attempts folder behind."""
        self._two_figures_declared()

        def finder(pdf, figures_dir, skip_pages, overrides=None):
            figures_dir.mkdir(parents=True, exist_ok=True)
            raise PrepareError("attempt failed")

        with self.assertRaises(PrepareError):
            prepare(self.reports, self.work, hooks=_hooks(find_elements=finder))
        self.assertFalse(self.report_file(".attempts").exists())

    def test_failed_page_ocr_is_cached_once(self):
        """Review minor: a failed OCR of one region is not repeated for the same region."""
        calls = []

        def failing(pdf, page, rect, lang):
            calls.append(page)
            raise PrepareError("tesseract_missing")

        memo = report_prepare._memoized_ocr(failing)
        for _ in range(2):
            with self.assertRaises(PrepareError):
                memo(self.pdf, 2, [1, 2, 3, 4], "fra")
        self.assertEqual(len(calls), 1)

    def test_the_titled_grid_decision_reaches_elements_json_through_prepare(self):
        """Review minor: the grid rule runs on the kept records of a real preparation and its flag is written."""
        self._two_figures_declared()
        doc = fitz.open(str(self.pdf))
        page = doc[1]
        # the shipped titled minimums are five columns and three rows (tables.titled_min_cols/rows)
        index = 0
        for y in (430, 455, 480, 505, 530):
            for x in (60, 140, 220, 300, 380):
                page.insert_text((x, y), f"c{index}", fontsize=10)
                index += 1
        page.insert_text((60, 650), "Axis", fontsize=10)
        doc.saveIncr()
        doc.close()

        def finder(pdf, figures_dir, skip_pages, overrides=None):
            figures_dir.mkdir(parents=True, exist_ok=True)
            records = []
            for name, title, rect in (("F1.png", "Figure 1: A", [50, 420, 400, 560]),
                                      ("F2.png", "Figure 2: B", [50, 640, 400, 700])):
                (figures_dir / name).write_bytes(b"png")
                records.append({"element_id": name[:-4], "element_type": "figure", "page": 2, "file": name,
                                "rect": rect, "source": "vector", "title": {"text": title}})
            return records

        prepare(self.reports, self.work, hooks=_hooks(find_elements=finder))
        elements = {e["element_id"]: e for e in json.loads(self.report_file("elements.json").read_text(encoding="utf-8"))}
        self.assertEqual(elements["F1"]["title_kind_mismatch"], "table_titled_figure")
        self.assertEqual(elements["F1"]["title_kind_source"], "script")
        self.assertIsNone(elements["F2"]["title_kind_mismatch"])

    def test_untitled_files_go_to_a_subfolder_and_are_recorded(self):
        """Owner N2: the figures folder holds only titled files; untitled ones go to figures/untitled, recorded."""
        self._two_figures_declared()

        def finder(pdf, figures_dir, skip_pages, overrides=None):
            figures_dir.mkdir(parents=True, exist_ok=True)
            records = []
            for name, title in (("F1.png", "Figure 1: A"), ("F2.png", "Figure 2: B"), ("F-u01.png", None)):
                (figures_dir / name).write_bytes(b"png")
                record = {"element_id": name[:-4], "element_type": "figure", "page": 2, "file": name,
                          "title": {"text": title} if title else None}
                records.append(record)
            return records

        prepare(self.reports, self.work, hooks=_hooks(find_elements=finder))
        figures = self.report_file("figures")
        self.assertEqual(sorted(p.name for p in figures.glob("*.png")), ["F1.png", "F2.png"])
        self.assertTrue((figures / "untitled" / "F-u01.png").exists())
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["untitled_figures"], {"count": 1, "pages": [2]})
        self.assertEqual([a["status"] for a in meta["figure_attempts"]], ["ok"])  # untitled never fails an attempt
        elements = json.loads(self.report_file("elements.json").read_text(encoding="utf-8"))
        untitled = [e for e in elements if e["element_id"] == "F-u01"][0]
        self.assertEqual(untitled["file"], "untitled/F-u01.png")

    def test_count_status_written_to_meta(self):
        """Issue 126 plan 6 E2: a declared figure with no extracted figure is a mismatch in report_meta.json."""
        list_text = "Liste des figures\nFigure 1. Schema ........ 4\nFigure 2. Courbe ........ 6\nFigure 3. Bloc ........ 8"
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": list_text}, {"text": BODY_TEXT}])
        prepare(self.reports, self.work, hooks=_hooks())
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["figure_count_status"], "mismatch")
        self.assertEqual(meta["extracted_figures"], 0)
        self.assertEqual(meta["missing_figure_numbers"], ["1", "2", "3"])
        self.assertEqual(meta["table_count_status"], "not_found")

    def test_declared_counts_written_to_meta(self):
        """Issue 126 plan 5 E1: the printed figure count of the list is written to report_meta.json (fictitious)."""
        list_text = "Liste des figures\nFigure 1. Schema ........ 4\nFigure 2. Courbe ........ 6\nFigure 3. Bloc ........ 8"
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": list_text}, {"text": BODY_TEXT}])
        prepare(self.reports, self.work, hooks=_hooks())
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["declared_figures"], 3)
        self.assertEqual(meta["declared_figure_numbers"], ["1", "2", "3"])
        self.assertIsNone(meta["declared_tables"])

    def test_elements_file_written(self):
        prepare(self.reports, self.work, hooks=_hooks())
        elements = json.loads(self.report_file("elements.json").read_text(encoding="utf-8"))
        self.assertIsInstance(elements, list)
        self.assertEqual(elements, [])

    def test_table_markdown_added_to_the_page_text(self):
        table = {"element_id": "T01", "element_type": "table", "page": 2,
                 "rect": [50.0, 300.0, 500.0, 400.0], "file": "T01.png", "title": None, "legend": "",
                 "notes": [], "caption": None, "drawing_area_ratio": None,
                 "markdown": "| Nom | Valeur |\n|---|---|\n| Alpha | 12 |"}
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": TABLE_BODY_TEXT}, {"text": SIGNATURE_TEXT}])
        prepare(self.reports, self.work, hooks=_hooks(find_elements=lambda pdf, out, skip, overrides=None: [table]))
        text = self.report_file("pages", "p002.md").read_text(encoding="utf-8")
        # The fixture report is French (meta language fr), so its heading is the French one (D3).
        self.assertIn("## Tableau T01 (détecté)", text)
        self.assertIn("| Alpha | 12 |", text)
        self.assertIn("Le tableau", text)

    def _table_image_record(self):
        """
        Purpose: Build one fictitious table_image element record (plan 8), as extract_elements returns it.
        Inputs:
            None.
        Outputs:
            dict - the record, on page 2, with its title above.
        Raises:
            None.
        """
        return {"element_id": "T01", "element_type": "table_image", "page": 2,
                "rect": [50.0, 300.0, 500.0, 400.0], "file": "T01.png",
                "title": {"text": "Tableau 1 : Mesures", "position": "above", "alignment": "center"},
                "legend": "", "notes": [], "caption": "Tableau 1 : Mesures", "source": "raster",
                "pixel_size": [100, 80]}

    def test_titled_table_image_reaches_page_markdown(self):
        """Issue 126 plan 8 E3: the OCR words of a table drawn as an image become rows of the page text (fictitious)."""
        words = [(60.0, 310.0, 90.0, 320.0, "Mesure", 0, 0, 0), (200.0, 310.0, 240.0, 320.0, "Valeur", 0, 0, 1),
                 (60.0, 330.0, 90.0, 340.0, "Masse", 0, 0, 2), (200.0, 330.0, 220.0, 340.0, "12.5", 0, 0, 3)]
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": TABLE_BODY_TEXT}, {"text": SIGNATURE_TEXT}])
        hooks = report_prepare.PrepHooks(preflight=lambda languages: None, ocr_page=_no_ocr,
                                         find_elements=lambda pdf, out, skip, overrides=None: [self._table_image_record()],
                                         ocr_words=lambda pdf, page, rect, language: words)
        prepare(self.reports, self.work, hooks=hooks)
        text = self.report_file("pages", "p002.md").read_text(encoding="utf-8")
        self.assertIn("## Tableau T01 (détecté)", text)
        self.assertIn("| Mesure | Valeur |", text)
        self.assertIn("| Masse | 12.5 |", text)
        record = json.loads(self.report_file("elements.json").read_text(encoding="utf-8"))[0]
        self.assertEqual(record["element_type"], "table_image")
        self.assertIn("markdown", record)

    def test_empty_table_image_is_unreadable_and_not_a_figure(self):
        """Issue 126 plan 8 E3: a table drawn as an image with no OCR word is unreadable, never an empty table."""
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": TABLE_BODY_TEXT}, {"text": SIGNATURE_TEXT}])
        hooks = report_prepare.PrepHooks(preflight=lambda languages: None, ocr_page=_no_ocr,
                                         find_elements=lambda pdf, out, skip, overrides=None: [self._table_image_record()],
                                         ocr_words=lambda pdf, page, rect, language: [])
        prepare(self.reports, self.work, hooks=hooks)
        record = json.loads(self.report_file("elements.json").read_text(encoding="utf-8"))[0]
        self.assertEqual(record["element_type"], "table_image")
        self.assertEqual(record["status"], "table_image_unreadable")
        self.assertEqual(record["status_reason"], "0 rows found, 2 needed")
        self.assertNotIn("markdown", record)
        self.assertNotIn("| --- |", self.report_file("pages", "p002.md").read_text(encoding="utf-8"))

    def test_two_table_images_on_one_page_cost_one_ocr(self):
        """Review M3 (series C): the OCR of a page is cached for one preparation; a second region reuses it."""
        calls = []

        def reader(pdf, page_number, language, dpi):
            calls.append(page_number)
            return [(10.0, 10.0, 20.0, 20.0, "Mesure", 0, 0, 0)]

        hook = report_prepare._make_ocr_words_hook(300, page_reader=reader)
        hook(self.pdf, 1, [0.0, 0.0, 100.0, 100.0], "fra")
        hook(self.pdf, 1, [0.0, 0.0, 100.0, 100.0], "fra")
        self.assertEqual(calls, [1])
        hook(self.pdf, 2, [0.0, 0.0, 100.0, 100.0], "fra")
        self.assertEqual(calls, [1, 2])

    def test_only_words_inside_the_element_rect_are_returned(self):
        """Review M4 (series C): a stub textpage gives words inside and outside a sub-rect; only the inside ones return."""

        class StubPage:
            def __init__(self):
                self.textpages = 0

            def get_textpage_ocr(self, language, dpi, full):
                self.textpages += 1
                return "stub-textpage"

            def get_text(self, kind, textpage=None):
                assert kind == "words" and textpage == "stub-textpage"
                return [(110.0, 110.0, 130.0, 120.0, "dedans", 0, 0, 0),
                        (10.0, 10.0, 30.0, 20.0, "dehors", 0, 0, 1),
                        (190.0, 110.0, 230.0, 120.0, "bord", 0, 0, 2)]

        stub = StubPage()
        hook = report_prepare._make_ocr_words_hook(
            300, page_reader=lambda pdf, number, language, dpi: report_prepare._page_words(stub, language, dpi))
        words = hook(self.pdf, 1, [100.0, 100.0, 150.0, 150.0], "fra")
        self.assertEqual([word[4] for word in words], ["dedans"])
        self.assertEqual(stub.textpages, 1)

    def test_ocr_error_gives_a_category_and_never_the_path(self):
        """Security correction (series C, M3): the PrepareError holds a fixed category and the type name, never the
        error text, which can carry the PDF path (fictitious path here)."""
        leaking = FileNotFoundError("C:/Etudiants/Fictif Dupont/rapport.pdf introuvable")
        with patch.object(report_prepare.fitz, "open", side_effect=leaking):
            with self.assertRaises(PrepareError) as ctx:
                report_prepare._ocr_page_words(self.pdf, 1, "fra", 300)
        text = str(ctx.exception)
        self.assertIn("tesseract_missing", text)
        self.assertIn("FileNotFoundError", text)
        self.assertNotIn("Dupont", text)
        self.assertNotIn("Etudiants", text)

    def test_unlisted_ocr_error_is_ocr_failed(self):
        """Security correction (series C, M3): an exception type with no category is reported as ocr_failed."""
        with patch.object(report_prepare.fitz, "open", side_effect=RuntimeError("secret detail")):
            with self.assertRaises(PrepareError) as ctx:
                report_prepare._ocr_page_words(self.pdf, 1, "fra", 300)
        self.assertIn("ocr_failed", str(ctx.exception))
        self.assertNotIn("secret detail", str(ctx.exception))

    def test_table_image_without_an_ocr_hook_is_a_named_refusal(self):
        """Issue 126 plan 8 E3: a table_image with no OCR hook given is refused by name, never guessed."""
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": TABLE_BODY_TEXT}, {"text": SIGNATURE_TEXT}])
        with self.assertRaises(PrepareError) as ctx:
            prepare(self.reports, self.work, hooks=_hooks(find_elements=lambda pdf, out, skip, overrides=None: [self._table_image_record()]))
        self.assertIn("OCR", str(ctx.exception))

    @unittest.skipUnless(os.environ.get("TESSDATA_PREFIX"), "needs TESSDATA_PREFIX (Tesseract) to run real OCR")
    def test_real_ocr_reads_the_words_of_a_table_image(self):
        """Issue 126 plan 8 E3: real OCR of a fictitious picture of two words (skips without TESSDATA_PREFIX)."""
        source = fitz.open()
        page = source.new_page(width=400, height=120)
        page.insert_text((20, 70), "Mesure", fontsize=28)
        pix = page.get_pixmap(dpi=200)
        probe = self.tmp / "table_image_probe.pdf"
        doc = fitz.open()
        picture_page = doc.new_page(width=400, height=120)
        picture_page.insert_image(picture_page.rect, pixmap=pix)
        doc.save(str(probe))
        doc.close()
        source.close()
        words = report_prepare._ocr_page_words(probe, 1, "eng", 300)
        self.assertTrue(any("Mesure" in str(word[4]) for word in words))

    def test_missing_min_anchor_key_writes_no_elements_file(self):
        cfg = self.work.parent / "ugs_config_no_anchor.json"
        cfg.write_text(json.dumps({"other.key": {"value": 1, "provenance": "fictitious"}}), encoding="utf-8")
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": TABLE_BODY_TEXT}, {"text": SIGNATURE_TEXT}])
        with patch.object(ugs_tables, "DEFAULT_CONFIG_PATH", cfg):
            with self.assertRaises(PrepareError) as ctx:
                prepare(self.reports, self.work, hooks=_hooks())
        self.assertIn("tables.min_anchor_chars", str(ctx.exception))
        self.assertFalse(list(self.work.rglob("elements.json")))

    def test_missing_table_text_language_writes_no_elements_file(self):
        """F2: a language with no table text refuses the report before any write of its elements."""
        cfg = self.work.parent / "table_text_en_only.json"
        cfg.write_text(json.dumps({"en": {"heading": {"value": "## Table {element_id} (detected)", "provenance": "t"},
                                          "page_line": {"value": "Page {page}", "provenance": "t"}}}), encoding="utf-8")
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": TABLE_BODY_TEXT}, {"text": SIGNATURE_TEXT}])
        with patch.object(ugs_tables, "TABLE_TEXT_PATH", cfg):
            with self.assertRaises(PrepareError) as ctx:
                prepare(self.reports, self.work, hooks=_hooks())
        self.assertIn("'fr'", str(ctx.exception))
        self.assertFalse(list(self.work.rglob("elements.json")))

    def test_tables_dropped_is_read_from_the_extraction_file(self):
        """F0: the count of tables dropped by the extraction is surfaced in report_meta.json, 0 when none."""
        report_dir = self.work / "R01"
        report_dir.mkdir(parents=True)
        self.assertEqual(report_prepare._tables_dropped(report_dir), 0)
        (report_dir / report_prepare.TABLE_STATS_FILE).write_text(json.dumps({"tables_dropped": 2}), encoding="utf-8")
        self.assertEqual(report_prepare._tables_dropped(report_dir), 2)

    def test_second_run_changes_nothing(self):
        prepare(self.reports, self.work, hooks=_hooks())
        first_files = _snapshot(self.work)
        first_ids = json.loads((self.work / "ids.json").read_text(encoding="utf-8"))
        prepare(self.reports, self.work, hooks=_hooks())
        self.assertEqual(_snapshot(self.work), first_files)
        self.assertEqual(json.loads((self.work / "ids.json").read_text(encoding="utf-8")), first_ids)

    def test_preflight_failure_stops_before_any_write(self):
        def refuse(languages):
            raise OcrUnavailable("Tesseract language data missing: fra.traineddata not found")

        with self.assertRaises(report_prepare.OcrPreflightError) as raised:
            prepare(self.reports, self.work, hooks=_hooks(preflight=refuse))
        self.assertIn("fra.traineddata", str(raised.exception))
        self.assertFalse(self.work.exists())
        self.assertEqual([path.name for path in self.reports.iterdir()], ["report.pdf"])

    def test_preflight_checks_every_language_code_of_the_map_once(self):
        seen = []
        prepare(self.reports, self.work, hooks=_hooks(preflight=lambda languages: seen.append(list(languages))))
        self.assertEqual(len(seen), 1)
        self.assertEqual(sorted(set(seen[0])), ["eng", "fra"])

    def test_a_damaged_page_is_repaired_by_ocr_in_the_detected_language(self):
        texts = [COVER_TEXT, "Le re���seau est �", SIGNATURE_TEXT]
        calls = []

        def ocr(pdf, page_number, tesseract_language):
            calls.append((page_number, tesseract_language))
            return "Le réseau est fiable ﬁn"

        with patch.object(report_prepare, "_extract_page_text", return_value=texts):
            prepare(self.reports, self.work, hooks=_hooks(ocr_page=ocr))
        self.assertEqual(calls, [(2, "fra")])
        self.assertEqual(self.report_file("pages", "p002.md").read_text(encoding="utf-8"), "Le réseau est fiable fin")
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["text_quality"][1]["replacement_chars"], 4)
        self.assertTrue(meta["text_quality"][1]["ocr"])
        self.assertFalse(meta["text_quality"][0]["ocr"])

    def test_a_page_without_any_text_is_sent_to_ocr_and_flagged_when_still_empty(self):
        texts = [COVER_TEXT, "", SIGNATURE_TEXT]
        calls = []

        def ocr(pdf, page_number, tesseract_language):
            calls.append(page_number)
            return ""

        with patch.object(report_prepare, "_extract_page_text", return_value=texts):
            prepare(self.reports, self.work, hooks=_hooks(ocr_page=ocr))
        self.assertEqual(calls, [2])
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertTrue(meta["text_quality"][1]["empty"])
        self.assertTrue(meta["text_quality"][1]["ocr"])

    def test_unreadable_pages_are_listed_in_meta(self):
        texts = [COVER_TEXT, "", SIGNATURE_TEXT]
        with patch.object(report_prepare, "_extract_page_text", return_value=texts):
            prepare(self.reports, self.work, hooks=_hooks(ocr_page=lambda pdf, number, language: ""))
        meta = json.loads(self.report_file("report_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["unreadable_pages"], [2])
        self.assertTrue(all(isinstance(number, int) for number in meta["unreadable_pages"]))

    def test_undecidable_language_refuses_the_report_with_a_named_reason(self):
        self.pdf.unlink()
        make_report(self.reports / "undecidable.pdf", [{"text": "Page 1"}])
        make_report(self.reports / "french.pdf", [{"text": COVER_TEXT}, {"text": BODY_TEXT}])
        result = prepare(self.reports, self.work, hooks=_hooks())
        by_id = {item["report_id"]: item for item in result}
        # Sorted names: french.pdf is R01 and undecidable.pdf is R02.
        self.assertIn("language", by_id["R02"]["refused"])
        self.assertIn("R02", by_id["R02"]["refused"])
        self.assertFalse((self.work / "R02" / "pages").exists())
        self.assertNotIn("refused", by_id["R01"])
        self.assertTrue((self.work / "R01" / "pages" / "p002.md").exists())

    def test_library_messages_never_reach_stdout(self):
        def chatty(languages):
            fitz.message("OCR on page 1 (library progress line)")

        out = io.StringIO()
        with redirect_stdout(out):
            prepare(self.reports, self.work, hooks=_hooks(preflight=chatty))
        self.assertNotIn("library progress line", out.getvalue())

    def test_a_missing_preparation_key_is_named(self):
        config = ugs_config.load(ugs_config.default_path())
        del config["text.ocr_dpi"]
        with patch("report_prepare.ugs_config.load", return_value=config):
            with self.assertRaises(PrepareError) as raised:
                prepare(self.reports, self.work, hooks=_hooks())
        self.assertIn("text.ocr_dpi", str(raised.exception))

    def test_an_ocr_refusal_names_the_missing_part_and_prints_no_path(self):
        def refuse(languages):
            raise OcrUnavailable("Tesseract language data missing: fra.traineddata not found")

        out = io.StringIO()
        with patch.object(report_prepare, "_default_hooks", return_value=_hooks(preflight=refuse)):
            with redirect_stdout(out):
                code = main([ARGUMENTS[0], str(self.reports), ARGUMENTS[1], str(self.work)])
        self.assertEqual(code, 2)
        self.assertIn("fra.traineddata", json.loads(out.getvalue())["reason"])
        self.assertNotIn(str(self.reports), out.getvalue())

    @unittest.skipUnless(os.environ.get("TESSDATA_PREFIX"), "TESSDATA_PREFIX is not set: the real OCR is not run")
    def test_real_ocr_reads_a_rendered_probe_word(self):
        source = fitz.open()
        page = source.new_page(width=400, height=200)
        page.insert_text((20, 120), "Test", fontsize=48)
        probe = self.tmp / "probe.pdf"
        source.save(str(probe))
        source.close()
        text = REAL_OCR_PAGE(probe, 1, "eng", 300)
        self.assertIn("test", text.lower())


class PrepareOnlyTests(unittest.TestCase):
    """prepare(only=...) prepares the named reports again and leaves the others as they are (2026-12-18)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.reports = self.tmp / "reports"
        self.reports.mkdir()
        self.work = self.reports / "_correction"
        make_report(self.reports / "first.pdf", [{"text": COVER_TEXT}, {"text": BODY_TEXT}])
        make_report(self.reports / "second.pdf", [{"text": COVER_TEXT}, {"text": BODY_TEXT}])
        prepare(self.reports, self.work, hooks=_hooks())
        for report_id in ("R01", "R02"):
            (self.work / report_id / "pages" / "p002.md").write_text("STALE", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def page(self, report_id):
        """Return the text of page 2 of a prepared report."""
        return (self.work / report_id / "pages" / "p002.md").read_text(encoding="utf-8")

    def test_only_the_named_report_is_prepared_again(self):
        results = prepare(self.reports, self.work, hooks=_hooks(), only=["R02"])
        self.assertEqual([result["report_id"] for result in results], ["R02"])
        self.assertEqual(self.page("R01"), "STALE")
        self.assertIn("Le réseau", self.page("R02"))

    def test_the_id_map_keeps_every_report(self):
        prepare(self.reports, self.work, hooks=_hooks(), only=["R02"])
        ids = json.loads((self.work / "ids.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(ids), ["R01", "R02"])

    def test_an_unknown_id_is_refused_and_nothing_is_written(self):
        with self.assertRaises(PrepareError) as raised:
            prepare(self.reports, self.work, hooks=_hooks(), only=["R09"])
        self.assertIn("R09", str(raised.exception))
        self.assertEqual(self.page("R01"), "STALE")
        self.assertEqual(self.page("R02"), "STALE")


class PageRolesCheckTests(unittest.TestCase):
    """Owner, 2026-12-18: the vision model, not a threshold, says where the content begins; its roles replace the script's
    before the pages are written and the elements are searched. The model is a script here (R21)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.reports = self.tmp / "reports"
        self.reports.mkdir()
        self.work = self.reports / "_correction"
        make_report(self.reports / "report.pdf", [{"text": COVER_TEXT}, {"text": BODY_TEXT}, {"text": SIGNATURE_TEXT}])
        self.received = []

    def meta(self):
        return json.loads(self.work.joinpath("R01", "report_meta.json").read_text(encoding="utf-8"))

    def prepare_with(self, doc):
        def call(pdf_path, texts, image_dir):
            self.received.append((pdf_path.name, len(texts), image_dir))
            return doc
        return prepare(self.reports, self.work, hooks=_hooks(), page_roles_call=call)

    def test_a_report_that_opens_on_content_keeps_page_1_graded_although_the_script_saw_a_cover(self):
        doc = {"pages": {"1": {"status": "done", "roles": ["content"]}}, "first_content": 1, "complete": True}
        results = self.prepare_with(doc)
        meta = self.meta()
        self.assertEqual(meta["excluded_pages"], [{"page": 3, "reason": "signature_table"}])  # the cover of the script is gone
        self.assertEqual(meta["front_roles"]["body_start"], 1)
        self.assertIsNone(meta["front_roles"]["cover"])
        self.assertEqual(meta["page_roles_check"], {"status": "done", "first_content": 1, "pages_checked": 1, "changed": [1]})
        self.assertEqual(results[0]["page_roles"], meta["page_roles_check"])
        page_one = self.work.joinpath("R01", "pages", "p001.md").read_text(encoding="utf-8")
        self.assertNotIn("page excluded", page_one)
        self.assertIn("Université", page_one)  # the page is graded with its own text

    def test_the_hook_gets_the_pdf_the_page_texts_and_a_folder_of_the_report(self):
        doc = {"pages": {"1": {"status": "done", "roles": ["content"]}}, "first_content": 1, "complete": True}
        self.prepare_with(doc)
        self.assertEqual(self.received[0][:2], ("report.pdf", 3))
        self.assertEqual(self.received[0][2], self.work / "R01" / "model_images")

    def test_the_document_and_the_script_roles_are_saved_for_the_audit(self):
        doc = {"pages": {"1": {"status": "done", "roles": ["cover"]}, "2": {"status": "done", "roles": ["content"]}},
               "first_content": 2, "complete": True}
        self.prepare_with(doc)
        saved = json.loads(self.work.joinpath("R01", "page_roles.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["first_content"], 2)
        self.assertEqual(saved["script_front_roles"]["cover"], [1])
        self.assertEqual(saved["changed"], [])

    def test_a_check_that_could_not_finish_keeps_the_roles_of_the_script_and_says_so(self):
        doc = {"pages": {"1": {"status": "not_run", "code": "invalid"}}, "first_content": None, "complete": False}
        self.prepare_with(doc)
        meta = self.meta()
        self.assertEqual(meta["excluded_pages"], [{"page": 1, "reason": "cover"}, {"page": 3, "reason": "signature_table"}])
        self.assertEqual(meta["page_roles_check"], {"status": "not_run", "pages_checked": 0})

    def test_without_the_check_the_meta_says_not_applicable_and_no_document_is_written(self):
        prepare(self.reports, self.work, hooks=_hooks())
        self.assertEqual(self.meta()["page_roles_check"], {"status": "not_applicable"})
        self.assertFalse(self.work.joinpath("R01", "page_roles.json").exists())


class TitledGridSignalTests(unittest.TestCase):
    """Review A (decision of the session): a titled figure whose region is a grid is a table, by the script."""

    GRID = [(60, 130, "r1c1"), (200, 130, "r1c2"), (340, 130, "r1c3"),
            (60, 160, "r2c1"), (200, 160, "r2c2"), (340, 160, "r2c3"),
            (60, 190, "r3c1"), (200, 190, "r3c2"), (340, 190, "r3c3")]
    CHART = [(60, 130, "Axis"), (300, 220, "Curve")]
    RECT = [50, 110, 400, 210]

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.pdf = self.tmp / "fixture.pdf"
        doc = fitz.open()
        page = doc.new_page(width=612, height=792)
        for x, y, text in self.GRID:
            page.insert_text((x, y), text, fontsize=10)
        for x, y, text in [(x + 0, y + 0, t) for x, y, t in self.CHART]:
            page.insert_text((x, y + 300), text, fontsize=10)  # the chart sits lower on the same page
        doc.save(str(self.pdf))
        doc.close()
        self.settings = table_image.ImageSettings(column_gap_pt=8.0, min_rows=3, row_overlap_ratio=0.5)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def record(self, element_id, rect, source="vector", title="Figure 3: x", **extra):
        base = {"element_type": "figure", "element_id": element_id, "page": 1, "rect": rect,
                "file": f"{element_id}.png", "source": source,
                "title": {"text": title} if title else None, "figure_id": element_id}
        base.update(extra)
        return base

    def decide(self, records, page_words=None, strong=(3, 3), weak=(3, 3), min_words=1, min_text_share=0.0,
               text_min_chars=3):
        return report_prepare._decide_title_kinds(records, self.pdf, page_words, lambda: "eng", self.settings,
                                                 strong[0], strong[1], weak[0], weak[1], min_words, min_text_share,
                                                 text_min_chars)

    def test_a_vector_grid_under_a_figure_title_is_flagged_by_the_script(self):
        records = self.decide([self.record("F3", self.RECT)])
        self.assertEqual(records[0]["title_kind_mismatch"], "table_titled_figure")
        self.assertEqual(records[0]["title_kind_source"], "script")
        self.assertEqual((records[0]["element_id"], records[0]["file"]), ("F3", "F3.png"))

    def test_a_chart_under_a_figure_title_is_not_flagged(self):
        records = self.decide([self.record("F4", [50, 400, 400, 500])])
        self.assertIsNone(records[0].get("title_kind_mismatch"))

    def test_an_untitled_grid_is_never_flagged_by_this_rule(self):
        records = self.decide([self.record("F-u01", self.RECT, title=None)])
        self.assertIsNone(records[0].get("title_kind_mismatch"))

    def test_an_existing_script_flag_is_kept(self):
        records = self.decide([self.record("F5", [50, 400, 400, 500], title_kind_mismatch="table_titled_figure",
                                           title_kind_source="script")])
        self.assertEqual(records[0]["title_kind_mismatch"], "table_titled_figure")

    def test_a_raster_grid_is_read_once_per_page_and_clipped_to_its_region(self):
        calls = []

        def page_words(pdf, page, rect, codes):  # the raw OCR hook: the memo reads the whole page once
            calls.append(page)
            words = [(x, y, x + 20, y + 10, t, 0, 0, 0) for x, y, t in self.GRID]
            words.append((500, 500, 520, 510, "outside", 0, 0, 0))
            return words

        records = self.decide([self.record("F6", self.RECT, source="raster"),
                               self.record("F7", [50, 110, 400, 210], source="raster")],
                              report_prepare._memoized_page_ocr(page_words))
        self.assertEqual([r.get("title_kind_mismatch") for r in records],
                         ["table_titled_figure", "table_titled_figure"])
        self.assertEqual(calls, [1])

    def test_without_ocr_a_raster_is_left_unflagged(self):
        records = self.decide([self.record("F8", self.RECT, source="raster")], page_words=None)
        self.assertIsNone(records[0].get("title_kind_mismatch"))

    def test_a_raster_chart_whose_ocr_reads_only_noise_is_not_a_table(self):
        # R02 F20 (2026-12-07): the OCR of a raster chart returned 44 one- and two-character fragments that fall in
        # rows and columns by chance, so the grid rule read the chart as a table under a figure title.
        noise = [(60 + 70 * c, 130 + 30 * r, "i" if (r + c) % 2 else "~") for r in range(3) for c in range(5)]

        def page_words(pdf, page, codes):
            return [(x, y, x + 20, y + 10, t, 0, 0, 0) for x, y, t in noise]

        for share, expected in ((0.0, "table_titled_figure"), (0.3, None)):
            with self.subTest(min_text_share=share):
                records = self.decide([self.record("F20", self.RECT, source="raster")], page_words,
                                      strong=(3, 5), weak=(3, 5), min_text_share=share)
                self.assertEqual(records[0].get("title_kind_mismatch"), expected)
        self.assertEqual(records[0]["title_grid_reading"], "none")
        self.assertIs(records[0]["title_grid"], False)

    def test_a_grid_of_real_words_is_still_a_table_with_the_text_share_rule(self):
        real = [(60 + 70 * c, 130 + 30 * r, "mot%d%d" % (r, c)) for r in range(3) for c in range(5)]

        def page_words(pdf, page, codes):
            return [(x, y, x + 20, y + 10, t, 0, 0, 0) for x, y, t in real]

        records = self.decide([self.record("F6", self.RECT, source="raster")], page_words,
                              strong=(3, 5), weak=(3, 5), min_text_share=0.3)
        self.assertEqual(records[0]["title_kind_mismatch"], "table_titled_figure")

    def test_a_table_image_records_its_grid_reading_without_a_flag(self):
        record = self.record("T-i01", self.RECT, source="raster", title="Tableau 1: x", element_type="table_image")
        records = self.decide([record], page_words=lambda pdf, page, codes: [
            (x, y, x + 20, y + 10, t, 0, 0, 0) for x, y, t in self.GRID])
        self.assertIs(records[0]["title_grid"], True)
        self.assertIsNone(records[0].get("title_kind_mismatch"))


class TitledGridReadingTests(unittest.TestCase):
    """Review 6 (F7 rule): a titled region reads as strong, weak, none or unreadable, and only strong is a flag."""

    GRID = TitledGridSignalTests.GRID
    CHART = TitledGridSignalTests.CHART
    RECT = TitledGridSignalTests.RECT
    setUp = TitledGridSignalTests.setUp
    tearDown = TitledGridSignalTests.tearDown
    record = TitledGridSignalTests.record
    decide = TitledGridSignalTests.decide

    def test_a_raster_region_whose_ocr_fails_or_is_absent_gives_no_words(self):
        # Review minor: an unavailable OCR is None, never an exception and never a grid reading.
        record = self.record("F20", self.RECT, source="raster")
        self.assertIsNone(report_prepare._region_words(self.pdf, record, None, lambda: "eng"))

        def failing(pdf, page, codes):
            raise report_prepare.PrepareError("planted OCR failure")

        self.assertIsNone(report_prepare._region_words(self.pdf, record,
                                                       report_prepare._memoized_page_ocr(
                                                           lambda pdf, page, rect, codes: failing(pdf, page, codes)),
                                                       lambda: "eng"))

    def test_a_region_with_too_few_words_is_unreadable(self):
        records = self.decide([self.record("F9", self.RECT)], min_words=100)
        self.assertIsNone(records[0]["title_grid"])
        self.assertIsNone(records[0]["title_grid_reading"])
        self.assertIsNone(records[0].get("title_kind_mismatch"))

    def test_a_grid_between_the_weak_and_the_strong_thresholds_is_weak_and_not_flagged(self):
        records = self.decide([self.record("F10", self.RECT)], strong=(3, 5), weak=(3, 3))
        self.assertEqual(records[0]["title_grid_reading"], "weak")
        self.assertIs(records[0]["title_grid"], False)
        self.assertIsNone(records[0].get("title_kind_mismatch"))

    def test_a_region_below_the_weak_grid_is_none(self):
        records = self.decide([self.record("F11", self.RECT)], strong=(3, 5), weak=(3, 4))
        self.assertEqual(records[0]["title_grid_reading"], "none")
        self.assertIs(records[0]["title_grid"], False)

    def test_a_strong_grid_is_strong_and_flagged(self):
        records = self.decide([self.record("F12", self.RECT)], strong=(3, 3), weak=(3, 3))
        self.assertEqual(records[0]["title_grid_reading"], "strong")
        self.assertEqual(records[0]["title_kind_source"], "script")


class InImageTitleTests(unittest.TestCase):
    """Plan 24 Task 1: a title drawn inside an untitled raster figure is found, and the element takes its printed number."""

    RECT = [100, 100, 500, 400]

    def setUp(self):
        """
        Purpose: Give each test a folder with an untitled figure file and a fictitious PDF path.
        Inputs:
            None.
        Outputs:
            None. Sets self.folder, self.pdf and the element file.
        Raises:
            None.
        """
        self.folder = Path(tempfile.mkdtemp())
        self.pdf = self.folder / "fixture.pdf"
        (self.folder / "F-u01.png").write_bytes(b"png")
        self.markers = element_labels_markers()

    def tearDown(self):
        """
        Purpose: Remove the temporary folder.
        Inputs:
            None.
        Outputs:
            None.
        Raises:
            None.
        """
        shutil.rmtree(self.folder, ignore_errors=True)

    def words_at(self, y0, text, x0=150, x1=450):
        """
        Purpose: Build the OCR word tuples of one fictitious line, spread over its width.
        Inputs:
            y0 (float): the top of the line.
            text (str): the fictitious words.
            x0, x1 (float): the line extent.
        Outputs:
            list[tuple]: the word tuples with block and line numbers.
        Raises:
            None.
        """
        parts = text.split()
        step = (x1 - x0) / len(parts)
        return [(x0 + i * step, y0, x0 + (i + 1) * step, y0 + 12, word, 1, 1, i) for i, word in enumerate(parts)]

    def record(self, element_id="F-u01", title=None, source="raster", element_type="figure"):
        """
        Purpose: Build one fictitious element record of a figure finder.
        Inputs:
            element_id (str): the id of the record.
            title (dict | None): the title already attached, None for an untitled element.
            source (str): raster or vector.
            element_type (str): figure or table_image.
        Outputs:
            dict: the record.
        Raises:
            None.
        """
        return {"element_id": element_id, "element_type": element_type, "page": 1, "rect": self.RECT,
                "file": f"{element_id}.png", "source": source, "title": title, "figure_id": element_id}

    def decide(self, records, words, folder=None):
        """
        Purpose: Run the in-image rule with a stub page reader that returns the given words.
        Inputs:
            records (list[dict]): the records of one attempt.
            words (list[tuple]): the OCR words of the page.
            folder (Path | None): the attempt folder, the setUp folder by default.
        Outputs:
            list[dict]: the records after the rule.
        Raises:
            None.
        """
        return report_prepare._decide_in_image_titles(records, folder or self.folder, self.pdf,
                                                     lambda pdf, page, codes: words, lambda: "eng", 0.15,
                                                     self.markers)

    def test_a_bottom_figure_title_gives_the_printed_number_and_file(self):
        records = self.decide([self.record()], self.words_at(372, "Figure 4 Temperature"))
        record = records[0]
        self.assertEqual((record["element_id"], record["element_type"], record["file"]), ("F4", "figure", "F4.png"))
        self.assertEqual(record["title"]["position"], "in_image_bottom")
        self.assertEqual(record["title"]["alignment"], "center")
        self.assertEqual(record["figure_id"], "F4")
        self.assertTrue((self.folder / "F4.png").exists())
        self.assertFalse((self.folder / "F-u01.png").exists())

    def test_a_table_title_in_the_image_makes_a_table_image(self):
        records = self.decide([self.record()], self.words_at(104, "Tableau 2 Budget", 100, 220))
        record = records[0]
        self.assertEqual((record["element_id"], record["element_type"]), ("T2", "table_image"))
        self.assertEqual(record["title"]["position"], "in_image_top")
        self.assertNotIn("figure_id", record)
        self.assertNotIn("drawing_area_ratio", record)

    def test_a_text_title_wins_over_an_in_image_title(self):
        titled = self.record(title={"text": "Figure 3 Text", "position": "below", "alignment": "left"})
        records = self.decide([titled], self.words_at(372, "Figure 4 Temperature"))
        self.assertEqual(records[0]["title"]["text"], "Figure 3 Text")
        self.assertEqual(records[0]["element_id"], "F-u01")

    def test_a_marker_word_in_the_middle_of_the_image_is_not_a_title(self):
        records = self.decide([self.record()], self.words_at(200, "Figure of merit"))
        self.assertIsNone(records[0]["title"])
        self.assertEqual(records[0]["element_id"], "F-u01")

    def test_a_vector_element_is_left_to_its_own_text_layer(self):
        records = self.decide([self.record(source="vector")], self.words_at(372, "Figure 4 Temperature"))
        self.assertIsNone(records[0]["title"])

    def test_an_id_already_given_gets_a_suffix(self):
        other = self.record("F4")
        other["title"] = {"text": "Figure 4 Autre", "position": "below", "alignment": "left"}
        records = self.decide([self.record(), other], self.words_at(372, "Figure 4 Temperature"))
        self.assertEqual(records[0]["element_id"], "F4-b")
        self.assertEqual(records[0]["file"], "F4-b.png")

    def test_a_file_already_on_disk_is_never_overwritten(self):
        (self.folder / "F4.png").write_bytes(b"other")
        records = self.decide([self.record()], self.words_at(372, "Figure 4 Temperature"))
        self.assertEqual(records[0]["status"], "in_image_name_taken")
        self.assertEqual(records[0]["element_id"], "F-u01")
        self.assertEqual((self.folder / "F4.png").read_bytes(), b"other")
        self.assertTrue((self.folder / "F-u01.png").exists())

    def test_the_band_ratio_is_read_from_the_criteria_file(self):
        self.assertEqual(report_prepare._load_in_image_band(), 0.15)

    def test_a_missing_band_ratio_is_named(self):
        broken = self.folder / "criteria.json"
        broken.write_text(json.dumps({"extraction": {}}), encoding="utf-8")
        with patch.object(report_prepare, "FIGURE_CRITERIA_FILE", broken):
            with self.assertRaises(PrepareError) as raised:
                report_prepare._load_in_image_band()
        self.assertIn("in_image_title_band_ratio", str(raised.exception))


class RefreshElementsTests(unittest.TestCase):
    """Plan 45: the elements of a prepared report are found again with the rules of the first search (pages untouched)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.reports = self.tmp / "reports"
        self.reports.mkdir()
        self.work = self.reports / "_correction"
        self.pdf = self.reports / "report.pdf"
        make_report(self.pdf, [{"text": COVER_TEXT}, {"text": BODY_TEXT}, {"text": SIGNATURE_TEXT}])

    def tearDown(self):
        shutil.rmtree(self.tmp)

    @staticmethod
    def _finder(figures=0, table_markdown=None):
        """A finder giving the given number of figures on page 2, and one table when markdown is given."""
        def finder(pdf, figures_dir, skip_pages, overrides=None):
            figures_dir.mkdir(parents=True, exist_ok=True)
            records = []
            for number in range(1, figures + 1):
                (figures_dir / f"F{number:02d}.png").write_bytes(b"png")
                records.append({"element_id": f"F{number:02d}", "element_type": "figure", "page": 2,
                                "file": f"F{number:02d}.png", "title": {"text": f"Figure {number}: Schema"}})
            if table_markdown:
                records.append({"element_id": "T01", "element_type": "table", "page": 2, "rect": [72, 200, 300, 260],
                                "markdown": table_markdown, "title": None, "file": None})
            return records
        return finder

    def _prepare(self, **finder_args):
        prepare(self.reports, self.work, hooks=_hooks(find_elements=self._finder(**finder_args)))

    def _refresh(self, dry_run=False, report_id="R01", **finder_args):
        return report_prepare.refresh_elements(self.reports, self.work, report_id,
                                               hooks=_hooks(find_elements=self._finder(**finder_args)), dry_run=dry_run)

    def _read(self, name):
        return json.loads((self.work / "R01" / name).read_text(encoding="utf-8"))

    def test_the_new_figures_are_written_and_the_pages_and_ids_do_not_change(self):
        self._prepare()
        before = _snapshot(self.work)
        result = self._refresh(figures=2)
        after = _snapshot(self.work)
        self.assertEqual(result["old"], {})
        self.assertEqual(result["new"], {"figure": 2})
        self.assertTrue(result["written"])
        self.assertEqual(len(self._read("elements.json")), 2)
        self.assertEqual(self._read("report_meta.json")["extracted_figures"], 2)
        self.assertTrue((self.work / "R01" / "figures" / "F02.png").exists())
        pages = {key: value for key, value in before.items() if key.startswith("R01" + os.sep + "pages") or key == "ids.json"}
        self.assertTrue(pages)
        for key, value in pages.items():
            self.assertEqual(after[key], value, key)

    def test_a_dry_run_names_the_counts_and_writes_nothing(self):
        self._prepare()
        before = _snapshot(self.work)
        result = self._refresh(dry_run=True, figures=3)
        self.assertEqual((result["new"], result["written"]), ({"figure": 3}, False))
        self.assertEqual(_snapshot(self.work), before)

    def test_a_change_of_the_tables_is_refused_and_nothing_is_written(self):
        self._prepare(table_markdown="| a | b |\n| --- | --- |\n| 1 | 2 |")
        before = _snapshot(self.work)
        with self.assertRaises(PrepareError) as raised:
            self._refresh(figures=1, table_markdown="| a | b |\n| --- | --- |\n| 9 | 9 |")
        self.assertIn("R01", str(raised.exception))
        self.assertIn("tables", str(raised.exception))
        self.assertEqual(_snapshot(self.work), before)

    def test_an_unchanged_table_is_accepted_with_a_new_figure(self):
        table = "| a | b |\n| --- | --- |\n| 1 | 2 |"
        self._prepare(table_markdown=table)
        result = self._refresh(figures=1, table_markdown=table)
        self.assertEqual(result["new"], {"figure": 1, "table": 1})

    def test_the_pictures_the_vision_model_found_and_their_files_survive_a_refresh(self):
        # code review round 1 (2026-12-17): a refresh must never destroy what the figure check added
        self._prepare()
        kept = {"element_id": "T-iv01", "vision_id": "F-uv01", "element_type": "table_image", "page": 2, "markdown": "| a |",
                "file": "untitled/T-iv01.png", "found_by": "vision", "title": None}
        plain = {"element_id": "F-uv02", "vision_id": "F-uv02", "element_type": "figure", "page": 2, "file": "untitled/F-uv02.png",
                 "found_by": "vision", "title": None}
        folder = self.work / "R01" / "figures" / "untitled"
        folder.mkdir(parents=True)
        for record in (kept, plain):
            (self.work / "R01" / "figures" / record["file"]).write_bytes(b"png-" + record["element_id"].encode())
        (self.work / "R01" / "elements.json").write_text(json.dumps([kept, plain]), encoding="utf-8")
        result = self._refresh(figures=1)
        saved = self._read("elements.json")
        self.assertEqual(sorted(e["element_id"] for e in saved), ["F-uv02", "F01", "T-iv01"])
        self.assertEqual(result["new"], {"figure": 2, "table_image": 1})
        self.assertEqual((self.work / "R01" / "figures" / "untitled" / "T-iv01.png").read_bytes(), b"png-T-iv01")
        self.assertTrue((self.work / "R01" / "figures" / "F01.png").exists())

    def test_an_unknown_report_is_refused_by_its_id(self):
        self._prepare()
        with self.assertRaises(PrepareError) as raised:
            self._refresh(report_id="R09")
        self.assertIn("R09", str(raised.exception))

    def test_a_failing_search_leaves_the_report_as_it_was(self):
        self._prepare(figures=1)
        before = _snapshot(self.work)

        def broken(pdf, figures_dir, skip_pages, overrides=None):
            raise PrepareError("the element finder failed")
        with self.assertRaises(PrepareError):
            report_prepare.refresh_elements(self.reports, self.work, "R01", hooks=_hooks(find_elements=broken))
        self.assertEqual(_snapshot(self.work), before)


class ClassifyAddedElementsTests(unittest.TestCase):
    """Plan 45: a picture the vision model found goes through the rules of the preparation, figure or table drawn as an image."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.reports = self.tmp / "reports"
        self.reports.mkdir()
        self.work = self.reports / "_correction"
        make_report(self.reports / "report.pdf", [{"text": COVER_TEXT}, {"text": BODY_TEXT}, {"text": SIGNATURE_TEXT}])
        prepare(self.reports, self.work, hooks=_hooks(find_elements=lambda pdf, folder, skip, overrides=None: []))
        self.figures = self.work / "R01" / "figures"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def record(self, number=1):
        name = f"F-uv{number:02d}"
        (self.figures / "untitled").mkdir(parents=True, exist_ok=True)
        (self.figures / "untitled" / f"{name}.png").write_bytes(b"png")
        return {"element_id": name, "vision_id": name, "element_type": "figure", "page": 2, "rect": [100, 300, 400, 500],
                "file": f"untitled/{name}.png", "title": None, "caption": "", "found_by": "vision"}

    def classify(self, records, words=None):
        hooks = report_prepare.PrepHooks(preflight=lambda languages: None, ocr_page=_no_ocr,
                                         find_elements=lambda *a, **k: [], ocr_words=(lambda pdf, page, rect, lang: words or []))
        return report_prepare.classify_added_elements(self.reports, self.work, "R01", records, hooks=hooks)

    @staticmethod
    def grid(rows, cols):
        return [(100 + c * 100, 300 + r * 15, 140 + c * 100, 310 + r * 15, f"w{r}{c}", 0, 0, 0)
                for r in range(rows) for c in range(cols)]

    def test_a_picture_whose_ocr_rebuilds_a_grid_becomes_a_table_image_with_its_file_in_the_untitled_folder(self):
        result = self.classify([self.record()], self.grid(3, 3))
        self.assertEqual([(r["element_type"], r["element_id"], r["file"]) for r in result],
                         [("table_image", "T-iv01", "untitled/T-iv01.png")])
        self.assertTrue((self.figures / "untitled" / "T-iv01.png").is_file())
        self.assertTrue((self.figures / "untitled" / "F-uv01.png").exists())  # the raw crop stays until elements.json is written
        self.assertEqual(result[0]["vision_id"], "F-uv01")

    def test_a_picture_with_no_grid_stays_a_figure_and_keeps_its_file(self):
        result = self.classify([self.record()], [])
        self.assertEqual([(r["element_type"], r["element_id"], r["file"]) for r in result],
                         [("figure", "F-uv01", "untitled/F-uv01.png")])
        self.assertTrue((self.figures / "untitled" / "F-uv01.png").is_file())

    def test_the_raw_crop_stays_until_the_elements_are_written_and_a_second_classification_gives_the_same_result(self):
        # code review round 2 (2026-12-17): an interruption between the classification and the write of elements.json
        first = self.classify([self.record()], self.grid(3, 3))
        self.assertTrue((self.figures / "untitled" / "F-uv01.png").is_file())
        second = self.classify([self.record()], self.grid(3, 3))
        self.assertEqual([(r["element_id"], r["file"]) for r in first], [(r["element_id"], r["file"]) for r in second])
        self.assertEqual(second[0]["element_type"], "table_image")

    def test_a_table_image_never_overwrites_a_file_already_there(self):
        (self.figures / "T-iv01.png").write_bytes(b"other")
        result = self.classify([self.record()], self.grid(3, 3))
        self.assertEqual((result[0]["element_type"], result[0]["status"]), ("figure", "untitled_name_taken"))
        self.assertEqual((self.figures / "T-iv01.png").read_bytes(), b"other")

    def test_an_unprepared_report_is_refused_by_its_id(self):
        with self.assertRaises(PrepareError) as raised:
            report_prepare.classify_added_elements(self.reports, self.work, "R09", [], hooks=_hooks())
        self.assertIn("R09", str(raised.exception))


def element_labels_markers():
    """
    Purpose: Load the shipped element markers for the in-image tests.
    Inputs:
        None.
    Outputs:
        dict: the markers as element_labels.load_markers returns them.
    Raises:
        None.
    """
    return report_prepare.element_labels.load_markers(report_prepare.ELEMENT_MARKERS_FILE)


if __name__ == "__main__":
    unittest.main()
