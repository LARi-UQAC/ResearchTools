# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
citation_table - the validation of every citation of a report: references, figures and tables (2026-12-08, owner
order after R01 item I11).

One calculation serves the three kinds. Each listed reference and each titled figure or table must be cited in the
text, and at least one of its citations must stand in a sentence, whichever it is (sentence_split). The result is a
document of numbers and flags, never text of the report, written beside the grade and printed in the annex as one
validation table per kind. Stage: assembly (ugs_assemble) and annex (pdf_annex).
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import crossref_checks
import reference_table
import sentence_split
import ugs_config
import ugs_text

MIN_WORDS_KEY = "checks.min_sentence_words"
KIND_REFERENCE = "reference"
KIND_FIGURE = "figure"
KIND_TABLE = "table"
KINDS = (KIND_REFERENCE, KIND_FIGURE, KIND_TABLE)
TEXT_YES = "yes"
TEXT_UNCLEAR = "unclear"
TEXT_NO = "no"


class CitationTableError(ValueError):
    """Raised when the setting of the minimum of words is missing or malformed (R3)."""


def load_min_words(path: Optional[Path] = None) -> int:
    """
    Purpose: Read the minimum of words that makes a text a sentence (checks.min_sentence_words).
    Inputs:
        path: Optional[Path] - the configuration file; None means assets/ugs_config.json.
    Outputs:
        int - the minimum, at least 1.
    Raises:
        CitationTableError: the file is unreadable, the key is missing or its value is not a positive integer.
    """
    config_path = Path(path) if path is not None else ugs_config.default_path()
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CitationTableError(f"cannot read {config_path.name}: {exc}") from None
    entry = raw.get(MIN_WORDS_KEY) if isinstance(raw, dict) else None
    value = entry.get("value") if isinstance(entry, dict) else None
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise CitationTableError(f"{MIN_WORDS_KEY} must be a positive integer in {config_path.name}")
    return value


def _number_text(number: Any) -> str:
    """
    Purpose: Write a figure or table number as text: (2, 1) gives "2.1".
    Inputs:
        number: Any - a tuple of integers.
    Outputs:
        str - the number, dots between the parts.
    Raises:
        None.
    """
    return ".".join(str(part) for part in number)


