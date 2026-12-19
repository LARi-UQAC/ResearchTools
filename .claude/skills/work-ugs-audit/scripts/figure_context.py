# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
figure_context - every passage of a report that cites a figure, a table or an equation, with the text around it (Issue
#126, plan 44 Tasks 2b to 2d, owner 2026-12-07 to 2026-12-10).

The review of an element compares what it shows with what the text says about it, so the model needs all the places where
the report cites it, not the first one (ugs_figures.citing_text returns the first only). A passage is a blank-line paragraph
with its page. A short paragraph (a lead-in) takes the paragraph before it. The citation forms are the printed number,
a list ("Figures 3 and 4", "Figures 3, 4 and 7") and a range ("Figures 3 to 5"). A caption line and the pages before the
body (the contents and the lists of figures, tables) are never a citation. A phrase that points to the element below
("the table below") has no number: it is given to the n-th element of its page. For an equation the paragraph before it and
the paragraph after it (where its variables are defined) are returned too. Pure functions over the page texts, no model.
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCRIPTS_DIR = Path(__file__).resolve().parent
CONTEXT_PATH = SCRIPTS_DIR.parent / "assets" / "figure_context.json"
MARKERS_PATH = SCRIPTS_DIR.parent.parent / "figure-review" / "assets" / "element_markers.json"
KIND_FIGURE, KIND_TABLE, KIND_EQUATION = "figure", "table", "equation"
KINDS = (KIND_FIGURE, KIND_TABLE, KIND_EQUATION)
CAPTION_SEPARATORS = r"[:\-–.]"
EQUATION_LINE_RE = re.compile(r"^\[equation p(\d+) #(\d+)\]")


class FigureContextError(ValueError):
    """Raised when the words file is missing or malformed, or the kind is unknown (named, R3)."""


def load_words(kind: str, context_path: Path = CONTEXT_PATH, markers_path: Path = MARKERS_PATH) -> Dict[str, List[str]]:
    """
    Purpose: Read the words that cite one kind of element, longest first, and the words that point below.
    Inputs:
        kind (str): `figure`, `table` or `equation`.
        context_path (Path): assets/figure_context.json.
        markers_path (Path): figure-review's element_markers.json (the figure and table words).
    Outputs:
        Dict[str, List[str]]: `prefixes` (the words that name the element), `below` and `above` (pointing words).
    Raises:
        FigureContextError: the kind is unknown, a file is unreadable or a key is missing.
    """
    if kind not in KINDS:
        raise FigureContextError(f"unknown kind {kind!r}, expected one of {KINDS}")
    try:
        context = json.loads(Path(context_path).read_text(encoding="utf-8"))
        markers = json.loads(Path(markers_path).read_text(encoding="utf-8"))
        key = "equation_prefixes" if kind == KIND_EQUATION else f"{kind}_prefixes"
        prefixes = (context if kind == KIND_EQUATION else markers)[key]
        return {"prefixes": sorted((str(word) for word in prefixes), key=len, reverse=True),
                "below": sorted(context["below_words"], key=len, reverse=True), "above": list(context["above_words"]),
                "and": list(context["and_words"]), "range": list(context["range_words"]),
                "plural": list(context["plural_suffixes"])}
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        raise FigureContextError(f"cannot read the words of {kind}: {exc!r}") from exc


def _expand(text: str, words: Dict[str, List[str]]) -> List[str]:
    """
    Purpose: Read the numbers cited after a marker word: one number, a list or a range, as printed ("2", "2.1").
    Inputs:
        text (str): the text after the marker word, for example "3 and 4" or "3 to 5".
        words (dict): load_words.
    Outputs:
        List[str]: the numbers cited, a range expanded between two whole numbers.
    """
    separators = "|".join(re.escape(word) for word in words["and"] + words["range"])
    parts = re.split(rf"\s*(?:{separators})\s*|\s+(?={'|'.join(re.escape(w) for w in words['and'] + words['range'])})", text)
    return [part for part in parts if part]


def cited_numbers(paragraph: str, words: Dict[str, List[str]]) -> List[str]:
    """
    Purpose: List every number a paragraph cites for one kind: "Figure 3", "Figures 3 and 4", "Figures 3, 4 and 7",
        "Figures 3 to 5" (a range between two whole numbers is expanded).
    Inputs:
        paragraph (str): a blank-line paragraph.
        words (dict): load_words for the kind.
    Outputs:
        List[str]: the numbers in order of appearance, without duplicates.
    """
    prefixes = "|".join(re.escape(word) for word in words["prefixes"])
    plural = "|".join(re.escape(s) for s in words["plural"])
    word_list = "|".join(re.escape(w) for w in words["and"] + words["range"])
    number = r"\d+(?:\.\d+)*"
    pattern = re.compile(rf"\b(?:{prefixes})(?:{plural})?\s*\(?\s*(?P<run>{number}(?:\s*(?:{word_list})\s*{number})*)\s*\)?", re.IGNORECASE)
    found: List[str] = []
    for match in pattern.finditer(paragraph):
        tokens = re.findall(rf"{number}|(?:{word_list})", match.group("run"))
        index = 0
        while index < len(tokens):
            token = tokens[index]
            if re.fullmatch(number, token):
                if index + 2 < len(tokens) + 0 and tokens[index + 1] in words["range"] and re.fullmatch(number, tokens[index + 2] if index + 2 < len(tokens) else ""):
                    low, high = token, tokens[index + 2]
                    if low.isdigit() and high.isdigit() and int(low) < int(high):
                        found.extend(str(n) for n in range(int(low), int(high) + 1))
                        index += 3
                        continue
                found.append(token)
            index += 1
    seen: List[str] = []
    for item in found:
        if item not in seen:
            seen.append(item)
    return seen


def _is_caption(line: str, words: Dict[str, List[str]]) -> bool:
    """A caption line opens with a marker word and a number, then a colon, a hyphen, an en dash or a period."""
    prefixes = "|".join(re.escape(word) for word in words["prefixes"])
    return bool(re.match(rf"^(?:{prefixes})\s*\d+(?:\.\d+)*\s*{CAPTION_SEPARATORS}", line.strip().lstrip("*_# "), re.IGNORECASE))


def _paragraphs(page_text: str, words: Dict[str, List[str]]) -> List[str]:
    """The running paragraphs of a page: the caption lines, the table rows, the headings and the picture marks removed."""
    kept = []
    for paragraph in page_text.split("\n\n"):
        lines = [line for line in paragraph.splitlines()
                 if line.strip() and not line.strip().startswith(("|", "#", "**==>", "==>")) and not _is_caption(line, words)]
        if lines:
            kept.append("\n".join(lines).strip())
    return kept


def _word_count(text: str) -> int:
    """The number of words of a text."""
    return len(re.findall(r"\w+", text))


def citing_passages(pages: Sequence[str], kind: str, number: Any, first_page: int = 1, own_page: Optional[int] = None,
                    rank_on_page: int = 0, min_words: int = 10, context_path: Path = CONTEXT_PATH,
                    markers_path: Path = MARKERS_PATH) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Return every passage of the report that cites one element, in document order: the paragraph with its page, and the
        paragraph before it when the citing paragraph is only a short lead-in.

    Details:
        The pages before `first_page` (the contents and the lists of figures and tables) are never searched. A caption
        is never a citation. A paragraph that names the kind with a pointing word ("below", "ci-dessous") and no number is
        given to the element at `rank_on_page` among those of its kind on `own_page`, counted from 0, so "the table
        below" is not read as the citation of every table.

    Inputs:
        pages (Sequence[str]): the page texts.
        kind (str): `figure`, `table` or `equation`.
        number (Any): the number printed in the title of the element, for example 3 or "2.1".
        first_page (int): the first page searched, 1-based.
        own_page (int | None): the page of the element, to resolve the pointing words; None leaves them out.
        rank_on_page (int): the rank of the element among the elements of its kind on its page, from 0.
        min_words (int): a citing paragraph with fewer words takes the paragraph before it (review.citation_min_words).
        context_path, markers_path (Path): the words files.

    Outputs:
        List[Dict[str, Any]]: per passage `page`, `text` and `lead_in` (the paragraph before, "" when none), `pointing`
        True for a phrase resolved from a pointing word; an empty list when the element is cited nowhere.

    Raises:
        FigureContextError: an unknown kind or an unreadable words file.
    --------------------------------------------------------------------------
    """
    words = load_words(kind, context_path, markers_path)
    target = str(number)
    below = "|".join(re.escape(word) for word in words["below"])
    prefixes = "|".join(re.escape(word) for word in words["prefixes"])
    pointing = re.compile(rf"\b(?:{prefixes})s?\b[^.\n]{{0,40}}\b(?:{below})\b|\b(?:{below})\b[^.\n]{{0,40}}\b(?:{prefixes})s?\b", re.IGNORECASE)
    passages: List[Dict[str, Any]] = []
    own_pointing: List[Dict[str, Any]] = []
    for page_number, text in enumerate(pages, start=1):
        if page_number < max(first_page, 1):
            continue
        paragraphs = _paragraphs(text, words)
        for index, paragraph in enumerate(paragraphs):
            lead_in = paragraphs[index - 1] if index > 0 and _word_count(paragraph) < min_words else ""
            if target in cited_numbers(paragraph, words):
                passages.append({"page": page_number, "text": paragraph, "lead_in": lead_in, "pointing": False})
            elif own_page == page_number and not cited_numbers(paragraph, words) and pointing.search(paragraph):
                own_pointing.append({"page": page_number, "text": paragraph, "lead_in": lead_in, "pointing": True})
    if own_pointing:
        passages.append(own_pointing[min(rank_on_page, len(own_pointing) - 1)])
    return sorted(passages, key=lambda p: p["page"])


def equation_neighbours(pages: Sequence[str], page: int, index: int) -> Dict[str, str]:
    """
    Purpose: Give the paragraph before an equation line and the one after it (where its variables are defined), from the
        `[equation p<N> #<k>]` line the equation step wrote into the page text.
    Inputs:
        pages (Sequence[str]): the page texts.
        page (int): the 1-based page of the equation.
        index (int): the number of the equation on its page, from 1.
    Outputs:
        Dict[str, str]: `before` and `after`, "" when there is none (the equation opens or ends the page), and `line` the
        equation line itself; all "" when the equation line is not found.
    """
    empty = {"before": "", "after": "", "line": ""}
    if not 1 <= page <= len(pages):
        return empty
    paragraphs = pages[page - 1].split("\n\n")
    for position, paragraph in enumerate(paragraphs):
        for line in paragraph.splitlines():
            match = EQUATION_LINE_RE.match(line.strip())
            if match and int(match.group(1)) == page and int(match.group(2)) == index:
                before = next((p.strip() for p in reversed(paragraphs[:position]) if p.strip() and not EQUATION_LINE_RE.match(p.strip())), "")
                after = next((p.strip() for p in paragraphs[position + 1:] if p.strip() and not EQUATION_LINE_RE.match(p.strip())), "")
                return {"before": before, "after": after, "line": line.strip()}
    return empty
