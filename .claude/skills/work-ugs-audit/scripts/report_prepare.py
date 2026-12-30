# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-08

"""
Report preparation - gives every PDF report of a folder a stable pseudonymous id, and writes its pages, its
metadata and its elements into the work folder.

Purpose: the ids (R01, R02...) replace the file names everywhere after this step. For each report the preparation
detects the language once from the text layer, proves that OCR works for the languages of the map, repairs the
damaged pages by OCR in the detected language, marks the excluded pages, extracts the elements (figures, tables,
logos) and adds the Markdown of each table to the text of its page. The result is written per report as
`report_meta.json` and `elements.json`, with the page files. File names appear only in the id map.
Exit codes: 0 done, 1 unexpected failure, 2 refusal.
"""
import argparse
import dataclasses
import json
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

SCRIPTS_DIR = Path(__file__).resolve().parent
FIGURE_REVIEW_DIR = SCRIPTS_DIR.parent.parent / "figure-review"
for _folder in (SCRIPTS_DIR, FIGURE_REVIEW_DIR / "scripts"):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

import fitz  # noqa: E402
import file_replace  # noqa: E402
import element_labels  # noqa: E402
import count_check  # noqa: E402
import count_loop  # noqa: E402
import front_matter  # noqa: E402
import front_pages  # noqa: E402
import md_tables  # noqa: E402
import page_check  # noqa: E402
import page_roles  # noqa: E402
import page_roles_check  # noqa: E402
import text_quality  # noqa: E402
import ugs_config  # noqa: E402
from figure_extract import ELEMENT_SETTING_KEYS, _element_id, extract_elements  # noqa: E402
from text_quality import OcrUnavailable, TextQualityError  # noqa: E402
import table_image  # noqa: E402
from ugs_tables import (TABLE_IMAGE_TYPE, TablesError, enrich_page_text, load_min_anchor_chars, load_overlap_settings,  # noqa: E402
                        load_table_text, tables_on_page)
from ugs_text import LanguageUndecidable, detect_language, load_hints  # noqa: E402

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_REFUSAL = 2
IDS_FILE_NAME = "ids.json"
PAGES_FOLDER = "pages"
TABLE_STATS_FILE = "table_extraction.json"
ATTEMPTS_FOLDER = ".attempts"
UNTITLED_FOLDER = "untitled"
PAGE_FILE_PREFIX = "p"
ASSETS_DIR = SCRIPTS_DIR.parent / "assets"
HINTS_FILE = ASSETS_DIR / "language_hints.json"
PAGE_ROLES_FILE = ASSETS_DIR / "page_roles.json"
FIGURE_CRITERIA_FILE = FIGURE_REVIEW_DIR / "assets" / "figure_criteria.json"
ELEMENT_MARKERS_FILE = FIGURE_REVIEW_DIR / "assets" / "element_markers.json"
EXTRACTION_BLOCK = "extraction"
CONFIG_KEYS = (
    "reports.id_prefix",
    "reports.id_digits",
    "reports.page_digits",
    "reports.meta_file_name",
    "reports.elements_file_name",
    "reports.figures_folder",
    "text.excluded_folder",
    "text.excluded_marker",
    "text.min_replacement_chars",
    "text.min_words_per_page",
    "text.ocr_dpi",
    "pages.small_image_max_area_ratio",
    "pages.char_ratio_min",
    "pages.char_ratio_max",
    "pages.char_check_min_pdf_chars",
)


class PrepareError(ValueError):
    """Raised when the reports cannot be prepared. Its message never holds a file name."""


class OcrPreflightError(PrepareError):
    """Raised when OCR cannot run for the languages of the map. Its message names the missing tool or data."""


@dataclass(frozen=True)
class PrepHooks:
    """
    Purpose: The effects a preparation run needs from outside, so that the tests can inject them.
    Inputs (fields):
        preflight (Callable[[List[str]], None]): proves OCR works for the Tesseract codes given, raises on failure.
        ocr_page (Callable[[Path, int, str], str]): OCR of one page, given the 1-based page and the Tesseract code(s).
        find_elements (Callable[[Path, Path, List[int]], List[dict]]): the element records of a PDF, given the
            folder for the figure files and the 1-based pages to skip.
    Outputs:
        PrepHooks: the bundle of the three callables.
    Raises:
        None.
    """

    preflight: Callable[[List[str]], None]
    ocr_page: Callable[[Path, int, str], str]
    find_elements: Callable[[Path, Path, List[int]], List[Dict[str, Any]]]
    ocr_words: Optional[Callable[[Path, int, Sequence[float], str], List[tuple]]] = None
    # The vision model that says what each first page is (page_roles_check); None when no validated vision role is at hand,
    # and the report keeps the roles of the script, which the run line and the annex then say were not validated.
    page_roles: Optional[Callable[[Path, List[str], Path], Dict[str, Any]]] = None


def _is_pdf(file_path: Path) -> bool:
    """
    Purpose: Tell whether a file is a PDF by its extension.
    Inputs:
        file_path (Path): the file.
    Outputs:
        bool: True for a .pdf file, whatever the case of the extension.
    Raises:
        None.
    """
    return file_path.suffix.lower() == ".pdf"


def _load_settings() -> dict:
    """
    Purpose: Read the id, page, file, text and page-role formats from the shipped configuration.
    Inputs:
        None.
    Outputs:
        dict: the keys of CONFIG_KEYS with their values.
    Raises:
        PrepareError: when the configuration cannot be read or a key is missing (the message names the key).
    """
    try:
        config = ugs_config.load(ugs_config.default_path())
    except ugs_config.ConfigError as error:
        raise PrepareError(f"configuration unreadable: {error}") from error
    for key in CONFIG_KEYS:
        if key not in config:
            raise PrepareError(f"configuration key '{key}' is missing")
    return {key: config[key] for key in CONFIG_KEYS}


def _load_context() -> dict:
    """
    Purpose: Read the data files of the preparation: the language hints, the OCR language map and the page-role
        markers. Each is named in the error when it cannot be read (R3).
    Inputs:
        None.
    Outputs:
        dict: 'hints' (language hints), 'ocr' (the OCR data values) and 'markers' (the page-role markers).
    Raises:
        PrepareError: when a data file is unreadable or incomplete (the message names the key or file).
    """
    try:
        hints = load_hints(HINTS_FILE)
        ocr = text_quality.load_ocr_settings()
        markers = page_roles.load_markers(PAGE_ROLES_FILE)
        front_matter_settings = front_matter.load_entry_settings()
    except (OSError, ValueError, TextQualityError, page_roles.PageRolesConfigError,
            front_pages.FrontMatterConfigError) as error:
        raise PrepareError(f"data file unreadable: {error}") from error
    return {"hints": hints, "ocr": ocr, "markers": markers, "front_matter": front_matter_settings}


def _ocr_languages(language_codes: Dict[str, List[str]]) -> List[str]:
    """
    Purpose: List every Tesseract code of the language map once, in the map's order.
    Inputs:
        language_codes (dict): the language map of the OCR data file (key to list of codes).
    Outputs:
        list[str]: the distinct codes, e.g. ["fra", "eng"].
    Raises:
        PrepareError: when an entry is not a list of codes.
    """
    codes: List[str] = []
    for entry in language_codes.values():
        if not isinstance(entry, list) or not all(isinstance(code, str) and code for code in entry):
            raise PrepareError("the OCR language map holds an entry that is not a list of codes")
        for code in entry:
            if code not in codes:
                codes.append(code)
    return codes


