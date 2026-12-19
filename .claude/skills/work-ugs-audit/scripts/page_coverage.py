# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
page_coverage - a counter that proves every content page of a report is used in an evaluation (Issue #126, plan 43,
owner 2026-12-07).

It reads the files of one report and one loop (report_meta.json, sections.json, grade.json, language.json) and gives the
same numbers on every run: no model, no clock. A content page is covered when it belongs to the section of an item AND
the grade record of that item says the page was sent to the model. The language step is read against the pages it
should have judged. The document holds page numbers, item ids and counts only, never text of the report. Stage: after
grading (ugs_driver run line, annex checks) and on demand.

Exit codes of the command line: 0 every content page is covered, 1 pages are not covered or the language step missed
pages (they are listed), 2 refusal (R12): a missing file, a page of a section that was not sent, a missing setting.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ugs_config

SETTINGS_PATH = SCRIPTS_DIR.parent / "assets" / "page_coverage.json"
META_NAME_KEY = "reports.meta_file_name"
SECTIONS_NAME = "sections.json"
GRADE_NAME = "grade.json"
LANGUAGE_NAME = "language.json"
LOOP_STATE_NAME = "loop_state.json"
PAGES_DIR = "pages"
SECTION_OK = "ok"
RATED = "rated"
NOT_RUN = "not_run"
SOURCE_RECORDED = "recorded"
SOURCE_SECTION = "section_pages"
EXIT_DONE, EXIT_UNCOVERED, EXIT_REFUSED = 0, 1, 2
PAGE_COVERAGE_CHECK_ID = "page_coverage"  # the row of the annex table of checks (plan 43 task 4)


class CoverageError(ValueError):
    """Raised when a file is missing or unreadable or a setting is missing."""


class PageNotSentError(CoverageError):
    """Raised when a rated item's section holds a page its record says was not sent to the model (ids and numbers only)."""

    def __init__(self, item_id: str, pages: List[int]):
        """Purpose: Name the item and the pages. Inputs: item_id (str), pages (List[int]) - the pages not sent."""
        super().__init__(f"item {item_id}: pages {page_ranges(pages)} of its section were not sent to the model")
        self.item_id = item_id
        self.pages = list(pages)


