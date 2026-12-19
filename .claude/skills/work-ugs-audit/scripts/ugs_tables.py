# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-16

"""
ugs_tables.py - the table text and the element records of one report (Issue #122, plan 4).

The preparation of a report writes `elements.json`, one record per figure, table or logo found on the pages.
This module reads those records, gives the table Markdown of a page to the page text the models read when the
text layer does not already carry it, and hands the figure records to the figure step, which then judges
figures only. Nothing from a report leaves this module except the page text it returns to its caller.
"""
import collections
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TABLE_TYPE = "table"
TABLE_IMAGE_TYPE = "table_image"  # plan 8: included in the page text only once its Markdown exists
FIGURE_TYPE = "figure"
TABLE_TEXT_PATH = Path(__file__).resolve().parent.parent / "assets" / "table_text.json"
TABLE_TEXT_KEYS = ("heading", "page_line")
SEPARATOR_PATTERN = r"[\s|:\-]*"
IGNORED_CHARS_PATTERN = r"[\s|]"
MIN_ANCHOR_KEY = "tables.min_anchor_chars"
OVERLAP_SHARE_KEY = "tables.min_word_overlap"
OVERLAP_WORDS_KEY = "tables.overlap_min_words"
WORD_PATTERN = re.compile(r"[^\W_]{2,}")
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "assets" / "ugs_config.json"


class TablesError(ValueError):
    """A record or the elements file is not usable; the message names the file or the key."""


def load_min_anchor_chars(path: Optional[Path] = None) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the shortest anchor, in characters after normalisation, that can prove a table is already in
        the page text (`tables.min_anchor_chars`).

    Inputs:
        path (Path | None): the configuration file; None means the work-ugs-audit assets file

    Outputs:
        value (int): the configured minimum, a positive integer.

    Raises:
        TablesError: the file is missing or not JSON, the key is absent, or its value is not a positive
        integer; the message names the key and the file (R3).
    --------------------------------------------------------------------------
    """
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TablesError(f"configuration {config_path.name} is not readable JSON: {exc}") from None
    entry = raw.get(MIN_ANCHOR_KEY) if isinstance(raw, dict) else None
    value = entry.get("value") if isinstance(entry, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise TablesError(f"missing or invalid key '{MIN_ANCHOR_KEY}' in {config_path.name}")
    return value


def load_overlap_settings(path: Optional[Path] = None) -> Tuple[float, int]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the share of a table's words that proves it is already in the page text, and the fewest words a
        table must have for that share to count (`tables.min_word_overlap`, `tables.overlap_min_words`).

    Inputs:
        path (Path | None): the configuration file; None means the work-ugs-audit assets file

    Outputs:
        settings (tuple): (share, minimum words): the share above 0 and at most 1, the words a positive integer.

    Raises:
        TablesError: the file is missing or not JSON, a key is absent or its value is out of range; the message
        names the key and the file (R3).
    --------------------------------------------------------------------------
    """
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TablesError(f"configuration {config_path.name} is not readable JSON: {exc}") from None

    def value_of(key: str) -> Any:
        entry = raw.get(key) if isinstance(raw, dict) else None
        return entry.get("value") if isinstance(entry, dict) else None

    share, words = value_of(OVERLAP_SHARE_KEY), value_of(OVERLAP_WORDS_KEY)
    if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 < share <= 1:
        raise TablesError(f"missing or invalid key '{OVERLAP_SHARE_KEY}' in {config_path.name}")
    if isinstance(words, bool) or not isinstance(words, int) or words < 1:
        raise TablesError(f"missing or invalid key '{OVERLAP_WORDS_KEY}' in {config_path.name}")
    return float(share), words


def _words(text: str) -> collections.Counter:
    """The words of a text, lower case, two letters or digits at least, line breaks of cells read as spaces."""
    return collections.Counter(word.casefold() for word in WORD_PATTERN.findall(text.replace("<br>", " ")))


def _already_in_page(markdown: str, page_text: str, share: float, minimum_words: int) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        Say whether a table is already written in the page text, in another form, from the share of its words that
        the page holds: the same table written by the converter with another cell split, a <br> or bold marks.

    Inputs:
        markdown (str): the Markdown of the table.
        page_text (str): the text of the page.
        share (float): the share of the table's words, above 0 and at most 1, that proves it is there.
        minimum_words (int): the fewest words a table needs for the share to count.

    Outputs:
        present (bool): True when the table has at least minimum_words words and the share of them found in the
        page, counted with their repeats, reaches `share`.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    table_words = _words(markdown)
    total = sum(table_words.values())
    if total < minimum_words:
        return False
    found = sum((table_words & _words(page_text)).values())
    return found / total >= share