def _load_extraction_settings() -> Dict[str, Any]:
    """
    Purpose: Read the element extraction settings from the `extraction` block of the figure criteria file, as plain
        values (R0, R3). Each key of ELEMENT_SETTING_KEYS must be present.
    Inputs:
        None.
    Outputs:
        dict: the value of each key of ELEMENT_SETTING_KEYS.
    Raises:
        PrepareError: when the file is unreadable or a key is missing (the message names the key).
    """
    try:
        document = json.loads(FIGURE_CRITERIA_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PrepareError("the figure criteria file is unreadable") from error
    block = document.get(EXTRACTION_BLOCK) if isinstance(document, dict) else None
    if not isinstance(block, dict):
        raise PrepareError(f"the '{EXTRACTION_BLOCK}' block is missing from the figure criteria")
    settings: Dict[str, Any] = {}
    for key in ELEMENT_SETTING_KEYS:
        entry = block.get(key)
        if not isinstance(entry, dict) or "value" not in entry:
            raise PrepareError(f"extraction setting '{key}' is missing from the figure criteria")
        settings[key] = entry["value"]
    return settings


def _run_preflight(languages: List[str]) -> None:
    """
    Purpose: Prove that OCR works for each Tesseract code, through text_quality.ocr_preflight.
    Inputs:
        languages (list[str]): the Tesseract codes to prove.
    Outputs:
        None. Returns only when every language is proven.
    Raises:
        OcrUnavailable: when a tool or a language data file is missing, or the probe word is not read.
    """
    text_quality.ocr_preflight(languages)


def _run_ocr_page(pdf_path: Path, page_number: int, tesseract_language: str, dpi: int) -> str:
    """
    Purpose: OCR one page of a PDF with pymupdf4llm, in the given language and at the given resolution. The OCR is
        forced, so the text layer of the page is replaced by the text read from its image.
    Inputs:
        pdf_path (Path): the PDF.
        page_number (int): the 1-based page.
        tesseract_language (str): the Tesseract code(s), joined with '+' when there are several.
        dpi (int): the resolution of the OCR, in dots per inch.
    Outputs:
        str: the text of the page read by OCR.
    Raises:
        PrepareError: when pymupdf4llm is missing or the OCR call fails (the message holds no file name).
    """
    try:
        import pymupdf4llm
    except ImportError as error:
        raise PrepareError("pymupdf4llm is required and is not installed") from error
    try:
        chunks = pymupdf4llm.to_markdown(str(pdf_path), pages=[page_number - 1], page_chunks=True,
                                         force_ocr=True, ocr_language=tesseract_language, ocr_dpi=dpi)
    except Exception as error:
        raise PrepareError(f"OCR of a page failed: {type(error).__name__}") from error
    return md_tables.collapse_merged_headers("\n".join(chunk.get("text", "") for chunk in chunks))


def _page_words(page: Any, tesseract_language: str, dpi: int) -> List[tuple]:
    """
    Purpose: Run the OCR of one page object and return every word it reads (review M3/M4, series C).
    Details: Takes a page object rather than a path, so a stub page can stand in for PyMuPDF in the tests.
    Inputs:
        page (Any): a PyMuPDF page, or an object with the same get_textpage_ocr and get_text methods.
        tesseract_language (str): the Tesseract code(s), joined with '+' when there are several.
        dpi (int): the resolution of the OCR, in dots per inch.
    Outputs:
        List[tuple]: the word tuples (x0, y0, x1, y1, text, ...) of the whole page.
    Raises:
        None: the caller wraps any error of the page object.
    """
    textpage = page.get_textpage_ocr(language=tesseract_language, dpi=dpi, full=True)
    return list(page.get_text("words", textpage=textpage))


# Exception type name -> fixed failure category, the only OCR failure detail a PrepareError carries (security).
OCR_FAILURE_CATEGORIES = {"FileNotFoundError": "tesseract_missing", "IndexError": "page_out_of_range"}
OCR_FAILURE_DEFAULT = "ocr_failed"


def _ocr_page_words(pdf_path: Path, page_number: int, tesseract_language: str, dpi: int) -> List[tuple]:
    """
    Purpose: OCR one page of a PDF and return its word tuples, for a table drawn as an image (plan 8, E3).
    Inputs:
        pdf_path (Path): the PDF.
        page_number (int): the 1-based page.
        tesseract_language (str): the Tesseract code(s), joined with '+' when there are several.
        dpi (int): the resolution of the OCR, in dots per inch.
    Outputs:
        List[tuple]: the word tuples of the page.
    Raises:
        PrepareError: when the OCR fails; the message holds a fixed failure category and the exception type name,
            never the error text, which can carry the PDF path.
    """
    try:
        document = fitz.open(str(pdf_path))
        try:
            return _page_words(document[page_number - 1], tesseract_language, dpi)
        finally:
            document.close()
    except Exception as error:
        # Security correction: the error text can hold the PDF path, so only a fixed category and the type name go out.
        category = OCR_FAILURE_CATEGORIES.get(type(error).__name__, OCR_FAILURE_DEFAULT)
        raise PrepareError(f"OCR of a table drawn as an image failed: {category} ({type(error).__name__})") from None


def _words_in_rect(words: List[tuple], rect: Sequence[float]) -> List[tuple]:
    """
    Purpose: Keep the words whose centre lies inside a region of the page (review M4, series C).
    Inputs:
        words (List[tuple]): word tuples (x0, y0, x1, y1, text, ...) of the page.
        rect (Sequence[float]): the region as x0, y0, x1, y1 in points.
    Outputs:
        List[tuple]: the words inside the region, in their original order.
    Raises:
        None.
    """
    x0, y0, x1, y1 = rect
    kept = []
    for word in words:
        centre_x = (word[0] + word[2]) / 2
        centre_y = (word[1] + word[3]) / 2
        if x0 <= centre_x <= x1 and y0 <= centre_y <= y1:
            kept.append(word)
    return kept


def _make_ocr_words_hook(dpi: int, page_reader: Callable[[Path, int, str, int], List[tuple]] = _ocr_page_words
                         ) -> Callable[[Path, int, Sequence[float], str], List[tuple]]:
    """
    Purpose: Build the word-box OCR hook of one preparation run, which OCRs each page once and caches its words
        (review M3, series C): two tables drawn as images on one page cost one OCR.
    Inputs:
        dpi (int): the resolution of the OCR, in dots per inch.
        page_reader (Callable): reads every word of one page; the real one is _ocr_page_words.
    Outputs:
        Callable: ocr_words(pdf_path, page_number, rect, tesseract_language) -> words inside the rect.
    Raises:
        None.
    """
    cache: Dict[tuple, List[tuple]] = {}

    def ocr_words(pdf_path: Path, page_number: int, rect: Sequence[float], tesseract_language: str) -> List[tuple]:
        """
        Purpose: Return the words of one region, reading the page only the first time it is asked for.
        Inputs:
            pdf_path (Path): the PDF.
            page_number (int): the 1-based page.
            rect (Sequence[float]): the region as x0, y0, x1, y1 in points.
            tesseract_language (str): the Tesseract code(s).
        Outputs:
            List[tuple]: the words inside the region.
        Raises:
            PrepareError: when the page OCR fails.
        """
        key = (str(pdf_path), page_number, tesseract_language)
        if key not in cache:
            cache[key] = page_reader(pdf_path, page_number, tesseract_language, dpi)
        return _words_in_rect(cache[key], rect)

    return ocr_words


def _read_table_images(elements: List[Dict[str, Any]], pdf_file: Path, hooks: PrepHooks, language: str,
                       language_codes: Dict[str, List[str]],
                       settings: table_image.ImageSettings) -> List[Dict[str, Any]]:
    """
    Purpose: Give each table drawn as an image its Markdown rows, read by OCR, or mark it unreadable (plan 8, E3).
    Details: OCR is called only for a table_image record, so a report with none needs no OCR hook. A record with no
        usable row keeps its type and gets the status table_image_unreadable, never an empty table.
    Inputs:
        elements (list[dict]): the element records of the report, changed in place.
        pdf_file (Path): the PDF of the report.
        hooks (PrepHooks): the word-box OCR hook.
        language (str): the report language, to choose the Tesseract codes.
        language_codes (dict): the language map of the OCR data file.
        settings (table_image.ImageSettings): the column gap, the minimum rows and the row overlap ratio.
    Outputs:
        list[dict]: the same records; each table_image has markdown, or the status table_image_unreadable.
    Raises:
        PrepareError: when a table_image exists and no OCR hook was given, or the Tesseract codes are unknown.
    """
    images = [record for record in elements if record.get("element_type") == TABLE_IMAGE_TYPE]
    if not images:
        return elements
    if hooks.ocr_words is None:
        raise PrepareError("a table drawn as an image needs an OCR hook, none was given")
    try:
        tesseract_language = "+".join(text_quality.tesseract_codes(language, language_codes))
    except text_quality.QualityConfigError as error:
        raise PrepareError(str(error)) from None
    for record in images:
        words = hooks.ocr_words(pdf_file, record["page"], record["rect"], tesseract_language)
        try:
            record["markdown"] = table_image.words_to_markdown(
                words, settings.column_gap_pt, settings.min_rows, settings.row_overlap_ratio)
        except table_image.TableImageUnreadable as error:
            record["status"] = "table_image_unreadable"
            record["status_reason"] = str(error)  # counts only, never the words (review M1)
    return elements


def _tables_dropped(report_dir: Path) -> int:
    """
    Purpose: Read how many tables the element extraction dropped for having no readable cells (F0).
    Inputs:
        report_dir (Path): the report folder, holding TABLE_STATS_FILE once the extraction has run.
    Outputs:
        int - the count; 0 when the extraction wrote no statistics file.
    Raises:
        PrepareError: the statistics file is unreadable or holds no whole number.
    """
    return _read_tables_dropped(report_dir / TABLE_STATS_FILE)


def _read_tables_dropped(path: Path) -> int:
    """
    Purpose: Read the count of dropped tables from one extraction statistics file.
    Inputs:
        path (Path): the statistics file; 0 when it does not exist.
    Outputs:
        int - the count of tables dropped.
    Raises:
        PrepareError: the statistics file is unreadable or holds no whole number.
    """
    if not path.exists():
        return 0
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("tables_dropped")
    except (OSError, ValueError, AttributeError) as error:
        raise PrepareError(f"{TABLE_STATS_FILE} is unreadable") from error
    if isinstance(value, bool) or not isinstance(value, int):
        raise PrepareError(f"{TABLE_STATS_FILE} holds no whole number of dropped tables")
    return value


def _run_find_elements(pdf_path: Path, figures_dir: Path, skip_pages: List[int],
                       overrides: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """
    Purpose: Extract the elements of a PDF with figure-review's extract_elements, the settings and the markers read
        from the figure-review data files.
    Details: overrides replace some extraction settings for one attempt of the count loop (plan 12 Task 3).
    Inputs:
        pdf_path (Path): the PDF.
        figures_dir (Path): the folder for the figure files.
        skip_pages (list[int]): the 1-based pages to leave out (excluded pages).
        overrides (dict | None): extraction setting values replacing the file's, for one attempt.
    Outputs:
        list[dict]: the element records in reading order.
    Raises:
        PrepareError: when a settings or marker file is unreadable or incomplete.
    """
    settings = _load_extraction_settings()
    if overrides:
        settings.update(overrides)
    try:
        markers = element_labels.load_markers(ELEMENT_MARKERS_FILE)
    except (OSError, ValueError, element_labels.MarkerError) as error:
        raise PrepareError("the element markers file is unreadable or incomplete") from error
    stats: Dict[str, Any] = {}
    records = extract_elements(pdf_path, figures_dir, settings, markers, skip_pages=skip_pages, stats=stats)
    _write_atomic(figures_dir.parent / TABLE_STATS_FILE, json.dumps(stats, indent=2))
    return records


def _load_loop_settings() -> tuple:
    """
    Purpose: Read the count loop settings (count_max_iterations, count_gap_steps_pt) from the extraction block of
        the figure criteria file (plan 12 E6, R0, R3).
    Inputs:
        None.
    Outputs:
        tuple - (max_iterations, steps) as count_loop.read_loop_settings returns them.
    Raises:
        PrepareError: when the file is unreadable or a loop setting is missing or malformed (the message names it).
    """
    try:
        document = json.loads(FIGURE_CRITERIA_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PrepareError("the figure criteria file is unreadable") from error
    block = document.get(EXTRACTION_BLOCK) if isinstance(document, dict) else None
    if not isinstance(block, dict):
        raise PrepareError(f"the '{EXTRACTION_BLOCK}' block is missing from the figure criteria")
    try:
        return count_loop.read_loop_settings(block)
    except count_loop.CountLoopError as error:
        raise PrepareError(str(error)) from None


def _memoized_ocr(ocr_words: Optional[Callable]) -> Optional[Callable]:
    """
    Purpose: Wrap the word-box OCR hook so that one region of one page is read once per preparation (plan 11).
    Inputs:
        ocr_words (Callable | None): the word-box OCR hook, or None when there is none.
    Outputs:
        Callable | None - the memoized hook, or None when ocr_words is None.
    Raises:
        None: an error of the hook is not cached and propagates to the caller.
    """
    if ocr_words is None:
        return None
    cache: Dict[tuple, Any] = {}

    def memoized(pdf_path: Path, page_number: int, rect: Sequence[float], tesseract_language: str) -> List[tuple]:
        """
        Purpose: Return the words of one region, reading it through the hook only on the first call.
        Inputs:
            pdf_path (Path): the PDF.
            page_number (int): the 1-based page.
            rect (Sequence[float]): the region rectangle.
            tesseract_language (str): the Tesseract codes.
        Outputs:
            List[tuple] - the word boxes of the region.
        Raises:
            Exception: whatever the hook raised the first time, raised again without a second OCR.
        """
        key = (str(pdf_path), page_number, tuple(round(float(v), 2) for v in rect), tesseract_language)
        if key not in cache:
            try:
                cache[key] = ("ok", ocr_words(pdf_path, page_number, rect, tesseract_language))
            except Exception as error:  # review minor: a failed OCR is remembered and raised again, not repeated
                cache[key] = ("error", error)
        state, value = cache[key]
        if state == "error":
            raise value
        return value

    return memoized


def _classify_untitled_records(records: List[Dict[str, Any]], folder: Path, pdf_file: Path,
                               ocr_words: Optional[Callable], tesseract_language: Callable[[], str],
                               image_settings: table_image.ImageSettings, min_rows: int,
                               min_cols: int) -> List[Dict[str, Any]]:
    """
    Purpose: Decide, for each untitled figure record, whether it is a table drawn as an image (plan 11, spec E5).
    Details: An untitled figure whose OCR rebuilds a grid of min_rows by min_cols becomes a table_image with the
        id T-u<NN> and its file is renamed to match. When OCR cannot run, the record stays a figure with the
        status untitled_ocr_unavailable (a fixed category, never the error text).
    Inputs:
        records (list[dict]): the element records of one attempt, changed in place.
        folder (Path): the folder holding the attempt's PNG files.
        pdf_file (Path): the PDF of the report.
        ocr_words (Callable | None): the memoized word-box OCR hook.
        tesseract_language (Callable[[], str]): the Tesseract codes, computed only when OCR is needed.
        image_settings (table_image.ImageSettings): the column gap, rows and overlap of a table drawn as an image.
        min_rows (int): the fewest rows of an untitled table.
        min_cols (int): the fewest columns of an untitled table.
    Outputs:
        list[dict]: the same records.
    Raises:
        PrepareError: when the Tesseract codes of the language are unknown.
    """
    for record in records:
        if record.get("element_type") != "figure" or record.get("title") is not None:
            continue
        element_id = str(record.get("element_id", ""))
        if not element_id.startswith("F-u"):
            continue
        if ocr_words is None:
            record["status"] = "untitled_ocr_unavailable"
            continue
        codes = tesseract_language()  # review minor: a configuration error raises here, not as an OCR status
        try:
            words = ocr_words(pdf_file, record["page"], record["rect"], codes)
        except (PrepareError, TextQualityError, OSError):
            record["status"] = "untitled_ocr_unavailable"
            continue
        kind = table_image.classify_untitled(words, image_settings.column_gap_pt, min_rows, min_cols,
                                             image_settings.row_overlap_ratio)
        if kind != table_image.UNTITLED_TABLE:
            continue
        # Review I1: a distinct prefix, so the id never collides with a ruled table's T-u<NN>; a target file that
        # already exists is never overwritten, the record stays a figure with a fixed status.
        new_id = "T-i" + element_id[len("F-u"):]
        old_file = folder / record["file"]
        target = folder / f"{new_id}.png"
        if target.exists():
            record["status"] = "untitled_name_taken"
            continue
        if old_file.exists():
            old_file.rename(target)
        record.update({"element_type": TABLE_IMAGE_TYPE, "element_id": new_id, "file": f"{new_id}.png"})
        record.pop("figure_id", None)
        record.pop("drawing_area_ratio", None)
    return records


def _memoized_page_ocr(ocr_words: Optional[Callable]) -> Optional[Callable]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give a page-level word reader that OCRs each page once (review A): the titled-figure grid rule reads the
        whole page, then keeps the words of each region.

    Inputs:
        ocr_words (Callable | None): the word-box OCR hook (pdf, page, rect, codes).

    Outputs:
        Callable | None: a reader (pdf, page_number, codes) -> list of word tuples, memoized per page and language;
        None when no OCR hook is given. A failed OCR is remembered and raised again without a second OCR.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if ocr_words is None:
        return None
    cache: Dict[tuple, tuple] = {}

    def page_words(pdf_path: Path, page_number: int, tesseract_language: str) -> List[tuple]:
        """
        --------------------------------------------------------------------------
        Purpose: Return the word boxes of one whole page, reading it through the hook only on the first call.
        Inputs:
            pdf_path (Path): the PDF.
            page_number (int): the 1-based page.
            tesseract_language (str): the Tesseract codes.
        Outputs:
            list[tuple]: the word boxes of the page.
        Raises:
            Exception: whatever the hook raised the first time, raised again without a second OCR.
        --------------------------------------------------------------------------
        """
        key = (str(pdf_path), page_number, tesseract_language)
        if key not in cache:
            with fitz.open(str(pdf_path)) as doc:
                rect = doc[page_number - 1].rect
            try:
                cache[key] = ("ok", ocr_words(pdf_path, page_number, [rect.x0, rect.y0, rect.x1, rect.y1],
                                              tesseract_language))
            except Exception as error:  # noqa: BLE001 - remembered, then raised again on each later read
                cache[key] = ("error", error)
        state, value = cache[key]
        if state == "error":
            raise value
        return value

    return page_words


def _region_words(pdf_file: Path, record: Dict[str, Any], page_words: Optional[Callable],
                  tesseract_language: Callable[[], str]) -> Optional[List[tuple]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the word boxes of one element region: its own text layer for a vector region, the clipped words of the
        page OCR for a raster one (review A).

    Inputs:
        pdf_file (Path): the PDF of the report.
        record (dict): an element record with page (1-based), rect and source.
        page_words (Callable | None): the page-level reader, None when OCR is unavailable.
        tesseract_language (Callable[[], str]): the Tesseract codes, computed only for a raster.

    Outputs:
        list[tuple] | None: the words, or None when a raster cannot be read.

    Raises:
        PrepareError: when the Tesseract codes of the language are unknown.
    --------------------------------------------------------------------------
    """
    rect = fitz.Rect(record["rect"])
    if record.get("source") == "vector":
        with fitz.open(str(pdf_file)) as doc:
            return list(doc[record["page"] - 1].get_text("words", clip=rect))
    if page_words is None:
        return None
    codes = tesseract_language()
    try:
        words = page_words(pdf_file, record["page"], codes)
    except (PrepareError, TextQualityError, OSError):
        return None
    inside = []
    for word in words:
        centre = fitz.Point((word[0] + word[2]) / 2, (word[1] + word[3]) / 2)
        if rect.contains(centre):
            inside.append(word)
    return inside


IN_IMAGE_BAND_KEY = "in_image_title_band_ratio"
IN_IMAGE_SOURCE = "image"
IN_IMAGE_NAME_TAKEN = "in_image_name_taken"


def _load_in_image_band() -> float:
    """
    Purpose: Read the share of the element height searched for a title drawn inside it (plan 24, Task 1), from the
        `extraction` block of the figure criteria file (R0, R3).
    Inputs:
        None.
    Outputs:
        float - the band ratio, above 0 and at most 0.5.
    Raises:
        PrepareError: when the file is unreadable, the key is missing or the value is not a ratio of that range.
    """
    try:
        document = json.loads(FIGURE_CRITERIA_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PrepareError("the figure criteria file is unreadable") from error
    block = document.get(EXTRACTION_BLOCK) if isinstance(document, dict) else None
    entry = block.get(IN_IMAGE_BAND_KEY) if isinstance(block, dict) else None
    if not isinstance(entry, dict) or "value" not in entry:
        raise PrepareError(f"extraction setting '{IN_IMAGE_BAND_KEY}' is missing from the figure criteria")
    value = entry["value"]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 0.5:
        raise PrepareError(f"extraction setting '{IN_IMAGE_BAND_KEY}' must be a ratio above 0 and at most 0.5")
    return float(value)


def _decide_in_image_titles(records: List[Dict[str, Any]], folder: Path, pdf_file: Path,
                            page_words: Optional[Callable], tesseract_language: Callable[[], str],
                            band_ratio: float, markers: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Purpose: Give an untitled raster figure the title written inside its image (plan 24, Task 1). The element then
        takes its printed number as its id and file name, as a text title gives it.
    Details: Runs inside the classify step of each count-loop attempt, so the count loop sees the titles found. Only a
        raster figure with no title is read. A table marker found in the image makes the element a table_image. A
        text title is never replaced. An id or a file already taken is never overwritten: the record keeps its id and
        carries the status in_image_name_taken.
    Inputs:
        records (list[dict]): the element records of one attempt, changed in place.
        folder (Path): the attempt folder holding the element files.
        pdf_file (Path): the PDF of the report.
        page_words (Callable | None): the page-level reader (pdf, page, codes), None when OCR is unavailable.
        tesseract_language (Callable[[], str]): the Tesseract codes of the report language.
        band_ratio (float): the share of the element height read at each edge.
        markers (dict): the data returned by element_labels.load_markers.
    Outputs:
        list[dict]: the same records. A titled record carries title (text, position in_image_top or in_image_bottom,
        alignment) and title_source "image".
    Raises:
        PrepareError: when the Tesseract codes of the language are unknown.
    """
    for record in records:
        if record.get("element_type") != "figure" or record.get("title") is not None:
            continue
        if record.get("source") != "raster" or "rect" not in record or "page" not in record:
            continue
        words = _region_words(pdf_file, record, page_words, tesseract_language)
        if not words:
            continue
        rect = fitz.Rect(record["rect"])
        found, new_kind = None, "figure"
        for element_type in ("figure", "table"):
            found = element_labels.find_in_image_title(words, rect, element_type, markers, band_ratio)
            if found is not None:
                new_kind = "figure" if element_type == "figure" else TABLE_IMAGE_TYPE
                break
        if found is None:
            continue
        title = {"text": found["text"], "position": found["position"], "alignment": found["alignment"]}
        taken = {str(other.get("element_id", "")).lower() for other in records if other is not record}
        new_id = _element_id(new_kind, title, {}, taken)
        new_file = f"{new_id}.png"
        old_file = folder / record["file"] if record.get("file") else None
        target = folder / new_file
        if target.exists() and (old_file is None or target.resolve() != old_file.resolve()):
            record["status"] = IN_IMAGE_NAME_TAKEN
            continue
        if old_file is not None and old_file.exists():
            old_file.rename(target)
        record.update({"element_type": new_kind, "element_id": new_id, "file": new_file, "title": title,
                       "caption": title["text"], "title_source": IN_IMAGE_SOURCE})
        if new_kind == "figure":
            record["figure_id"] = new_id
        else:
            record.pop("figure_id", None)  # plan 7: a table_image has no figure_id nor ratio
            record.pop("drawing_area_ratio", None)
    return records


def _decide_title_kinds(records: List[Dict[str, Any]], pdf_file: Path, page_words: Optional[Callable],
                        tesseract_language: Callable[[], str], image_settings: table_image.ImageSettings,
                        strong_rows: int, strong_cols: int, weak_rows: int, weak_cols: int,
                        min_words: int, min_text_share: float, text_min_chars: int) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Flag a titled figure whose region is a grid of text as a table printed under a figure title (review A, the
        script signal of N7), and record the grid reading of every titled element as title_grid.

    Details:
        Runs on the FINAL kept records, after the count loop, so the decision never depends on an attempt. An
        untitled element is never flagged (review B). A flag already set by the ruled-grid branch is kept. Only
        the grid rule decides here; the vision answer is a candidate and is decided in ugs_figures.

    Inputs:
        records (list[dict]): the element records of the kept attempt, changed in place.
        pdf_file (Path): the PDF of the report.
        page_words (Callable | None): the page-level reader, None when OCR is unavailable.
        tesseract_language (Callable[[], str]): the Tesseract codes of the report language.
        image_settings (table_image.ImageSettings): the column gap and row overlap of the grid rule.
        strong_rows, strong_cols (int): the minimum rows and columns of a grid that is a table (titled minimums).
        weak_rows, weak_cols (int): the minimums of a weak grid, the untitled ones (review 6).
        min_words (int): the fewest words of a region; fewer make it unreadable (review 6).
        min_text_share (float): the smallest share of text-like words (table_image.text_share); a region under it is
            read as "none", never as a grid, since the OCR of a chart is noise that can fall in rows by chance.
        text_min_chars (int): the fewest letters or digits that make a word text-like.

    Outputs:
        list[dict]: the same records. title_grid_reading is strong, weak, none, or None when unreadable; title_grid is
        True only for strong. A flagged figure carries title_kind_mismatch and title_kind_source "script".

    Raises:
        PrepareError: when the Tesseract codes of the language are unknown.
    --------------------------------------------------------------------------
    """
    for record in records:
        record.setdefault("title_kind_mismatch", None)  # every element record carries both keys (N7)
        record.setdefault("title_kind_source", None)
        if record.get("element_type") not in ("figure", "table_image") or record.get("title") is None:
            continue
        if "rect" not in record or "page" not in record:  # an element record from the finder always has both
            continue
        words = _region_words(pdf_file, record, page_words, tesseract_language)
        if words is None or len(words) < min_words:  # review 6: too few words to read a grid at all
            record["title_grid"] = None
            record["title_grid_reading"] = None
            continue
        if table_image.text_share(words, text_min_chars) < min_text_share:  # 2026-12-07: R02 F20, a chart whose OCR is noise
            reading = "none"
        else:
            reading = table_image.grid_reading(words, image_settings, (strong_rows, strong_cols),
                                               (weak_rows, weak_cols))
        record["title_grid_reading"] = reading
        record["title_grid"] = reading == "strong"
        if reading == "strong" and record["element_type"] == "figure" and not record.get("title_kind_mismatch"):
            record["title_kind_mismatch"] = "table_titled_figure"
            record["title_kind_source"] = "script"
    return records


def _extract_elements_with_loop(pdf_file: Path, report_dir: Path, figures_name: str, skip_pages: List[int],
                                hooks: PrepHooks, declared_figures: Optional[int],
                                classify: Optional[Callable[[List[Dict[str, Any]], Path], List[Dict[str, Any]]]] = None,
                                declared: Optional[Dict[str, Any]] = None) -> tuple:
    """
    Purpose: Extract the elements of a report under the count loop (plan 12 Task 3, spec E6). Each attempt renders
        into a folder of its own inside the report folder; only the kept attempt's files reach the figures folder.
    Details: The kept attempt is the one whose figure count equals the declared count, else the closest one. The
        table statistics of the kept attempt are written to the report's statistics file. The attempts folder is
        removed at the end, so a rejected attempt leaves no file.
    Inputs:
        pdf_file (Path): the PDF of the report.
        report_dir (Path): the report folder.
        figures_name (str): the figures folder name, from the settings.
        skip_pages (List[int]): the 1-based pages to leave out.
        hooks (PrepHooks): the element finder; called with overrides only on a re-run.
        declared_figures (Optional[int]): the declared figure count, None when the list was not found.
    Outputs:
        tuple - (records of the kept attempt, the attempts as count_loop records them).
    Raises:
        PrepareError: when the loop settings are missing or a statistics file is unreadable.
    """
    max_iterations, steps = _load_loop_settings()
    scratch = report_dir / ATTEMPTS_FOLDER
    if scratch.exists():
        shutil.rmtree(scratch)
    try:
        return _run_loop_attempts(pdf_file, report_dir, figures_name, skip_pages, scratch, max_iterations, steps,
                                  hooks, declared_figures, classify, declared)
    finally:
        if scratch.exists():
            shutil.rmtree(scratch)


def _run_loop_attempts(pdf_file: Path, report_dir: Path, figures_name: str, skip_pages: List[int], scratch: Path,
                       max_iterations: int, steps: list, hooks: PrepHooks, declared_figures: Optional[int],
                       classify: Optional[Callable], declared: Optional[Dict[str, Any]]) -> tuple:
    """
    Purpose: Run the attempts of the count loop and keep the chosen one (plan 12 Task 3). Called by
        _extract_elements_with_loop, which removes the attempts folder whatever the outcome.
    Inputs:
        pdf_file (Path): the PDF of the report.
        report_dir (Path): the report folder.
        figures_name (str): the figures folder name.
        skip_pages (List[int]): the 1-based pages to leave out.
        scratch (Path): the attempts folder.
        max_iterations (int): the re-runs allowed.
        steps (list): the override dicts of the re-runs.
        hooks (PrepHooks): the element finder.
        declared_figures (Optional[int]): the declared figure count.
        classify (Callable | None): the untitled-region rule of each attempt.
        declared (dict | None): the declared counts, for the judge.
    Outputs:
        tuple - (records of the kept attempt, attempts).
    Raises:
        PrepareError: when a statistics file is unreadable.
    """
    folders: List[Path] = []
    dropped: List[int] = []

    def extract(overrides: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Purpose: Run one attempt of the extraction into its own folder and read its table statistics.
        Inputs:
            overrides (dict): the setting overrides of the attempt; empty on the first attempt.
        Outputs:
            list[dict] - the element records of the attempt.
        Raises:
            PrepareError: when the attempt's statistics file is unreadable.
        """
        folder = scratch / f"attempt{len(folders) + 1:02d}"
        folders.append(folder)
        stats_file = scratch / TABLE_STATS_FILE
        if stats_file.exists():
            stats_file.unlink()  # a previous attempt's statistics must not be read as this one's
        kwargs = {"overrides": overrides} if overrides else {}
        records = hooks.find_elements(pdf_file, folder, skip_pages, **kwargs)
        if classify is not None:  # plan 11: an untitled region may become a table_image, its file renamed
            records = classify(records, folder)
        dropped.append(_read_tables_dropped(stats_file))
        return records

    def judge(records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Purpose: Judge one attempt's figures against the declared list: count, missing and extra printed numbers.
        Inputs:
            records (list[dict]): the records of the attempt.
        Outputs:
            dict - extracted, missing and extra, as the count loop reads them.
        Raises:
            None.
        """
        counted = count_check.compare_counts(declared or {}, records)
        return {"extracted": counted["extracted_figures"], "missing": counted["missing_figure_numbers"],
                "extra": counted["extra_figure_numbers"]}

    result = count_loop.run_count_loop(extract, declared_figures, steps, max_iterations,
                                       judge=judge if declared is not None else None)
    index = result["kept_attempt"]
    kept = folders[index]
    figures_dir = report_dir / figures_name
    if figures_dir.exists():
        shutil.rmtree(figures_dir)
    figures_dir.mkdir(parents=True, exist_ok=True)
    if kept.exists():
        for entry in kept.iterdir():
            shutil.move(str(entry), str(figures_dir / entry.name))
    # Owner N2: an element with no title is kept apart, in figures/untitled, so the figures folder holds only the
    # titled numbers; the record names its file relative to the figures folder.
    for record in result["records"]:
        if record.get("title") is None and record.get("file"):
            source = figures_dir / record["file"]
            if source.exists():
                untitled_dir = figures_dir / UNTITLED_FOLDER
                untitled_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source), str(untitled_dir / source.name))
            record["file"] = f"{UNTITLED_FOLDER}/{source.name}"
    _write_atomic(report_dir / TABLE_STATS_FILE, json.dumps({"tables_dropped": dropped[index]}))
    return result["records"], result["attempts"]


def _default_hooks(dpi: int) -> PrepHooks:
    """
    Purpose: Build the hooks of a real run: the OCR preflight, the real OCR of a page and the real element extraction.
    Inputs:
        dpi (int): the resolution of the OCR of a page (text.ocr_dpi).
    Outputs:
        PrepHooks: the real hooks.
    Raises:
        None.
    """
    return PrepHooks(
        preflight=_run_preflight,
        ocr_page=lambda pdf_path, page_number, language: _run_ocr_page(pdf_path, page_number, language, dpi),
        find_elements=_run_find_elements,
        ocr_words=_make_ocr_words_hook(dpi),
    )


def _extract_page_text(pdf_path: Path) -> list[str]:
    """
    Purpose: Extract the Markdown text of every page of a PDF from its text layer, page by page. OCR is off here:
        the damaged pages are repaired in a later stage, in the detected language.
    Inputs:
        pdf_path (Path): the PDF.
    Outputs:
        list[str]: one text per page, index 0 being page 1, with the copies of merged header cells emptied
        (md_tables).
    Raises:
        PrepareError: when pymupdf4llm is missing or cannot read the file (the message holds no file name).
    """
    try:
        import pymupdf4llm
    except ImportError as error:
        raise PrepareError("pymupdf4llm is required and is not installed") from error
    try:
        chunks = pymupdf4llm.to_markdown(str(pdf_path), page_chunks=True, use_ocr=False)
    except Exception as error:
        raise PrepareError(f"text extraction failed: {type(error).__name__}") from error
    # pymupdf4llm copies a merged header cell into every column it spans (owner, 2026-12-06: a table of contents
    # appeared four times on a page); the copies are emptied here, before any other step reads the text.
    return [md_tables.collapse_merged_headers(chunk.get("text", "")) for chunk in chunks]


def _write_atomic(path: Path, text: str) -> None:
    """
    Purpose: Write a text file in one step: the content goes to a temporary file, which then replaces the target.
    Inputs:
        path (Path): the file to write; its folder is created when absent.
        text (str): the content, written as UTF-8.
    Outputs:
        None. Writes path, and no temporary file remains beside it.
    Raises:
        OSError: when the file cannot be written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    file_replace.replace(temporary, path)


def _route_library_messages() -> None:
    """
    Purpose: Send the messages of PyMuPDF and pymupdf4llm (the OCR progress, the parser notes) to stderr. Their
        default is stdout, which would put text ahead of the single JSON line the command prints.
    Inputs:
        None.
    Outputs:
        None. Changes the destination of the library messages for the rest of the process.
    Raises:
        None.
    """
    fitz.set_messages(stream=sys.stderr)


def _load_ids(ids_file: Path) -> dict[str, str]:
    """
    Purpose: Read the id map written by an earlier run.
    Inputs:
        ids_file (Path): the id map file.
    Outputs:
        dict[str, str]: id to file name, empty when the file does not exist.
    Raises:
        PrepareError: when the file is not a JSON object.
    """
    if not ids_file.exists():
        return {}
    try:
        ids = json.loads(ids_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise PrepareError("the id map is not valid JSON") from error
    if not isinstance(ids, dict):
        raise PrepareError("the id map is not a JSON object")
    return ids


def _check_work_dir(reports_dir: Path, work_dir: Path) -> None:
    """
    Purpose: Refuse a work folder that is not a folder directly inside the reports folder.
    Details: The paths are resolved first, so links and '..' cannot escape the check. The work folder must be a
        direct child of the reports folder (owner decision 2026-11-15) and must not be the reports folder itself.
        The listing of the reports reads files only, so the work folder is never taken for a report.
    Inputs:
        reports_dir (Path): the reports folder.
        work_dir (Path): the work folder.
    Outputs:
        None.
    Raises:
        PrepareError: when the work folder is the reports folder or is not directly inside it.
    """
    reports = reports_dir.resolve()
    work = work_dir.resolve()
    if work == reports or work.parent != reports:
        raise PrepareError("the work folder must be a folder directly inside the reports folder")


def _find_report_elements(pdf_file: Path, report_dir: Path, settings: dict, context: dict, hooks: PrepHooks,
                          language: str, skip_pages: List[int], declared: Dict[str, Any],
                          found: Optional[List[Dict[str, Any]]] = None) -> tuple:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find the elements of one report (figures, tables, table images, logos) with the count loop, the untitled
        and in-image title rules, the title kinds and the table-image reading.

    Details:
        The part of the preparation that decides what the elements are, shared by `_prepare_report` and
        `refresh_elements`, so a re-extraction can never follow other rules than the first one. It writes the figure
        files of the kept attempt into the figures folder of the report, but not elements.json nor report_meta.json.

    Inputs:
        pdf_file (Path): the PDF of the report.
        report_dir (Path): the report folder.
        settings (dict): the values of CONFIG_KEYS.
        context (dict): the hints, the OCR data and the page-role markers (see _load_context).
        hooks (PrepHooks): the OCR calls and the element finder.
        language (str): the report language, "fr" or "en".
        skip_pages (List[int]): the 1-based pages left out (excluded and front pages).
        declared (Dict[str, Any]): the declared counts of front_matter.declared_counts.
        found (List[dict] | None): records found by the vision model after the search; when given, no search is made and the
            same classification rules are applied to them, their files being in the figures folder of the report.

    Outputs:
        tuple: (the element records, the attempts of the count loop; none for `found`).

    Raises:
        PrepareError: a table-image setting is missing, the Tesseract codes are unknown, or the extraction fails.
    --------------------------------------------------------------------------
    """
    try:
        image_settings = table_image.load_image_settings()
        untitled_rows, untitled_cols = table_image.load_untitled_settings()
        titled_rows, titled_cols = table_image.load_titled_settings()
        titled_words = table_image.load_titled_min_words()
        titled_text_share = table_image.load_titled_min_text_share()
        text_min_chars = table_image.load_text_word_min_chars()
    except table_image.TableImageError as error:
        raise PrepareError(str(error)) from None
    ocr_words = _memoized_ocr(hooks.ocr_words)
    memo_hooks = dataclasses.replace(hooks, ocr_words=ocr_words)

    def tesseract_language() -> str:
        """
        Purpose: Give the Tesseract codes of the report language, as the table reading does.
        Inputs:
            None.
        Outputs:
            str - the codes joined with '+'.
        Raises:
            PrepareError: when the language has no Tesseract codes.
        """
        try:
            return "+".join(text_quality.tesseract_codes(language, context["ocr"]["language_codes"]))
        except text_quality.QualityConfigError as error:
            raise PrepareError(str(error)) from None

    page_ocr = _memoized_page_ocr(hooks.ocr_words)  # plan 24: one OCR per page, shared by every attempt
    markers = element_labels.load_markers(ELEMENT_MARKERS_FILE)
    in_image_band = _load_in_image_band()

    def classify(records: List[Dict[str, Any]], folder: Path) -> List[Dict[str, Any]]:
        """
        Purpose: Apply the in-image title rule, then the untitled-region rule, to one attempt's records.
        Inputs:
            records (list[dict]): the records of the attempt.
            folder (Path): the attempt folder.
        Outputs:
            list[dict] - the records, as _classify_untitled_records returns them.
        Raises:
            PrepareError: when the Tesseract codes are unknown.
        """
        records = _decide_in_image_titles(records, folder, pdf_file, page_ocr, tesseract_language, in_image_band,
                                          markers)
        return _classify_untitled_records(records, folder, pdf_file, ocr_words, tesseract_language,
                                          image_settings, untitled_rows, untitled_cols)

    def settle(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Purpose: Decide the title kind of the final records, then read the tables drawn as images.
        Inputs:
            records (list[dict]): the final records of the search.
        Outputs:
            list[dict] - the records, with title_kind_mismatch and the table-image Markdown set.
        Raises:
            PrepareError: when the Tesseract codes are unknown.
        """
        records = _decide_title_kinds(records, pdf_file, _memoized_page_ocr(hooks.ocr_words), tesseract_language,
                                      image_settings, titled_rows, titled_cols, untitled_rows, untitled_cols,
                                      titled_words, titled_text_share, text_min_chars)  # review A: final records only; D and 6: the keys
        return _read_table_images(records, pdf_file, memo_hooks, language, context["ocr"]["language_codes"], image_settings)

    if found is not None:
        # Pictures the vision model found after the search (plan 45): the same rules decide whether each is a figure or a
        # table drawn as an image, and the title kind is decided the same way, with no new search.
        figures_dir = report_dir / settings["reports.figures_folder"]
        elements = settle(classify(found, figures_dir))
        for record in elements:  # an element with no title keeps its file in the untitled folder, as after a search
            if record.get("title") is None and record.get("file") and not str(record["file"]).startswith(UNTITLED_FOLDER + "/"):
                source = figures_dir / record["file"]
                if source.exists():
                    (figures_dir / UNTITLED_FOLDER).mkdir(parents=True, exist_ok=True)
                    shutil.move(str(source), str(figures_dir / UNTITLED_FOLDER / source.name))
                record["file"] = f"{UNTITLED_FOLDER}/{source.name}"
        return elements, []
    elements, figure_attempts = _extract_elements_with_loop(pdf_file, report_dir, settings["reports.figures_folder"],
                                                            skip_pages, memo_hooks, declared["declared_figures"],
                                                            classify=classify, declared=declared)
    return settle(elements), figure_attempts


def _prepare_report(pdf_file: Path, report_id: str, work_dir: Path, settings: dict, context: dict,
                    hooks: PrepHooks) -> dict:
    """
    Purpose: Prepare one report: detect its language, repair its damaged pages, mark its excluded pages, extract its
        elements and write its page files, report_meta.json and elements.json.
    Details: The order is fixed: language from the text layer, OCR repair of the damaged and text-less pages, excluded
        pages from the repaired text, elements with the excluded pages skipped, then the table Markdown added to each
        page that is kept. The original text of an excluded page is kept in the excluded folder. When the text layer
        gives no language decision, the report is refused before any file of it is written, and the result carries
        the reason under 'refused'; the other reports are still prepared.
    Inputs:
        pdf_file (Path): the PDF of the report.
        report_id (str): the id of the report.
        work_dir (Path): the work folder.
        settings (dict): the values of CONFIG_KEYS.
        context (dict): the hints, the OCR data and the page-role markers (see _load_context).
        hooks (PrepHooks): the OCR page call and the element finder.
    Outputs:
        dict: 'report_id', 'pages' (count), 'empty_pages' (1-based numbers of the pages with no text layer before
        repair), 'warnings' (the pages whose Markdown holds far more or far fewer characters than their PDF page,
        from page_check, also kept in report_meta.json under 'page_warnings') and, for a refused report only,
        'refused' (the reason, which names the id and never the file).
        Side effects: writes the page files, the excluded folder, elements.json and report_meta.json of the report
        (none for a refused report). report_meta.json lists the empty pages still unreadable after OCR under
        'unreadable_pages'.
    Raises:
        PrepareError: when the text, the repair or the elements cannot be produced.
    """
    report_dir = work_dir / report_id
    texts = _extract_page_text(pdf_file)
    empty_pages = [number for number, text in enumerate(texts, start=1) if not text.strip()]
    try:
        language = detect_language(texts, context["hints"])
    except LanguageUndecidable as error:
        return {"report_id": report_id, "pages": len(texts), "empty_pages": empty_pages,
                "refused": f"{report_id}: {error}"}
    # D4: the configured anchor length is read before any file of this report is written, so a missing key
    # refuses the preparation with nothing on disk for it, instead of failing midway through the pages.
    try:
        minimum_anchor = load_min_anchor_chars()
        overlap_settings = load_overlap_settings()
        table_texts = load_table_text(language)
    except TablesError as error:
        raise PrepareError(str(error)) from None
    repair_settings = {"min_replacement_chars": settings["text.min_replacement_chars"],
                       "min_words_per_page": settings["text.min_words_per_page"],
                       "language_codes": context["ocr"]["language_codes"]}
    new_texts, quality = text_quality.repair_pages(pdf_file, texts, language, repair_settings, hooks.ocr_page)

    small_images = page_roles.small_image_counts(pdf_file, settings["pages.small_image_max_area_ratio"])
    excluded = page_roles.excluded_pages(new_texts, small_images, context["markers"])
    try:
        front_roles = front_pages.find_front_roles(new_texts, language, context["front_matter"], small_images)
    except front_pages.FrontMatterConfigError as error:
        raise PrepareError(str(error)) from None
    # Owner, 2026-12-18: no threshold decides where the content begins. The script's roles are a first reading; the vision model
    # looks at the pages from page 1 and names each one, and its answer replaces the script's before anything uses them.
    script_roles, script_excluded = front_roles, excluded
    page_check_doc, changed = None, []
    if hooks.page_roles is not None:
        page_check_doc = hooks.page_roles(pdf_file, new_texts, report_dir / "model_images")
        front_roles, excluded, changed = page_roles_check.settle(page_check_doc, front_roles, excluded, len(new_texts))
        _write_atomic(report_dir / page_roles_check.STATE_FILE, json.dumps(
            {**page_check_doc, "script_front_roles": script_roles, "script_excluded": script_excluded, "changed": changed},
            indent=2, ensure_ascii=False))
    reasons = {entry["page"]: entry["reason"] for entry in excluded}
    try:
        declared = front_matter.declared_counts(new_texts, front_roles, language, context["front_matter"])
    except front_pages.FrontMatterConfigError as error:
        raise PrepareError(str(error)) from None

    excluded_dir = report_dir / settings["text.excluded_folder"]
    if excluded_dir.exists():
        shutil.rmtree(excluded_dir)
    # N3 (plan 16): a front page (cover, version, contents, lists) is never sent to the element finder as content.
    front_skip = [page for page, mode in front_pages.page_modes(front_roles, context["front_matter"]).items()
                  if mode != front_pages.FULL_MODE]
    skip_pages = sorted(set(reasons) | set(front_skip))
    elements, figure_attempts = _find_report_elements(pdf_file, report_dir, settings, context, hooks, language,
                                                      skip_pages, declared)
    _write_atomic(report_dir / settings["reports.elements_file_name"],
                  json.dumps(elements, indent=2, ensure_ascii=False))

    final_texts: List[str] = []
    for number, text in enumerate(new_texts, start=1):
        page_path = report_dir / PAGES_FOLDER / f"{PAGE_FILE_PREFIX}{number:0{settings['reports.page_digits']}d}.md"
        if number in reasons:
            marker = settings["text.excluded_marker"].format(reason=reasons[number])
            _write_atomic(page_path, marker)
            _write_atomic(excluded_dir / page_path.name, texts[number - 1])
            final_texts.append(marker)
        else:
            final = enrich_page_text(text, tables_on_page(elements, number), language, minimum_anchor, table_texts,
                                       overlap_settings)
            _write_atomic(page_path, final)
            final_texts.append(final)
    # Owner, 2026-12-06: each converted page is compared with the characters of its PDF page, before anything is
    # graded; a page far outside the usual ratio is a warning (recorded here, printed by the driver).
    # A page whose table was read from an image by OCR holds far more text than its text layer: it is not compared.
    image_table_pages = {element["page"] for element in elements
                         if element.get("element_type") == TABLE_IMAGE_TYPE and element.get("markdown")}
    page_warnings = page_check.check_pages(
        page_check.pdf_page_chars(pdf_file), final_texts, set(reasons) | image_table_pages,
        settings["pages.char_ratio_min"],
        settings["pages.char_ratio_max"], settings["pages.char_check_min_pdf_chars"])

    unreadable_pages = [entry["page"] for entry in quality if entry["empty"]]
    meta = {"language": language, "excluded_pages": excluded, "text_quality": quality,
            "page_warnings": page_warnings,
            "tables_dropped": _tables_dropped(report_dir),
            "unreadable_pages": unreadable_pages, "front_roles": front_roles,
            "page_roles_check": page_roles_check.summary_row(page_check_doc, changed), **declared,
            "figure_attempts": figure_attempts, **count_check.compare_counts(declared, elements)}
    _write_atomic(report_dir / settings["reports.meta_file_name"], json.dumps(meta, indent=2, ensure_ascii=False))
    return {"report_id": report_id, "pages": len(texts), "empty_pages": empty_pages, "warnings": page_warnings,
            "page_roles": meta["page_roles_check"]}


def prepare(reports_dir: Path, work_dir: Path, hooks: Optional[PrepHooks] = None,
            page_roles_call: Optional[Callable[[Path, List[str], Path], Dict[str, Any]]] = None,
            only: Optional[Iterable[str]] = None) -> list[dict]:
    """
    Purpose: Give every PDF of the reports folder a stable id and prepare its pages, metadata and elements.
    Details: Ids follow the sorted file names. A rerun keeps the ids already given, and a report added later takes
        the next number. The OCR preflight runs once, before any file is written, for every Tesseract code of the
        language map; a failure stops the run with nothing written.
    Inputs:
        reports_dir (Path): the folder holding the PDF reports.
        work_dir (Path): the work folder, directly inside the reports folder.
        hooks (PrepHooks | None): the injected effects; None means the real OCR and element extraction.
        page_roles_call (Callable | None): the vision check of the first pages, call(pdf, texts, image_dir) -> the document of
            page_roles_check.check_report; None keeps the roles of the script and says so in report_meta.json.
        only (Iterable[str] | None): report ids to prepare again (2026-12-18, after the element finder was corrected);
            every other report is left as it is. None prepares every PDF.
    Outputs:
        list[dict]: one dict per PDF (per report of `only` when it is given) with 'report_id', 'pages' (count), 'empty_pages' (1-based numbers) and, for a
        refused report, 'refused' (see _prepare_report).
        Side effects: writes ids.json and, per report, its page files, excluded folder, elements.json and
        report_meta.json in work_dir.
    Raises:
        PrepareError: when the work folder is not directly inside the reports folder, the id map is unreadable, the
            configuration or a data file is incomplete, a PDF cannot be read, or `only` names an id with no report.
        OcrPreflightError: when OCR cannot run for a language of the map (the message names the tool or the data).
    """
    _check_work_dir(reports_dir, work_dir)
    _route_library_messages()
    settings = _load_settings()
    context = _load_context()
    prefix = settings["reports.id_prefix"]
    id_digits = settings["reports.id_digits"]
    if hooks is None:
        hooks = _default_hooks(settings["text.ocr_dpi"])
    if page_roles_call is not None:
        hooks = dataclasses.replace(hooks, page_roles=page_roles_call)

    ids_file = work_dir / IDS_FILE_NAME
    ids = _load_ids(ids_file)
    id_of_name = {name: report_id for report_id, name in ids.items()}
    taken = [int(report_id[len(prefix):]) for report_id in ids if report_id[len(prefix):].isdigit()]
    next_number = max(taken, default=0) + 1

    assignments = []
    for pdf_file in sorted(path for path in reports_dir.iterdir() if path.is_file() and _is_pdf(path)):
        report_id = id_of_name.get(pdf_file.name)
        if report_id is None:
            report_id = f"{prefix}{next_number:0{id_digits}d}"
            ids[report_id] = pdf_file.name
            id_of_name[pdf_file.name] = report_id
            next_number += 1
        assignments.append((pdf_file, report_id))
    if only is not None:
        wanted = set(only)
        unknown = sorted(wanted - {report_id for _pdf, report_id in assignments})
        if unknown:
            raise PrepareError("unknown report id " + ", ".join(unknown))
        assignments = [(pdf_file, report_id) for pdf_file, report_id in assignments if report_id in wanted]

    try:
        hooks.preflight(_ocr_languages(context["ocr"]["language_codes"]))
    except OcrUnavailable as error:
        raise OcrPreflightError(str(error)) from error

    results = [_prepare_report(pdf_file, report_id, work_dir, settings, context, hooks)
               for pdf_file, report_id in assignments]
    work_dir.mkdir(parents=True, exist_ok=True)
    _write_atomic(ids_file, json.dumps(ids, indent=2, ensure_ascii=False))
    return results


def _counts_by_type(elements: List[Dict[str, Any]]) -> Dict[str, int]:
    """Count the element records by type, for the one-line report of a refresh (numbers only)."""
    counts: Dict[str, int] = {}
    for element in elements:
        counts[element.get("element_type")] = counts.get(element.get("element_type"), 0) + 1
    return counts


def _table_signature(elements: List[Dict[str, Any]]) -> list:
    """The tables of a record list as (type, page, Markdown), sorted: what the page texts were written from."""
    return sorted((element["element_type"], element.get("page"), element.get("markdown") or "")
                  for element in elements if element.get("element_type") in ("table", TABLE_IMAGE_TYPE))


def refresh_elements(reports_dir: Path, work_dir: Path, report_id: str, hooks: Optional[PrepHooks] = None,
                     dry_run: bool = False) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find again the elements of one prepared report with the rules of the first search, after the element
        finder was corrected, without touching its page files.

    Details:
        The search runs in a temporary report folder. The result replaces elements.json, the figures folder and the
        element fields of report_meta.json only when the tables are exactly those of the first search, because the
        page files hold their Markdown. A different table list is a refusal that names the report: that report is
        prepared again instead. Nothing is written on a refusal, a failure or a dry run.

    Inputs:
        reports_dir (Path): the folder holding the PDF reports.
        work_dir (Path): the work folder, directly inside the reports folder.
        report_id (str): the id of the prepared report, for example R02.
        hooks (PrepHooks | None): the injected effects; None means the real OCR and element finder.
        dry_run (bool): True computes and reports the counts and writes nothing.

    Outputs:
        dict: report_id, old and new (the element count by type) and written (False on a dry run).

    Raises:
        PrepareError: the report is not prepared or its PDF is missing, the tables would change, or the search fails.
    --------------------------------------------------------------------------
    """
    _check_work_dir(reports_dir, work_dir)
    _route_library_messages()
    settings = _load_settings()
    context = _load_context()
    if hooks is None:
        hooks = _default_hooks(settings["text.ocr_dpi"])
    ids = _load_ids(work_dir / IDS_FILE_NAME)
    if report_id not in ids:
        raise PrepareError(f"{report_id} is not a prepared report of this work folder")
    pdf_file = reports_dir / ids[report_id]
    if not pdf_file.is_file():
        raise PrepareError(f"the PDF of {report_id} is missing from the reports folder")
    report_dir = work_dir / report_id
    meta_path = report_dir / settings["reports.meta_file_name"]
    elements_path = report_dir / settings["reports.elements_file_name"]
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        old = json.loads(elements_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PrepareError(f"{report_id} was not prepared: its meta or elements file is unreadable") from error
    declared = {key: value for key, value in meta.items() if key.startswith("declared_")}
    front_skip = [page for page, mode in front_pages.page_modes(meta["front_roles"], context["front_matter"]).items()
                  if mode != front_pages.FULL_MODE]
    skip_pages = sorted({entry["page"] for entry in meta["excluded_pages"]} | set(front_skip))

    with tempfile.TemporaryDirectory(dir=work_dir, prefix=".refresh-") as scratch_name:
        scratch = Path(scratch_name)
        new, attempts = _find_report_elements(pdf_file, scratch, settings, context, hooks, meta["language"],
                                              skip_pages, declared)
        # The pictures the vision model added (found_by vision, plan 45) are not the script's: they are kept with their
        # files, and a table image among them is not part of the table comparison.
        by_vision = [element for element in old if element.get("found_by") == "vision"]
        old = [element for element in old if element.get("found_by") != "vision"]
        if _table_signature(new) != _table_signature(old):
            raise PrepareError(f"{report_id}: the tables would change, so its pages would no longer match: "
                               "prepare this report again instead")
        new = new + by_vision
        old = old + by_vision
        result = {"report_id": report_id, "old": _counts_by_type(old), "new": _counts_by_type(new),
                  "written": not dry_run}
        if dry_run:
            return result
        figures_dir = report_dir / settings["reports.figures_folder"]
        saved = scratch / "vision_files"
        for element in by_vision:  # their crops go aside first, then back into the new figures folder
            source = figures_dir / str(element.get("file") or "")
            if element.get("file") and source.is_file():
                (saved / element["file"]).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, saved / element["file"])
        if figures_dir.exists():
            shutil.rmtree(figures_dir)
        kept = scratch / settings["reports.figures_folder"]
        if kept.exists():
            shutil.move(str(kept), str(figures_dir))
        else:
            figures_dir.mkdir(parents=True, exist_ok=True)
        if saved.exists():
            for source in saved.rglob("*"):
                if source.is_file():
                    target = figures_dir / source.relative_to(saved)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
        _write_atomic(elements_path, json.dumps(new, indent=2, ensure_ascii=False))
        meta.update({"figure_attempts": attempts, "tables_dropped": _tables_dropped(scratch),
                     **count_check.compare_counts(declared, new)})
        _write_atomic(meta_path, json.dumps(meta, indent=2, ensure_ascii=False))
    return result


def classify_added_elements(reports_dir: Path, work_dir: Path, report_id: str, records: List[Dict[str, Any]],
                            hooks: Optional[PrepHooks] = None) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Apply the rules of the preparation to pictures the vision model found after the search (plan 45): an untitled
        picture whose OCR rebuilds a grid becomes a table drawn as an image, and the title kind is decided as for any other
        element, so a picture the script missed is not treated differently from one it found.

    Details:
        The files of the records are in the figures folder of the report (untitled/F-uvNN.png). A table image takes the id
        T-ivNN and its file is moved beside the other untitled ones; a target file that exists is never overwritten, the
        record stays a figure with a fixed status. The page files are not rewritten, so the text of a table read this way
        reaches the element and the review but not the pages that were already graded.

    Inputs:
        reports_dir (Path): the folder holding the PDF reports.
        work_dir (Path): the work folder, directly inside the reports folder.
        report_id (str): the id of the prepared report.
        records (List[dict]): the records of the pictures found by the model (found_by vision).
        hooks (PrepHooks | None): the injected effects; None means the real OCR.

    Outputs:
        List[dict]: the records after the rules, in the same order.

    Raises:
        PrepareError: the report is not prepared or its PDF is missing, or an OCR setting is unknown.
    --------------------------------------------------------------------------
    """
    _check_work_dir(reports_dir, work_dir)
    _route_library_messages()
    settings = _load_settings()
    context = _load_context()
    if hooks is None:
        hooks = _default_hooks(settings["text.ocr_dpi"])
    ids = _load_ids(work_dir / IDS_FILE_NAME)
    if report_id not in ids:
        raise PrepareError(f"{report_id} is not a prepared report of this work folder")
    pdf_file = reports_dir / ids[report_id]
    if not pdf_file.is_file():
        raise PrepareError(f"the PDF of {report_id} is missing from the reports folder")
    try:
        language = json.loads((work_dir / report_id / settings["reports.meta_file_name"]).read_text(encoding="utf-8"))["language"]
    except (OSError, ValueError, KeyError) as error:
        raise PrepareError(f"{report_id} was not prepared: its meta file is unreadable") from error
    # The rules work on a copy of the crops in a temporary folder, and the results are copied back: the raw crops stay where
    # they are until the caller has written elements.json, so an interruption leaves a state the same call repeats exactly
    # (code review round 2, 2026-12-17).
    real_figures = work_dir / report_id / settings["reports.figures_folder"]
    with tempfile.TemporaryDirectory(dir=work_dir, prefix=".classify-") as scratch_name:
        scratch_report = Path(scratch_name) / report_id
        scratch_figures = scratch_report / settings["reports.figures_folder"]
        scratch_figures.mkdir(parents=True)
        if real_figures.is_dir():  # an empty placeholder per file already there, so a target name that is taken stays taken
            for existing in real_figures.rglob("*"):
                if existing.is_file():
                    (scratch_figures / existing.relative_to(real_figures)).parent.mkdir(parents=True, exist_ok=True)
                    (scratch_figures / existing.relative_to(real_figures)).touch()
        for record in records:
            source = real_figures / str(record.get("file") or "")
            if record.get("file") and source.is_file():
                shutil.copy2(source, scratch_figures / record["file"])
        elements, _attempts = _find_report_elements(pdf_file, scratch_report, settings, context, hooks, language, [], {},
                                                    found=records)
        for record in elements:
            made = scratch_figures / str(record.get("file") or "")
            if record.get("file") and made.is_file() and made.stat().st_size > 0:
                target = real_figures / record["file"]
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(made, target)
    return elements


def skipped_count(reports_dir: Path) -> int:
    """
    Purpose: Count the files of the reports folder that are not PDFs.
    Inputs:
        reports_dir (Path): the reports folder.
    Outputs:
        int: the number of non-PDF files (folders are not counted).
    Raises:
        None.
    """
    return sum(1 for path in reports_dir.iterdir() if path.is_file() and not _is_pdf(path))


def main(argv: Optional[list[str]] = None) -> int:
    """
    Purpose: Command-line entry point. Prints one JSON line made of ids and counts only, never a file name. A refused
        OCR preflight also prints its reason, which names the missing tool or language data and no report.
    Inputs:
        argv (list[str] | None): --reports DIR --work DIR [--dry-run] [--json].
    Outputs:
        int: 0 done, 2 refusal, 1 unexpected failure. With --dry-run nothing is written.
    Raises:
        None. Every error is turned into a printed JSON line and an exit code.
    """
    parser = argparse.ArgumentParser(description="Give the PDF reports of a folder an id and a Markdown file per page.")
    parser.add_argument("--reports", required=True, help="Folder of the reports.")
    parser.add_argument("--work", required=True, help="Work folder, directly inside the reports folder.")
    parser.add_argument("--dry-run", action="store_true", help="Count the reports and write nothing.")
    parser.add_argument("--json", action="store_true", help="JSON output (the only output).")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    reports_dir = Path(args.reports)
    work_dir = Path(args.work)
    if not reports_dir.is_dir():
        print(json.dumps({"error": "reports folder not found", "status": "refused"}))
        return EXIT_REFUSAL
    try:
        if args.dry_run:
            _check_work_dir(reports_dir, work_dir)
            pdf_count = sum(1 for path in reports_dir.iterdir() if path.is_file() and _is_pdf(path))
            print(json.dumps({"reports": pdf_count, "skipped": skipped_count(reports_dir)}))
            return EXIT_OK
        results = prepare(reports_dir, work_dir)
        refused = [{"report_id": result["report_id"], "reason": result["refused"]}
                   for result in results if "refused" in result]
        print(json.dumps({"reports": len(results), "skipped": skipped_count(reports_dir),
                          "ids": [result["report_id"] for result in results], "refused": refused}))
        return EXIT_OK
    except OcrPreflightError as error:
        print(json.dumps({"error": "OCR preflight refused", "reason": str(error), "status": "refused"}))
        return EXIT_REFUSAL
    except PrepareError:
        print(json.dumps({"error": "preparation refused", "status": "refused"}))
        return EXIT_REFUSAL
    except Exception as error:
        print(json.dumps({"error": "unexpected error during preparation", "error_type": type(error).__name__,
                          "status": "failure"}))
        return EXIT_FAILURE


if __name__ == "__main__":
    sys.exit(main())
