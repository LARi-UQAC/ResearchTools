# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-13

import sys
import argparse
import io
import json
import math
import re
import html
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP
from pathlib import Path
from typing import Optional, List, Dict

import fitz

# The validation codes are owned by ugs_grade (R2): the annex only labels them.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ugs_grade import GRADE_CODES, element_losses, load_grade_scale
from page_coverage import PAGE_COVERAGE_CHECK_ID
from crossref_checks import (CHECK_IDS, CITATION_CHECK_ID, COUNT_CHECK_IDS, APPENDIX_CHECK_ID, UNTITLED_CHECK_ID, TITLE_KIND_CHECK_ID,
                         STATUS_OK, STATUS_NOT_OK, STATUS_NOT_APPLICABLE)

DEFAULT_TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "annex.template.html"
DEFAULT_LABELS = Path(__file__).resolve().parent.parent / "assets" / "annex_labels.json"

LABEL_LANGUAGES = ("fr", "en")
LANGUAGE_CLASS_KEYS = ("language_class_comment", "language_class_label_only")
LANGUAGE_COUNT_KEYS = ("language_counts_title", "language_counts_class_column", "language_counts_errors_column",
                       "language_counts_total", "language_counts_pages", "language_counts_average",
                       "language_counts_penalty", "language_counts_penalty_value", "language_counts_after",
                       "language_counts_incomplete")
REVIEW_KEYS = ("review_comment", "review_comment_fault", "review_fault_variable", "review_fault_unit", "review_fault_notation",
               "review_fault_sign", "review_fault_term", "review_fault_definition", "review_fault_transcription", "review_fault_other",
               "review_title", "review_general_title", "review_deductions_title", "review_item_column",
               "review_element_column", "review_problems_column", "review_points_column", "review_none", "review_report_only",
               "review_applied", "review_total", "review_uncharged", "review_disagreed", "review_incomplete", "review_skipped", "review_unreadable")
LABEL_TEXT_KEYS = ("title", "loop", "item", "score", "status", "comment", "total", "excluded",
                   "corrector", "auditor", "revision", "max_points")
# The two notes of an item in each loop, in column order: the corrector's, then the auditor's (plan 36).
SCORE_ROLES = ("corrector", "auditor")
NO_NOTE_TEXT = "-"
REVISION_NUMBER_TOKEN = "{n}"
ELEMENT_VERDICT_KEYS = ("present", "partial", "absent")
STATUS_KEYS = ("rated", "not_applicable", "not_run")
COLUMN_KEYS = ("item", "score", "status")
PERCENT_TOTAL = 100
# The detail keys crossref_checks writes (missing, out_of_order, repeated, skipped); the annex labels each one.
CHECK_DETAIL_KEYS = ("missing", "out_of_order", "repeated", "skipped", "count", "declared", "extracted", "extra", "ids",
                     "content_pages", "evaluated_pages", "not_evaluated", "language_missing", "pages_checked", "visuals_added",
                     "unconfirmed", "pages_not_run")
# N7 (plan 20): the two wrong-title codes, each with its comment in annex_labels.json (title_kind_comments).
TITLE_KIND_CODES = ("table_titled_figure", "figure_titled_table")
# Plan 24 Task 3: the title placement check id and its three codes (title_placement_comments in annex_labels.json).
TITLE_PLACEMENT_CHECK_ID = "title_placement"
TITLE_PLACEMENT_CODES = ("figure_misplaced", "table_misplaced", "in_image")
# N5: the count of a check is one whole number, not a list; it is printed as "<label> : <n>".
COUNT_DETAIL_KEY = "count"
# Plan 6 E2: the declared and extracted counts of a figure or table row are whole numbers too.
WHOLE_COUNT_DETAIL_KEYS = (COUNT_DETAIL_KEY, "declared", "extracted", "content_pages", "evaluated_pages", "pages_checked",
                           "visuals_added", "unconfirmed")
FIGURE_CHECK_ID = "figure_check"  # the row of the vision validation of the pictures (plan 45)
CHECK_STATUS_KEYS = (STATUS_OK, STATUS_NOT_OK, STATUS_NOT_APPLICABLE)

# One placeholder: an upper-case name between double braces. Filled in a single pass (see build_html).
PLACEHOLDER_RE = re.compile(r"\{\{([A-Z_]+)\}\}")


class AnnexError(ValueError):
    code = "annex_error"  # the ledger note of a run blocked by it (review round 2, finding 9)
    """
    Purpose: Error raised when annex generation fails.
    """
    pass


def _read_json_file(path: Path) -> dict:
    """
    Purpose: Read a JSON object from a file of the skill, with a named error for each failure.
    Inputs:
        path: Path - The JSON file.
    Outputs:
        dict - The parsed object.
    Raises:
        AnnexError: If the file cannot be read, is not JSON, or is not a JSON object.
    """
    try:
        text = Path(path).read_text(encoding="utf-8-sig")  # a byte-order mark is accepted (the shipped file carries one)
    except OSError as e:
        raise AnnexError(f"annex data file cannot be read: {path}") from e
    try:
        data = json.loads(text)
    except ValueError as e:
        raise AnnexError(f"annex data file is not valid JSON: {path}") from e
    if not isinstance(data, dict):
        raise AnnexError(f"annex data file must hold a JSON object: {path}")
    return data


def _require(mapping: dict, key: str, path: Path, where: str):
    """
    Purpose: Return one required value of a data file, or raise a named error for a missing one (R3).
    Inputs:
        mapping: dict - The object holding the key.
        key: str - The key required.
        path: Path - The data file, named in the message.
        where: str - The dotted place of the object, named in the message.
    Outputs:
        The value stored under the key.
    Raises:
        AnnexError: If the key is absent or null.
    """
    if mapping.get(key) is None:
        raise AnnexError(f"key {where}.{key} is missing in {path}")
    return mapping[key]


def _require_text(mapping: dict, key: str, path: Path, where: str) -> str:
    """
    Purpose: Return one required non-empty text of a data file.
    Inputs:
        mapping: dict - The object holding the key.
        key: str - The key required.
        path: Path - The data file, named in the message.
        where: str - The dotted place of the object, named in the message.
    Outputs:
        str - The text.
    Raises:
        AnnexError: If the key is absent or the value is not a non-empty string.
    """
    value = _require(mapping, key, path, where)
    if not isinstance(value, str) or not value.strip():
        raise AnnexError(f"key {where}.{key} must be a non-empty text in {path}")
    return value