def _rows(numbers: List[str], sentences_by_number: Dict[str, List[str]], min_words: int,
          model: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """
    Purpose: Build the rows of one kind: for each number, how many sentences cite it and whether its text is adequate.
    Details: text is "yes" when one citing sentence is a sentence (whichever it is). Otherwise it is "unclear": the
        script cannot tell a text that presents the element without its number ("the figure below") from no text at
        all. "no" is reserved for the local model (owner, 2026-12-08): it is written only when the model judged a
        complete absence (verdict fail), and the model's pass makes it "yes". Any other model answer is ignored.
    Inputs:
        numbers: List[str] - the numbers to validate, in document order, each once.
        sentences_by_number: Dict[str, List[str]] - the sentences that cite each number.
        min_words: int - the minimum of words of a sentence.
        model: Optional[Dict[str, str]] - the model verdict per number (pass or fail), None for the references.
    Outputs:
        List[Dict[str, Any]] - {"number", "count", "text" (yes, unclear or no), "adequate" (text is yes)}; no text.
    Raises:
        None.
    """
    rows = []
    for number in numbers:
        citing = sentences_by_number.get(number, [])
        if any(sentence_split.is_adequate(sentence, min_words) for sentence in citing):
            text = TEXT_YES
        else:
            verdict = (model or {}).get(number)
            text = TEXT_YES if verdict == "pass" else TEXT_NO if verdict == "fail" else TEXT_UNCLEAR
        rows.append({"number": number, "count": len(citing), "text": text, "adequate": text == TEXT_YES})
    return rows


def _element_sentences(sentences: List[str], prefixes: List[str], max_number: int) -> Dict[str, List[str]]:
    """
    Purpose: Group the sentences by the figure or table numbers they cite.
    Inputs:
        sentences: List[str] - the body sentences.
        prefixes: List[str] - the marker words of the kind.
        max_number: int - the ceiling of crossref_checks.parse_number.
    Outputs:
        Dict[str, List[str]] - number text to the sentences that cite it, each sentence once per number.
    Raises:
        None.
    """
    pattern = crossref_checks._citation_pattern(prefixes)
    grouped: Dict[str, List[str]] = {}
    for sentence in sentences:
        seen = set()
        for match in pattern.finditer(sentence):
            number = crossref_checks.parse_number(match.group(1), max_number)
            if number is None:
                continue
            key = _number_text(number)
            if key not in seen:
                seen.add(key)
                grouped.setdefault(key, []).append(sentence)
    return grouped


def build(pages: List[str], elements: List[Dict[str, Any]], markers: Dict[str, Any], abbreviations: List[str],
          min_words: int, settings: Dict[str, Any], model: Optional[Dict[str, Dict[str, str]]] = None) -> Dict[str, Any]:
    """
    Purpose: Validate every citation of a report: each listed reference, each titled figure and each titled table.
    Details: `pages` are the prepared pages (crossref_checks.prepared_pages): excluded pages removed and titles
        stripped. The reference list is cut off the body first, so its own brackets are never citations. A kind with
        nothing to validate has no rows. all_adequate is None when no kind has a row, False as soon as one row is not
        cited, has no adequate sentence, or a cited reference number is missing from the list.
    Inputs:
        pages: List[str] - the prepared page texts.
        elements: List[Dict[str, Any]] - the element records, for the figure and table titles.
        markers: Dict[str, Any] - element_labels.load_markers.
        abbreviations: List[str] - the abbreviations ending in a period.
        min_words: int - the minimum of words of a sentence.
        settings: Dict[str, Any] - partial_max_share and max_range_span (reference_table.load_settings) and max_number.
        model: Optional[Dict[str, Dict[str, str]]] - the model verdict (pass or fail) per figure and table number, from
            the figures step; None when there is none.
    Outputs:
        Dict[str, Any] - min_words, kinds (per kind: rows, and unlisted for the references), all_adequate (True when
            every row is yes) and answer (yes, no or unclear; None with nothing to validate). Numbers and flags only,
            never text of the report.
    Raises:
        crossref_checks.CrossrefConfigError: a marker list is missing.
    """
    body_text, refs = ugs_text.split_body_and_references(pages)
    is_caption = crossref_checks.caption_line_test(markers)
    sentences = sentence_split.body_sentences(body_text, abbreviations, is_caption)
    span = settings["max_range_span"]
    max_number = settings["max_number"]

    # A reference may be cited in a caption or in a table cell: those units count for the references only.
    units = sentence_split.body_sentences(body_text, abbreviations, None, keep_table_cells=True)
    by_reference = reference_table.reference_sentences(units, span)
    table = reference_table.build_table(refs, body_text, span, 1 - settings["partial_max_share"]) if refs else None
    reference_numbers = [str(row["number"]) for row in table["rows"] if row["number"] is not None] if table else []
    reference_numbers = list(dict.fromkeys(reference_numbers))
    unlisted = sorted({n for n in by_reference if n not in set(reference_numbers)}, key=int) if table else []
    kinds: Dict[str, Dict[str, Any]] = {
        KIND_REFERENCE: {"rows": _rows(reference_numbers, by_reference, min_words), "unlisted": unlisted}}

    for kind, element_type, prefix_key in ((KIND_FIGURE, crossref_checks.ELEMENT_FIGURE, "figure"),
                                           (KIND_TABLE, crossref_checks.ELEMENT_TABLE, "table")):
        prefixes = crossref_checks._marker_list(markers, element_type)
        numbers = [_number_text(n) for n in crossref_checks._title_numbers(elements, element_type, prefixes, max_number)]
        numbers = list(dict.fromkeys(numbers))
        kinds[kind] = {"rows": _rows(numbers, _element_sentences(sentences, prefixes, max_number), min_words,
                                     (model or {}).get(kind)),
                       "unlisted": []}

    all_rows = [row for kind in KINDS for row in kinds[kind]["rows"]]
    if not all_rows and not unlisted:
        verdict: Optional[bool] = None
        answer: Optional[str] = None
    else:
        verdict = all(row["text"] == TEXT_YES for row in all_rows) and not unlisted
        answer = (TEXT_NO if any(row["text"] == TEXT_NO for row in all_rows)
                  else TEXT_YES if verdict else TEXT_UNCLEAR)
    return {"min_words": min_words, "kinds": kinds, "all_adequate": verdict, "answer": answer}
