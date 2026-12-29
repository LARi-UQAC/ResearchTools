# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude (Anthropic)
# Created: 2026-12-27
"""Every part of a report reaches the grader, and this module proves it.

Three parts. `complete_sections` gives the text that falls between two sections, and the pages no item holds, to the items
beside them. `search_whole_report` reads the rest of the report again for an item that lost points. `check` counts, from
what was really sent to the grader, the characters, tables, figures and pictures that no item received.

Command: python evidence_coverage.py --work DIR [--loop N]   numbers and ids only, exit 0 when every report was read whole,
3 when a part was not, 2 on a refusal.
"""
import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set

import page_coverage
import ugs_config
import ugs_sections
from ugs_grade import _item_text, grade_item
from ugs_revise import PICTURE_NOTES_NAME, _earlier_grade_text, _read_notes, needs_revision, picture_markers
from ugs_text import NotRun, StepContext, fill, page_blocks

COVERAGE_NAME = "evidence_coverage.json"
OPTION = "grade.whole_report"
COMPLETE_PROMPT = "complete_item"
NOTE_PROMPT = "evidence_note"
COMPLETED = "completed"
EXIT_OK, EXIT_REFUSED, EXIT_UNREAD = 0, 2, 3


def enabled() -> bool:
    """Whether the first loop reads the whole report (`grade.whole_report`). Raises ugs_config.ConfigError when the key is missing."""
    return ugs_config.load(ugs_config.default_path())[OPTION] is True


def _lines(text: str) -> Set[int]:
    """The indexes of the lines of a page that hold something."""
    return {index for index, line in enumerate(text.split("\n")) if line.strip()}


def _given(result: Dict[str, Any], item_id: str, numbers: List[int], pages: List[str]) -> Dict[int, Set[int]]:
    """The lines of each page an item receives when it is sent these pages, with the cuts of its section."""
    entry = result["items"][item_id]
    segments = ugs_sections.entry_segments(result.get("headings", []), entry)
    out: Dict[int, Set[int]] = {}
    for number in numbers:
        if not 1 <= number <= len(pages):
            continue
        whole = _lines(pages[number - 1])
        found = segments.get(number)
        out[number] = whole if found is None else {i for i in whole if any(a <= i and (b is None or i < b) for a, b in found)}
    return out


def complete_sections(result: Dict[str, Any], pages: List[str], content_pages: List[int], element_pages: Set[int]) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Leave no text of a content page outside every item.

    Details:
        A page no item holds joins the item of the nearest page (the page before first), unless the model said it belongs to
        no item (a contents list) and it holds no figure, table or picture. A page cut at a heading whose text is in no item
        is given whole (`whole_pages`) to the items that hold it.

    Inputs:
        result (dict): the sections of the report; never changed.
        pages (List[str]): the page texts.
        content_pages (List[int]): the content pages.
        element_pages (Set[int]): the pages that hold a figure, a table or a picture.

    Outputs:
        new (dict): the completed copy; equal to the input when nothing was missing.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    new = json.loads(json.dumps(result))
    items = {key: entry for key, entry in new["items"].items() if entry.get("status") == ugs_sections.STATUS_OK and entry.get("pages")}
    if not items:
        return new
    said_none = set((new.get("uncovered") or {}).get("none", []))
    held = {page for entry in items.values() for page in entry["pages"]}
    for page in content_pages:
        if page in held or (page in said_none and page not in element_pages):
            continue
        near = min(held, key=lambda other: (abs(other - page), other > page))
        for entry in items.values():
            if near in entry["pages"]:
                entry["pages"] = sorted(set(entry["pages"]) | {page})
                entry["added_pages"] = sorted(set(entry.get("added_pages", [])) | {page})
                break
    for page in content_pages:
        holders = [key for key, entry in items.items() if page in entry["pages"]]
        if not holders:
            continue
        read = set().union(*(_given(new, key, [page], pages).get(page, set()) for key in holders))
        if _lines(pages[page - 1]) - read:
            for key in holders:
                items[key]["whole_pages"] = sorted(set(items[key].get("whole_pages", [])) | {page})
    if new.get("uncovered"):
        held = {page for entry in items.values() for page in entry["pages"]}
        for key in ("pages", "none"):
            new["uncovered"][key] = [page for page in new["uncovered"].get(key, []) if page not in held]
    return new