def _replace_converter_block(text: str, markdown: str, share: float) -> Optional[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Replace, in a page text, the Markdown table block that the converter wrote for a table by the Markdown of
        the same table taken from the PDF, at the same place: one copy, and the cells the converter lost (often the
        numbers) come back.

    Details:
        A block is a run of lines that start with a bar. It is the converter's copy of the table when at least `share`
        of the table's words are in the block and at least `share` of the block's words are in the table: a large
        block that only contains the words among many others is not. The best such block is replaced.

    Inputs:
        text (str): the text of one page.
        markdown (str): the Markdown of the table taken from the PDF.
        share (float): the share, above 0 and at most 1, both ways.

    Outputs:
        text (str | None): the page with the block replaced, or None when no block matches.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    lines = text.split("\n")
    table_words = _words(markdown)
    wanted = sum(table_words.values())
    best, best_score = None, 0.0
    start = 0
    while start < len(lines):
        if not lines[start].strip().startswith("|"):
            start += 1
            continue
        end = start
        while end < len(lines) and lines[end].strip().startswith("|"):
            end += 1
        block_words = _words("\n".join(lines[start:end]))
        shared = sum((block_words & table_words).values())
        recall, precision = shared / wanted, shared / max(1, sum(block_words.values()))
        if recall >= share and precision >= share and recall * precision > best_score:
            best, best_score = (start, end), recall * precision
        start = end
    if best is None:
        return None
    lines[best[0]:best[1]] = markdown.strip().split("\n")
    return "\n".join(lines)


def load_table_text(language: str, path: Optional[Path] = None) -> Dict[str, str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the heading and the page line that introduce an added table, for one report language (D3).

    Inputs:
        language (str): the report language, `fr` or `en`
        path (Path | None): the data file; None means assets/table_text.json

    Outputs:
        texts (dict): {"heading": str, "page_line": str}, the templates with their {element_id} and {page} slots.

    Raises:
        TablesError: the file is not readable JSON, the language is not in it (the message names the language
        and the file, no English fallback), or one of the two keys is missing (R3).
    --------------------------------------------------------------------------
    """
    text_path = Path(path) if path is not None else TABLE_TEXT_PATH
    try:
        raw = json.loads(text_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TablesError(f"{text_path.name} is not readable JSON: {exc}") from None
    entry = raw.get(language) if isinstance(raw, dict) else None
    if not isinstance(entry, dict):
        raise TablesError(f"language '{language}' is not in {text_path.name}")
    texts = {}
    for key in TABLE_TEXT_KEYS:
        slot = entry.get(key)
        value = slot.get("value") if isinstance(slot, dict) else None
        if not isinstance(value, str) or not value:
            raise TablesError(f"key '{language}.{key}' is missing or empty in {text_path.name}")
        texts[key] = value
    return texts


def _fill_slots(template: str, values: Dict[str, Any]) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Replace the named slots of a template in one pass, so a value containing braces or a percent sign is
        copied as it is and never interpreted, nor is a slot inside a value substituted again.

    Inputs:
        template (str): the template with {name} slots
        values (dict): the value of each slot name

    Outputs:
        text (str): the filled template.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    return re.sub(r"\{(element_id|page)\}", lambda match: str(values[match.group(1)]), template)


def _require(record: Dict[str, Any], key: str) -> Any:
    """
    --------------------------------------------------------------------------
    Purpose:
        Return one key of an element record, or raise a named error when it is absent (R3).

    Inputs:
        record (dict): an element record
        key (str): the key required

    Outputs:
        value (Any): the value stored under `key`.

    Raises:
        TablesError: the key is missing from the record.
    --------------------------------------------------------------------------
    """
    if key not in record:
        raise TablesError(f"element record {record.get('element_id', '?')} has no key '{key}'")
    return record[key]


def _top(record: Dict[str, Any]) -> float:
    """
    --------------------------------------------------------------------------
    Purpose:
        Return the vertical position of an element record, used to order records in reading order.

    Inputs:
        record (dict): an element record with a `rect` of four numbers [x0, y0, x1, y1]

    Outputs:
        top (float): the y coordinate of the top edge of the element.

    Raises:
        TablesError: the `rect` key is missing from the record.
    --------------------------------------------------------------------------
    """
    return float(_require(record, "rect")[1])


def _key(text: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Reduce a line or a text to the form used to compare a table row with the page text.

    Inputs:
        text (str): any text

    Outputs:
        key (str): the text without spaces and pipes, in lower case.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    return re.sub(IGNORED_CHARS_PATTERN, "", text).casefold()


def _anchor_row(markdown: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Choose the line of a table Markdown that identifies it in the page text: its first data row, the row
        after the header, or the header when the table has no other row.

    Inputs:
        markdown (str): the Markdown of one table

    Outputs:
        line (str): the chosen line, or an empty string when the Markdown holds no row beyond separators.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    rows = [line for line in markdown.splitlines()
            if line.strip() and not re.fullmatch(SEPARATOR_PATTERN, line)]
    if not rows:
        return ""
    return rows[1] if len(rows) > 1 else rows[0]


def load_elements(path: Path) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the element records of a report from its `elements.json`.

    Inputs:
        path (Path): the `elements.json` file of the report

    Outputs:
        records (list[dict]): the records in file order, an empty list when the file does not exist.

    Raises:
        TablesError: the file is not valid JSON, or its content is not a list of objects.
    --------------------------------------------------------------------------
    """
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TablesError(f"{path.name} is not readable JSON: {exc}") from None
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise TablesError(f"{path.name} must hold a JSON list of element records")
    return data


def tables_on_page(elements: List[Dict[str, Any]], page: int) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Select the table records of one page, in reading order.

    Inputs:
        elements (list[dict]): the element records of a report
        page (int): the page, 1-based

    Outputs:
        tables (list[dict]): the records of type `table` on that page, sorted by their top edge.

    Raises:
        TablesError: a table record has no `rect`.
    --------------------------------------------------------------------------
    """
    found = [e for e in elements if e.get("page") == page and (
        e.get("element_type") == TABLE_TYPE
        or (e.get("element_type") == TABLE_IMAGE_TYPE and e.get("markdown")))]
    return sorted(found, key=_top)


def enrich_page_text(text: str, tables: List[Dict[str, Any]], language: str,
                     min_anchor_chars: Optional[int] = None,
                     table_texts: Optional[Dict[str, str]] = None,
                     overlap: Optional[Tuple[float, int]] = None) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Append the Markdown of each table whose first data row is not already in the page text.

    Details:
        The row compared is the first data row after the header, or the header of a table with no other row.
        Spaces, pipes and case are ignored on both sides. A table with no row beyond its separator adds
        nothing. An anchor shorter than `min_anchor_chars` after normalisation cannot prove the table is in
        the text (a short number matches almost any page), so the table is added: the model then sees it
        twice rather than not at all, unless the page already holds at least `tables.min_word_overlap` of its words
        and the table has `tables.overlap_min_words` words or more: it is then the same table in another form
        (another cell split, a <br>, bold marks), and the converter's block is replaced by this one in place
        (`_replace_converter_block`); with no matching block the table is added. The added block is headed by the element id and states the page, in
        the order given.

    Inputs:
        text (str): the text of one page
        tables (list[dict]): the table records of that page, in reading order (see tables_on_page)
        language (str): the report language, `fr` or `en`, selecting the heading and the page line (D3)
        min_anchor_chars (int | None): the shortest anchor that proves presence; None reads
            `tables.min_anchor_chars` from the configuration
        table_texts (dict | None): the heading and page line of an added table; None reads them from the data file
        overlap (tuple | None): (share, minimum words) of the word-overlap rule; None reads them from the
            configuration

    Outputs:
        page_text (str): the text with the missing tables appended, or `text` itself when nothing is added.

    Raises:
        TablesError: a table record has no `element_id` or no `page`, the language has no text, or the
        configured minimum is absent.
    --------------------------------------------------------------------------
    """
    minimum = load_min_anchor_chars() if min_anchor_chars is None else min_anchor_chars
    texts = load_table_text(language) if table_texts is None else table_texts
    share, minimum_words = load_overlap_settings() if overlap is None else overlap
    haystack = _key(text)
    blocks = []
    for table in tables:
        markdown = (table.get("markdown") or "").strip()
        anchor = _key(_anchor_row(markdown))
        if not anchor or (len(anchor) >= minimum and anchor in haystack):
            continue
        if _already_in_page(markdown, text, share, minimum_words):  # owner, 2026-12-06: written twice otherwise
            replaced = _replace_converter_block(text, markdown, share)
            if replaced is not None:
                text = replaced
                haystack = _key(text)
                continue
        element_id = _require(table, "element_id")
        page = _require(table, "page")
        values = {"element_id": element_id, "page": page}
        blocks.append("\n".join([_fill_slots(texts["heading"], values),
                                 _fill_slots(texts["page_line"], values), "", markdown]))
    if not blocks:
        return text
    body = "\n\n".join(blocks)
    return f"{text.rstrip()}\n\n{body}" if text.strip() else body


def figure_records(elements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Select the figure records of a report for the figure step, each with a `figure_id` equal to its
        element id, in reading order.

    Inputs:
        elements (list[dict]): the element records of a report

    Outputs:
        records (list[dict]): copies of the records of type `figure`, with `figure_id` added, sorted by page
        and top edge. Tables and logos are not returned.

    Raises:
        TablesError: a figure record has no `element_id`, `page` or `rect`.
    --------------------------------------------------------------------------
    """
    figures = [e for e in elements if e.get("element_type") == FIGURE_TYPE]
    for record in figures:
        _require(record, "element_id")
        _require(record, "page")
    ordered = sorted(figures, key=lambda e: (e["page"], _top(e)))
    return [dict(record, figure_id=record["element_id"]) for record in ordered]
