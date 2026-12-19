# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-06

"""
ugs_blocked - what a report that ended failed or with blocked steps tells the person at the terminal (2026-12-06,
owner request): for each blocked ledger line, why it is blocked and which file holds the result.

It reads the step ledger and a small table of plain sentences kept as data (assets/blocked_reasons.json, R6). It holds
ids, codes, file names and line numbers of the toolkit's own code only, never a word of a report, a grade or a rubric.
"""
import json
from pathlib import Path
from types import TracebackType
from typing import Any, Dict, List, Optional

from ugs_ledger import parse

TABLE_PATH = Path(__file__).resolve().parent.parent / "assets" / "blocked_reasons.json"
BLOCKED_MARK = "!"
FIGURE_STEP = "figures"


class BlockedTableError(Exception):
    """The table of blocked reasons is missing or unusable; the message names the file and the key."""


def load_table(path: Path = TABLE_PATH) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the table of plain reasons and result files of the blocked steps.

    Inputs:
        path (Path): the JSON file, `assets/blocked_reasons.json` by default.

    Outputs:
        table (dict): `files` (step to file name) and `reasons` (a list of {prefix, text}).

    Raises:
        BlockedTableError: the file is missing, is not JSON or lacks `files` or `reasons` (R3: the message names both).
    --------------------------------------------------------------------------
    """
    try:
        table = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BlockedTableError(f"blocked reasons table unreadable: {path} ({type(error).__name__})") from error
    for key in ("files", "reasons"):
        if not isinstance(table.get(key), (dict, list)):
            raise BlockedTableError(f"blocked reasons table {path} has no key '{key}'")
    return table


def _step_of(label: str) -> str:
    """The step a ledger label belongs to: `grade I01` is grade, `figure F2` is figures, other labels are themselves."""
    if label.startswith("grade "):
        return "grade"
    if label.startswith("figure ") or label == FIGURE_STEP:
        return FIGURE_STEP
    return label


def _reason_for(note: str, table: Dict[str, Any]) -> str:
    """
    The plain sentence of every table prefix a word of the note starts with, joined; empty when none does.

    A note can carry several counts, such as `not_run=1 disagree=2`, and each one needs its sentence. A note with no
    space is one word, so the first matching prefix still gives its sentence alone.
    """
    sentences: List[str] = []
    for word in note.split():
        for row in table["reasons"]:
            if word.startswith(row["prefix"]):
                if row["text"] not in sentences:
                    sentences.append(row["text"])
                break
    return "; ".join(sentences)


def blocked_lines(ledger_text: str, report_id: str, loop: int, table: Optional[Dict[str, Any]] = None) -> List[Dict[str, str]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        List the blocked lines of one report in the ledger, each with its code, a plain reason and the file that
        holds the result, so the terminal can say why a report ended blocked and where to look.

    Inputs:
        ledger_text (str): the text of ledger.md.
        report_id (str): the report id, for example R01.
        loop (int): the loop number, which names the folder `loop-N/<report id>`.
        table (dict | None): the table of reasons, loaded from the assets when None.

    Outputs:
        entries (List[dict]): one per blocked line, in ledger order, with `label`, `note` (the code, possibly empty),
        `reason` (a sentence, empty for a code the table does not know) and `file` (a path relative to the work
        folder, ending in `/` for a step that has no single result file).

    Raises:
        BlockedTableError: the table cannot be read.
    --------------------------------------------------------------------------
    """
    table = table if table is not None else load_table()
    folder = f"loop-{loop}/{report_id}/"
    entries: List[Dict[str, str]] = []
    for line in parse(ledger_text):
        if line["report_id"] != report_id or line["mark"] != BLOCKED_MARK:
            continue
        note = line.get("note") or ""
        entries.append({"label": line["label"], "note": note, "reason": _reason_for(note, table),
                        "file": folder + table["files"].get(_step_of(line["label"]), "")})
    return entries


def format_entry(report_id: str, entry: Dict[str, str]) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        One terminal line for a blocked ledger line.

    Inputs:
        report_id (str): the report id.
        entry (dict): an item of blocked_lines.

    Outputs:
        line (str): `R01    blocked: grade I01 - error=ValueError: the reason (file loop-1/R01/grade.json)`; the
        reason is left out for a code the table does not know.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    code = f" - {entry['note']}" if entry["note"] else ""
    reason = f": {entry['reason']}" if entry["reason"] else ""
    return f"{report_id}    blocked: {entry['label']}{code}{reason} (file {entry['file']})"


def raised_in(error: BaseException) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Where an exception was raised: the file name and the line of the deepest frame of its traceback. It never
        returns the message, which can hold text of a report.

    Inputs:
        error (BaseException): the exception caught.

    Outputs:
        where (str): `ugs_grade.py:231`, or an empty string when the exception carries no traceback.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    frame: Optional[TracebackType] = error.__traceback__
    if frame is None:
        return ""
    while frame.tb_next is not None:
        frame = frame.tb_next
    return f"{Path(frame.tb_frame.f_code.co_filename).name}:{frame.tb_lineno}"