def search_whole_report(item: dict, record: dict, pages: List[str], section_pages: List[int], call: Callable, ctx: StepContext,
                        language: str, note: str, report_id: Optional[str] = None) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Look for the missing proof of one item in every page of the report, so a figure or an annex far from its section counts.

    Details:
        Nothing is asked for an item with no loss, or already searched (`completed_pages`). The pages are read in as few
        questions as the window allows, the nearest pages first. A new grade is kept only when its score is higher; it is
        audited on the pages it was read on (`pages_sent`, `revised_from`).

    Inputs:
        item, record (dict): the rubric item and its first grade.
        pages (List[str]): the page texts, with the picture descriptions.
        section_pages (List[int]): the pages the first reader had.
        call, ctx, language, note, report_id: as ugs_grade.grade_item; the prompt is `complete_item`.

    Outputs:
        dict: the record, with `completed_pages` (every page read) and, when better, `revision` completed and `revised_from`.

    Raises:
        NotRun: a refusal that is not retryable (the server is gone).
    --------------------------------------------------------------------------
    """
    if "completed_pages" in record or not needs_revision(record, item):
        return record
    full_note = note + "\n\n" + _earlier_grade_text(record, item)
    overhead = ctx.count(fill(ctx.prompts[COMPLETE_PROMPT], {"ITEM": _item_text(item), "SECTIONS": "", "LEVELS": str(ctx.levels),
                                                             "LANGUAGE_OF_REPORT": language, "CALIBRATION_NOTE": full_note}))
    budget = ctx.window_tokens - ctx.reserve_tokens - overhead

    def fits(numbers: List[int]) -> bool:
        """Whether these pages fit the window."""
        try:
            return ctx.count(page_blocks(pages, sorted(numbers))) <= budget
        except NotRun as error:
            if error.kind == "over_budget":
                return False
            raise

    middle = sorted(section_pages)[len(section_pages) // 2] if section_pages else 1
    left = sorted((n for n in range(1, len(pages) + 1) if pages[n - 1].strip()), key=lambda n: (abs(n - middle), n))
    best, read = record, set(record.get("pages_sent") or [])
    while left:
        window: List[int] = []
        for number in list(left):
            if fits(window + [number]):
                window.append(number)
                left.remove(number)
        if not window:  # one page larger than the window: refused before the run by the preflight
            break
        found = grade_item(item, pages, call, ctx, language, full_note, report_id, section_pages=sorted(window), prompt_name=COMPLETE_PROMPT)
        if found.get("status") != "rated":
            continue
        read.update(window)
        if best.get("status") != "rated" or float(found.get("score") or 0) > float(best.get("score") or 0):
            best = dict(found, revision=COMPLETED, revised_from={k: v for k, v in record.items() if k != "revised_from"})
    return dict(best, completed_pages=sorted(read))


def check(pages: List[str], result: Dict[str, Any], grade: dict, content_pages: List[int], elements: List[dict],
          notes: Dict[str, Any]) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Prove that every part of the report was given to the grader, from the pages each grade record says it was sent.

    Inputs:
        pages (List[str]): the page texts, without descriptions.
        result (dict): the sections used.
        grade (dict): the grade document; a record that is not rated proves nothing.
        content_pages (List[int]): the content pages.
        elements (List[dict]): the figures and tables found in the PDF, with `page` and `element_type`.
        notes (dict): the `pages` of picture_notes.json (page -> {pictures} or {missing}).

    Outputs:
        dict: complete (bool); characters {total, read, set_aside, unread}; unread_pages; set_aside_pages (covers and contents
        lists no item needs); elements {type: {total, unread}}; pictures {total, described, title_only_pages}. Numbers only.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    read: Dict[int, Set[int]] = {}
    for record in grade.get("items", []):
        if record.get("status") not in ("rated", "not_applicable") or record["item_id"] not in result["items"]:
            continue
        whole = list(record.get("completed_pages") or []) + (list(record.get("pages_sent") or []) if record.get("revised_from") else [])
        for number in whole:
            if 1 <= number <= len(pages):
                read.setdefault(number, set()).update(_lines(pages[number - 1]))
        first = record.get("revised_from") or record
        for number, lines in _given(result, record["item_id"], list(first.get("pages_sent") or []), pages).items():
            read.setdefault(number, set()).update(lines)
    none = set((result.get("uncovered") or {}).get("none", []))
    size = {"total": 0, "read": 0, "set_aside": 0, "unread": 0}
    aside, unread = [], []
    for number, text in enumerate(pages, start=1):
        lines = text.split("\n")
        todo = _lines(text)
        length = lambda indexes: sum(len(lines[i]) for i in indexes)  # noqa: E731
        got = todo & read.get(number, set())
        size["total"] += length(todo)
        size["read"] += length(got)
        if todo - got:
            may_wait = not got and (number not in content_pages or number in none)
            (aside if may_wait else unread).append(number)
            size["set_aside" if may_wait else "unread"] += length(todo - got)
    kinds: Dict[str, Dict[str, int]] = {}
    for element in elements:
        entry = kinds.setdefault(str(element.get("element_type")), {"total": 0, "unread": 0})
        entry["total"] += 1
        entry["unread"] += element.get("page") in unread or (element.get("page") in aside and element.get("page") in content_pages)
    marked = {n: picture_markers(t) for n, t in enumerate(pages, start=1) if picture_markers(t)}
    seen = {n for n in marked if "pictures" in (notes.get(str(n)) or {})}
    return {"complete": not unread and not any(kind["unread"] for kind in kinds.values()), "characters": size, "unread_pages": unread,
            "set_aside_pages": aside, "elements": kinds,
            "pictures": {"total": sum(marked.values()), "described": sum(marked[n] for n in seen), "title_only_pages": sorted(set(marked) - seen)}}


def load_elements(work: Path, report_id: str) -> List[dict]:
    """The elements of a prepared report, [] when the folder has none (an old one)."""
    try:
        data = json.loads((work / report_id / "elements.json").read_text(encoding="utf-8"))
    except OSError:
        return []
    return data if isinstance(data, list) else next((v for v in data.values() if isinstance(v, list)), [])


def check_saved(work: Path, report_id: str, loop: int, pages: List[str]) -> Dict[str, Any]:
    """
    Purpose: Run `check` on the files of one report and one loop.
    Inputs: work (Path), report_id (str), loop (int), pages (List[str]): the page texts.
    Outputs: the result of check.
    Raises: OSError or ValueError when sections.json or grade.json cannot be read.
    """
    folder = work / f"loop-{loop}" / report_id
    read = lambda name: json.loads((folder / name).read_text(encoding="utf-8"))  # noqa: E731
    try:
        kinds = page_coverage.report_kinds(work, report_id)
        content = sorted(kinds["content"] + [p for p in kinds["blank"] if picture_markers(pages[p - 1])])
    except page_coverage.CoverageError:
        content = list(range(1, len(pages) + 1))
    return check(pages, read("sections.json"), read("grade.json"), content, load_elements(work, report_id),
                 _read_notes(folder / PICTURE_NOTES_NAME)["pages"])


def main(argv: Optional[List[str]] = None) -> int:
    """Print one JSON line per graded report. Exit 0 every part was read, 3 a part was not, 2 nothing to check."""
    from ugs_run import read_pages  # imported here: ugs_run imports this module
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", required=True)
    parser.add_argument("--loop", type=int, default=1)
    args = parser.parse_args(argv)
    work = Path(args.work)
    found = sorted(path.parent.name for path in (work / f"loop-{args.loop}").glob("*/grade.json"))
    if not found:
        print(json.dumps({"status": "refused", "reason": "no graded report in this loop"}))
        return EXIT_REFUSED
    code = EXIT_OK
    for report_id in found:
        line = check_saved(work, report_id, args.loop, read_pages(work, report_id))
        print(json.dumps({"report_id": report_id, **line}))
        code = code if line["complete"] else EXIT_UNREAD
    return code


if __name__ == "__main__":
    sys.exit(main())