def _is_number(value: object) -> bool:
    """
    Purpose: Tell a number from anything else, a boolean included.
    Inputs:
        value: object - The value to test.
    Outputs:
        bool - True for an int or a float that is not a boolean.
    """
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def load_layout(path: Path = DEFAULT_LABELS) -> dict:
    """
    Purpose: Return the layout block of the labels file, validated.
    Inputs:
        path: Path - The labels file.
    Outputs:
        dict - The keys page_margin (points, every side), text_top_inset (points, added at the top of the text
            area), max_unbroken_run (characters a run without a space may reach before a space is inserted) and
            column_widths_percent (the three fixed column widths; the comment takes the rest).
    Raises:
        AnnexError: If a layout key is missing or not a usable number, or the fixed columns leave no width.
    """
    data = _read_json_file(path)
    layout = _require(data, "layout", path, "root")
    if not isinstance(layout, dict):
        raise AnnexError(f"key layout must be an object in {path}")
    margin = _require(layout, "page_margin", path, "layout")
    if not _is_number(margin) or margin <= 0:
        raise AnnexError(f"key layout.page_margin must be a positive number in {path}")
    inset = _require(layout, "text_top_inset", path, "layout")
    if not _is_number(inset) or inset < 0:
        raise AnnexError(f"key layout.text_top_inset must be a number of zero or more in {path}")
    run = _require(layout, "max_unbroken_run", path, "layout")
    if isinstance(run, bool) or not isinstance(run, int) or run <= 0:
        raise AnnexError(f"key layout.max_unbroken_run must be a positive whole number in {path}")
    widths = _require(layout, "column_widths_percent", path, "layout")
    if not isinstance(widths, dict):
        raise AnnexError(f"key layout.column_widths_percent must be an object in {path}")
    for key in COLUMN_KEYS:
        value = _require(widths, key, path, "layout.column_widths_percent")
        if not _is_number(value) or value <= 0:
            raise AnnexError(f"key layout.column_widths_percent.{key} must be a positive number in {path}")
    if sum(widths[key] for key in COLUMN_KEYS) >= PERCENT_TOTAL:
        raise AnnexError(f"the fixed columns of layout.column_widths_percent leave no width for the comment in {path}")
    header_font = _require(layout, "note_header_font_pt", path, "layout")
    if not _is_number(header_font) or header_font <= 0:
        raise AnnexError(f"key layout.note_header_font_pt must be a positive number in {path}")
    comment_min = _require(layout, "comment_min_percent", path, "layout")
    if not _is_number(comment_min) or comment_min <= 0:
        raise AnnexError(f"key layout.comment_min_percent must be a positive number in {path}")
    if widths["item"] + widths["status"] + comment_min >= PERCENT_TOTAL:
        raise AnnexError(f"the item, status and comment minimum of the layout leave no width for a note column in {path}")
    return {
        "page_margin": margin,
        "text_top_inset": inset,
        "max_unbroken_run": run,
        "column_widths_percent": {key: widths[key] for key in COLUMN_KEYS},
        "comment_min_percent": comment_min,
        "note_header_font_pt": header_font,
    }


def load_default_language(path: Path = DEFAULT_LABELS) -> str:
    """
    Purpose: Give the language the annex uses when the caller names none, read from the labels file.
    Inputs:
        path: Path - The labels file.
    Outputs:
        str - The language code, "fr" or "en".
    Raises:
        AnnexError: If the key is missing or the language is not a known one.
    """
    data = _read_json_file(path)
    language = _require_text(data, "default_language", path, "root")
    if language not in LABEL_LANGUAGES:
        raise AnnexError(f"key default_language must be one of {LABEL_LANGUAGES} in {path}")
    return language


def _text_map(block: dict, key: str, path: Path, where: str, allowed: Optional[tuple]) -> Dict[str, str]:
    """
    Purpose: Return one required map of non-empty texts of a language block, optionally with fixed keys.
    Inputs:
        block: dict - The language block holding the key.
        key: str - The key of the map.
        path: Path - The labels file, named in the message.
        where: str - The dotted place of the block, named in the message.
        allowed: Optional[tuple] - The exact keys required, or None when any non-empty set of keys is accepted.
    Outputs:
        Dict[str, str] - The map, every value a non-empty text.
    Raises:
        AnnexError: If the map is absent, not an object, lacks an allowed key, holds an unexpected key, or holds
            an empty text.
    """
    values = _require(block, key, path, where)
    if not isinstance(values, dict) or not values:
        raise AnnexError(f"key {where}.{key} must be a non-empty object in {path}")
    if allowed is not None:
        missing = [name for name in allowed if name not in values]
        if missing:
            raise AnnexError(f"key {where}.{key} is missing {missing} in {path}")
        extra = sorted(set(values) - set(allowed))
        if extra:
            raise AnnexError(f"key {where}.{key} has keys with no meaning in {path}: {extra}")
    return {name: _require_text(values, name, path, f"{where}.{key}") for name in values}


# The texts of the citation validation tables (annex_labels.json); the kinds are those of citation_table.
CITATION_KINDS = ("reference", "figure", "table")
CITATION_TEXT_KEYS = ("citations_title", "citations_number_column", "citations_count_column",
                      "citations_adequate_column", "citations_yes", "citations_unclear", "citations_no", "citations_all_adequate",
                      "citations_unlisted", "citations_none")


# The texts of the equation validation table (plan 44 Task 8b); the values yes, no and - are those of the citation tables.
EQUATION_TEXT_KEYS = ("equations_title", "equations_equation_column", "equations_page_column", "equations_numbered_column",
                      "equations_explained_column", "equations_coherent_column")
EQUATION_VALUES = ("yes", "no", "unclear")


def _load_check_labels(block: dict, path: Path, where: str) -> dict:
    """
    Purpose: Read the labels of the cross-reference checks and of the excluded pages from one language block (R3).
    Inputs:
        block: dict - The language block of the labels file.
        path: Path - The labels file, named in the message.
        where: str - The language, named in the message.
    Outputs:
        dict - The keys checks_title, check_column, numbers_column, check_values (one label per check id),
            check_status_values (ok, not_ok, not_applicable), check_detail_values (one label per detail key),
            excluded_reason_values, excluded_item (text with {page} and {reason}) and excluded_separator.
    Raises:
        AnnexError: If a label is missing, empty, or a map holds a key the checks do not produce.
    """
    labels = {
        "checks_title": _require_text(block, "checks_title", path, where),
        "check_column": _require_text(block, "check_column", path, where),
        "numbers_column": _require_text(block, "numbers_column", path, where),
        "check_values": _text_map(block, "check_values", path, where, tuple(CHECK_IDS) + (CITATION_CHECK_ID,) + tuple(COUNT_CHECK_IDS) + (APPENDIX_CHECK_ID, UNTITLED_CHECK_ID, TITLE_KIND_CHECK_ID, TITLE_PLACEMENT_CHECK_ID, PAGE_COVERAGE_CHECK_ID, FIGURE_CHECK_ID)),
        "check_status_values": _text_map(block, "check_status_values", path, where, CHECK_STATUS_KEYS),
        "check_detail_values": _text_map(block, "check_detail_values", path, where, CHECK_DETAIL_KEYS),
        "excluded_reason_values": _text_map(block, "excluded_reason_values", path, where, None),
        "title_kind_comments": _text_map(block, "title_kind_comments", path, where, TITLE_KIND_CODES),
        "title_placement_comments": _text_map(block, "title_placement_comments", path, where, TITLE_PLACEMENT_CODES),
        "excluded_item": _require_text(block, "excluded_item", path, where),
    }
    separator = _require(block, "excluded_separator", path, where)
    if not isinstance(separator, str) or not separator:
        raise AnnexError(f"key {where}.excluded_separator must be a non-empty text in {path}")
    labels["excluded_separator"] = separator
    labels["citation_comment"] = _require_text(block, "citation_comment", path, where)  # N5 annotation comment
    # Plan 42: the comment of a language note states its class; both formats are data.
    for key in LANGUAGE_CLASS_KEYS + LANGUAGE_COUNT_KEYS + REVIEW_KEYS:
        labels[key] = _require_text(block, key, path, where)
    # 2026-12-08: the citation validation tables (reference, figure, table).
    for key in CITATION_TEXT_KEYS:
        labels[key] = _require_text(block, key, path, where)
    labels["citations_kind_values"] = _text_map(block, "citations_kind_values", path, where, CITATION_KINDS)
    for key in EQUATION_TEXT_KEYS:
        labels[key] = _require_text(block, key, path, where)
    return labels


