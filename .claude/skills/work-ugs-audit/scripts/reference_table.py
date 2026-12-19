# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
reference_table - the reference list against the citations of the text, and the two reference elements judged by
script (2026-12-08, owner order after R01 item I11).

The owner's rule: "citation in the text" needs no model. A table lists every reference of the list with a flag that
says whether the text cites it, and "presentation of the references" applies the placement rule already written (a
citation stands at the end of the sentence, before the period). Both verdicts are counts, never text, so they can be
shown to anyone and repeated byte for byte. Stage: grading (ugs_grade) and assembly (ugs_assemble).
"""

import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import crossref_checks
import element_labels
import sentence_split
import ugs_config
import ugs_text

CITATION_IN_TEXT = "citation_in_text"
REFERENCE_PRESENTATION = "reference_presentation"
SCRIPT_ELEMENT_KEYS = (CITATION_IN_TEXT, REFERENCE_PRESENTATION)

MARKERS_PATH = Path(__file__).resolve().parent.parent / "assets" / "script_elements.json"
SHARE_KEY = "references.partial_max_share"
SPAN_KEY = "references.max_range_span"
WORDS_KEY = "checks.min_sentence_words"

# A bracket group holding only numbers: [3], [2, 4], [6-8]. Words inside the bracket make it no citation.
BRACKET_RE = re.compile(r"\[\s*(\d+(?:\s*[,;–—\-]\s*\d+)*)\s*\]")
# An entry may start with a markdown bullet ("- [3] ..."), as the text layer of a list renders it.
ENTRY_NUMBER_RE = re.compile(r"^\s*(?:[-*•]\s+)?(?:\[(\d+)\]|(\d+)[.)])")
SEPARATOR_RE = re.compile(r"\s*([,;–—\-])\s*")
RANGE_MARKS = ("-", "–", "—")


class ReferenceTableError(ValueError):
    """Raised when the script-element data or the settings are missing or malformed (R3)."""


def load_settings(path: Optional[Path] = None) -> Dict[str, Any]:
    """
    Purpose: Read the two settings of the reference checks from the configuration.
    Inputs:
        path: Optional[Path] - the configuration file; None means assets/ugs_config.json.
    Outputs:
        Dict[str, Any] - partial_max_share (float, between 0 and 1 excluded), max_range_span (int, positive) and
            min_sentence_words (int, positive).
    Raises:
        ReferenceTableError: a key is missing or out of range.
    """
    try:
        config = ugs_config.load(Path(path) if path is not None else ugs_config.default_path())
    except ugs_config.ConfigError as exc:
        raise ReferenceTableError(str(exc)) from None
    share, span = config.get(SHARE_KEY), config.get(SPAN_KEY)
    if not isinstance(share, (int, float)) or isinstance(share, bool) or not 0 < share < 1:
        raise ReferenceTableError(f"{SHARE_KEY} must be a number between 0 and 1 in ugs_config.json")
    if not isinstance(span, int) or isinstance(span, bool) or span < 1:
        raise ReferenceTableError(f"{SPAN_KEY} must be a positive integer in ugs_config.json")
    words = config.get(WORDS_KEY)
    if not isinstance(words, int) or isinstance(words, bool) or words < 1:
        raise ReferenceTableError(f"{WORDS_KEY} must be a positive integer in ugs_config.json")
    return {"partial_max_share": float(share), "max_range_span": span, "min_sentence_words": words}


def _fold(text: Any) -> str:
    """
    Purpose: Give a text without accents, in lower case, with its spaces collapsed, for matching element names.
    Inputs:
        text: Any - the text; anything that is not text gives an empty string.
    Outputs:
        str - the folded text.
    Raises:
        None.
    """
    if not isinstance(text, str):
        return ""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(plain.casefold().split())


def load_markers(language: str, path: Optional[Path] = None) -> Dict[str, List[str]]:
    """
    Purpose: Read the fragments of element names that are judged by script, for one report language (R6).
    Inputs:
        language: str - "fr" or "en".
        path: Optional[Path] - the data file; None means assets/script_elements.json.
    Outputs:
        Dict[str, List[str]] - for each script element key, its folded fragments.
    Raises:
        ReferenceTableError: the file is unreadable, the language is absent or a key has no list of fragments.
    """
    markers_path = Path(path) if path is not None else MARKERS_PATH
    try:
        raw = json.loads(markers_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReferenceTableError(f"cannot read {markers_path.name}: {exc}") from None
    entry = raw.get(language) if isinstance(raw, dict) else None
    value = entry.get("value") if isinstance(entry, dict) else None
    if not isinstance(value, dict):
        raise ReferenceTableError(f"language '{language}' has no markers in {markers_path.name}")
    result: Dict[str, List[str]] = {}
    for key in SCRIPT_ELEMENT_KEYS:
        fragments = value.get(key)
        if not isinstance(fragments, list) or not fragments or not all(isinstance(f, str) for f in fragments):
            raise ReferenceTableError(f"'{key}' has no list of fragments for '{language}' in {markers_path.name}")
        result[key] = [_fold(fragment) for fragment in fragments]
    return result


def match_script_element(name: Any, markers: Dict[str, List[str]]) -> Optional[str]:
    """
    Purpose: Tell whether an element name is one the script judges, and which one.
    Inputs:
        name: Any - the element name as the model or the rubric wrote it.
        markers: Dict[str, List[str]] - from load_markers.
    Outputs:
        Optional[str] - CITATION_IN_TEXT, REFERENCE_PRESENTATION, or None.
    Raises:
        None.
    """
    folded = _fold(name)
    if not folded:
        return None
    for key in SCRIPT_ELEMENT_KEYS:
        if any(fragment and fragment in folded for fragment in markers.get(key, [])):
            return key
    return None


def citation_numbers(body_text: str, max_range_span: int) -> Set[int]:
    """
    Purpose: Collect every reference number cited in the text: [3], [2, 4] and [6-8] (a range is expanded).
    Inputs:
        body_text: str - the report text without its reference list.
        max_range_span: int - the widest range expanded number by number; a wider one keeps its two ends only.
    Outputs:
        Set[int] - the cited numbers.
    Raises:
        None.
    """
    numbers: Set[int] = set()
    for match in BRACKET_RE.finditer(body_text):
        parts = SEPARATOR_RE.split(match.group(1))
        values = parts[0::2]
        marks = parts[1::2]
        ints = [int(value) for value in values]
        numbers.update(ints)
        for index, mark in enumerate(marks):
            if mark in RANGE_MARKS:
                low, high = ints[index], ints[index + 1]
                if 0 < high - low <= max_range_span:
                    numbers.update(range(low, high + 1))
    return numbers


def reference_sentences(sentences: List[str], max_range_span: int) -> Dict[str, List[str]]:
    """
    Purpose: Group the body sentences by the reference numbers they cite ([3], [2, 4], [6-8]).
    Inputs:
        sentences: List[str] - the body sentences (sentence_split.body_sentences).
        max_range_span: int - see citation_numbers.
    Outputs:
        Dict[str, List[str]] - number text to the sentences that cite it.
    Raises:
        None.
    """
    grouped: Dict[str, List[str]] = {}
    for sentence in sentences:
        for number in citation_numbers(sentence, max_range_span):
            grouped.setdefault(str(number), []).append(sentence)
    return grouped


def reference_number(entry_text: str) -> Optional[int]:
    """
    Purpose: Read the number an entry of the reference list starts with ("[3] ..." or "3. ...").
    Inputs:
        entry_text: str - the text of the entry.
    Outputs:
        Optional[int] - the number, None when the entry carries none.
    Raises:
        None.
    """
    match = ENTRY_NUMBER_RE.match(entry_text or "")
    if not match:
        return None
    return int(match.group(1) or match.group(2))


def _bracketed(entry_text: str) -> bool:
    """
    Purpose: Tell whether an entry is numbered with square brackets, as the rubric asks.
    Inputs:
        entry_text: str - the text of the entry.
    Outputs:
        bool - True for "[3] ...".
    Raises:
        None.
    """
    match = ENTRY_NUMBER_RE.match(entry_text or "")
    return bool(match and match.group(1))


def build_table(refs: List[dict], body_text: str, max_range_span: int, min_numbered_share: float = 0.5) -> Dict[str, Any]:
    """
    Purpose: Build the table of the reference list against the text: one row per listed reference with a cited flag.
    Details: When at least min_numbered_share of the entries carry a number, the list is a numbered list and the
        entries without a number are continuations or page artefacts (a picture mark, a running footer): they are
        counted in `artifacts` and left out of the table. Otherwise the list is not numbered and every entry counts.
    Inputs:
        refs: List[dict] - the entries of ugs_text.split_body_and_references (page and text).
        body_text: str - the report text without its reference list.
        max_range_span: int - see citation_numbers.
        min_numbered_share: float - the share of numbered entries that makes the list a numbered list.
    Outputs:
        Dict[str, Any] - rows (index, number, page, bracketed, cited), listed, uncited (numbers listed and never
            cited), unlisted (numbers cited and never listed), unnumbered (entries with no number that count),
            artifacts (entries with no number that do not count) and sites (how many citation brackets the text
            holds). Counts and numbers only, never reference text.
    Raises:
        None.
    """
    cited = citation_numbers(body_text, max_range_span)
    rows = []
    for index, entry in enumerate(refs, start=1):
        number = reference_number(entry["text"])
        rows.append({"index": index, "number": number, "page": entry.get("page"),
                     "bracketed": _bracketed(entry["text"]),
                     "cited": number in cited if number is not None else False})
    numbered = [row for row in rows if row["number"] is not None]
    numbered_list = bool(rows) and len(numbered) / len(rows) >= min_numbered_share and bool(numbered)
    artifacts = len(rows) - len(numbered) if numbered_list else 0
    if numbered_list:
        rows = numbered
    listed_numbers = {row["number"] for row in rows if row["number"] is not None}
    return {
        "rows": rows,
        "listed": len(rows),
        "uncited": [row["number"] for row in rows if row["number"] is not None and not row["cited"]],
        "unlisted": sorted(cited - listed_numbers),
        "unnumbered": sum(1 for row in rows if row["number"] is None),
        "artifacts": artifacts,
        "sites": len(BRACKET_RE.findall(body_text)),
    }


def _verdict(problems: int, total: int, max_share: float) -> str:
    """
    Purpose: Turn a count of problems into present, partial or absent.
    Inputs:
        problems: int - the references or citations at fault.
        total: int - the references and citations judged.
        max_share: float - the largest share of problems that still leaves the element partial.
    Outputs:
        str - "absent" when nothing was judged or the share is above max_share, "present" with no problem, else "partial".
    Raises:
        None.
    """
    if total <= 0:
        return "absent"
    if problems <= 0:
        return "present"
    return "absent" if problems / total > max_share else "partial"


def element_verdicts(pages: List[str], language: str, settings: Dict[str, Any],
                     abbreviations: List[str]) -> Dict[str, Dict[str, Any]]:
    """
    Purpose: Judge the two reference elements of a rubric by script, from the pages of the report.
    Details: citation_in_text counts the listed references the text never cites, the cited numbers the list never
        holds, and the cited references none of whose citations stands in a sentence (sentence_split). reference_presentation counts the citations written after the period of their sentence and the entries
        that are not numbered with brackets. With no reference list found the result is empty, so the model's own
        judgment stands (a missing heading must never read as a missing list).
    Inputs:
        pages: List[str] - the page texts of the report.
        language: str - "fr" or "en", kept for the caller; the placement rule takes its abbreviations from the caller.
        settings: Dict[str, Any] - from load_settings.
        abbreviations: List[str] - the abbreviations ending in a period, from crossref_checks.load_citation_rules.
    Outputs:
        Dict[str, Dict[str, Any]] - per script element key: verdict, problems, total, and the counts behind them.
    Raises:
        None.
    """
    body_text, refs = ugs_text.split_body_and_references(pages)
    if not refs:
        return {}
    share = settings["partial_max_share"]
    table = build_table(refs, body_text, settings["max_range_span"], 1 - share)
    is_caption = crossref_checks.caption_line_test(element_labels.load_markers(crossref_checks.DEFAULT_MARKERS_PATH))
    sentences = sentence_split.body_sentences(body_text, abbreviations, is_caption)
    by_number = reference_sentences(sentences, settings["max_range_span"])
    no_sentence = [row["number"] for row in table["rows"]
                   if row["cited"] and not any(sentence_split.is_adequate(text, settings["min_sentence_words"])
                                               for text in by_number.get(str(row["number"]), []))]
    citation_problems = len(table["uncited"]) + len(table["unlisted"]) + len(no_sentence)
    citation_total = table["listed"] + len(table["unlisted"])
    misplaced = len(crossref_checks.misplaced_citations([body_text], abbreviations))
    presentation_problems = misplaced + table["unnumbered"] + sum(
        1 for row in table["rows"] if row["number"] is not None and not row["bracketed"])
    presentation_total = table["sites"] + table["listed"]
    return {
        CITATION_IN_TEXT: {"verdict": _verdict(citation_problems, citation_total, share),
                           "problems": citation_problems, "total": citation_total,
                           "listed": table["listed"], "uncited": len(table["uncited"]),
                           "unlisted": len(table["unlisted"]), "no_sentence": len(no_sentence)},
        REFERENCE_PRESENTATION: {"verdict": _verdict(presentation_problems, presentation_total, share),
                                 "problems": presentation_problems, "total": presentation_total,
                                 "misplaced": misplaced, "unnumbered": table["unnumbered"]},
    }


def table_document(pages: List[str], settings: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Purpose: Build the document written beside the grade: every reference of the list with its page, its number and
        whether the text cites it, plus the numbers cited and never listed. Numbers, pages and flags only.
    Inputs:
        pages: List[str] - the page texts of the report.
        settings: Dict[str, Any] - from load_settings.
    Outputs:
        Optional[Dict[str, Any]] - the table of build_table, None when no reference list is found.
    Raises:
        None.
    """
    body_text, refs = ugs_text.split_body_and_references(pages)
    if not refs:
        return None
    return build_table(refs, body_text, settings["max_range_span"], 1 - settings["partial_max_share"])
