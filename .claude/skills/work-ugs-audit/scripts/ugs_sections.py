"""
ugs_sections - the sections of a report and the section of each rubric item (Issue #126, plan 37).

Pipeline stage: work-ugs-audit, before the grade step. The headings of the page files give the map of the report. One
model call names, for each rubric item, the headings that open and close its section, and the code turns that answer
into the exact pages of the section. The grader and the auditor then see those pages and no other, and the note of an
item is placed on the title of its section (owner, 2026-12-07). Nothing here reads the text of a page except its
headings, and no model tag is named (R2).
"""
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ugs_bridge import NotRun
from ugs_config import default_path
from ugs_text import StepContext, fill

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
HEADINGS_FILE = Path(__file__).resolve().parent.parent / "assets" / "section_headings.json"
TEXT_CHARS_KEY = "sections.item_text_chars"
END = "END"
STATUS_OK = "ok"
STATUS_NOT_FOUND = "section_not_found"
STATUS_CONFLICT = "section_conflict"
STATUS_INVALID = "section_invalid"
EMPHASIS_RE = re.compile(r"[*_`]+")
PAREN_OPEN_RE = re.compile(r"\(\s+")
PAREN_CLOSE_RE = re.compile(r"\s+\)")


def read_settings(path: Optional[Path] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the settings of the locate step: the characters of each item shown to the model and the patterns of the
        headings that are not sections.

    Inputs:
        path (Path or None): the configuration JSON; None reads ugs_config.default_path(). The patterns always come
            from assets/section_headings.json.

    Outputs:
        settings (dict): item_text_chars (a positive int) and not_section_patterns (a list of compiled patterns).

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
    entry = raw.get(TEXT_CHARS_KEY) if isinstance(raw, dict) else None
    value = entry.get("value") if isinstance(entry, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"key '{TEXT_CHARS_KEY}' is missing or not a positive whole number in {config_path.name}")
    patterns = data.get("not_section_patterns") if isinstance(data, dict) else None
    if not isinstance(patterns, list) or not patterns:
        raise ValueError(f"'not_section_patterns' is missing in {HEADINGS_FILE.name}")
    try:
        compiled = [re.compile(pattern, re.IGNORECASE) for pattern in patterns]
    except re.error as exc:
        raise ValueError(f"a pattern of {HEADINGS_FILE.name} does not compile: {exc}") from None
    return {"item_text_chars": value, "not_section_patterns": compiled}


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
        level (the number of # marks), title (emphasis marks removed) and first_on_page (True when it is the first
        non-empty line of its page).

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
            headings.append({"id": "S%02d" % (len(headings) + 1), "page": number, "line": index,
                             "level": len(match.group(1)), "title": title, "first_on_page": index == first})
    return headings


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


def _schema_for(schema: dict, item_count: int, heading_ids: List[str]) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        The locate schema of one report: one entry per item, and only the heading ids of the report as start and stop
        (END as a stop only), so a constrained decoder cannot invent a heading.

    Inputs:
        schema (dict): the shared `sections` schema; never changed.
        item_count (int): the number of rubric items.
        heading_ids (List[str]): the ids of the headings of the report.

    Outputs:
        schema (dict): a copy with the counts and the enums fixed.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    fixed = json.loads(json.dumps(schema))
    items = fixed["properties"]["items"]
    items.update(minItems=item_count, maxItems=item_count)
    ranges = items["items"]["properties"]["ranges"]["items"]["properties"]
    ranges["start"]["enum"] = list(heading_ids)
    ranges["stop"]["enum"] = list(heading_ids) + [END]
    return fixed


def _parse_answer(answer: Any, headings: List[Dict[str, Any]], item_ids: List[str], page_count: int
                  ) -> Tuple[Dict[str, List[Tuple[str, str]]], Dict[str, List[int]], List[str]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read a locate answer and say what is wrong with it: an unknown item or heading, a stop that does not come after
        its start, a missing or repeated item. An item with an empty list of ranges is valid (the report has no section
        for it).

    Inputs:
        answer (Any): the model answer.
        headings (List[dict]): the heading map.
        item_ids (List[str]): the ids of the rubric items.
        page_count (int): the number of pages of the report.

    Outputs:
        result (tuple): (ranges, pages, problems), the first two keyed by item id, only for the items whose ranges are
        all valid, problems being sentences without any text of the report.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    problems: List[str] = []
    ranges: Dict[str, List[Tuple[str, str]]] = {}
    pages: Dict[str, List[int]] = {}
    entries = answer.get("items") if isinstance(answer, dict) else None
    if not isinstance(entries, list):
        return ranges, pages, ["the answer has no list `items`"]
    seen = set()
    for entry in entries:
        item_id = entry.get("id") if isinstance(entry, dict) else None
        if item_id not in item_ids:
            problems.append(f"unknown item {item_id!r}")
            continue
        if item_id in seen:
            problems.append(f"item {item_id} is given twice")
            continue
        seen.add(item_id)
        raw = entry.get("ranges")
        if not isinstance(raw, list):
            problems.append(f"item {item_id} has no list of ranges")
            continue
        good, covered, bad = [], set(), False
        for pair in raw:
            start = pair.get("start") if isinstance(pair, dict) else None
            stop = pair.get("stop") if isinstance(pair, dict) else None
            try:
                covered.update(pages_for_range(headings, start, stop, page_count))
                good.append((start, stop))
            except ValueError as exc:
                problems.append(f"item {item_id}: {exc}")
                bad = True
        if not bad:
            ranges[item_id] = good
            pages[item_id] = sorted(covered)
    for item_id in item_ids:
        if item_id not in seen:
            problems.append(f"item {item_id} has no entry")
    return ranges, pages, problems


def _clashes(ranges: Dict[str, List[Tuple[str, str]]]) -> Dict[str, List[str]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find the items that start at the same heading: two evaluations must never sit in one section title.

    Inputs:
        ranges (dict): item id to its list of (start, stop) pairs.

    Outputs:
        clashes (dict): heading id to the sorted ids of the items that start there, only where there are at least two.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    by_start: Dict[str, set] = {}
    for item_id, pairs in ranges.items():
        for start, _stop in pairs:
            by_start.setdefault(start, set()).add(item_id)
    return {start: sorted(ids) for start, ids in by_start.items() if len(ids) > 1}


def _items_block(rubric: dict, limit: int) -> str:
    """One line per item: its id, its title and the first `limit` characters of its text on one line."""
    lines = []
    for item in rubric["items"]:
        text = " ".join(str(item.get("text") or "").split())[:limit]
        lines.append(f"{item['id']} | {item.get('title', '')} | {text}")
    return "\n".join(lines)


def locate_sections(rubric: dict, pages: List[str], call: Callable, ctx: StepContext) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Name the section of every rubric item: the heading that opens it, the pages it covers and the title the note of
        the item is placed on.

    Details:
        A report with no heading makes no model call: every item is section_not_found. Otherwise one model call lists
        the headings and the items. An invalid answer or two items on one heading are asked again, up to
        ctx.grade_retries times, naming the faults. An item the model leaves with no range is accepted as
        section_not_found. At the end an item still in a clash is section_conflict and one still invalid is
        section_invalid; the others keep their sections.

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
    item_ids = [item["id"] for item in rubric["items"]]
    if not headings:
        return {"headings": [], "items": {item_id: {"status": STATUS_NOT_FOUND, "reason": "the report has no heading"}
                                          for item_id in item_ids}}
    order = {heading["id"]: index for index, heading in enumerate(headings)}
    heading_block = "\n".join(f"{h['id']} | p{h['page']} | {h['title']}" for h in headings)
    items_block = _items_block(rubric, settings["item_text_chars"])
    schema = _schema_for(ctx.schemas["sections"], len(item_ids), [h["id"] for h in headings])

    feedback = ""
    ranges: Dict[str, List[Tuple[str, str]]] = {}
    covered: Dict[str, List[int]] = {}
    problems: List[str] = []
    clashes: Dict[str, List[str]] = {}
    last_error: Optional[NotRun] = None
    answered = False
    for _attempt in range(ctx.grade_retries + 1):
        prompt = fill(ctx.prompts["sections"], {"FEEDBACK": feedback, "HEADINGS": heading_block,
                                                "ITEMS": items_block})
        try:
            answer = call(prompt, schema)
        except NotRun as error:
            if not error.retryable:
                raise
            last_error = error
            continue
        answered = True
        ranges, covered, problems = _parse_answer(answer, headings, item_ids, len(pages))
        clashes = _clashes(ranges)
        if not problems and not clashes:
            break
        notes = list(problems) + [f"items {', '.join(ids)} all start at heading {start}; each item needs its own title"
                                  for start, ids in sorted(clashes.items())]
        feedback = "Your previous answer was refused: " + "; ".join(notes) + ". Answer again for every item."
    if not answered:
        raise last_error if last_error is not None else NotRun("invalid", "the locate call gave no answer")

    clashing = {item_id for ids in clashes.values() for item_id in ids}
    result: Dict[str, Any] = {}
    for item_id in item_ids:
        if item_id not in ranges:
            reasons = [p for p in problems if f"item {item_id}" in p]
            result[item_id] = {"status": STATUS_INVALID, "reason": "; ".join(reasons) or "the answer was refused"}
        elif item_id in clashing:
            result[item_id] = {"status": STATUS_CONFLICT, "reason": "another item starts at the same heading"}
        elif not ranges[item_id]:
            result[item_id] = {"status": STATUS_NOT_FOUND, "reason": "no heading holds this item"}
        else:
            first = min((start for start, _stop in ranges[item_id]), key=lambda start: order[start])
            heading = headings[order[first]]
            result[item_id] = {"status": STATUS_OK, "ranges": [{"start": a, "stop": b} for a, b in ranges[item_id]],
                               "pages": covered[item_id], "title_id": first, "title": heading["title"],
                               "page": heading["page"]}
    return {"headings": headings, "items": result}