def load_labels(path: Path, language: str) -> dict:
    """
    Purpose: Load the annex labels of one language, with the column widths of the layout block.
    Details: The labels are French and English data (R6). The validation labels must cover exactly the codes of
        ugs_grade.GRADE_CODES except ok, so a new code without a label is refused here, before any page is written.
    Inputs:
        path: Path - The labels file (annex_labels.json).
        language: str - "fr" or "en".
    Outputs:
        dict - The keys title, loop, item, score, status, comment, total, excluded (texts), status_values (a map
            of grade status to label), validation_values (a map of each refusal code to its label) and
            column_widths_percent (the three fixed column widths).
    Raises:
        AnnexError: If the language is not fr or en, or a label, a status or a code is missing or empty (R3).
    """
    if language not in LABEL_LANGUAGES:
        raise AnnexError(f"annex language must be one of {LABEL_LANGUAGES}, not {language!r}")
    data = _read_json_file(path)
    block = _require(data, language, path, "root")
    if not isinstance(block, dict):
        raise AnnexError(f"key {language} must be an object in {path}")
    where = language
    labels = {key: _require_text(block, key, path, where) for key in LABEL_TEXT_KEYS}

    statuses = _require(block, "status_values", path, where)
    if not isinstance(statuses, dict):
        raise AnnexError(f"key {where}.status_values must be an object in {path}")
    labels["status_values"] = {
        key: _require_text(statuses, key, path, f"{where}.status_values") for key in STATUS_KEYS
    }

    codes = _require(block, "validation_values", path, where)
    if not isinstance(codes, dict):
        raise AnnexError(f"key {where}.validation_values must be an object in {path}")
    refusals = [code for code in GRADE_CODES if code != "ok"]
    for code in refusals:
        _require_text(codes, code, path, f"{where}.validation_values")
    extra = sorted(set(codes) - set(refusals))
    if extra:
        raise AnnexError(f"key {where}.validation_values has codes with no grade meaning in {path}: {extra}")
    labels["validation_values"] = {code: codes[code] for code in refusals}

    # The element texts of the item comment (owner, 2026-11-27): verdict labels and the sentences of the comment.
    verdicts = _require(block, "element_verdicts", path, where)
    if not isinstance(verdicts, dict):
        raise AnnexError(f"key {where}.element_verdicts must be an object in {path}")
    labels["element_verdicts"] = {key: _require_text(verdicts, key, path, f"{where}.element_verdicts")
                                  for key in ELEMENT_VERDICT_KEYS}
    for key in ("lost_points", "all_elements_present", "unverified_quote", "label_colon", "loss_separator",
                "quote_open", "quote_close"):
        labels[key] = _require_text(block, key, path, where)

    labels.update(_load_check_labels(block, path, where))

    layout = load_layout(path)
    labels["column_widths_percent"] = layout["column_widths_percent"]
    labels["comment_min_percent"] = layout["comment_min_percent"]
    labels["note_header_font_pt"] = layout["note_header_font_pt"]
    labels["max_unbroken_run"] = layout["max_unbroken_run"]
    if REVISION_NUMBER_TOKEN not in labels["revision"]:
        raise AnnexError(f"key {where}.revision must hold {REVISION_NUMBER_TOKEN} for the revision number in {path}")
    return labels


def _break_long_runs(text: str, run_chars: int) -> str:
    """
    Purpose: Insert a space into every run of non-space characters longer than run_chars, so the engine wraps it.
    Details: The story engine clips a word wider than its cell instead of breaking it, so a long address or an
        unbroken string would otherwise be lost or pushed past the margin. Only the display changes, never the text
        order; a run of run_chars or fewer is left as written.
    Inputs:
        text: str - The text of a cell.
        run_chars: int - The longest run kept whole, from the layout block.
    Outputs:
        str - The text with a space every run_chars characters inside each long run.
    """
    def split(match: "re.Match[str]") -> str:
        """
        Purpose: Cut one matched run into pieces of run_chars characters, joined by spaces.
        Inputs:
            match: re.Match[str] - The match of one run of non-space characters.
        Outputs:
            str - The run with a space every run_chars characters.
        """
        run = match.group(0)
        return " ".join(run[i:i + run_chars] for i in range(0, len(run), run_chars))

    return re.sub(rf"\S{{{run_chars + 1},}}", split, text)


def _status_text(status: str, labels: Optional[dict]) -> str:
    """
    Purpose: Give the text shown for a grade status, the raw status when no labels are given.
    Inputs:
        status: str - The grade status.
        labels: Optional[dict] - The labels of one language, or None.
    Outputs:
        str - The label of the status, or the status itself when labels is None.
    Raises:
        AnnexError: If labels are given and hold no label for the status.
    """
    if labels is None:
        return status
    if status not in labels["status_values"]:
        raise AnnexError(f"no label for the grade status {status!r}")
    return labels["status_values"][status]


def _validation_text(code: str, labels: dict) -> str:
    """
    Purpose: Give the label of a refusal code in the document language.
    Inputs:
        code: str - The validation code of the grade item, not "ok".
        labels: dict - The labels of one language.
    Outputs:
        str - The short label of the code.
    Raises:
        AnnexError: If the code has no label.
    """
    if code not in labels["validation_values"]:
        raise AnnexError(f"no label for the validation code {code!r}")
    return labels["validation_values"][code]


ELEMENT_LABEL_WORDS_KEY = "grade.element_label_words"