def load_settings(path: Path = SETTINGS_PATH) -> Dict[str, Any]:
    """
    Purpose: Read the roles whose pages are front matter and the roles whose pages are never read (data, R0 and R6).
    Inputs:
        path (Path): assets/page_coverage.json by default.
    Outputs:
        Dict[str, Any]: `front_roles` and `excluded_roles`, lists of role names of report_meta.json.
    Raises:
        CoverageError: the file is unreadable or a key is missing or malformed (named, R3).
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CoverageError(f"cannot read {Path(path).name}: {exc}") from exc
    found: Dict[str, Any] = {}
    for key in ("front_roles", "excluded_roles"):
        entry = data.get(key) if isinstance(data, dict) else None
        value = entry.get("value") if isinstance(entry, dict) else None
        if not isinstance(value, list) or not all(isinstance(role, str) for role in value):
            raise CoverageError(f"missing or malformed key '{key}' in {Path(path).name}")
        found[key] = value
    return found


def page_ranges(numbers: List[int]) -> str:
    """
    Purpose: Write sorted page numbers as ranges, for example [2, 5, 6, 7] gives "2, 5-7".
    Inputs:
        numbers (List[int]): page numbers.
    Outputs:
        str: the ranges, "" for no page.
    """
    pages = sorted(set(numbers))
    parts: List[str] = []
    index = 0
    while index < len(pages):
        end = index
        while end + 1 < len(pages) and pages[end + 1] == pages[end] + 1:
            end += 1
        parts.append(str(pages[index]) if end == index else f"{pages[index]}-{pages[end]}")
        index = end + 1
    return ", ".join(parts)


def _read_json(path: Path) -> Any:
    """
    Purpose: Read a JSON file of the work folder.
    Inputs:
        path (Path): the file.
    Outputs:
        Any: the parsed content.
    Raises:
        CoverageError: the file is missing or not JSON.
    """
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CoverageError(f"cannot read {path.name}: {exc}") from exc


def _current_loop(work: Path) -> int:
    """
    Purpose: Read the current loop of the work folder (loop_state.json), 1 when there is none.
    Inputs:
        work (Path): the work folder.
    Outputs:
        int: the loop number.
    """
    state = work / LOOP_STATE_NAME
    if not state.is_file():
        return 1
    loop = _read_json(state).get("loop", 1)
    return loop if isinstance(loop, int) and not isinstance(loop, bool) and loop >= 1 else 1


def _pages_of(meta: dict, report_dir: Path) -> int:
    """
    Purpose: Count the pages of a report: the per-page quality records of report_meta.json, else the page files.
    Inputs:
        meta (dict): report_meta.json.
        report_dir (Path): the report folder.
    Outputs:
        int: the number of pages.
    Raises:
        CoverageError: no page can be counted.
    """
    quality = meta.get("text_quality")
    if isinstance(quality, list) and quality:
        return max(len(quality), max((entry.get("page", 0) for entry in quality if isinstance(entry, dict)), default=0))
    files = list((report_dir / PAGES_DIR).glob("p*.md"))
    if not files:
        raise CoverageError("the report has no page record and no page file")
    return len(files)


def _role_pages(meta: dict, roles: List[str]) -> List[int]:
    """
    Purpose: List the pages of the front roles named in the settings.
    Inputs:
        meta (dict): report_meta.json.
        roles (List[str]): the role names.
    Outputs:
        List[int]: the pages, unsorted, without duplicates.
    """
    found = set()
    for role in roles:
        pages = (meta.get("front_roles") or {}).get(role)
        if isinstance(pages, list):
            found.update(page for page in pages if isinstance(page, int))
    return sorted(found)


def _language_part(language_doc: Optional[dict], expected: List[int]) -> Optional[Dict[str, Any]]:
    """
    Purpose: Read the pages the language step judged against the pages it should have judged.
    Inputs:
        language_doc (dict | None): language.json, None when the step left none.
        expected (List[int]): every page that is neither excluded nor blank.
    Outputs:
        dict | None: expected, judged, not_run and missing (page numbers and counts), None without language.json.
    """
    if language_doc is None:
        return None
    try:
        records = {int(number): record for number, record in (language_doc.get("pages") or {}).items()}
    except (TypeError, ValueError) as exc:
        raise CoverageError("language.json holds a page key that is not a page number") from exc
    not_run = sorted(number for number in expected if records.get(number, {}).get("not_run"))
    judged = [number for number in expected if number in records and not records[number].get("not_run")]
    missing = [number for number in expected if number not in records]
    return {"expected": len(expected), "judged": len(judged), "not_run": not_run, "missing": missing}


def report_kinds(work: Path, report_id: str, settings_path: Path = SETTINGS_PATH) -> Dict[str, Any]:
    """
    Purpose: Sort the pages of a report by kind from report_meta.json alone: excluded (the cover and the signature pages),
        front (the pages of the front roles), blank (a page with no text) and content (every other page), plan 43.
    Inputs:
        work (Path): the work folder (_correction).
        report_id (str): the report, for example R01.
        settings_path (Path): the front roles file.
    Outputs:
        Dict[str, Any]: `pages_total`, `excluded`, `front`, `blank` and `content`, page numbers in ascending order, and
        `meta` (report_meta.json) for the callers that read more of it.
    Raises:
        CoverageError: a file is missing or a setting is missing.
    """
    settings = load_settings(settings_path)
    work = Path(work)
    report_dir = work / report_id
    meta_name = ugs_config.load(ugs_config.default_path())[META_NAME_KEY]
    meta = _read_json(report_dir / meta_name)
    total = _pages_of(meta, report_dir)
    excluded = sorted({entry["page"] for entry in meta.get("excluded_pages", [])
                       if isinstance(entry, dict) and isinstance(entry.get("page"), int)}
                      | set(_role_pages(meta, settings["excluded_roles"])))
    front = [page for page in _role_pages(meta, settings["front_roles"]) if page not in excluded]
    quality = {entry.get("page"): entry for entry in meta.get("text_quality", []) if isinstance(entry, dict)}
    blank = [page for page in range(1, total + 1)
             if page not in excluded and page not in front and quality.get(page, {}).get("empty")]
    content = [page for page in range(1, total + 1) if page not in excluded and page not in front and page not in blank]
    return {"pages_total": total, "excluded": excluded, "front": front, "blank": blank, "content": content, "meta": meta}


def build_document(work: Path, report_id: str, loop: Optional[int] = None,
                   settings_path: Path = SETTINGS_PATH) -> Dict[str, Any]:
    """
    Purpose: Count the pages of a report by kind and say which content pages an item used (plan 43).
    Details: Kinds: excluded (the cover and the signature pages of report_meta.json), front (the pages of the front
        roles), blank (a page with no text), content (every other page). A content page is covered when an item whose
        section is ok holds it and its grade record lists it in `pages_sent`; a record written before `pages_sent`
        existed has none, so its section pages are read and the item is listed under records_without_pages_sent.
    Inputs:
        work (Path): the work folder (_correction).
        report_id (str): the report, for example R01.
        loop (int | None): the loop; None reads loop_state.json.
        settings_path (Path): the front roles file.
    Outputs:
        Dict[str, Any]: the document of numbers and ids (see the keys in the code).
    Raises:
        CoverageError: a file is missing, a setting is missing, or a rated item's section has a page its record says was
            not sent (the item and the pages are named).
    """
    work = Path(work)
    loop = _current_loop(work) if loop is None else loop
    loop_dir = work / f"loop-{loop}" / report_id
    kinds = report_kinds(work, report_id, settings_path)
    total, excluded, front, blank, content = (kinds[key] for key in ("pages_total", "excluded", "front", "blank", "content"))

    sections = _read_json(loop_dir / SECTIONS_NAME)
    grade_path = loop_dir / GRADE_NAME
    records = ({record["item_id"]: record for record in _read_json(grade_path).get("items", [])
                if isinstance(record, dict) and "item_id" in record} if grade_path.is_file() else {})
    covered = set()
    items: Dict[str, Dict[str, Any]] = {}
    without = []
    for item_id, entry in sorted((sections.get("items") or {}).items()):
        if entry.get("status") != SECTION_OK:
            continue
        section = sorted({page for page in entry.get("pages", []) if 1 <= page <= total})
        record = records.get(item_id)
        if record is None or record.get("status") == NOT_RUN:
            continue  # not graded, or the model did not answer: it covers nothing, whatever pages the record names
        recorded = record.get("pages_sent")
        if isinstance(recorded, list):
            sent, source = sorted(set(recorded)), SOURCE_RECORDED
            if record.get("status") == RATED:
                lost = [page for page in section if page not in sent]
                if lost:
                    raise PageNotSentError(item_id, lost)
        else:
            sent, source = section, SOURCE_SECTION
            without.append(item_id)
        items[item_id] = {"section_pages": len(section), "pages_sent": len(sent), "source": source}
        covered.update(page for page in section if page in sent)

    covered_content = sorted(page for page in content if page in covered)
    uncovered = [page for page in content if page not in covered]
    language_path = loop_dir / LANGUAGE_NAME
    language = _language_part(_read_json(language_path) if language_path.is_file() else None,
                              [page for page in range(1, total + 1) if page not in excluded and page not in blank])
    language_ok = language is None or not (language["not_run"] or language["missing"])
    return {"report_id": report_id, "loop": loop, "pages_total": total,
            "kinds": {"excluded": excluded, "front": front, "blank": blank, "content": content},
            "content_pages": len(content), "covered_pages": len(covered_content), "uncovered_pages": len(uncovered),
            "covered": covered_content, "uncovered": uncovered, "uncovered_ranges": page_ranges(uncovered),
            "items": items, "records_without_pages_sent": without, "language": language,
            "complete": not uncovered and language_ok}


def main(argv: Optional[List[str]] = None) -> int:
    """
    Purpose: The command line: count the pages of one report and list the content pages no item used.
    Inputs:
        argv (List[str] | None): --work DIR --report R01 [--loop N] [--json].
    Outputs:
        int: 0 every content page is covered, 1 pages not covered (listed), 2 refusal. Prints one JSON object with --json,
        else one line of counts.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--work", required=True, type=Path, help="the work folder (_correction)")
    parser.add_argument("--report", required=True, help="the report id, for example R01")
    parser.add_argument("--loop", type=int, help="the loop; default the current one")
    parser.add_argument("--json", action="store_true", help="print the document as JSON")
    args = parser.parse_args(argv)
    try:
        document = build_document(args.work, args.report, args.loop)
    except (CoverageError, KeyError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    if args.json:
        print(json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        line = (f"{document['report_id']} loop {document['loop']}: {document['content_pages']} content pages, "
                f"{document['covered_pages']} used by an item, {document['uncovered_pages']} not used")
        print(line + (f" ({document['uncovered_ranges']})" if document["uncovered"] else ""))
    return EXIT_DONE if document["complete"] else EXIT_UNCOVERED


if __name__ == "__main__":
    sys.exit(main())
