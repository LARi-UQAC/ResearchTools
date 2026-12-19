# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
review_checks - which checks of the technical review apply to a part of a report, their instructions, and the cut of a
section into chunks (Issue #126, plan 44 Task 1, owner 2026-12-07).

The owner's sequence is data (assets/review_checks.json): equations, figures, theory, numerical values, simulation results,
general comments on the technical coherence, project management. A script, not the model, decides which of them apply to a
chunk of pages, from patterns on its text and from the kinds of the elements (elements.json) on its pages, so only the
instructions that apply go into the prompt, in the owner's order. A section too large for the window is cut at its own
sub-headings, never in the middle of a subsection. Pure functions, no model, no clock. Stage: review (ugs_review).
"""

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

CHECKS_PATH = Path(__file__).resolve().parent.parent / "assets" / "review_checks.json"
LANGUAGES = ("fr", "en")
SCOPE_CHUNK, SCOPE_FIGURE = "chunk", "figure"


class ReviewChecksError(ValueError):
    """Raised when the checks file is missing or malformed, or a section cannot be cut to fit (named)."""


class SectionTooLarge(ReviewChecksError):
    """Raised when a part of a section that has no sub-heading inside does not fit the window; the pages are named."""

    def __init__(self, pages: List[int]):
        """Purpose: Name the pages. Inputs: pages (List[int]) - the pages of the part that does not fit."""
        super().__init__(f"pages {pages[0]}-{pages[-1]} have no sub-heading to cut at and do not fit the window")
        self.pages = list(pages)


def load_checks(path: Path = CHECKS_PATH) -> List[Dict[str, Any]]:
    """
    Purpose: Read and validate the checks of the review (data, R0 and R6), in the owner's order.
    Inputs:
        path (Path): assets/review_checks.json by default.
    Outputs:
        List[Dict[str, Any]]: the checks sorted by `order`, each with id, order, scope, compiled `regexes`, element_kinds,
        always and the instruction text in both languages.
    Raises:
        ReviewChecksError: the file is unreadable, a check misses a key, an id is repeated, a pattern does not compile or an
            instruction lacks a language (the check and the key are named, R3).
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReviewChecksError(f"cannot read {Path(path).name}: {exc}") from exc
    checks = data.get("checks") if isinstance(data, dict) else None
    if not isinstance(checks, list) or not checks:
        raise ReviewChecksError(f"missing key 'checks' in {Path(path).name}")
    seen, loaded = set(), []
    for check in checks:
        name = check.get("id", "?") if isinstance(check, dict) else "?"
        for key in ("id", "order", "scope", "patterns", "element_kinds", "instruction"):
            if not isinstance(check, dict) or key not in check:
                raise ReviewChecksError(f"check {name}: missing key '{key}' in {Path(path).name}")
        if check["id"] in seen:
            raise ReviewChecksError(f"check {name}: the id is repeated")
        seen.add(check["id"])
        for language in LANGUAGES:
            if not isinstance(check["instruction"].get(language), str) or not check["instruction"][language].strip():
                raise ReviewChecksError(f"check {name}: the instruction has no '{language}' text")
        try:
            regexes = [re.compile(pattern, re.IGNORECASE) for pattern in check["patterns"]]
        except re.error as exc:
            raise ReviewChecksError(f"check {name}: a pattern does not compile ({exc})") from exc
        loaded.append(dict(check, regexes=regexes, always=bool(check.get("always"))))
    return sorted(loaded, key=lambda check: check["order"])


def applicable_checks(text: str, element_kinds: Sequence[str], checks: List[Dict[str, Any]],
                      scope: str = SCOPE_CHUNK) -> List[Dict[str, Any]]:
    """
    Purpose: Choose the checks that apply to a chunk of pages, in the owner's order.
    Details: A check applies when it is `always`, or a pattern matches the text, or one of the kinds of the elements on the
        pages is one of its `element_kinds`. Only the checks of the asked scope are returned (a figure is reviewed apart).
    Inputs:
        text (str): the text of the chunk.
        element_kinds (Sequence[str]): the kinds of the figures, tables and equations on the chunk pages (elements.json).
        checks (List[dict]): load_checks.
        scope (str): `chunk` for the text prompt, `figure` for the figure prompt.
    Outputs:
        List[dict]: the applicable checks in order.
    """
    kinds = set(element_kinds)
    chosen = []
    for check in checks:
        if scope not in check["scope"]:
            continue
        if check["always"] or any(regex.search(text) for regex in check["regexes"]) or kinds & set(check["element_kinds"]):
            chosen.append(check)
    return chosen


def instructions_text(checks: List[Dict[str, Any]], language: str) -> str:
    """
    Purpose: Write the instructions of the chosen checks as the model reads them, numbered in the owner's order.
    Inputs:
        checks (List[dict]): the chosen checks.
        language (str): `fr` or `en`.
    Outputs:
        str: one numbered line per check.
    Raises:
        ReviewChecksError: the language is neither fr nor en.
    """
    if language not in LANGUAGES:
        raise ReviewChecksError(f"the language must be one of {LANGUAGES}, not {language!r}")
    return "\n".join(f"{number}. {check['instruction'][language]}" for number, check in enumerate(checks, start=1))


def cut_chunks(section_pages: Sequence[int], headings: Sequence[Dict[str, Any]], start_depth: int,
               fits: Callable[[List[int]], bool]) -> List[List[int]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Cut the pages of a section into chunks that fit the window, at the pages where one of its sub-headings starts and
        never in the middle of a subsection.

    Details:
        The units are the runs of consecutive pages between the pages that open a sub-heading (a heading deeper than the
        section's own, on a page of the section after its first page). Consecutive units are packed greedily while the
        chunk fits. A section that fits whole is one chunk. A unit that does not fit alone has no sub-heading to cut at.

    Inputs:
        section_pages (Sequence[int]): the pages of the section, ascending.
        headings (Sequence[dict]): the heading map (ugs_sections.build_headings), each with page and depth.
        start_depth (int): the depth of the heading that opens the section.
        fits (Callable): fits(pages) -> True when the chunk of these pages fits the window budget (the caller counts the
            tokens with its own counter and prompt overhead).

    Outputs:
        List[List[int]]: the chunks, each a list of consecutive pages, together all the pages of the section once.

    Raises:
        SectionTooLarge: a unit with no sub-heading inside does not fit; its pages are named.
    --------------------------------------------------------------------------
    """
    pages = sorted(set(section_pages))
    if not pages:
        return []
    if fits(pages):
        return [pages]
    starts = {h["page"] for h in headings if h["depth"] > start_depth and h["page"] in pages and h["page"] != pages[0]}
    units: List[List[int]] = []
    for page in pages:
        if not units or page in starts or page != units[-1][-1] + 1:  # a gap between ranges also opens a unit
            units.append([page])
        else:
            units[-1].append(page)
    chunks: List[List[int]] = []
    for unit in units:
        if not fits(unit):
            raise SectionTooLarge(unit)
        if chunks and fits(chunks[-1] + unit):
            chunks[-1] = chunks[-1] + unit
        else:
            chunks.append(list(unit))
    return chunks
