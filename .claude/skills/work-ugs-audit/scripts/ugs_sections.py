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
SUBTITLE_RE = re.compile(r"^#{2,6}\s+(.+?)\s*$", re.M)
END = "END"
STATUS_OK = "ok"
STATUS_NOT_FOUND = "section_not_found"
STATUS_CONFLICT = "section_conflict"
STATUS_INVALID = "section_invalid"
EMPHASIS_RE = re.compile(r"[*_`]+")
NUMBER_RE = re.compile(r"^(\d+(?:\.\d+)*)\.?(?:\s|$)")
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
    for key in (TEXT_CHARS_KEY, SNIPPET_CHARS_KEY):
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
    return {"item_text_chars": value, "heading_text_chars": numbers[SNIPPET_CHARS_KEY], **compiled}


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


def _heading_block(headings: List[Dict[str, Any]], page_count: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The headings as the model reads them: one line each with its id, the pages its section covers and its title,
        indented by depth, so a chapter and its subsections can be told apart and the extent of each is visible.

    Inputs:
        headings (List[dict]): the result of build_headings.
        page_count (int): the number of pages of the report.

    Outputs:
        block (str): the lines joined by a newline.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    lines = []
    for index, heading in enumerate(headings):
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
    note = feedback
    last_error: Optional[NotRun] = None
    answered = False
    for _attempt in range(ctx.grade_retries + 1):
        prompt = fill(ctx.prompts["sections"], {"FEEDBACK": note, "HEADINGS": headings_block,
                                                "ITEM": _item_block(item, limit)})
        try:
            answer = call(prompt, schema)
        except NotRun as error:
            if not error.retryable:
                raise
            last_error = error
            continue
        answered = True
        starts = answer.get("starts") if isinstance(answer, dict) else None
        unknown = [] if not isinstance(starts, list) else [start for start in starts if start not in order]
        if isinstance(starts, list) and not unknown:
            return sorted(set(starts), key=lambda start: order[start])
        note = ("Your previous answer was refused: " + ("`starts` must be a list of heading ids" if not isinstance(starts, list)
                else "unknown heading " + ", ".join(map(str, unknown))) + ". Answer again.")
    if not answered and last_error is not None:
        raise last_error
    return None


def locate_sections(rubric: dict, pages: List[str], call: Callable, ctx: StepContext) -> Dict[str, Any]:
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
        times, then it is section_conflict. An item with no heading is section_not_found, one with no valid answer
        section_invalid.

    Inputs:
        rubric (dict): the rubric, with items carrying id, title and text.
        pages (List[str]): the page texts.
        call (Callable): the model call, call(prompt, schema) -> dict.
        ctx (StepContext): the step context; prompts["sections"], schemas["sections"] and grade_retries are read.

    Outputs:
        result (dict): headings (the map) and items, a map from item id to {status, and for ok: ranges, pages,
        title_id, title, page; otherwise reason}. It holds no text of a page.

    Raises:
        NotRun: a model refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    settings = read_settings()
    headings = build_headings(pages, settings)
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
            how[item["id"]] = "title"
            holder[match["id"]] = item["id"]
    for item in items:
        if item["id"] not in chosen:
            chosen[item["id"]] = _ask_item(item, block, order, call, ctx, schema, limit, "")
            how[item["id"]] = "model"

    conflict: Dict[str, str] = {}
    for item in items:
        item_id = item["id"]
        if how[item_id] == "title":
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

    result: Dict[str, Any] = {}
    for item in items:
        item_id = item["id"]
        starts = chosen[item_id]
        if starts is None:
            result[item_id] = {"status": STATUS_INVALID, "reason": "no valid answer for this item"}
        elif item_id in conflict:
            result[item_id] = {"status": STATUS_CONFLICT,
                               "reason": f"another item ({conflict[item_id]}) opens at the same heading"}
        elif not starts:
            result[item_id] = {"status": STATUS_NOT_FOUND, "reason": "no heading holds this item"}
        else:
            covered: set = set()
            ranges = []
            for start in starts:
                stop = section_stop(headings, order[start])
                covered.update(pages_for_range(headings, start, stop, len(pages)))
                ranges.append({"start": start, "stop": stop})
            first = headings[order[starts[0]]]
            result[item_id] = {"status": STATUS_OK, "ranges": ranges, "pages": sorted(covered),
                               "title_id": first["id"], "title": first["title"], "page": first["page"],
                               "how": how[item_id]}
    return {"headings": headings, "items": result}