def _points_text(value, decimals: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Format a point figure for the student: three decimals, with the trailing zeros and a bare point dropped.
    Inputs:
        value: Any - a number (int, float or Decimal).
    Outputs:
        text (str): the figure, for example 0.875, 0.125 or 1.
    --------------------------------------------------------------------------
    """
    quantum = Decimal(1).scaleb(-decimals)
    text = format(Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _share_losses(losses: list, target: Decimal, decimals: int) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        Round the lost points of the elements to the displayed decimals so that they add up to the points lost in
        total (largest remainder), so the student can add them up (review round 1, finding 10).
    Inputs:
        losses (list[dict]): the losses, each with lost (points).
        target (Decimal): the points lost by the item, maximum minus score.
        decimals (int): the decimals shown.
    Outputs:
        shown (list[Decimal]): one value per loss, in the order of losses.
    --------------------------------------------------------------------------
    """
    quantum = Decimal(1).scaleb(-decimals)
    units = [Decimal(str(loss["lost"])) / quantum for loss in losses]
    floors = [unit.to_integral_value(rounding=ROUND_FLOOR) for unit in units]
    total = (target / quantum).to_integral_value(rounding=ROUND_HALF_UP)
    deficit = int(total - sum(floors))
    order = sorted(range(len(units)), key=lambda k: units[k] - floors[k], reverse=True)
    shown = list(floors)
    for step in range(abs(deficit)):
        if deficit > 0:
            shown[order[step % len(order)]] += 1
        else:
            shown[order[::-1][step % len(order)]] -= 1
    return [value * quantum for value in shown]


def read_score_decimals(path: Path = DEFAULT_LABELS.parent / "ugs_config.json") -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read how many decimals a point figure shows: the decimals of grade.score_step (review round 1, finding 10).
    Inputs:
        path (Path): the configuration JSON, normally ugs_config.default_path().
    Outputs:
        decimals (int): the number of decimals of the step, zero or more.
    Raises:
        AnnexError: if the file is unreadable or the key is absent or not a positive number (R3).
    --------------------------------------------------------------------------
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AnnexError(f"cannot read {path}: {exc}") from exc
    entry = raw.get("grade.score_step") if isinstance(raw, dict) else None
    if not isinstance(entry, dict) or "value" not in entry:
        raise AnnexError(f"missing key 'grade.score_step' in {path}")
    value = entry["value"]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise AnnexError(f"'grade.score_step' must be a positive number in {path}")
    return max(0, -Decimal(str(value)).as_tuple().exponent)


def _cut_words(text: str, max_words: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Shorten an element text to a number of words, on a word, with three dots when it is cut.
    Inputs:
        text (str): the element text of the rubric.
        max_words (int): the most words kept.
    Outputs:
        text (str): the text, cut when it had more words.
    --------------------------------------------------------------------------
    """
    words = text.split()
    if len(words) <= max_words:
        return " ".join(words)
    return " ".join(words[:max_words]) + "..."


def read_element_label_words(path: Path = DEFAULT_LABELS.parent / "ugs_config.json") -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the most words of an element text kept in a comment (grade.element_label_words).
    Inputs:
        path (Path): the configuration JSON, normally ugs_config.default_path().
    Outputs:
        words (int): a positive whole number.
    Raises:
        AnnexError: if the file is unreadable, the key is absent or the value is not a positive whole number (R3).
    --------------------------------------------------------------------------
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AnnexError(f"cannot read {path}: {exc}") from exc
    entry = raw.get(ELEMENT_LABEL_WORDS_KEY) if isinstance(raw, dict) else None
    if not isinstance(entry, dict) or "value" not in entry:
        raise AnnexError(f"missing key '{ELEMENT_LABEL_WORDS_KEY}' in {path}")
    value = entry["value"]
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise AnnexError(f"'{ELEMENT_LABEL_WORDS_KEY}' must be a positive whole number in {path}")
    return value


def item_comment(item: dict, max_points, labels: dict, max_words: Optional[int] = None,
                 decimals: Optional[int] = None) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The comment of one rated item, as the student reads it in the PDF note and in the annex (owner, 2026-11-27):
        the score, the model's sentence about this section, then every lost point named with its element, or the
        sentence that every element is present.
    Details:
        Each lost element reads « <element> » <verdict> -<points>, and an element marked present whose quote no tier
        verified says so. An element text longer than max_words is cut on a word with three dots.
    Inputs:
        item (dict): a grade record, with item_id, score, comment and losses (from ugs_grade.with_level_score).
        max_points (Any): the maximum of the rubric item.
        labels (dict): the annex labels of the report language, from load_labels.
        max_words (int | None): the most words of an element text; None reads grade.element_label_words.
    Outputs:
        text (str): the comment for the note and the annex.
    Raises:
        AnnexError: if a label is missing, or max_words is None and the configuration is unreadable (R3).
    --------------------------------------------------------------------------
    """
    if max_words is None:
        max_words = read_element_label_words()
    if decimals is None:
        decimals = read_score_decimals()
    comment = " ".join(str(item.get("comment") or "").split())
    score = item.get("score") or 0
    head = "%s %s / %s:" % (item["item_id"], _points_text(score, decimals), max_points)
    text = head + (" " + comment if comment else "")
    losses = item.get("losses")
    if losses is None:
        # Review round 1, finding 4: a record without the losses key derives them from its elements, else no sentence.
        if not item.get("elements"):
            return text
        losses = element_losses(item["elements"], max_points, load_grade_scale())
    if not losses:
        return text + " " + labels["all_elements_present"]
    target = Decimal(str(max_points)) - Decimal(str(score))
    shown = _share_losses(losses, target, decimals)
    parts = []
    for loss, value in zip(losses, shown):
        part = "%s%s%s %s -%s" % (labels["quote_open"], _cut_words(str(loss.get("text") or ""), max_words),
                                  labels["quote_close"], labels["element_verdicts"][loss["verdict"]],
                                  _points_text(value, decimals))
        if loss.get("unverified"):
            part += " (%s)" % labels["unverified_quote"]
        parts.append(part)
    return text + " " + labels["lost_points"] + labels["label_colon"] + labels["loss_separator"].join(parts)


def column_widths(labels: dict, score_columns: int) -> Dict[str, float]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The width in percent of every column of the rubric table for a number of note columns.

    Details:
        The item and status columns keep their fixed width. Each note column takes the width of layout.column_widths
        score, or less when many loops would leave the comment under layout.comment_min_percent (plan 36). The
        comment takes what is left, so the widths always add up to 100.

    Inputs:
        labels (dict): the labels of one language, from load_labels.
        score_columns (int): how many note columns the table has, one or more.

    Outputs:
        widths (dict): item, score (one note column), status and comment, in percent.

    Raises:
        AnnexError: when score_columns is not a positive whole number.
    --------------------------------------------------------------------------
    """
    if isinstance(score_columns, bool) or not isinstance(score_columns, int) or score_columns < 1:
        raise AnnexError("the number of note columns must be a positive whole number")
    fixed = labels["column_widths_percent"]
    room = PERCENT_TOTAL - fixed["item"] - fixed["status"] - labels["comment_min_percent"]
    each = min(fixed["score"], math.floor(room / score_columns * 100) / 100)
    comment = round(PERCENT_TOTAL - fixed["item"] - fixed["status"] - each * score_columns, 2)
    return {"item": fixed["item"], "score": each, "status": fixed["status"], "comment": comment}


def _score_headings(labels: dict, history: List[dict]) -> List[tuple]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The heading of every note column: the role, then who gave the note. A loop after the first is a revision.

    Inputs:
        labels (dict): the labels of one language, from load_labels.
        history (list[dict]): the loops from the first to the current, each with an optional models dict.

    Outputs:
        headings (list[tuple]): one (role text, model text) pair per note column, the corrector then the auditor of
        each loop. The model text is the model tag, else the role name of the loop's models file, else empty.
    --------------------------------------------------------------------------
    """
    headings = []
    for index, entry in enumerate(history):
        prefix = ""
        if index:
            prefix = labels["revision"].replace(REVISION_NUMBER_TOKEN, str(index)) + " - "
        models = entry.get("models") or {}
        for role in SCORE_ROLES:
            info = models.get(role) or {}
            headings.append((prefix + labels[role], str(info.get("model") or info.get("role") or "")))
    return headings


def render_header(labels: dict, history: Optional[List[dict]] = None) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The header cells of the rubric table: item, the note columns, status and comment.

    Details:
        Without a history the table has the single note column of before. With one, each loop adds the corrector's
        note and the auditor's note, each headed by its role and the model that gave it (owner, 2026-12-07).

    Inputs:
        labels (dict): the labels of one language, from load_labels.
        history (list[dict] | None): the loops from the first to the current, or None for one note column.

    Outputs:
        html (str): the `th` cells, without the enclosing row.
    --------------------------------------------------------------------------
    """
    headings = [(labels["score"], "")] if history is None else _score_headings(labels, history)
    widths = column_widths(labels, len(headings))

    def cell(text: str, width: float, who: str = "", small: bool = False) -> str:
        body = html.escape(text) + (f"<br>{html.escape(who)}" if who else "")
        size = f"font-size:{labels['note_header_font_pt']:g}pt;" if small else ""
        return f"<th style=\"{size}width:{width:g}%\">{body}</th>"

    cells = [cell(labels["item"], widths["item"])]
    # The narrow note columns carry a smaller header font so the role and the model tag fit their width.
    cells += [cell(text, widths["score"], who, small=history is not None) for text, who in headings]
    cells += [cell(labels["status"], widths["status"]), cell(labels["comment"], widths["comment"])]
    return "".join(cells)


def _corrector_cell(grade_item: dict, labels: dict, decimals: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The corrector's note of one item for the table: the number, the not-run label, or a dash.

    Inputs:
        grade_item (dict): the grade record of the item in one loop; empty when the loop has none for it.
        labels (dict): the labels of one language, from load_labels.
        decimals (int): the decimals of a point figure.

    Outputs:
        text (str): the cell text, not yet escaped.

    Raises:
        AnnexError: the not-run status has no label.
    --------------------------------------------------------------------------
    """
    status = grade_item.get("status", "not_run")
    if status == "rated" and _is_number(grade_item.get("score")):
        return _points_text(grade_item["score"], decimals)
    if status == "not_run":
        return _status_text("not_run", labels)
    return NO_NOTE_TEXT


def _auditor_cell(grade_item: dict, decimals: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The auditor's note of one item for the table: the number, or a dash when the auditor gave none.

    Inputs:
        grade_item (dict): the grade record of the item in one loop; empty when the loop has none for it.
        decimals (int): the decimals of a point figure.

    Outputs:
        text (str): the cell text, not yet escaped.
    --------------------------------------------------------------------------
    """
    if grade_item.get("status") == "rated" and _is_number(grade_item.get("audit_score")):
        return _points_text(grade_item["audit_score"], decimals)
    return NO_NOTE_TEXT


def _auditor_total(rubric: dict, grade: dict, decimals: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The total of the auditor's notes of one loop: shown only when every rated item has one, since a sum over a
        part of the items would read as a total.

    Inputs:
        rubric (dict): the rubric definition.
        grade (dict): the grade of the loop.
        decimals (int): the decimals of a point figure.

    Outputs:
        text (str): the total, or a dash.
    --------------------------------------------------------------------------
    """
    by_id = {item["item_id"]: item for item in grade.get("items", [])}
    total = Decimal(0)
    rated = 0
    for item in rubric.get("items", []):
        record = by_id.get(item["id"], {})
        if record.get("status") != "rated":
            continue
        if not _is_number(record.get("audit_score")):
            return NO_NOTE_TEXT
        total += Decimal(str(record["audit_score"]))
        rated += 1
    return _points_text(total, decimals) if rated else NO_NOTE_TEXT


def _history_cells(item_id: str, history: List[dict], labels: dict, decimals: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The note cells of one rubric item over the loops: the corrector's then the auditor's of each loop.

    Inputs:
        item_id (str): the rubric item id.
        history (list[dict]): the loops from the first to the current, each with a `grade` dict.
        labels (dict): the labels of one language, from load_labels.
        decimals (int): the decimals of a point figure.

    Outputs:
        html (str): the concatenated `td` cells, escaped, two per loop.
    --------------------------------------------------------------------------
    """
    cells = []
    for entry in history:
        record = {r["item_id"]: r for r in entry["grade"].get("items", [])}.get(item_id, {})
        cells.append(_corrector_cell(record, labels, decimals))
        cells.append(_auditor_cell(record, decimals))
    return "".join(f"<td>{html.escape(text)}</td>" for text in cells)


def _total_text(total: object, decimals: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The corrector's total of one loop as the totals file holds it, in the figure format of the item rows when
        that format loses nothing, so the annex never shows a total the totals file does not hold.

    Inputs:
        total (object): the `total` of a totals dict: a number, a numeric text or None.
        decimals (int): the decimals of a point figure.

    Outputs:
        text (str): a dash for None, the exact text when it has more places than `decimals` or is not a number,
        else the figure formatted like the item rows.
    --------------------------------------------------------------------------
    """
    if total is None:
        return NO_NOTE_TEXT
    try:
        exact = Decimal(str(total))
    except ArithmeticError:
        return str(total)
    if not exact.is_finite() or -exact.as_tuple().exponent > decimals:
        return str(total)
    return _points_text(exact, decimals)


def _total_row(rubric: dict, history: List[dict], labels: dict, decimals: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The last row of the table: a total under each note column, none under the status and the comment.

    Inputs:
        rubric (dict): the rubric definition.
        history (list[dict]): the loops from the first to the current, each with `grade` and `totals`.
        labels (dict): the labels of one language, from load_labels.
        decimals (int): the decimals of a point figure.

    Outputs:
        html (str): one `tr` row; a total the totals file does not hold is a dash.
    --------------------------------------------------------------------------
    """
    cells = []
    for entry in history:
        total = (entry.get("totals") or {}).get("total")
        cells.append(_total_text(total, decimals))
        cells.append(_auditor_total(rubric, entry["grade"], decimals))
    notes = "".join(f"<td>{html.escape(text)}</td>" for text in cells)
    return f"<tr><td><b>{html.escape(labels['total'])}</b></td>{notes}<td></td><td></td></tr>"


def render_rows(rubric: dict, grade: dict, totals: dict, labels: Optional[dict] = None,
                history: Optional[List[dict]] = None) -> str:
    """
    Purpose: Render HTML rows for the rubric table.
    Details: With labels, statuses and the not-run score use the document language, a refused proof
        (validation other than ok, absent counts as ok) shows its label under the comment, and a run of text
        longer than the layout's max_unbroken_run is split so the engine wraps it. Without labels the rows are
        rendered as before, with the raw status, no validation label and no split. With a history (plan 36) every
        item shows, for each loop, the corrector's note and the auditor's note, and a total row follows.
    Inputs:
        rubric: dict - The rubric definition.
        grade: dict - The grade data.
        totals: dict - The totals data.
        labels: Optional[dict] - The labels of one language, from load_labels, or None.
        history: Optional[List[dict]] - The loops from the first to the current, each with loop, grade, totals and
            models (a dict or None); None keeps the single note column.
    Outputs:
        str - HTML string of table rows.
    Raises:
        AnnexError: If labels are given and a status or a validation code has no label, or a history comes with
            no labels.
    """
    if history is not None and labels is None:
        raise AnnexError("an annex with the notes of several loops needs the labels of its language")
    decimals = read_score_decimals() if history is not None else 0
    grade_items = {item["item_id"]: item for item in grade.get("items", [])}
    rows = []

    for item in rubric.get("items", []):
        item_id = item["id"]
        max_points = item.get("max_points", 0)

        grade_item = grade_items.get(item_id, {})
        status = grade_item.get("status", "not_run")
        score = grade_item.get("score")
        raw_title = item.get("title", "")
        raw_comment = grade_item.get("comment", "")
        if labels is not None and grade_item.get("status") == "rated":
            # The comment the student reads: the score, the section sentence and every lost point (2026-11-27).
            raw_comment = item_comment(grade_item, max_points, labels)
        if labels is not None:
            raw_title = _break_long_runs(raw_title, labels["max_unbroken_run"])
            raw_comment = _break_long_runs(raw_comment, labels["max_unbroken_run"])
        title = html.escape(raw_title)
        comment = html.escape(raw_comment)

        if status == "not_run":
            score_str = _status_text("not_run", labels)
        else:
            score_str = f"{score} / {max_points}"
        status_str = html.escape(_status_text(status, labels))

        if labels is not None:
            code = grade_item.get("validation", "ok")
            if code != "ok":
                comment += f"<br><i>{html.escape(_validation_text(code, labels))}</i>"

        if history is None:
            row = f"<tr><td>{title}</td><td>{score_str}</td><td>{status_str}</td><td>{comment}</td></tr>"
        else:
            # The maximum moves into the item cell: the note columns are narrow and hold the number only.
            maximum = html.escape(f"{labels['max_points']} {_points_text(max_points, decimals)}")
            notes = _history_cells(item_id, history, labels, decimals)
            row = (f"<tr><td>{title} <i>({maximum})</i></td>{notes}"
                   f"<td>{status_str}</td><td>{comment}</td></tr>")
        rows.append(row)

    if history is not None:
        rows.append(_total_row(rubric, history, labels, decimals))
    return "\n".join(rows)


def _is_whole_number(value: object) -> bool:
    """
    Purpose: Tell a whole number from anything else, a boolean included.
    Inputs:
        value: object - The value to test.
    Outputs:
        bool - True for an int that is not a boolean.
    """
    return isinstance(value, int) and not isinstance(value, bool)


def _number_text(number: object) -> str:
    """
    Purpose: Format one number of a check the way the report writes it, its parts joined by dots.
    Inputs:
        number: object - A non-empty list or tuple of whole numbers, for example (2, 1) for 2.1, or a whole number
            (a page number).
    Outputs:
        str - The dotted number, for example "2.1".
    Raises:
        AnnexError: If the value is not a non-empty list or tuple of whole numbers.
    """
    if isinstance(number, str) and number.strip():
        # An appendix id is a letter (A, B) and is printed as it is (plan 15).
        return number.strip()
    if _is_whole_number(number):
        return str(number)  # a page number (plan 43)
    if not isinstance(number, (list, tuple)) or not number or not all(_is_whole_number(p) for p in number):
        raise AnnexError("a check number must be a list of whole numbers or a non-empty text id")
    return ".".join(str(part) for part in number)


def _check_numbers_text(detail: object, labels: dict) -> str:
    """
    Purpose: Print the numbers of one check's detail, numbers only, grouped under the label of each detail key.
    Details: Only the numbers are printed. The keys are printed as their labels, in the fixed order of
        CHECK_DETAIL_KEYS, and a key with no number is left out.
    Inputs:
        detail: object - The detail of one check: an object of number lists.
        labels: dict - The labels of one language, from load_labels.
    Outputs:
        str - For example "Missing : 2.1, 2.3"; an empty string when every list is empty.
    Raises:
        AnnexError: If the detail is not an object, holds a key with no label, or a value that is not a list.
    """
    if not isinstance(detail, dict):
        raise AnnexError("a check detail must be an object")
    unknown = sorted(set(detail) - set(CHECK_DETAIL_KEYS))
    if unknown:
        raise AnnexError(f"no label for the check detail keys {unknown}")
    parts = []
    for key in CHECK_DETAIL_KEYS:
        if key not in detail:
            continue
        value = detail[key]
        if key in WHOLE_COUNT_DETAIL_KEYS:
            if isinstance(value, bool) or not isinstance(value, int):
                raise AnnexError("the check detail 'count' must be a whole number")
            parts.append(f"{labels['check_detail_values'][key]} : {value}")
            continue
        if not isinstance(value, (list, tuple)):
            raise AnnexError(f"the check detail {key!r} must be a list")
        numbers = [_number_text(number) for number in value]
        if numbers:
            parts.append(f"{labels['check_detail_values'][key]} : {', '.join(numbers)}")
    return "; ".join(parts)


def render_checks(checks: List[dict], labels: dict) -> str:
    """
    Purpose: Render the table of the cross-reference checks: the label of each check, its status label and its
        numbers. The three columns take the widths of the rubric table (item and status), the numbers the rest.
    Details: Nothing from a check's detail is printed except its numbers, so no text of a report reaches the annex
        through this table (spec R9).
    Inputs:
        checks: List[dict] - The check entries of crossref_checks.run_checks: id, status and detail.
        labels: dict - The labels of one language, from load_labels.
    Outputs:
        str - An HTML heading and table.
    Raises:
        AnnexError: If a check id or status has no label, or a detail is not made of numbers.
    """
    widths = labels["column_widths_percent"]
    numbers_width = PERCENT_TOTAL - widths["item"] - widths["status"]
    header = (
        f"<tr><th style=\"width:{widths['item']:g}%\">{html.escape(labels['check_column'])}</th>"
        f"<th style=\"width:{widths['status']:g}%\">{html.escape(labels['status'])}</th>"
        f"<th style=\"width:{numbers_width:g}%\">{html.escape(labels['numbers_column'])}</th></tr>"
    )
    rows = []
    for check in checks:
        check_id = check.get("id")
        status = check.get("status")
        if check_id not in labels["check_values"]:
            raise AnnexError(f"no label for the check {check_id!r}")
        if status not in labels["check_status_values"]:
            raise AnnexError(f"no label for the check status {status!r}")
        name = html.escape(labels["check_values"][check_id])
        status_text = html.escape(labels["check_status_values"][status])
        numbers = html.escape(_check_numbers_text(check.get("detail"), labels))
        rows.append(f"<tr><td>{name}</td><td>{status_text}</td><td>{numbers}</td></tr>")
    return (
        f"<h3>{html.escape(labels['checks_title'])}</h3>\n"
        "<table style=\"width:100%; border-collapse:collapse;\" border=\"1\" cellpadding=\"4\">\n"
        f"{header}\n" + "\n".join(rows) + "\n</table>"
    )


def _citation_answer_text(value: str, labels: dict) -> str:
    """
    Purpose: Give the printed text of a citation answer: yes, unclear (a dash) or no.
    Details: "no" is reserved for the local model, which judged a complete absence of presentation (owner, 2026-12-08).
    Inputs:
        value: str - "yes", "unclear" or "no".
        labels: dict - the labels of one language, from load_labels.
    Outputs:
        str - the label of the answer.
    Raises:
        AnnexError: if the value is none of the three.
    """
    keys = {"yes": "citations_yes", "unclear": "citations_unclear", "no": "citations_no"}
    if value not in keys:
        raise AnnexError(f"no label for the citation answer {value!r}")
    return labels[keys[value]]


def render_citation_tables(doc: Optional[dict], labels: dict) -> str:
    """
    Purpose: Render the citation validation tables of the annex: one table per kind (references, figures, tables)
        with, for each number, how many sentences cite it and whether its text is adequate, then the answer to the
        question "does every citation have an adequate text".
    Details: Only numbers and flags are printed, so no text of the report reaches the annex through these tables. A
        kind with no row prints the label "nothing to validate" instead of an empty table. With nothing to validate
        at all the summary line is left out.
    Inputs:
        doc: Optional[dict] - the document of citation_table.build, None when there is none.
        labels: dict - the labels of one language, from load_labels.
    Outputs:
        str - an HTML heading, the tables and the summary line, empty when doc is None.
    Raises:
        AnnexError: if a kind has no label.
    """
    if doc is None:
        return ""
    kinds = labels["citations_kind_values"]
    parts = [f"<h3>{html.escape(labels['citations_title'])}</h3>"]
    for kind in CITATION_KINDS:
        if kind not in kinds:
            raise AnnexError(f"no label for the citation kind {kind!r}")
        block = doc["kinds"][kind]
        parts.append(f"<h4>{html.escape(kinds[kind])}</h4>")
        if not block["rows"]:
            parts.append(f"<p>{html.escape(labels['citations_none'])}</p>")
        else:
            rows = "\n".join(
                f"<tr><td>{html.escape(str(row['number']))}</td><td>{row['count']}</td>"
                f"<td>{html.escape(_citation_answer_text(row.get('text') or ('yes' if row.get('adequate') else 'unclear'), labels))}</td></tr>"
                for row in block["rows"])
            parts.append(
                "<table style=\"width:100%; border-collapse:collapse;\" border=\"1\" cellpadding=\"4\">\n"
                f"<tr><th>{html.escape(labels['citations_number_column'])}</th>"
                f"<th>{html.escape(labels['citations_count_column'])}</th>"
                f"<th>{html.escape(labels['citations_adequate_column'])}</th></tr>\n{rows}\n</table>")
        if block.get("unlisted"):
            numbers = ", ".join(str(number) for number in block["unlisted"])
            parts.append("<p>" + html.escape(labels["citations_unlisted"].replace("{numbers}", numbers)) + "</p>")
    summary = doc.get("answer") or (None if doc.get("all_adequate") is None else ("yes" if doc["all_adequate"] else "unclear"))
    if summary is not None:
        answer = _citation_answer_text(summary, labels)
        parts.append("<p><b>" + html.escape(labels["citations_all_adequate"].replace("{answer}", answer)) + "</b></p>")
    return "\n".join(parts)


def render_equation_table(doc: Optional[dict], labels: dict) -> str:
    """
    Purpose: Render the equation validation table of the annex, after the three citation tables (plan 44 Task 8b, owner
        2026-12-08): one row per equation with whether it is numbered, whether it is explained with its variables
        identified and whether the text around it is coherent with it.
    Details: Numbers and flags only, so no text of the report reaches the annex through this table. A value is Oui, - or
        Non with the labels of the citation tables; Non in the last two columns is written only for what the local model
        found and the auditor confirmed (see ugs_assemble.equation_table_document).
    Inputs:
        doc: Optional[dict] - {"rows": [{label, page, numbered, explained, coherent}]}, None when there is none.
        labels: dict - the labels of one language, from load_labels.
    Outputs:
        str - an HTML heading and the table, or the label "nothing to validate" for no equation; empty when doc is None.
    Raises:
        AnnexError: a label is missing, or a row holds a value other than yes, no or unclear.
    """
    if doc is None:
        return ""
    for key in EQUATION_TEXT_KEYS:
        if key not in labels:
            raise AnnexError(f"the annex label {key!r} is missing")
    parts = [f"<h4>{html.escape(labels['equations_title'])}</h4>"]
    if not doc["rows"]:
        parts.append(f"<p>{html.escape(labels['citations_none'])}</p>")
        return "\n".join(parts)
    rows = []
    for row in doc["rows"]:
        values = [row["numbered"], row["explained"], row["coherent"]]
        if any(value not in EQUATION_VALUES for value in values):
            raise AnnexError(f"the equation row {row.get('label')!r} holds a value other than yes, no or unclear")
        cells = "".join(f"<td>{html.escape(_citation_answer_text(value, labels))}</td>" for value in values)
        rows.append(f"<tr><td>{html.escape(str(row['label']))}</td><td>{row['page']}</td>{cells}</tr>")
    parts.append(
        "<table style=\"width:100%; border-collapse:collapse;\" border=\"1\" cellpadding=\"4\">\n"
        f"<tr><th>{html.escape(labels['equations_equation_column'])}</th><th>{html.escape(labels['equations_page_column'])}</th>"
        f"<th>{html.escape(labels['equations_numbered_column'])}</th><th>{html.escape(labels['equations_explained_column'])}</th>"
        f"<th>{html.escape(labels['equations_coherent_column'])}</th></tr>\n" + "\n".join(rows) + "\n</table>")
    return "\n".join(parts)


def render_language_count(doc: Optional[dict], class_labels: Dict[str, str], labels: dict) -> str:
    """
    Purpose: Render the table that ends the annex: the language errors of the report by class (O, G, V, S, P, C), their
        total, the pages judged, the average per page and the penalty (plan 42, owner 2026-12-07).
    Details: Numbers only, so no text of the report reaches the annex through it. When a page did not run the table says
        so, with the pages, and shows no penalty and no total after the penalty, never a silent zero (R8).
    Inputs:
        doc: Optional[dict] - the document of language_count (by_class, total, pages_judged, pages_not_run, average,
            complete, penalty_percent, penalty_points, total_after_penalty); None when there is none.
        class_labels: Dict[str, str] - the label of each class code in the report language.
        labels: dict - the labels of one language, from load_labels.
    Outputs:
        str - an HTML heading, the table and the incomplete sentence when needed, empty when doc is None.
    Raises:
        AnnexError: a class of the document has no label.
    """
    if doc is None:
        return ""
    rows = []
    for code, count in doc["by_class"].items():
        if code not in class_labels:
            raise AnnexError(f"no label for the language class {code!r}")
        rows.append(f"<tr><td>{html.escape(class_labels[code])} ({html.escape(code)})</td><td>{count}</td></tr>")
    rows.append(f"<tr><td><b>{html.escape(labels['language_counts_total'])}</b></td><td><b>{doc['total']}</b></td></tr>")
    rows.append(f"<tr><td>{html.escape(labels['language_counts_pages'])}</td><td>{doc['pages_judged']}</td></tr>")
    rows.append(f"<tr><td>{html.escape(labels['language_counts_average'])}</td><td>{'-' if doc['average'] is None else doc['average']}</td></tr>")
    parts = [f"<h3>{html.escape(labels['language_counts_title'])}</h3>"]
    if doc.get("penalty_percent") is not None:
        value = labels["language_counts_penalty_value"].replace("{percent}", f"{doc['penalty_percent']:g}").replace(
            "{points}", str(doc["penalty_points"]))
        rows.append(f"<tr><td>{html.escape(labels['language_counts_penalty'])}</td><td>{html.escape(value)}</td></tr>")
        if doc.get("total_after_penalty") is not None:
            rows.append(f"<tr><td>{html.escape(labels['language_counts_after'])}</td>"
                        f"<td>{html.escape(str(doc['total_after_penalty']))}</td></tr>")
    parts.append("<table style=\"width:100%; border-collapse:collapse;\" border=\"1\" cellpadding=\"4\">\n"
                 f"<tr><th>{html.escape(labels['language_counts_class_column'])}</th>"
                 f"<th>{html.escape(labels['language_counts_errors_column'])}</th></tr>\n" + "\n".join(rows) + "\n</table>")
    if not doc.get("complete", True):
        pages = ", ".join(str(number) for number in doc.get("pages_not_run", []))
        parts.append("<p>" + html.escape(labels["language_counts_incomplete"].replace("{pages}", pages)) + "</p>")
    return "\n".join(parts)


def render_review(state: Optional[dict], applied: bool, labels: dict) -> str:
    """
    Purpose: Render the technical review at the end of the annex: the deductions by item and element, the counts the
        auditor did not confirm, and the general text (plan 44 Task 8).
    Details: The deductions table holds item ids, element ids and numbers only. The general text is the grader's own
        text written from the stored reviews and audited, so it is shown whole. Report-only deductions say so.
    Inputs:
        state (dict | None): review.json (deductions, confirmation, counts, summary); None gives an empty string.
        applied (bool): True when the deductions are taken from the grade.
        labels (dict): the labels of one language, from load_labels.
    Outputs:
        str - an HTML heading, the deductions, the counts and the general text; empty without a review.
    Raises:
        None.
    """
    if not state:
        return ""
    parts = [f"<h3>{html.escape(labels['review_title'])}</h3>"]
    rows, total = [], 0
    for item_id, deduction in sorted((state.get("deductions") or {}).items()):
        for entry in deduction.get("deductions", []):
            rows.append(f"<tr><td>{html.escape(item_id)}</td><td>{html.escape(str(entry['element']))}</td>"
                        f"<td>{entry['problems']}</td><td>{html.escape(str(entry['points']))}</td></tr>")
        total += float(deduction.get("points", 0))
    if rows:
        rows.append(f"<tr><td colspan=\"3\"><b>{html.escape(labels['review_total'])}</b></td><td><b>{total:g}</b></td></tr>")
        parts.append(f"<h4>{html.escape(labels['review_deductions_title'])}</h4>"
                     "<table style=\"width:100%; border-collapse:collapse;\" border=\"1\" cellpadding=\"4\">\n"
                     f"<tr><th>{html.escape(labels['review_item_column'])}</th><th>{html.escape(labels['review_element_column'])}</th>"
                     f"<th>{html.escape(labels['review_problems_column'])}</th><th>{html.escape(labels['review_points_column'])}</th></tr>\n"
                     + "\n".join(rows) + "\n</table>")
        parts.append("<p>" + html.escape(labels["review_applied" if applied else "review_report_only"]) + "</p>")
    else:
        parts.append("<p>" + html.escape(labels["review_none"]) + "</p>")
    uncharged = sum(d.get("uncharged", 0) for d in (state.get("deductions") or {}).values())
    disagreed = (state.get("counts") or {}).get("disagreed", 0)
    not_run = (state.get("counts") or {}).get("not_run", 0)
    skipped = (state.get("counts") or {}).get("skipped", 0)
    unreadable = (state.get("counts") or {}).get("unreadable", 0)
    for key, count in (("review_uncharged", uncharged), ("review_disagreed", disagreed), ("review_incomplete", not_run),
                       ("review_skipped", skipped), ("review_unreadable", unreadable)):
        if count:
            parts.append("<p>" + html.escape(labels[key].replace("{count}", str(count))) + "</p>")
    text = (state.get("summary") or {}).get("text")
    if text:
        parts.append(f"<h4>{html.escape(labels['review_general_title'])}</h4><p>{html.escape(text)}</p>")
    return "\n".join(parts)


def _label_placeholders(labels: dict) -> Dict[str, str]:
    """
    Purpose: Map each label and column width of one language to its template placeholder.
    Inputs:
        labels: dict - The labels of one language, from load_labels.
    Outputs:
        Dict[str, str] - Placeholder name (without braces) to its escaped text; the comment width is the remainder.
    """
    values = {f"L_{key.upper()}": html.escape(labels[key]) for key in LABEL_TEXT_KEYS}
    widths = labels["column_widths_percent"]
    for key in COLUMN_KEYS:
        values[f"W_{key.upper()}"] = f"{widths[key]:g}"
    values["W_COMMENT"] = f"{PERCENT_TOTAL - sum(widths[key] for key in COLUMN_KEYS):g}"
    return values


def build_html(template: str, rows: str, report_id: str, loop: int, total: Optional[str],
               labels: Optional[dict] = None, excluded_note: str = "", checks_html: str = "",
               history: Optional[List[dict]] = None) -> str:
    """
    Purpose: Build the final HTML annex.
    Details: Every placeholder is replaced in one pass, so a value that itself contains braces is never
        replaced again. The excluded note is escaped, since it is text and not markup. The checks table is
        HTML built by render_checks and is inserted as it is.
    Inputs:
        template: str - The HTML template.
        rows: str - The rendered rows.
        report_id: str - The report ID.
        loop: int - The loop number.
        total: Optional[str] - The total score string or None.
        labels: Optional[dict] - The labels of one language, from load_labels, or None when the template has
            no label placeholder.
        excluded_note: str - The text of the excluded pages, empty when there are none.
        checks_html: str - The HTML of the cross-reference checks (render_checks), empty when there are none.
        history: Optional[List[dict]] - The loops of the table, the same list render_rows was given, for the header
            of the note columns; None for the single note column.
    Outputs:
        str - The final HTML string.
    Raises:
        AnnexError: If the template holds a placeholder this function does not fill.
    """
    total_str = total if total is not None else "-"

    replacements = {
        "REPORT_ID": report_id,
        "LOOP": str(loop),
        "ROWS": rows,
        "TOTAL": total_str,
        "EXCLUDED": html.escape(excluded_note),
        "CHECKS": checks_html,
    }
    if labels is not None:
        replacements.update(_label_placeholders(labels))
        replacements["HEADER"] = render_header(labels, history)

    unknown = sorted({name for name in PLACEHOLDER_RE.findall(template) if name not in replacements})
    if unknown:
        raise AnnexError(f"Unreplaced placeholders found: {['{{' + name + '}}' for name in unknown]}")

    return PLACEHOLDER_RE.sub(lambda match: replacements[match.group(1)], template)


def replace_annex(pdf: Path, first_page: int, html: str, expected_pages: Optional[int] = None) -> int:
    """
    Purpose: Put an edited annex in place of the old one: the pages from `first_page` on are removed from a copy of the PDF, the
        new annex is appended to the copy, and the copy replaces the file only when it is complete.
    Details: The annotated report is never left without its annex by a failure: the original file stays as it was until the
        new one is whole. A PDF held open by a viewer cannot be replaced on Windows, which is named in the error.
    Inputs:
        pdf: Path - the annotated PDF, report pages then annex.
        first_page: int - the 1-based page where the old annex starts (annex.json), at least 2: the report keeps its first page.
        html: str - the new annex, as append_annex lays it out.
        expected_pages: int | None - the annex page count recorded with first_page (annex.json); when given, the PDF must have
            exactly first_page - 1 + expected_pages pages, so a record older than the file can never delete report pages.
    Outputs:
        int - the number of annex pages now at the end of the PDF.
    Raises:
        AnnexError: first_page is below 2 or after the page following the last, the page count does not match the record, the PDF
        cannot be read, or it cannot be replaced.
    """
    try:
        with fitz.open(str(pdf)) as doc:
            count = doc.page_count
            if first_page < 2 or first_page > count + 1:
                raise AnnexError(f"the annex cannot start at page {first_page} of a PDF of {count} pages")
            if expected_pages is not None and count != first_page - 1 + expected_pages:
                raise AnnexError("the annotated PDF no longer matches the recorded annex (annex.json): run the assemble step again")
            if first_page <= count:
                doc.delete_pages(first_page - 1, count - 1)
            copy = Path(pdf).with_name(Path(pdf).name + ".new")
            copy.unlink(missing_ok=True)  # a copy a crash left behind
            doc.save(str(copy))
    except (RuntimeError, ValueError, OSError) as error:
        if isinstance(error, AnnexError):
            raise
        raise AnnexError(f"the PDF cannot be read or written ({type(error).__name__})") from error
    try:
        added = append_annex(copy, html)
        copy.replace(pdf)
    except OSError as error:
        copy.unlink(missing_ok=True)
        raise AnnexError("the annotated PDF cannot be replaced: close it in the PDF viewer and run the command again") from error
    except Exception:
        copy.unlink(missing_ok=True)
        raise
    return added


def append_annex(pdf: Path, html: str) -> int:
    """
    Purpose: Append the HTML annex to the PDF.
    Details: The margin and the top inset come from the layout block of annex_labels.json, and every word of the
        annex lies inside the margin. The annex is laid out by PyMuPDF's story engine.
    Inputs:
        pdf: Path - Path to the PDF file.
        html: str - The HTML content to append.
    Outputs:
        int - Number of pages added.
    Raises:
        AnnexError: If the layout block cannot be read from the labels file.
    """
    buffer = io.BytesIO()
    writer = fitz.DocumentWriter(buffer)
    story = fitz.Story(html=html)

    layout = load_layout(DEFAULT_LABELS)
    margin = layout["page_margin"]
    page_rect = fitz.paper_rect("a4")
    content_rect = page_rect + (margin, margin + layout["text_top_inset"], -margin, -margin)

    def rectfn(rect_num, filled):
        return (page_rect, content_rect, fitz.Identity)

    story.write(writer, rectfn)
    writer.close()

    # The annex stays in memory: a temporary file on disk stays locked on Windows
    annex_doc = fitz.open("pdf", buffer.getvalue())
    doc = fitz.open(str(pdf))
    initial_pages = doc.page_count
    doc.insert_pdf(annex_doc)
    pages_added = doc.page_count - initial_pages
    annex_doc.close()
    doc.saveIncr()
    doc.close()

    return pages_added


def main(argv: Optional[List[str]] = None) -> int:
    """
    Purpose: Main entry point.
    Inputs:
        argv: Optional[List[str]] - Command line arguments.
    Outputs:
        int - Exit code: 0 done, 2 refusal (a missing input, a file that is not a PDF, a label or layout the
            annex cannot use), 1 failure.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--rubric", required=True)
    parser.add_argument("--grade", required=True)
    parser.add_argument("--totals", required=True)
    parser.add_argument("--report-id", required=True)
    parser.add_argument("--loop", type=int, required=True)
    parser.add_argument("--template", default=None)
    parser.add_argument("--labels", default=None)
    parser.add_argument("--language", choices=LABEL_LANGUAGES, default=None,
                        help="the language of the report; the default comes from the labels file")
    parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    pdf_path = Path(args.pdf)
    template_path = Path(args.template) if args.template else DEFAULT_TEMPLATE
    labels_path = Path(args.labels) if args.labels else DEFAULT_LABELS
    # Messages name no path: a file name can carry a student name.
    for path in (pdf_path, Path(args.rubric), Path(args.grade), Path(args.totals), template_path, labels_path):
        if not path.is_file():
            print("Refusal: an input file is missing", file=sys.stderr)
            return 2
    with open(pdf_path, "rb") as handle:
        if handle.read(5) != b"%PDF-":
            print("Refusal: the file to extend is not a PDF", file=sys.stderr)
            return 2

    try:
        rubric = json.loads(Path(args.rubric).read_text(encoding="utf-8"))
        grade = json.loads(Path(args.grade).read_text(encoding="utf-8"))
        totals = json.loads(Path(args.totals).read_text(encoding="utf-8"))
        template = template_path.read_text(encoding="utf-8")

        language = args.language or load_default_language(labels_path)
        labels = load_labels(labels_path, language)

        rows = render_rows(rubric, grade, totals, labels)
        html_text = build_html(template, rows, args.report_id, args.loop, totals.get("total"), labels)
        pages_added = append_annex(pdf_path, html_text)

        if args.json:
            print(json.dumps({"pages_added": pages_added}))
        else:
            print(pages_added)
        return 0

    except AnnexError as e:
        print(f"Refusal: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"Failure: {type(e).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
