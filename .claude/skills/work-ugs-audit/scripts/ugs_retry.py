# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-06

"""
ugs_retry - `run --retry-blocked` of the work-ugs-audit driver (2026-12-06, owner decision after the R01 acceptance).

A resume reuses every record it saved, a not_run one included, so a block caused by a model that did not answer could
only be lifted by editing the result files by hand. This module does that edit, and only that: it removes the records
a rerun can redo, opens the ledger lines of what it removed, and opens the steps that depend on them. It calls no model
and reads no report text: it holds ids, page numbers and marks only.
"""
from pathlib import Path
from typing import Any, Dict, List, Optional

import batch_stats
import ugs_ledger
from ugs_run import STEPS, _load_json

# The ledger owns its marks: the first is an open line and the last a blocked one.
OPEN, BLOCKED = ugs_ledger.MARKS[0], ugs_ledger.MARKS[-1]
GRADE_PREFIX = "grade "
FIGURE_PREFIX = "figure "


def _empty() -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The result of reopen_blocked when nothing was reopened.
    Inputs:
        None.
    Outputs:
        result (dict): `grade`, `language` and `figures` as empty lists, `audit` and `assemble` as False.
    Raises:
        None.
    --------------------------------------------------------------------------
    """
    return {"grade": [], "language": [], "figures": [], "audit": False, "review": False, "assemble": False}


def _save(path: Path, data: Any, dry_run: bool) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Write a result file atomically, unless this is a dry run.
    Inputs:
        path (Path): the file to write.
        data (Any): the JSON document.
        dry_run (bool): True writes nothing.
    Outputs:
        None. The file is replaced as a side effect when dry_run is False.
    Raises:
        OSError: when the file cannot be written.
    --------------------------------------------------------------------------
    """
    if not dry_run:
        batch_stats.write_json_atomic(path, data)


def _retry_grade(loop_dir: Path, ids: List[str], dry_run: bool) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Remove the not_run records of the blocked grade lines; a rated record is never removed. The saved
        `sections.json` is kept (plan 41): it holds the owner's assignments, and an item blocked for its section is graded
        on its new section once the owner has assigned one with `sections --assign`.
    Inputs:
        loop_dir (Path): the loop folder of the report.
        ids (List[str]): the item ids of the blocked grade lines.
        dry_run (bool): True writes nothing.
    Outputs:
        None. grade.json is rewritten without those records when any was removed.
    Raises:
        OSError: when grade.json cannot be written.
    --------------------------------------------------------------------------
    """
    path = loop_dir / "grade.json"
    doc = _load_json(path)
    if not doc:
        return
    removed = [record for record in doc.get("items", [])
               if record.get("item_id") in ids and record.get("status") == "not_run"]
    kept = [record for record in doc.get("items", []) if record not in removed]
    if len(kept) != len(doc.get("items", [])):
        _save(path, dict(doc, items=kept), dry_run)


def _retry_language(loop_dir: Path, dry_run: bool) -> List[int]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Remove the pages that did not run from language.json and return their numbers.
    Inputs:
        loop_dir (Path): the loop folder of the report.
        dry_run (bool): True writes nothing.
    Outputs:
        failed (List[int]): the page numbers removed, ascending; language.json is rewritten without them.
    Raises:
        OSError: when language.json cannot be written.
    --------------------------------------------------------------------------
    """
    path = loop_dir / "language.json"
    doc = _load_json(path)
    if not doc:
        return []
    pages = doc.get("pages") or {}
    if not pages:
        # A file written before the final result kept `pages` (before 2026-12-06): the records cannot be told apart,
        # so nothing is removed and the whole step reruns. The numbers are still reported, from `not_run`.
        return sorted(int(number) for number in doc.get("not_run") or [])
    failed = sorted(int(number) for number, record in pages.items() if record.get("not_run"))
    if failed:
        kept = {number: record for number, record in pages.items() if not record.get("not_run")}
        _save(path, dict(doc, pages=kept), dry_run)
    return failed


