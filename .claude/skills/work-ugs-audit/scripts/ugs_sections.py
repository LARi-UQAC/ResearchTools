# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-07

"""
ugs_sections - the sections of a report and the section of each rubric item (Issue #126, plan 37).

Pipeline stage: work-ugs-audit, before the grade step. The headings of the page files give the map of the report, each
with its depth (from its numbering) and so its natural end. One model call per rubric item names the heading or headings
that open the section of the item, and the code turns that choice into the exact pages of the section. The grader and the auditor then see those pages and no other, and the note of an
item is placed on the title of its section (owner, 2026-12-07). Nothing here reads the text of a page except its
headings, and no model tag is named (R2).
"""
import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ugs_bridge import NotRun
from ugs_config import default_path
from ugs_text import StepContext, fill

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
HEADINGS_FILE = Path(__file__).resolve().parent.parent / "assets" / "section_headings.json"
TEXT_CHARS_KEY = "sections.item_text_chars"
SNIPPET_CHARS_KEY = "sections.heading_text_chars"
PAGES_CHARS_KEY = "sections.uncovered_text_chars"
HOW_TEXT = "text"  # no heading of its own: the pages were found from the text of the report, and may be shared
HOW_WHOLE = "whole_report"  # no section found and no owner to ask: the item is read on every content page
HOW_CONTENT = "content"  # the pages were given to the item by what their text is about, with no heading
SUBTITLE_RE = re.compile(r"^#{2,6}\s+(.+?)\s*$", re.M)
END = "END"
STATUS_OK = "ok"
STATUS_NOT_FOUND = "section_not_found"
STATUS_CONFLICT = "section_conflict"
STATUS_INVALID = "section_invalid"
MATCH_CLOSE = "close"
MATCH_WEAK = "weak"
HOW_TITLE, HOW_MODEL, HOW_SIMILAR, HOW_USER = "title", "model", "similar", "user"
LIST_SEPARATOR = ","
NONE_WORD = "none"
CUT_MARK = "[...]"  # in the text of a boundary page: the part of the page outside the section is left out
PAGE_TOKEN_RE = re.compile(r"^[pP]?(\d+)(?:-(\d+))?$")  # an owner assignment by pages: p7, 7, p7-12
EMPHASIS_RE = re.compile(r"[*_`]+")
# A number part has one or two digits: a title that opens with a year or a quantity (2024 Rapport...) has no number.
NUMBER_RE = re.compile(r"^(\d{1,2}(?:\.\d{1,2})*)\.?(?:\s|$)")
PAREN_OPEN_RE = re.compile(r"\(\s+")
PAREN_CLOSE_RE = re.compile(r"\s+\)")


