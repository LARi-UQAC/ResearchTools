# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-07

"""
page_cut - a sentence cut by a page break, completed at the bottom of its page and ignored at the top of the next
(Issue #126, plan 42, owner 2026-12-07).

Pipeline stage: work-ugs-audit, language step. The language step sends each page alone, so a sentence that crosses a
page break reaches the model cut at the end of one page and headless at the top of the next. This module finds those
breaks. For each one it gives the fragment at the top of the next page, up to its first sentence end: the language step
adds it to the end of the page above, so the sentence is judged whole there, and removes it from the top of the next
page, so it is judged once. Nothing here calls a model, and no pattern or number is written in code (R0, R6): they
come from `assets/page_cut.json` and from the `language.cut_*` keys of `assets/ugs_config.json`.
"""
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

import ugs_config

DATA_PATH = Path(__file__).resolve().parent.parent / "assets" / "page_cut.json"
INT_KEYS = {
    "continuation_max_chars": "language.cut_continuation_max_chars",
    "running_edge_lines": "language.cut_running_edge_lines",
    "running_min_pages": "language.cut_running_min_pages",
}
SHARE_KEY = "language.cut_running_share"
PATTERN_KEYS = ("terminal", "structural", "sentence_end")
DIGITS_RE = re.compile(r"\d+")
MARKS_RE = re.compile(r"[|*_#]+")
DIGIT_ONLY_RE = re.compile(r"^\W*\d+\W*$")
LEADING_EMPHASIS_RE = re.compile(r"^[*_\s]+")


