# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-12

"""
page_scope - pages the owner says hold no content to evaluate (Issue #126, plan 43, owner 2026-12-12).

An annex of result screenshots, for example, is held by no item and the owner confirms there is nothing to judge on it. The
pages are then written as excluded in report_meta.json (so the counter, the language step and the review leave them
alone), and what a earlier run already recorded for them is taken out: the language records and findings, and the pages
the sections file listed as uncovered. Stage: preparation and review of the sections, before the run.
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List

import file_replace
import page_coverage
import ugs_config
import ugs_language

NO_CONTENT_REASON = "owner_no_content"
RANGE_RE = re.compile(r"^(\d+)(?:-(\d+))?$")
# A live loop folder is `loop-N`; `loop-N.reopened` holds what `reopen` moved aside and is never rewritten (ugs_driver.cmd_reopen).
LOOP_DIR_RE = re.compile(r"^loop-\d+$")


class PageScopeError(ValueError):
    """Raised when a page list is malformed or names a page the report does not have."""


def parse_pages(text: str, page_count: int) -> List[int]:
    """
    Purpose: Read a page list such as `90-95` or `3,7-9` into the sorted pages, each inside the report.
    Inputs:
        text (str): comma separated pages and ranges.
        page_count (int): the number of pages of the report.
    Outputs:
        List[int]: the pages, ascending, once each.
    Raises:
        PageScopeError: an empty list, a malformed part, a reversed range or a page outside 1..page_count.
    """
    pages = set()
    for part in str(text).split(","):
        match = RANGE_RE.match(part.strip())
        if not match:
            raise PageScopeError("a page list looks like 90-95 or 3,7-9")
        first, last = int(match.group(1)), int(match.group(2) or match.group(1))
        if first > last or first < 1 or last > page_count:
            raise PageScopeError(f"pages {first}-{last} are not inside the report (1-{page_count})")
        pages.update(range(first, last + 1))
    return sorted(pages)


def _write_json(path: Path, data: Any) -> None:
    """Write a JSON file through a temporary file beside it, so a crash never leaves a half file (R9)."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    file_replace.replace(temporary, path)


def mark_no_content(work: Path, report_id: str, pages: List[int], dry_run: bool = False) -> Dict[str, int]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Record that the pages hold no content to evaluate: they become excluded pages of the report, and what the loop
        folders kept for them is removed.

    Details:
        Added to `excluded_pages` of report_meta.json with the reason `owner_no_content` (a page already excluded keeps its
        own reason). For every loop folder of the report: the language records and findings of these pages are removed
        from language.json, and the pages leave the `uncovered` list of sections.json. A dry run counts and writes nothing.

    Inputs:
        work (Path): the work folder.
        report_id (str): the report, for example R01.
        pages (List[int]): the pages, from parse_pages.
        dry_run (bool): True counts only.

    Outputs:
        Dict[str, int]: `excluded` (pages newly excluded), `language_pages` (language records removed) and `uncovered`
        (pages taken off the uncovered list), counts only.

    Raises:
        page_coverage.CoverageError: the report has no report_meta.json.
    --------------------------------------------------------------------------
    """
    work = Path(work)
    report_dir = work / report_id
    meta_path = report_dir / ugs_config.load(ugs_config.default_path())[page_coverage.META_NAME_KEY]
    page_coverage.report_kinds(work, report_id)  # refuses a folder with no metadata, naming it
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    already = {entry.get("page") for entry in meta.get("excluded_pages", []) if isinstance(entry, dict)}
    new = [page for page in pages if page not in already]
    counts = {"excluded": len(new), "language_pages": 0, "uncovered": 0}
    if new and not dry_run:
        meta["excluded_pages"] = list(meta.get("excluded_pages", [])) + [{"page": page, "reason": NO_CONTENT_REASON} for page in new]
        _write_json(meta_path, meta)
    wanted = set(pages)
    for loop_dir in sorted(path for path in work.glob(f"loop-*/{report_id}") if LOOP_DIR_RE.match(path.parent.name)):
        language_path = loop_dir / "language.json"
        if language_path.is_file():
            data = json.loads(language_path.read_text(encoding="utf-8"))
            records = {int(number): record for number, record in (data.get("pages") or {}).items()}
            dropped = [number for number in records if number in wanted]
            counts["language_pages"] += len(dropped)
            if dropped and not dry_run:
                kept = {number: record for number, record in records.items() if number not in wanted}
                _write_json(language_path, ugs_language._partial(kept))
        sections_path = loop_dir / "sections.json"
        if sections_path.is_file():
            sections = json.loads(sections_path.read_text(encoding="utf-8"))
            block = sections.get("uncovered") or {}
            left = [page for page in block.get("pages", []) if page not in wanted]
            counts["uncovered"] += len(block.get("pages", [])) - len(left)
            if len(left) != len(block.get("pages", [])) and not dry_run:
                block["pages"] = left
                sections["uncovered"] = block
                _write_json(sections_path, sections)
    return counts