def read_settings(path: Optional[Path] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the settings of the locate step: the characters of each item shown to the model, the patterns of the
        headings that are not sections and the patterns of the unnumbered headings that open a part by themselves.

    Inputs:
        path (Path or None): the configuration JSON; None reads ugs_config.default_path(). The patterns always come
            from assets/section_headings.json.

    Outputs:
        settings (dict): item_text_chars (a positive int), not_section_patterns and top_level_patterns (lists of compiled
        patterns).

    Raises:
        ValueError: when a file is unreadable, the key is absent or not a positive whole number, or a pattern does not
            compile (R3, the message names the key or the file).
    --------------------------------------------------------------------------
    """
    config_path = default_path() if path is None else Path(path)
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
        data = json.loads(HEADINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"a locate settings file is unreadable: {exc}") from None
    numbers: Dict[str, int] = {}
    for key in (TEXT_CHARS_KEY, SNIPPET_CHARS_KEY, PAGES_CHARS_KEY):
        entry = raw.get(key) if isinstance(raw, dict) else None
        found = entry.get("value") if isinstance(entry, dict) else None
        if isinstance(found, bool) or not isinstance(found, int) or found <= 0:
            raise ValueError(f"key '{key}' is missing or not a positive whole number in {config_path.name}")
        numbers[key] = found
    value = numbers[TEXT_CHARS_KEY]
    compiled: Dict[str, List[Any]] = {}
    for key in ("not_section_patterns", "top_level_patterns"):
        patterns = data.get(key) if isinstance(data, dict) else None
        if not isinstance(patterns, list) or not patterns:
            raise ValueError(f"'{key}' is missing in {HEADINGS_FILE.name}")
        try:
            compiled[key] = [re.compile(pattern, re.IGNORECASE) for pattern in patterns]
        except re.error as exc:
            raise ValueError(f"a pattern of {HEADINGS_FILE.name} does not compile: {exc}") from None
    return {"item_text_chars": value, "heading_text_chars": numbers[SNIPPET_CHARS_KEY],
            "uncovered_text_chars": numbers[PAGES_CHARS_KEY], **compiled}


def build_headings(pages: List[str], settings: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        List the section headings of a report in document order: every markdown heading of every page, except the
        ones that name an extracted table or a figure or table caption.

    Inputs:
        pages (List[str]): the page texts, the first one being page 1.
        settings (dict or None): the result of read_settings; None reads it.

    Outputs:
        headings (List[dict]): one dict per heading with id (S01, S02, ...), page (1-based), line (index in the page),
        level (the number of # marks), depth (see _assign_depths), title (emphasis marks removed), first_on_page
        (True when it is the first non-empty line of its page) and snippet (the start of the first text line under the
        heading, `sections.heading_text_chars` characters, emphasis marks removed, "" when there is none).

    Raises:
        ValueError: as read_settings.
    --------------------------------------------------------------------------
    """
    settings = read_settings() if settings is None else settings
    headings: List[Dict[str, Any]] = []
    for number, text in enumerate(pages, start=1):
        lines = text.split("\n")
        first = next((index for index, line in enumerate(lines) if line.strip()), None)
        for index, line in enumerate(lines):
            match = HEADING_RE.match(line)
            if not match:
                continue
            title = " ".join(EMPHASIS_RE.sub("", match.group(2)).split())
            title = PAREN_CLOSE_RE.sub(")", PAREN_OPEN_RE.sub("(", title))
            if not title or any(pattern.search(title) for pattern in settings["not_section_patterns"]):
                continue
            next_line = next((line for line in lines[index + 1:] if line.strip()), "")
            following = "" if HEADING_RE.match(next_line) else next_line  # a heading right after has no text of its own
            snippet = " ".join(EMPHASIS_RE.sub("", following).split())[:settings["heading_text_chars"]]
            headings.append({"id": "S%02d" % (len(headings) + 1), "page": number, "line": index,
                             "level": len(match.group(1)), "title": title, "first_on_page": index == first,
                             "snippet": snippet})
    _assign_depths(headings, settings)
    return headings


def _assign_depths(headings: List[Dict[str, Any]], settings: Dict[str, Any]) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give each heading a depth, so the natural end of a section is the next heading of the same or a shallower depth.

    Details:
        A numbered heading has as many levels as its number has parts (3.1.2 is 3), except a single number that does not
        go beyond the last chapter number, which is a list item inside that chapter and one level below the last
        numbered heading. An unnumbered heading that matches
        a top-level pattern (contents, lists, references, appendices, acknowledgements, glossary) is depth 1. Any
        other unnumbered heading is one level below the last numbered heading when the report is numbered at all, and
        has its markdown level otherwise.

    Inputs:
        headings (List[dict]): the result of build_headings, changed in place (depth).
        settings (dict): the result of read_settings.

    Outputs:
        None. Each heading gets `depth`.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    numbered_any = any(NUMBER_RE.match(heading["title"]) for heading in headings)
    last_numbered = 0
    last_chapter = 0
    for heading in headings:
        match = NUMBER_RE.match(heading["title"])
        if match and "." not in match.group(1) and int(match.group(1)) <= last_chapter:
            # A single number that does not go forward is a list item inside a chapter, not a new chapter.
            heading["depth"] = last_numbered + 1
        elif match:
            heading["depth"] = match.group(1).count(".") + 1
            last_numbered = heading["depth"]
            if heading["depth"] == 1:
                last_chapter = int(match.group(1))
        elif any(pattern.search(heading["title"]) for pattern in settings["top_level_patterns"]):
            heading["depth"] = 1
        elif numbered_any and last_numbered:
            heading["depth"] = last_numbered + 1
        else:
            heading["depth"] = heading["level"]


def renumber(headings: List[Dict[str, Any]], settings: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Put a heading list that was edited (a heading dropped or added by the heading check) back in the shape
        build_headings gives: document order, ids S01, S02, ... and depths.

    Inputs:
        headings (List[dict]): the headings, each with page and line; changed in place (id, depth).
        settings (dict or None): the result of read_settings; None reads it.

    Outputs:
        headings (List[dict]): the same list, sorted by page then line.

    Raises:
        ValueError: as read_settings.
    --------------------------------------------------------------------------
    """
    settings = read_settings() if settings is None else settings
    headings.sort(key=lambda heading: (heading["page"], heading["line"]))
    for index, heading in enumerate(headings, start=1):
        heading["id"] = "S%02d" % index
    _assign_depths(headings, settings)
    return headings


def section_stop(headings: List[Dict[str, Any]], index: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The id of the first heading that is not part of the section opened by the heading at `index`: the next heading of
        the same or a shallower depth, or END.

    Inputs:
        headings (List[dict]): the result of build_headings.
        index (int): the position of the heading that opens the section.

    Outputs:
        stop (str): a heading id, or END when the section runs to the end of the report.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    for later in headings[index + 1:]:
        if later["depth"] <= headings[index]["depth"]:
            return later["id"]
    return END


def pages_for_range(headings: List[Dict[str, Any]], start_id: str, stop_id: str, page_count: int) -> List[int]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the pages of a section: from the page of its start heading to the page of its stop heading, the stop page
        included because the section runs to the stop title, unless that title is the first line of its page.

    Inputs:
        headings (List[dict]): the result of build_headings.
        start_id (str): the id of the heading that opens the section.
        stop_id (str): the id of the first heading that is not part of the section, or END.
        page_count (int): the number of pages of the report, the last page of an END range.

    Outputs:
        pages (List[int]): the 1-based page numbers, ascending, at least one.

    Raises:
        ValueError: when an id is unknown or the stop heading does not come after the start heading.
    --------------------------------------------------------------------------
    """
    order = {heading["id"]: index for index, heading in enumerate(headings)}
    if start_id not in order:
        raise ValueError(f"unknown start heading {start_id}")
    start = headings[order[start_id]]
    if stop_id == END:
        last = page_count
    else:
        if stop_id not in order:
            raise ValueError(f"unknown stop heading {stop_id}")
        if order[stop_id] <= order[start_id]:
            raise ValueError(f"stop heading {stop_id} does not come after start heading {start_id}")
        stop = headings[order[stop_id]]
        last = stop["page"] - 1 if stop["first_on_page"] else stop["page"]
    return list(range(start["page"], max(last, start["page"]) + 1))


def _schema_for(schema: dict, heading_ids: List[str]) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        The locate schema of one report: the starts of an item can only be heading ids of the report, so a constrained
        decoder cannot invent a heading.

    Inputs:
        schema (dict): the shared `sections` schema; never changed.
        heading_ids (List[str]): the ids of the headings of the report.

    Outputs:
        schema (dict): a copy with the enum fixed on the items of `starts`.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    fixed = json.loads(json.dumps(schema))
    fixed["properties"]["starts"]["items"]["enum"] = list(heading_ids)
    return fixed


def _heading_block(headings: List[Dict[str, Any]], page_count: int, only: Optional[set] = None) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The headings as the model reads them: one line each with its id, the pages its section covers and its title,
        indented by depth, so a chapter and its subsections can be told apart and the extent of each is visible.

    Inputs:
        headings (List[dict]): the result of build_headings.
        page_count (int): the number of pages of the report.
        only (set or None): the heading ids to show; None shows every heading. The section of a shown heading is
            still measured on the whole map.

    Outputs:
        block (str): the lines joined by a newline.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    lines = []
    for index, heading in enumerate(headings):
        if only is not None and heading["id"] not in only:
            continue
        pages = pages_for_range(headings, heading["id"], section_stop(headings, index), page_count)
        span = f"p{pages[0]}" if len(pages) == 1 else f"p{pages[0]}-{pages[-1]}"
        line = f"{heading['id']} | {span} | {'  ' * (min(heading['depth'], 6) - 1)}{heading['title']}"
        lines.append(line + (f" :: {heading['snippet']}" if heading.get("snippet") else ""))
    return "\n".join(lines)


def _normal(title: str) -> str:
    """A title as compared: its number removed, accents and case folded, punctuation dropped, spaces collapsed."""
    text = NUMBER_RE.sub("", title.strip(), count=1)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _title_match(item: dict, headings: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The heading whose title equals the title of the item, when exactly one such heading has the shallowest depth.
        The rubric titles often equal the headings of the student template, and the code needs no model to see it.

    Inputs:
        item (dict): the rubric item.
        headings (List[dict]): the result of build_headings.

    Outputs:
        heading (dict or None): the unique shallowest equal heading, None when there is none or two of the same depth.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    key = _normal(str(item.get("title") or ""))
    if not key:
        return None
    equal = [heading for heading in headings if _normal(heading["title"]) == key]
    if not equal:
        return None
    shallowest = min(heading["depth"] for heading in equal)
    top = [heading for heading in equal if heading["depth"] == shallowest]
    return top[0] if len(top) == 1 else None


def _item_block(item: dict, limit: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The item as the model reads it: its id, its title, the first `limit` characters of its text on one line, and the
        titles of the sub-sections its text lists (the rubric's own markdown sub-headings), which name what is expected.

    Inputs:
        item (dict): the rubric item.
        limit (int): the characters of the text shown.

    Outputs:
        block (str): one line.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    raw = str(item.get("text") or "")
    text = " ".join(raw.split())[:limit]
    subtitles = [" ".join(found.split()) for found in SUBTITLE_RE.findall(raw)]
    tail = f" | expected parts: {'; '.join(subtitles)}" if subtitles else ""
    return f"{item['id']} | {item.get('title', '')} | {text}{tail}"


def _ask_item(item: dict, headings_block: str, order: Dict[str, int], call: Callable, ctx: StepContext,
              schema: dict, limit: int, feedback: str) -> Optional[List[str]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Ask the model for the heading or headings that open the section of one item.

    Details:
        A retryable refusal or an answer that is not a list of known heading ids is asked again, up to
        ctx.grade_retries times, the fault named. An empty list is a valid answer: no heading holds the item.

    Inputs:
        item (dict): the rubric item.
        headings_block (str): the heading lines of the report.
        order (Dict[str, int]): heading id to its position, to refuse an unknown id.
        call (Callable): the model call, call(prompt, schema) -> dict.
        ctx (StepContext): the step context; prompts["sections"] and grade_retries are read.
        schema (dict): the schema of this report.
        limit (int): the characters of the item text shown.
        feedback (str): a sentence put in the prompt, empty for the first question.

    Outputs:
        starts (List[str] or None): the heading ids in document order without duplicates, [] when none holds the item,
        None when no valid answer came.

    Raises:
        NotRun: a model refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    def prompt_for(note: str) -> str:
        return fill(ctx.prompts["sections"], {"FEEDBACK": note, "HEADINGS": headings_block, "ITEM": _item_block(item, limit)})

    def validate(answer: Any) -> Tuple[Any, Optional[str]]:
        starts = answer.get("starts") if isinstance(answer, dict) else None
        if not isinstance(starts, list) or not all(isinstance(start, str) for start in starts):
            return None, "`starts` must be a list of heading ids"
        unknown = [start for start in starts if start not in order]
        if unknown:
            return None, "unknown heading " + ", ".join(map(str, unknown))
        return sorted(set(starts), key=lambda start: order[start]), None

    return _ask_validated(prompt_for, validate, call, schema, ctx, feedback)


def _ask_validated(prompt_for: Callable, validate: Callable, call: Callable, schema: dict, ctx: StepContext,
                   feedback: str) -> Any:
    """
    --------------------------------------------------------------------------
    Purpose:
        Ask the model one question until the answer is valid or the attempts are used: the one loop of the locate
        questions, so a refusal is handled the same way in the first and in the second question.

    Details:
        A retryable refusal is asked again. An answer the validator refuses is asked again with the fault named at
        the place of the feedback. After ctx.grade_retries + 1 attempts: a model that never answered raises its last
        refusal, one that answered only invalid things gives None.

    Inputs:
        prompt_for (Callable): prompt_for(note) -> the prompt, the note being the feedback or the last fault.
        validate (Callable): validate(answer) -> (value, None) when valid, (None, fault sentence) when not.
        call (Callable): the model call, call(prompt, schema) -> dict.
        schema (dict): the schema of the answer.
        ctx (StepContext): the step context; grade_retries is read.
        feedback (str): a sentence put in the first prompt, empty for none.

    Outputs:
        value (Any): the validated value, or None when no valid answer came.

    Raises:
        NotRun: a model refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    note = feedback
    last_error: Optional[NotRun] = None
    answered = False
    for _attempt in range(ctx.grade_retries + 1):
        try:
            answer = call(prompt_for(note), schema)
        except NotRun as error:
            if not error.retryable:
                raise
            last_error = error
            continue
        answered = True
        value, fault = validate(answer)
        if fault is None:
            return value
        note = "Your previous answer was refused: " + fault + ". Answer again."
    if not answered and last_error is not None:
        raise last_error
    return None


def _ask_similar(item: dict, free_block: str, order: Dict[str, int], free: set, call: Callable, ctx: StepContext,
                 schema: dict, limit: int) -> Optional[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The second question of an item the first one left without a section: the free heading closest to it in
        meaning, with the model's own word on how close it is.

    Inputs:
        item (dict): the rubric item.
        free_block (str): the lines of the free headings only.
        order (Dict[str, int]): heading id to its position in the report.
        free (set): the ids of the free headings; an answer outside it is refused.
        call (Callable): the model call, call(prompt, schema) -> dict.
        ctx (StepContext): the step context; prompts["sections_similar"] and grade_retries are read.
        schema (dict): the schema of this report's second question (ids fixed to the free headings).
        limit (int): the characters of the item text shown.

    Outputs:
        answer (dict or None): {"starts": ids in document order, "match": "close" or "weak"}, None when no valid
        answer came.

    Raises:
        NotRun: a model refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    def prompt_for(note: str) -> str:
        return fill(ctx.prompts["sections_similar"], {"FEEDBACK": note, "HEADINGS": free_block,
                                                      "ITEM": _item_block(item, limit)})

    def validate(answer: Any) -> Tuple[Any, Optional[str]]:
        starts = answer.get("starts") if isinstance(answer, dict) else None
        match = answer.get("match") if isinstance(answer, dict) else None
        if not isinstance(starts, list) or not all(isinstance(start, str) for start in starts):
            return None, "`starts` must be a list of heading ids"
        if match not in (MATCH_CLOSE, MATCH_WEAK):
            return None, f"`match` must be {MATCH_CLOSE} or {MATCH_WEAK}"
        outside = [start for start in starts if start not in free]
        if outside:
            return None, ", ".join(map(str, outside)) + " is not in the list of free headings"
        return {"starts": sorted(set(starts), key=lambda start: order[start]), "match": match}, None

    return _ask_validated(prompt_for, validate, call, schema, ctx, "")


def entry_segments(headings: List[Dict[str, Any]], entry: Dict[str, Any]) -> Dict[int, List[Tuple[int, Optional[int]]]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The part of each boundary page that belongs to a section: a section often starts in the middle of a page that ends
        another section, and ends in the middle of the page where the next one starts (owner, 2026-12-17).

    Details:
        For every range of the entry, the start heading cuts its page from its line, unless it is the first line of the
        page, and the stop heading cuts its page before its line, unless it is the first line of its page (then that page
        is not in the section at all). A page that a range holds whole is not listed: it is read whole. The lines are the
        indexes of `text.split("\n")`, the same as the `line` of a heading.

    Inputs:
        headings (List[dict]): the heading map of the result.
        entry (dict): an item entry of the result.

    Outputs:
        Dict[int, List[Tuple[int, int | None]]]: page number to its segments (first line, line after the last, None for the
        end of the page). Empty for an item with no ok section, no range or only pages given by the owner.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if entry.get("status") != STATUS_OK:
        return {}
    by_id = {heading["id"]: heading for heading in headings}
    segments: Dict[int, List[Tuple[int, Optional[int]]]] = {}
    whole: set = set(entry.get("whole_pages", []))  # given whole by evidence_coverage.complete_sections
    for found in entry.get("ranges", []):
        start = by_id.get(found["start"])
        stop = None if found["stop"] == END else by_id.get(found["stop"])
        if start is None:
            continue
        first = 0 if start["first_on_page"] else start["line"]
        last_page = None if stop is None else (stop["page"] - 1 if stop["first_on_page"] else stop["page"])
        end_line = None if stop is None or stop["first_on_page"] else stop["line"]
        for page in pages_for_range(headings, found["start"], found["stop"], max(h["page"] for h in headings)):
            begin = first if page == start["page"] else 0
            finish = end_line if (stop is not None and page == last_page and end_line is not None) else None
            if begin == 0 and finish is None:
                whole.add(page)
            else:
                segments.setdefault(page, []).append((begin, finish))
    return {page: found for page, found in segments.items() if page not in whole}


def pages_for_item(pages: List[str], result: Dict[str, Any], item_id: str) -> List[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The page texts an item is graded, audited and reviewed on: the same list as `pages`, with each boundary page of its
        section cut to the part that belongs to it, and `[...]` where text was left out.

    Inputs:
        pages (List[str]): the page texts of the report.
        result (dict): the sections of the report (headings and items).
        item_id (str): the item.

    Outputs:
        List[str]: a copy of `pages` (the same length, so page numbers keep their meaning); the pages that are not boundary
        pages of the item are the same objects. An unknown item, an item with no ok section or one given pages by the owner
        only returns `pages` itself.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    entry = (result.get("items") or {}).get(item_id)
    if not entry:
        return pages
    segments = entry_segments(result.get("headings", []), entry)
    if not segments:
        return pages
    cut = list(pages)
    for page, found in segments.items():
        if not 1 <= page <= len(pages):
            continue
        lines = pages[page - 1].split("\n")
        parts: List[str] = []
        for begin, finish in sorted(found):
            parts.append(("" if begin == 0 else CUT_MARK + "\n") + "\n".join(lines[begin:finish]))
        cut[page - 1] = "\n".join(parts) + ("\n" + CUT_MARK if any(f is not None for _b, f in found) else "")
    return cut


def _page_list(token: str, page_count: int) -> List[int]:
    """
    Purpose: Read one page token of an owner assignment (`p7`, `7`, `p7-12`) into its pages.
    Inputs:
        token (str): the token.
        page_count (int): the number of pages of the report.
    Outputs:
        List[int]: the pages, ascending.
    Raises:
        ValueError: the token is not a page range, a page is below 1 or past the last page, or the range is backwards.
    """
    match = PAGE_TOKEN_RE.match(token)
    if not match:
        raise ValueError(f"{token} is neither a heading id nor pages (p7-12)")
    first = int(match.group(1))
    last = int(match.group(2) or match.group(1))
    if first < 1 or last > page_count or first > last:
        raise ValueError(f"pages {first}-{last} are not inside the report (1-{page_count})")
    return list(range(first, last + 1))


def _ok_entry(headings: List[Dict[str, Any]], order: Dict[str, int], starts: List[str], page_count: int,
              how: str, extra_pages: Optional[List[int]] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The result entry of an item whose section is known: the ranges, the pages they cover and the title the note
        is placed on, which is the first heading in document order.

    Inputs:
        headings (List[dict]): the result of build_headings.
        order (Dict[str, int]): heading id to its position.
        starts (List[str]): the ids of the headings that open the section, in document order, at least one.
        page_count (int): the number of pages of the report.
        how (str): how the section was found (title, model, similar or user).
        extra_pages (List[int] | None): pages the owner gave directly, added to the pages of the ranges. With no heading
            at all the entry has no title (`title_id` None, `title` empty) and its page is the first of its pages.

    Outputs:
        entry (dict): status ok, ranges, pages, title_id, title, page and how.

    Raises:
        ValueError: as pages_for_range, for an id the map does not hold.
    --------------------------------------------------------------------------
    """
    covered: set = set(extra_pages or [])
    ranges = []
    for start in starts:
        stop = section_stop(headings, order[start])
        covered.update(pages_for_range(headings, start, stop, page_count))
        ranges.append({"start": start, "stop": stop})
    if not starts:
        return {"status": STATUS_OK, "ranges": [], "pages": sorted(covered), "title_id": None, "title": "",
                "page": min(covered), "how": how}
    first = headings[order[starts[0]]]
    return {"status": STATUS_OK, "ranges": ranges, "pages": sorted(covered), "title_id": first["id"],
            "title": first["title"], "page": first["page"], "how": how}


def _suggestion(headings: List[Dict[str, Any]], order: Dict[str, int], heading_id: str) -> Dict[str, Any]:
    """The weak guess of the model, shown to the owner and never assigned: the heading's id, title and page."""
    heading = headings[order[heading_id]]
    return {"title_id": heading["id"], "title": heading["title"], "page": heading["page"]}


def locate_sections(rubric: dict, pages: List[str], call: Callable, ctx: StepContext,
                    headings: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Name the section of every rubric item: the headings that open it, the pages it covers and the title the note of
        the item is placed on.

    Details:
        A report with no heading makes no model call: every item is section_not_found. Otherwise the model is asked once
        per item, so each question is small, with the heading lines of the report (id, the pages of its section, its
        title indented by depth). The section of a chosen heading ends at the next heading of the same or a shallower
        depth; an item may have several headings, so an annex that belongs to it is graded with it. A heading whose title
        equals the item title (number, accents and case ignored) and is the only one of its depth is assigned by the code
        with no model call (`how` is title, else model) and keeps its heading against any later claim. Two items must not
        share a heading: the later item (rubric order) is asked again naming the earlier one, up to ctx.grade_retries
        times. An item that is still without a section (no heading, a conflict, no valid answer) gets a second
        question, in rubric order, over the headings no item holds: the closest one by meaning. A `close` answer
        assigns it (`how` is similar); a `weak` one assigns nothing and is kept as a `suggestion` for the owner. What
        stays unresolved is section_not_found, section_conflict or section_invalid, and the owner decides it before the
        grading (apply_assignments).

    Inputs:
        rubric (dict): the rubric, with items carrying id, title and text.
        pages (List[str]): the page texts.
        call (Callable): the model call, call(prompt, schema) -> dict.
        ctx (StepContext): the step context; prompts and schemas `sections` and `sections_similar`, and
            grade_retries are read.
        headings (List[dict] or None): the headings of the report already checked against the PDF (heading_check);
            None builds them from the page texts.

    Outputs:
        result (dict): headings (the map) and items, a map from item id to {status, and for ok: ranges, pages,
        title_id, title, page, how; otherwise reason and, for a weak guess, suggestion}. It holds no text of a page.

    Raises:
        NotRun: a model refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    settings = read_settings()
    headings = build_headings(pages, settings) if headings is None else headings
    items = rubric["items"]
    if not headings:
        return {"headings": [], "items": {item["id"]: {"status": STATUS_NOT_FOUND, "reason": "the report has no heading"}
                                          for item in items}}
    order = {heading["id"]: index for index, heading in enumerate(headings)}
    block = _heading_block(headings, len(pages))
    schema = _schema_for(ctx.schemas["sections"], [h["id"] for h in headings])
    limit = settings["item_text_chars"]

    chosen: Dict[str, Optional[List[str]]] = {}
    how: Dict[str, str] = {}
    holder: Dict[str, str] = {}  # heading id -> the item that holds it
    for item in items:  # an equal title is assigned by the code, and keeps its heading against any later claim
        match = _title_match(item, headings)
        if match is not None and match["id"] not in holder:
            chosen[item["id"]] = [match["id"]]
            how[item["id"]] = HOW_TITLE
            holder[match["id"]] = item["id"]
    for item in items:
        if item["id"] not in chosen:
            chosen[item["id"]] = _ask_item(item, block, order, call, ctx, schema, limit, "")
            how[item["id"]] = HOW_MODEL

    conflict: Dict[str, str] = {}
    for item in items:
        item_id = item["id"]
        if how[item_id] == HOW_TITLE:
            continue
        for attempt in range(ctx.grade_retries + 1):
            starts = chosen[item_id]
            taken = [] if not starts else [(start, holder[start]) for start in starts if start in holder]
            if not taken:
                for start in starts or []:
                    holder[start] = item_id
                break
            if attempt == ctx.grade_retries:
                conflict[item_id] = ", ".join(sorted({other for _start, other in taken}))
                chosen[item_id] = starts
                break
            feedback = "Your previous answer was refused: " + "; ".join(
                f"heading {start} already opens the section of item {other}" for start, other in taken
            ) + ". Choose other headings for this item, or an empty list if no other heading holds it."
            chosen[item_id] = _ask_item(item, block, order, call, ctx, schema, limit, feedback)

    guess: Dict[str, str] = {}
    for item in items:  # the second question: the closest free heading, in rubric order so each pick leaves fewer
        item_id = item["id"]
        if chosen[item_id] and item_id not in conflict:
            continue
        free = {heading["id"] for heading in headings if heading["id"] not in holder}
        if not free:
            continue
        free_schema = _schema_for(ctx.schemas["sections_similar"], [h["id"] for h in headings if h["id"] in free])
        answer = _ask_similar(item, _heading_block(headings, len(pages), free), order, free, call, ctx, free_schema, limit)
        if answer is None:
            continue
        if answer["match"] == MATCH_CLOSE and answer["starts"]:
            chosen[item_id] = answer["starts"]
            how[item_id] = HOW_SIMILAR
            conflict.pop(item_id, None)
            for start in answer["starts"]:
                holder[start] = item_id
        elif answer["starts"]:
            guess[item_id] = answer["starts"][0]

    result: Dict[str, Any] = {}
    for item in items:
        item_id = item["id"]
        starts = chosen[item_id]
        if starts is None:
            entry: Dict[str, Any] = {"status": STATUS_INVALID, "reason": "no valid answer for this item"}
        elif item_id in conflict:
            entry = {"status": STATUS_CONFLICT, "reason": f"another item ({conflict[item_id]}) opens at the same heading"}
        elif not starts:
            entry = {"status": STATUS_NOT_FOUND, "reason": "no heading holds this item"}
        else:
            entry = _ok_entry(headings, order, starts, len(pages), how[item_id])
        if item_id in guess and entry["status"] != STATUS_OK:
            entry["suggestion"] = _suggestion(headings, order, guess[item_id])
        result[item_id] = entry
    return {"headings": headings, "items": result}


def uncovered_block(result: Dict[str, Any], content_pages: List[int], page_count: int) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The content pages no item section holds, and the headings that open them (plan 43): the owner decides what
        becomes of them before the grading.

    Details:
        A heading opens uncovered content when it lies inside no item's section and its own section holds an uncovered
        content page (it may sit mid-page on the last page of the item above). A heading inside the section of one
        already listed is not listed apart, so an annex and its sub-sections are one question. The front pages
        and the excluded pages are not content pages and are never listed.

    Inputs:
        result (dict): the result of locate_sections or apply_assignments.
        content_pages (List[int]): the content pages of the report (page_coverage.report_kinds).
        page_count (int): the number of pages of the report.

    Outputs:
        block (dict): `pages` (the uncovered content pages) and `headings` (their ids), both in document order, with
        empty `suggestions` and `attached` lists.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    headings = result.get("headings", [])
    order = {heading["id"]: index for index, heading in enumerate(headings)}
    held = set()
    inside = set()  # the positions of the headings that lie inside the section of an item
    for entry in result.get("items", {}).values():
        if entry.get("status") != STATUS_OK:
            continue
        held.update(entry.get("pages", []))
        for found in entry.get("ranges", []):
            last = len(headings) if found["stop"] == END else order[found["stop"]]
            inside.update(range(order[found["start"]], last))
    uncovered = sorted(set(content_pages) - held)
    candidates: List[str] = []
    skip_until = -1
    for index, heading in enumerate(headings):
        if index <= skip_until or index in inside:
            continue
        pages = pages_for_range(headings, heading["id"], section_stop(headings, index), page_count)
        if not any(page in uncovered for page in pages):
            continue
        candidates.append(heading["id"])
        stop = section_stop(headings, index)
        skip_until = len(headings) - 1 if stop == END else order[stop] - 1
    return {"pages": uncovered, "headings": candidates, "suggestions": [], "attached": [], "none": [], "page_suggestions": [],
            "content_pass": False}


def _ask_uncovered(heading_line: str, items_block: str, item_ids: List[str], call: Callable, ctx: StepContext,
                   schema: dict) -> Optional[Dict[str, str]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The question about a heading that opens uncovered content: which item does it belong to, and how sure is the
        model (plan 43, the second question of plan 41 turned round).

    Inputs:
        heading_line (str): the heading as the model reads it (id, pages of its section, title, start of its text).
        items_block (str): the rubric items, one block each.
        item_ids (List[str]): the item ids an answer may name, besides `none`.
        call (Callable): the model call, call(prompt, schema) -> dict.
        ctx (StepContext): the step context; prompts["sections_uncovered"] and grade_retries are read.
        schema (dict): the schema of this report's question (the item ids fixed).

    Outputs:
        answer (dict | None): {"item": an id or none, "match": close or weak}, None when no valid answer came.

    Raises:
        NotRun: a model refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    allowed = set(item_ids) | {NONE_WORD}

    def prompt_for(note: str) -> str:
        return fill(ctx.prompts["sections_uncovered"], {"FEEDBACK": note, "HEADING": heading_line, "ITEMS": items_block})

    def validate(answer: Any) -> Tuple[Any, Optional[str]]:
        item = answer.get("item") if isinstance(answer, dict) else None
        match = answer.get("match") if isinstance(answer, dict) else None
        if item not in allowed:
            return None, "`item` must be one of the item ids or none"
        if match not in (MATCH_CLOSE, MATCH_WEAK):
            return None, f"`match` must be {MATCH_CLOSE} or {MATCH_WEAK}"
        return {"item": item, "match": match}, None

    return _ask_validated(prompt_for, validate, call, schema, ctx, "")


def locate_uncovered(result: Dict[str, Any], content_pages: List[int], rubric: dict, call: Callable, ctx: StepContext,
                     page_count: int) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Name the content pages no item holds and ask, for each heading that opens them, which item it belongs to
        (plan 43). A `close` answer adds the heading to that item as one more range, so an annex is graded with its
        item; a `weak` one is only a suggestion for the owner. What stays uncovered needs the owner (needs_review).

    Details:
        The title the note of the item sits on does not move: the new range is added after the existing ones. An item
        that had no section takes the heading as its section. An item the owner chose (`how` is user) is never changed
        by a model answer: the answer is a suggestion for him. The input is not changed.

    Inputs:
        result (dict): the result of locate_sections.
        content_pages (List[int]): the content pages of the report.
        rubric (dict): the rubric, with items carrying id, title and text.
        call (Callable): the model call, call(prompt, schema) -> dict.
        ctx (StepContext): the step context.
        page_count (int): the number of pages of the report.

    Outputs:
        new (dict): a copy of the result with `uncovered` (pages, headings, suggestions, attached).

    Raises:
        NotRun: a model refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    new = json.loads(json.dumps(result))
    block = uncovered_block(new, content_pages, page_count)
    if block["headings"]:
        settings = read_settings()
        headings = new["headings"]
        order = {heading["id"]: index for index, heading in enumerate(headings)}
        item_ids = [item["id"] for item in rubric["items"]]
        items_block = "\n\n".join(_item_block(item, settings["item_text_chars"]) for item in rubric["items"])
        schema = json.loads(json.dumps(ctx.schemas["sections_uncovered"]))
        schema["properties"]["item"]["enum"] = item_ids + [NONE_WORD]
        for heading_id in block["headings"]:
            line = _heading_block(headings, page_count, {heading_id})
            answer = _ask_uncovered(line, items_block, item_ids, call, ctx, schema)
            if answer is None or answer["item"] == NONE_WORD:
                continue
            if answer["match"] == MATCH_CLOSE and new["items"][answer["item"]].get("how") != HOW_USER:
                entry = new["items"][answer["item"]]
                starts = [r["start"] for r in entry["ranges"]] if entry.get("status") == STATUS_OK else []
                new["items"][answer["item"]] = _ok_entry(headings, order, starts + [heading_id], page_count,
                                                         entry.get("how", HOW_SIMILAR) if starts else HOW_SIMILAR)
                block["attached"].append({"heading": heading_id, "item": answer["item"]})
            else:
                block["suggestions"].append({"heading": heading_id, "item": answer["item"]})
    new["uncovered"] = block
    _refresh_uncovered(new, content_pages, page_count)
    return new


def _units(block: Dict[str, Any], headings: List[Dict[str, Any]], pending: List[int]) -> List[List[int]]:
    """The pending pages as units asked about together: runs of consecutive pages, cut where a heading that opens uncovered
    content starts its page, so one question is about one part of the report."""
    opening = {heading["page"] for heading in headings if heading["id"] in set(block.get("headings", []))}
    units: List[List[int]] = []
    for page in sorted(pending):
        if units and page == units[-1][-1] + 1 and page not in opening:
            units[-1].append(page)
        else:
            units.append([page])
    return units


def _ask_pages(pages_text: str, items_block: str, item_ids: List[str], call: Callable, ctx: StepContext,
               schema: dict) -> Optional[Dict[str, str]]:
    """
    Purpose: The question about pages no item holds: which item are they about, judged by their text.
    Inputs:
        pages_text (str): the text of the pages as the model reads it. items_block (str): the rubric items, one each.
        item_ids (List[str]): the ids an answer may name, besides `none`. call (Callable): call(prompt, schema) -> dict.
        ctx (StepContext): prompts["sections_pages"] and grade_retries are read. schema (dict): the answer schema.
    Outputs:
        {"item": id or none, "match": close or weak}, None when no valid answer came.
    Raises:
        NotRun: a refusal that is not retryable, or a retryable one repeated until the attempts are used.
    """
    allowed = set(item_ids) | {NONE_WORD}

    def prompt_for(note: str) -> str:
        return fill(ctx.prompts["sections_pages"], {"FEEDBACK": note, "PAGES": pages_text, "ITEMS": items_block})

    def validate(answer: Any) -> Tuple[Any, Optional[str]]:
        item = answer.get("item") if isinstance(answer, dict) else None
        match = answer.get("match") if isinstance(answer, dict) else None
        if item not in allowed:
            return None, "`item` must be one of the item ids or none"
        if match not in (MATCH_CLOSE, MATCH_WEAK):
            return None, f"`match` must be {MATCH_CLOSE} or {MATCH_WEAK}"
        return {"item": item, "match": match}, None

    return _ask_validated(prompt_for, validate, call, schema, ctx, "")


def locate_uncovered_pages(result: Dict[str, Any], content_pages: List[int], pages: List[str], rubric: dict, call: Callable,
                           ctx: StepContext, page_count: int) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the pages no item section holds to the item their TEXT is about, with no need for a clear heading (owner,
        2026-12-17: a heading-only question could not recognise words under a heading the converter missed or that the
        rubric does not name).

    Details:
        Runs once per report (`uncovered.content_pass`). The pending pages are cut into units (runs of consecutive pages, cut
        where a heading that opens uncovered content starts) and the model reads each unit's text, bounded by
        `sections.uncovered_text_chars`. `close` and an item: the pages join the item (`added_pages`), as one more part of its
        section, and an item that had no section takes them as its section (`how` content, no title: its note sits on the
        first page). `close` and `none`: the pages are settled as belonging to no item, so they no longer wait for the owner.
        `weak`, or an item the owner chose: only a suggestion (`page_suggestions`). A unit the model never answers validly
        stays pending. The owner's confirmation is kept. The input is not changed.

    Inputs:
        result (dict): the sections of the report, with the `uncovered` block of locate_uncovered.
        content_pages (List[int]): the content pages. pages (List[str]): the page texts. rubric (dict): the rubric.
        call (Callable): call(prompt, schema) -> dict. ctx (StepContext): prompt and schema `sections_pages` and
        `sections_uncovered`. page_count (int): the number of pages.

    Outputs:
        dict: a copy of the result with the block updated.

    Raises:
        NotRun: a model refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    new = json.loads(json.dumps(result))
    block = new.get("uncovered") or uncovered_block(new, content_pages, page_count)
    if block.get("content_pass"):
        return new
    settings = read_settings()
    pending = [page for page in block.get("pages", []) if page not in set(block.get("none", []))]
    if pending:
        item_ids = [item["id"] for item in rubric["items"]]
        items_block = "\n\n".join(_item_block(item, settings["item_text_chars"]) for item in rubric["items"])
        schema = json.loads(json.dumps(ctx.schemas["sections_uncovered"]))
        schema["properties"]["item"]["enum"] = item_ids + [NONE_WORD]
        settled = set(block.get("none", []))
        for unit in _units(block, new.get("headings", []), pending):
            share = max(settings["uncovered_text_chars"] // len(unit), 1)
            text = "\n".join(f"### Page {number}\n{pages[number - 1][:share]}" for number in unit if 1 <= number <= len(pages))
            answer = _ask_pages(text, items_block, item_ids, call, ctx, schema)
            if answer is None:
                continue
            if answer["item"] == NONE_WORD:
                if answer["match"] == MATCH_CLOSE:
                    settled.update(unit)
                continue
            entry = new["items"][answer["item"]]
            if answer["match"] == MATCH_CLOSE and entry.get("how") != HOW_USER:
                if entry.get("status") == STATUS_OK:
                    entry["pages"] = sorted(set(entry["pages"]) | set(unit))
                    entry["added_pages"] = sorted(set(entry.get("added_pages", [])) | set(unit))
                else:
                    new["items"][answer["item"]] = {"status": STATUS_OK, "ranges": [], "pages": list(unit), "title_id": None,
                                                    "title": "", "page": unit[0], "how": HOW_CONTENT, "added_pages": list(unit)}
            else:
                block.setdefault("page_suggestions", []).append({"pages": list(unit), "item": answer["item"]})
        block["none"] = sorted(settled)
    block["content_pass"] = True
    new["uncovered"] = block
    _refresh_uncovered(new, content_pages, page_count)
    new["uncovered"]["content_pass"] = True
    return new


def unresolved(result: Dict[str, Any]) -> List[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The ids of the items that have no section, in the order of the result.

    Inputs:
        result (dict): the result of locate_sections or apply_assignments.

    Outputs:
        ids (List[str]): the ids whose status is not ok.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    return [item_id for item_id, entry in result.get("items", {}).items() if entry.get("status") != STATUS_OK]


def uncovered_pages(result: Dict[str, Any]) -> List[int]:
    """The content pages no item section holds and that still wait for an answer (plan 43), [] when the report was settled
    before the counter existed. The pages the model judged to belong to no item (`none`, owner 2026-12-17) do not wait."""
    block = result.get("uncovered") or {}
    settled = set(block.get("none", []))
    return [page for page in block.get("pages", []) if page not in settled]


def needs_review(result: Dict[str, Any]) -> bool:
    """True when an item has no section or a content page is held by no item, and the owner has not yet confirmed
    that (`confirmed` is set by the driver)."""
    return bool(unresolved(result) or uncovered_pages(result)) and not result.get("confirmed")


def _open_items(result: Dict[str, Any]) -> List[str]:
    """The items without a section, but not those the owner left without one on purpose (`none`)."""
    return [item_id for item_id in unresolved(result) if result["items"][item_id].get("how") != HOW_USER]


def _pages_text(pages: List[str], numbers: List[int], fits: Callable[[str], bool]) -> str:
    """The text of the pages with their numbers, every page cut by the same length until `fits` accepts it."""
    limit = max(len(pages[number - 1]) for number in numbers)
    while True:
        text = "\n\n".join(f"### Page {number}\n{pages[number - 1][:limit]}" for number in numbers)
        if limit <= 1 or fits(text):
            return text
        limit = limit * 3 // 4


def locate_by_text(result: Dict[str, Any], rubric: dict, pages: List[str], content_pages: List[int], calls: List[Callable],
                   ctx: StepContext) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give an item that no heading holds the pages whose text, figures or tables answer it, so the run needs no choice
        of the owner. A heading belongs to one item only, but a page may be read for several items.

    Details:
        Measured 2026-12-27: the grader gave a heading to one item as an extra, and the item it belonged to was left with
        nothing, since only pages held by no item were ever read. The models are asked in order; the first sure answer
        (`close` with at least one page) is kept.

    Inputs:
        result (dict): the sections of the report; never changed.
        rubric (dict): the rubric.
        pages (List[str]): the page texts.
        content_pages (List[int]): the content pages of the report, the only ones an answer may name.
        calls (List[Callable]): the model calls in the order they are asked, call(prompt, schema) -> dict.
        ctx (StepContext): prompt and schema `sections_item_pages`, the window, the reply reserve, count and grade_retries.

    Outputs:
        new (dict): a copy with the items found (`how` is text). An item without a sure answer stays as it was.

    Raises:
        NotRun: a model refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    new = json.loads(json.dumps(result))
    limit, allowed = read_settings()["item_text_chars"], set(content_pages)
    for item in (item for item in rubric["items"] if item["id"] in _open_items(result)):
        def ask_text(note: str, text: str, item: dict = item) -> str:
            return fill(ctx.prompts["sections_item_pages"], {"FEEDBACK": note, "PAGES": text, "ITEM": _item_block(item, limit)})

        def fits(text: str) -> bool:
            """Tell whether the prompt with this text leaves room for the reply."""
            try:
                return ctx.count(ask_text("", text)) + ctx.reserve_tokens <= ctx.window_tokens
            except NotRun as error:  # Ollama cuts a text over the window, so its counter refuses it instead of giving a size
                if error.kind != "over_budget":
                    raise
                return False

        text = _pages_text(pages, sorted(allowed), fits)

        def validate(answer: Any) -> Tuple[Any, Optional[str]]:
            found = answer.get("pages") if isinstance(answer, dict) else None
            if not isinstance(found, list) or not all(isinstance(page, int) and not isinstance(page, bool) for page in found):
                return None, "`pages` must be a list of page numbers"
            outside = sorted(set(found) - allowed)
            if outside:
                return None, "not a page shown: " + ", ".join(map(str, outside))
            if answer.get("match") not in (MATCH_CLOSE, MATCH_WEAK) or (answer["match"] == MATCH_CLOSE and not found):
                return None, "`match` must be close with at least one page, or weak"
            return (sorted(set(found)), answer["match"]), None

        for call in calls:
            answer = _ask_validated(lambda note: ask_text(note, text), validate, call, ctx.schemas["sections_item_pages"], ctx, "")
            if answer and answer[1] == MATCH_CLOSE:
                new["items"][item["id"]] = _ok_entry(new["headings"], {}, [], len(pages), HOW_TEXT, answer[0])
                break
    return new


def settle_alone(result: Dict[str, Any], content_pages: List[int], page_count: int) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Settle a report with no question to the owner: an item without a section is read on every content page, so a
        heading that was not recognised never costs points, and the pages no item holds stop waiting.

    Inputs:
        result (dict): the result of locate_sections; never changed.
        content_pages (List[int]): the content pages of the report.
        page_count (int): the number of pages of the report.

    Outputs:
        new (dict): a copy with those items ok (`how` is whole_report), `confirmed` true and `settled_by` program, so the
        files never say that the owner confirmed it.

    Raises:
        ValueError: an item has no section and the report has no content page.
    --------------------------------------------------------------------------
    """
    left = _open_items(result)
    if left and not content_pages:
        raise ValueError(f"no content page to read for {', '.join(left)}")
    new = apply_assignments(result, {item_id: [f"p{page}" for page in content_pages] for item_id in left}, page_count, content_pages)
    for item_id in left:
        new["items"][item_id]["how"] = HOW_WHOLE
    new.update(confirmed=True, settled_by="program")
    return new


def _targets(target: Any) -> List[str]:
    """The heading ids of an assignment: one id, `none`, or a comma list (the first gives the title of the note)."""
    if isinstance(target, str):
        return [part.strip() for part in target.split(LIST_SEPARATOR) if part.strip()]
    return list(target)


def apply_assignments(result: Dict[str, Any], assignments: Dict[str, Any], page_count: int,
                      content_pages: Optional[List[int]] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Apply the owner's choices: an item is given a heading or several, or none, and the section is computed again by
        the code, so the owner names headings and never types a page.

    Details:
        The assignments are applied together: two items may swap headings, but a heading cannot end up opening the
        section of two items. A heading given to an item replaces its section (`how` is user, no reason and no
        suggestion left). A list of headings, `S12,S75` (plan 43), gives the item one range each: the first gives the
        title the note sits on, the others are further ranges, for example an annex that belongs to it. Pages may be
        given instead of, or with, the headings (owner, 2026-12-17): `p7-12`, `p3,p9`, `S12,p20-22`; they are added to
        the pages of the section as they are, and an item given pages only has no title, so its note sits on its first
        page. `none` leaves the item without a section, marked as chosen by the owner. With the content pages, the uncovered pages are
        counted again and the suggestions of headings still uncovered are kept.

    Inputs:
        result (dict): the result of locate_sections; never changed.
        assignments (Dict[str, str | list]): item id to a comma list of heading ids and pages (`S12`, `p7-12`), or `none`.
        page_count (int): the number of pages of the report.
        content_pages (List[int] | None): the content pages of the report; None leaves `uncovered` as it is.

    Outputs:
        new (dict): a copy of the result with the assigned items rewritten.

    Raises:
        ValueError: an unknown item or heading id, a `none` mixed with a heading, a page outside the report or a range
            written backwards, or a heading that would open the section of two items.
    --------------------------------------------------------------------------
    """
    new = json.loads(json.dumps(result))
    headings = new["headings"]
    order = {heading["id"]: index for index, heading in enumerate(headings)}
    wanted: Dict[str, List[str]] = {}
    for item_id, target in assignments.items():
        if item_id not in new["items"]:
            raise ValueError(f"unknown item {item_id}")
        parts = _targets(target)
        if not parts or (NONE_WORD in parts and len(parts) > 1):
            raise ValueError(f"item {item_id}: give one or several headings or pages, or none")
        for part in parts:
            if part == NONE_WORD or part in order:
                continue
            if PAGE_TOKEN_RE.match(part):
                _page_list(part, page_count)  # refuses a page outside the report or a backwards range
                continue
            raise ValueError(f"unknown heading {part}")
        wanted[item_id] = parts
    holders: Dict[str, str] = {}
    for item_id, entry in new["items"].items():
        if item_id in wanted:
            continue
        for found in entry.get("ranges", []):
            holders[found["start"]] = item_id
    for item_id, parts in wanted.items():
        for part in parts:
            if part == NONE_WORD or part not in order:
                continue
            if part in holders:
                raise ValueError(f"heading {part} already opens the section of item {holders[part]}")
            holders[part] = item_id
    for item_id, parts in wanted.items():
        if parts == [NONE_WORD]:
            new["items"][item_id] = {"status": STATUS_NOT_FOUND, "how": HOW_USER,
                                     "reason": "no section, as chosen by the owner"}
        else:
            starts = [part for part in parts if part in order]
            pages = sorted({page for part in parts if part not in order for page in _page_list(part, page_count)})
            new["items"][item_id] = _ok_entry(headings, order, starts, page_count, HOW_USER, pages)
    if content_pages is not None:
        _refresh_uncovered(new, content_pages, page_count)
    return new


def _refresh_uncovered(result: Dict[str, Any], content_pages: List[int], page_count: int) -> None:
    """Count the uncovered pages again after the sections changed, keeping the suggestions of headings still uncovered."""
    old = result.get("uncovered") or {}
    block = uncovered_block(result, content_pages, page_count)
    block["suggestions"] = [s for s in old.get("suggestions", []) if s["heading"] in block["headings"]]
    block["attached"] = list(old.get("attached", []))
    block["none"] = [page for page in old.get("none", []) if page in block["pages"]]
    block["page_suggestions"] = [s for s in old.get("page_suggestions", []) if any(page in block["pages"] for page in s["pages"])]
    block["content_pass"] = bool(old.get("content_pass"))
    result["uncovered"] = block


def _page_span(pages: List[int]) -> str:
    """The pages of a section as the owner reads them: runs of consecutive pages joined, p3-6, p8."""
    runs: List[List[int]] = []
    for page in sorted(pages):
        if runs and page == runs[-1][-1] + 1:
            runs[-1].append(page)
        else:
            runs.append([page])
    return ", ".join(f"p{run[0]}" if len(run) == 1 else f"p{run[0]}-{run[-1]}" for run in runs)


def render_headings(result: Dict[str, Any]) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The heading list the owner picks an id from when an item has no section: id, page, line of the page (1-based, as an
        editor counts, so a section that starts or ends in the middle of a page can be located) and title indented by depth.

    Inputs:
        result (dict): the result of locate_sections.

    Outputs:
        text (str): one line per heading; ids, pages and heading titles only.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    return "\n".join(f"{heading['id']}  p{heading['page']} l{heading['line'] + 1}  {'  ' * (min(heading['depth'], 6) - 1)}{heading['title']}"
                     for heading in result.get("headings", []))


UNRESOLVED_WORDS = {STATUS_NOT_FOUND: "NOT FOUND", STATUS_CONFLICT: "CONFLICT", STATUS_INVALID: "NO ANSWER"}


def render_map(result: Dict[str, Any], rubric: dict) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The map the owner reads before the grading: for each item the section it will be graded on, its pages and how
        it was found, or why it has none and the model's guess.

    Inputs:
        result (dict): the result of locate_sections or apply_assignments.
        rubric (dict): the rubric, for the item titles.

    Outputs:
        text (str): one line per item in rubric order. It holds ids, titles of the rubric and of the headings, and
        page numbers; no text of a page.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    lines = []
    for item in rubric["items"]:
        entry = result["items"].get(item["id"], {"status": STATUS_NOT_FOUND, "reason": "not located"})
        head = f"{item['id']}  {item.get('title', '')}"
        if entry["status"] == STATUS_OK:
            where = f"{entry['title_id']}, {_page_span(entry['pages'])}" if entry.get("title_id") else _page_span(entry["pages"])
            lines.append(f"{head} -> {entry['title'] or 'pages given by the owner'} ({where}) [{entry.get('how', '')}]")
            continue
        line = f"{head} -> {UNRESOLVED_WORDS.get(entry['status'], entry['status'])}: {entry.get('reason', '')}"
        guess = entry.get("suggestion")
        if guess:
            line += f"; guess: {guess['title']} ({guess['title_id']}, p{guess['page']})"
        lines.append(line)
    block = result.get("uncovered") or {}
    pending = uncovered_pages(result)
    if pending:
        # Plan 43: the content pages no item holds, the headings that open them and the model's guess.
        lines.append(f"NOT USED by any item: {_page_span(pending)}; opened by {', '.join(block['headings']) or 'no heading'}")
        for guess in block.get("suggestions", []):
            lines.append(f"  guess: {guess['heading']} belongs to {guess['item']}")
        for guess in block.get("page_suggestions", []):
            lines.append(f"  guess by the text: {_page_span(guess['pages'])} look like {guess['item']}")
    if block.get("none"):
        lines.append(f"Settled by the model as belonging to no item: {_page_span(block['none'])}")
    added = [(item_id, entry["added_pages"]) for item_id, entry in result["items"].items() if entry.get("added_pages")]
    for item_id, found in added:
        lines.append(f"  {item_id} also holds {_page_span(found)}, given to it by what their text says")
    lines.extend(_check_lines(result.get("heading_check")))
    return "\n".join(lines)


def _check_lines(report: Optional[Dict[str, Any]]) -> List[str]:
    """The lines of the map about the check of the headings against the PDF (heading_check), empty when none was made."""
    if not report:
        return []
    if report.get("no_pdf") or report.get("no_text_layer"):
        return ["Titles NOT checked against the PDF: " + ("the PDF is missing" if report.get("no_pdf") else "it has no text layer")]
    lines = [f"Titles checked against the PDF: {report['layout']} confirmed by the layout, {report['asked']} page(s) put to the "
             f"vision model, {len(report['dropped'])} dropped, {len(report['added'])} added"
             + (f", {report['unanswered']} page(s) with no usable answer" if report.get("unanswered") else "")]
    lines.extend(f"  dropped (not a title on the page): p{found['page']} {found['title']}" for found in report["dropped"])
    lines.extend(f"  added (a title the converter missed): p{found['page']} {found['title']}" for found in report["added"])
    lines.extend(f"  title seen on the page but not found in its text: p{found['page']} {found['title']}" for found in report["unplaced"])
    return lines