def load_settings(config_path: Optional[Path] = None, data_path: Optional[Path] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the settings of the page-cut planner: the numbers of the `language.cut_*` keys and the three line
        patterns of `assets/page_cut.json`.

    Inputs:
        config_path (Path or None): the configuration JSON; None reads ugs_config.default_path().
        data_path (Path or None): the pattern file; None reads assets/page_cut.json.

    Outputs:
        settings (dict): continuation_max_chars, running_edge_lines and running_min_pages (positive whole numbers),
        running_share (a number above 0 and at most 1), and terminal, structural and sentence_end (compiled patterns).

    Raises:
        ValueError: a file is unreadable, a key or a pattern is missing, a number is not of the right kind, or a
            pattern does not compile (R3, the message names the key or the file).
    --------------------------------------------------------------------------
    """
    config_file = ugs_config.default_path() if config_path is None else Path(config_path)
    data_file = DATA_PATH if data_path is None else Path(data_path)
    try:
        config = ugs_config.load(config_file)
        data = json.loads(data_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"a page-cut settings file is unreadable: {exc}") from None
    settings: Dict[str, Any] = {}
    for name, key in INT_KEYS.items():
        value = config.get(key)
        if value is None:
            raise ValueError(f"key '{key}' is missing in {config_file.name}")
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"key '{key}' must be a positive whole number in {config_file.name}")
        settings[name] = value
    share = config.get(SHARE_KEY)
    if share is None:
        raise ValueError(f"key '{SHARE_KEY}' is missing in {config_file.name}")
    if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 < share <= 1:
        raise ValueError(f"key '{SHARE_KEY}' must be a number above 0 and at most 1 in {config_file.name}")
    settings["running_share"] = float(share)
    for key in PATTERN_KEYS:
        pattern = data.get(key) if isinstance(data, dict) else None
        if not isinstance(pattern, str) or not pattern:
            raise ValueError(f"pattern '{key}' is missing in {data_file.name}")
        try:
            settings[key] = re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"pattern '{key}' of {data_file.name} does not compile: {exc}") from None
    return settings


def line_key(line: str) -> str:
    """
    Purpose: The form of a line that is compared across pages: markup marks removed, every number replaced by one sign,
        lower case, spaces collapsed, so the footer of page 7 and the footer of page 8 are the same key.
    Inputs:
        line (str): one line of a page.
    Outputs:
        key (str): the comparable form, empty for a line with no text.
    Raises:
        None.
    """
    text = MARKS_RE.sub(" ", line)
    return " ".join(DIGITS_RE.sub("#", text).casefold().split())


def running_lines(pages: List[str], settings: Dict[str, Any]) -> Set[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find the running headers and footers: the lines at the top or at the bottom of the pages that repeat, digits
        ignored, on a large share of the pages. They belong to no sentence, so they are skipped to find the body of a
        page. Nothing about one report is written in the code: the lines are found by their repetition.

    Inputs:
        pages (List[str]): the page texts.
        settings (dict): the result of load_settings.

    Outputs:
        keys (Set[str]): the line_key of each running line.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    edge = settings["running_edge_lines"]
    counts: Dict[str, int] = {}
    for text in pages:
        lines = [line for line in text.split("\n") if line.strip()]
        found = {line_key(line) for line in lines[:edge] + lines[-edge:]}
        for key in found:
            if key:
                counts[key] = counts.get(key, 0) + 1
    needed = max(settings["running_min_pages"], math.ceil(settings["running_share"] * len(pages)))
    return {key for key, count in counts.items() if count >= needed}


def body_bounds(lines: List[str], running: Set[str]) -> Optional[Tuple[int, int]]:
    """
    Purpose: The index of the first and of the last body line of a page: the first and the last lines that are not blank,
        not a running line and not a bare page number.
    Inputs:
        lines (List[str]): the page split on newlines, blank lines kept so the indexes are those of the page text.
        running (Set[str]): the result of running_lines.
    Outputs:
        bounds (tuple or None): (first, last) indexes, None when the page has no body line.
    Raises:
        None.
    """
    def is_body(line: str) -> bool:
        return bool(line.strip()) and line_key(line) not in running and not DIGIT_ONLY_RE.match(line.strip())

    body = [index for index, line in enumerate(lines) if is_body(line)]
    return (body[0], body[-1]) if body else None


def _fragment(first: str, settings: Dict[str, Any]) -> str:
    """The start of a line up to its first sentence end, cut at a word when it runs past the configured size."""
    found = settings["sentence_end"].search(first)
    fragment = first[:found.end()] if found else first
    cap = settings["continuation_max_chars"]
    if len(fragment) > cap:
        fragment = fragment[:cap]
        fragment = fragment.rsplit(None, 1)[0] if any(char.isspace() for char in fragment) else fragment
    return fragment.strip()


def _is_open(last: str, settings: Dict[str, Any]) -> bool:
    """True when a body line is prose that stops with no sentence end: not a heading, a table row, a figure or an item."""
    return not settings["structural"].match(last) and not settings["terminal"].search(last)


def _is_continuation(first: str, settings: Dict[str, Any]) -> bool:
    """True when a body line goes on with a sentence: prose that does not start with a capital letter."""
    if settings["structural"].match(first):
        return False
    text = LEADING_EMPHASIS_RE.sub("", first)
    return bool(text) and not (text[0].isalpha() and text[0].isupper())


def plan_cuts(pages: List[str], settings: Dict[str, Any], skip_pages: FrozenSet[int] = frozenset()) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        For each page, say what to add at the end of its body and what to remove from the top of its body so that a
        sentence cut by a page break is judged whole, once.

    Details:
        A break between page N and page N+1 is a cut when the last body line of N is prose with no sentence end and the
        first body line of N+1 is prose that does not start with a capital letter. The fragment is the start of that
        first line up to its first sentence end, at most `continuation_max_chars`. The same string is added to page N
        (`append`) and dropped from page N+1 (`drop`), so the two pages always agree. A blank page, a page of mode none
        and a page that is only running lines take no part in a cut.

    Inputs:
        pages (List[str]): the page texts, the first one being page 1.
        settings (dict): the result of load_settings.
        skip_pages (FrozenSet[int]): the 1-based pages that are never judged (mode none), on either side of a cut.

    Outputs:
        cuts (List[dict]): one per page, with append, append_line, drop and drop_line; the text is "" and the line None
        when the page has nothing to add or to drop. The lines are indexes of the page split on newlines.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    cuts: List[Dict[str, Any]] = [{"append": "", "append_line": None, "drop": "", "drop_line": None} for _ in pages]
    running = running_lines(pages, settings)
    split = [text.split("\n") for text in pages]
    bounds = [body_bounds(lines, running) for lines in split]
    for index in range(len(pages) - 1):
        if (index + 1) in skip_pages or (index + 2) in skip_pages:
            continue
        here, there = bounds[index], bounds[index + 1]
        if here is None or there is None:
            continue
        last = split[index][here[1]].strip()
        first = split[index + 1][there[0]].strip()
        if not (_is_open(last, settings) and _is_continuation(first, settings)):
            continue
        fragment = _fragment(first, settings)
        if not fragment:
            continue
        cuts[index].update(append=fragment, append_line=here[1])
        cuts[index + 1].update(drop=fragment, drop_line=there[0])
    return cuts


def apply_cut(page_text: str, cut: Dict[str, Any]) -> Tuple[str, str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the text of a page as the language step sends it: the fragment that opens the page removed, and the
        fragment that completes its last sentence added after its last body line, above any footer.

    Inputs:
        page_text (str): the page text.
        cut (dict): the entry of this page in the result of plan_cuts.

    Outputs:
        result (tuple): (text sent to the model, text that was added at the end of the body, "" when none). A page with
        no cut comes back byte for byte.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if not cut["drop"] and not cut["append"]:
        return page_text, ""
    lines = page_text.split("\n")
    if cut["drop"]:
        stripped = lines[cut["drop_line"]].lstrip()
        if stripped.startswith(cut["drop"]):
            lines[cut["drop_line"]] = stripped[len(cut["drop"]):].lstrip()
    if cut["append"]:
        joined = lines[cut["append_line"]].rstrip() + " " + cut["append"]
        lines[cut["append_line"]] = joined.lstrip()
    return "\n".join(lines), cut["append"]