def _retry_figures(loop_dir: Path, ids: List[str], dry_run: bool) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Remove the records of the blocked figure lines that hold a not_run criterion; a clean record is kept.
    Inputs:
        loop_dir (Path): the loop folder of the report.
        ids (List[str]): the figure ids of the blocked figure lines.
        dry_run (bool): True writes nothing.
    Outputs:
        None. figures.json is rewritten without those records when any was removed.
    Raises:
        OSError: when figures.json cannot be written.
    --------------------------------------------------------------------------
    """
    path = loop_dir / "figures.json"
    doc = _load_json(path)
    if not doc:
        return

    def has_not_run(record: dict) -> bool:
        """
        Purpose: True when a figure record holds a criterion that did not run.
        Inputs: record (dict): a figure record.
        Outputs: result (bool): the answer.
        """
        return any(result.get("verdict") == "not_run" for result in (record.get("criteria") or {}).values())

    kept = [record for record in doc.get("figures", [])
            if not (record.get("figure_id") in ids and has_not_run(record))]
    if len(kept) != len(doc.get("figures", [])):
        _save(path, dict(doc, figures=kept), dry_run)


def reopen_blocked(work_dir: Path, loop: int, report_id: str, steps: Optional[List[str]] = None,
                   dry_run: bool = False) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Reopen what the last run left blocked for a reason a rerun can lift, so the next run does it again.

    Details:
        Blocked grade lines lose their not_run record, blocked figure lines lose the figure records that hold a
        not_run criterion, a blocked language line loses the pages that did not run, and a blocked audit or assemble
        line is opened. Opening the grade, language or figures also opens the audit (for the grade) and the assemble
        (for all four, the audit included since it can regrade an item), because a settled step is skipped and would
        never see the new result. Only the chosen steps
        are touched, and an audit disagreement is a verdict, not a failure: it is opened as a line but no record is
        removed, so an item that was audited keeps its audit unless its fingerprint changed. The result files are
        written before the ledger, so an interruption leaves lines the next call opens again.

    Inputs:
        work_dir (Path): the work folder holding ledger.md and loop-N/
        loop (int): the loop number
        report_id (str): the report id, for example R01
        steps (list[str] | None): the steps of `run --steps`, None for every step
        dry_run (bool): True computes the same result and writes nothing (R16)

    Outputs:
        reopened (dict): `grade` (item ids), `language` (page numbers), `figures` (figure ids), `audit` and
        `assemble` (True when that line was opened). Ids and numbers only, never report text (R17).

    Raises:
        OSError: a result file or the ledger cannot be written.
    --------------------------------------------------------------------------
    """
    wanted = list(steps) if steps is not None else list(STEPS)
    ledger_path = Path(work_dir) / "ledger.md"
    text = ugs_ledger.read(ledger_path)
    lines = [line for line in ugs_ledger.parse(text) if line["report_id"] == report_id]
    labels = {line["label"] for line in lines}
    blocked = {line["label"] for line in lines if line["mark"] == BLOCKED}
    loop_dir = Path(work_dir) / f"loop-{loop}" / report_id
    result = _empty()
    to_open: List[str] = []

    if "grade" in wanted:
        ids = sorted(label[len(GRADE_PREFIX):] for label in blocked if label.startswith(GRADE_PREFIX))
        if ids:
            _retry_grade(loop_dir, ids, dry_run)
            result["grade"] = ids
            to_open += [GRADE_PREFIX + item_id for item_id in ids]
    if "language" in wanted and "language" in blocked:
        result["language"] = _retry_language(loop_dir, dry_run)
        to_open.append("language")
    if "figures" in wanted:
        ids = sorted(label[len(FIGURE_PREFIX):] for label in blocked if label.startswith(FIGURE_PREFIX))
        if ids:
            _retry_figures(loop_dir, ids, dry_run)
            result["figures"] = ids
            to_open += [FIGURE_PREFIX + figure_id for figure_id in ids]
        if ids or "figures" in blocked:
            to_open.append("figures")
    if "audit" in wanted and ("audit" in blocked or result["grade"]):
        result["audit"] = True
        to_open.append("audit")
    # An audit that runs can regrade an item, so the assemble follows it as it follows the grade, the language and
    # the figures (R01 acceptance, 2026-12-06: the totals and the annex of the first assembly were left stale).
    # The review reads the grade, the figures and the audit: it follows each of them when one reopens.
    if "review" in wanted and ("review" in blocked or result["audit"] or result["grade"] or result["figures"]):
        result["review"] = True
        to_open.append("review")
    if "assemble" in wanted and ("assemble" in blocked or to_open):
        result["assemble"] = True
        to_open.append("assemble")

    if not dry_run:
        for label in dict.fromkeys(to_open):  # each line once, in order
            if label in labels:
                text = ugs_ledger.set_mark(text, report_id, label, OPEN)
        if to_open:
            ugs_ledger.write(ledger_path, text)
    return result
