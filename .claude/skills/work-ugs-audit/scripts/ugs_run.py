# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

"""
ugs_run.py - run the five grading steps of ONE report in one loop (Issue #104).

The steps are grade, language, figures, audit and assemble, in that order. Each is skipped when every ledger
line of it is already marked done or blocked, so a repeated run calls the model zero times and an interrupted
run continues where it stopped. The ledger receives only labels, marks and short codes, never text of the
report. A model that cannot run (NotRun) propagates and leaves the step open for a resume. An ordinary error
marks that step blocked, stops this report only and is returned as status failed.
"""
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import file_replace
from ugs_ledger import read, write, set_mark, parse, add_figures, add_step_line
from ugs_text import StepContext, read_pages, detect_language, LanguageUndecidable, PromptError
from ugs_grade import grade_report
from ugs_audit import audit_report
import evidence_coverage
from ugs_sections import (build_headings, settle_alone, locate_by_text, locate_sections, locate_uncovered, locate_uncovered_pages, apply_assignments, unresolved, needs_review,
                          uncovered_pages)
from ugs_language import language_report
import figure_check
import page_roles_check
import front_pages
import page_coverage
import quote_match
import report_prepare
import review_checks
import review_step
import ugs_grade
import ugs_review
import ugs_revise
from ugs_figures import figures_report
from ugs_assemble import assemble_report
from ugs_bridge import NotRun
from ugs_config import load as load_config, default_path as default_config_path
from ugs_tables import load_elements
from page_roles import LANGUAGES
from ugs_blocked import raised_in

STEPS = ("grade", "language", "figures", "audit", "review", "assemble")
DEFAULT_LANGUAGE = "en"
META_NAME_KEY = "reports.meta_file_name"
ELEMENTS_NAME_KEY = "reports.elements_file_name"
META_LANGUAGE_KEY = "language"


class LanguageError(ValueError):
    """Raised when the language recorded in a report's metadata is not one the pipeline supports."""
# A "!" line whose note starts with this prefix is an ordinary exception, not a block that waits for the owner:
# a resume retries it, so an unaudited grade can never reach the annex by being skipped.
ERROR_NOTE_PREFIX = "error="
# The detail of a mark record: a ledger mark written as a word, because the allow-list of ugs_events takes no "!".
MARK_WORDS = {"x": "done", "!": "blocked", " ": "open"}
# A ledger note that comes from a model answer must look like a snake_case code, so a sentence of a report
# (letters and spaces would pass the ledger's own check) can never be written into the ledger.
CODE_RE = re.compile(r"^[a-z0-9_]{1,30}$")
UNKNOWN_CODE = "not_run"


@dataclass
class _Job:
    """Everything the five steps share for one report in one loop."""
    work_dir: Path
    report_id: str
    loop: int
    src_pdf: Path
    call: Callable
    ctx: StepContext
    services: dict
    calibration_note: str
    fetch: Optional[Callable]
    pages: List[str]
    language: str
    ledger_path: Path
    loop_dir: Path

    def call_for(self, step: str) -> Callable:
        """The model call of a step: `call` may be one callable for every step or a map from step to callable."""
        return self.call[step] if isinstance(self.call, dict) else self.call

    def mark(self, label: str, mark: str, note: Optional[str] = None) -> None:
        """Set one ledger line, reading the file again so no step works on a stale text, then record the mark."""
        write(self.ledger_path, set_mark(read(self.ledger_path), self.report_id, label, mark, note))
        self.emit("mark", label, MARK_WORDS.get(mark))

    def emit(self, action: str, target: str, detail: Optional[str] = None) -> None:
        """
        --------------------------------------------------------------------------
        Purpose:
            Record one action of this step through the emitter of the step context, when there is one.

        Inputs:
            action (str): one of the actions of ugs_events
            target (str): an item label, a page range or a bare file name
            detail (str or None): an allow-listed detail, for a mark

        Outputs:
            None. The emitter never raises (ugs_events.make_emitter), so the step result is not changed by it.

        Raises:
            None.
        --------------------------------------------------------------------------
        """
        if self.ctx.emit is not None:
            self.ctx.emit(action, target, report_id=self.report_id, detail=detail)

    def save(self, path: Path, data: Any) -> None:
        """
        --------------------------------------------------------------------------
        Purpose:
            Write one JSON output file of a step and record its base name as a write action.

        Inputs:
            path (Path): the output file, inside the loop folder
            data (Any): the JSON document

        Outputs:
            None. The file is written before its record, so a record never names a file that does not exist.

        Raises:
            OSError: the output file cannot be written, as before plan 10.
        --------------------------------------------------------------------------
        """
        _write_json(path, data)
        self.emit("write", path.name)

    def ensure_figure_lines(self, figure_ids: List[str]) -> None:
        """Add the figure lines that are not yet in the ledger (add_figures skips the present ones)."""
        write(self.ledger_path, add_figures(read(self.ledger_path), self.report_id, figure_ids))


def _short_code(text: Any) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Turn a model-provided comment into a ledger note that can only be a code.

    Inputs:
        text (Any): the comment of a record

    Outputs:
        code (str): the text when it is a snake_case code of at most 30 characters, else `not_run`.
    --------------------------------------------------------------------------
    """
    return text if isinstance(text, str) and CODE_RE.match(text) else UNKNOWN_CODE


def _belongs(label: str, step: str) -> bool:
    """True when a ledger label is a line of the given step."""
    if step == "grade":
        return label.startswith("grade ")
    if step == "figures":
        return label == "figures" or label.startswith("figure ")
    return label == step


def _step_lines(ledger_text: str, report_id: str, step: str) -> List[dict]:
    return [s for s in parse(ledger_text) if s["report_id"] == report_id and _belongs(s["label"], step)]


def _is_settled(line: dict) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        Say whether one ledger line needs no further run: done, or blocked for a reason that waits for the owner.

    Details:
        A "!" line whose note is an error code (ERROR_NOTE_PREFIX) records an ordinary exception and is not
        settled, so a resume runs its step again. Every other "!" line is an explicit block (a model that
        answered not_run, a flagged audit, a missing vision validation) and stays settled.

    Inputs:
        line (dict): one step of ugs_ledger.parse, with keys `mark` and `note`

    Outputs:
        settled (bool): True for "x" and for a "!" line that is not an error.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if line["mark"] == "x":
        return True
    if line["mark"] == "!":
        return not (line.get("note") or "").startswith(ERROR_NOTE_PREFIX)
    return False


def _settled(ledger_text: str, report_id: str, step: str) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        Say whether a step has nothing left to do: it has ledger lines and every one is settled.

    Inputs:
        ledger_text (str): the ledger
        report_id (str): the report
        step (str): one of STEPS

    Outputs:
        settled (bool): False when the step has no line at all, or when one line is open or an exception.
    --------------------------------------------------------------------------
    """
    lines = _step_lines(ledger_text, report_id, step)
    return bool(lines) and all(_is_settled(line) for line in lines)


def _load_json(path: Path) -> Optional[dict]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _write_json(path: Path, data: Any) -> None:
    """
    Purpose: Write one JSON step file atomically (plan 30, Task 1): the text goes to a temporary file beside it, which
        replaces the file only when complete, so a crash never leaves a half-written file that blocks --continue.
    Inputs:
        path (Path): the file to write.
        data (Any): the JSON document.
    Outputs:
        None.
    Raises:
        OSError: when the write or the replace fails; the temporary file is removed and the old file is kept.
    """
    text = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    try:
        file_replace.replace(temporary, path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def report_language(work_dir: Path, report_id: str, pages: List[str], hints: dict) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the language of one report: the one recorded at preparation when its metadata file exists,
        otherwise the detector's answer from the page text and the language hints.

    Details:
        The metadata file is `<work_dir>/<report_id>/<reports.meta_file_name>` (ugs_config.json). Without it
        the detector runs exactly as before the metadata existed: with hints, detect_language; with none,
        DEFAULT_LANGUAGE.

    Inputs:
        work_dir (Path): the work folder
        report_id (str): the report id, for example R01
        pages (List[str]): the page texts of the report, used only by the detector
        hints (dict): the language hints, a map from 'fr' and 'en' to lists of words; empty when absent

    Outputs:
        language (str): 'fr' or 'en'.

    Raises:
        LanguageError: the metadata file is unreadable, holds no `language` key, or holds a value other
            than one of LANGUAGES. The message names the value or key and the file, never report text.
    --------------------------------------------------------------------------
    """
    meta_path = work_dir / report_id / load_config(default_config_path())[META_NAME_KEY]
    if not meta_path.exists():
        return detect_language(pages, hints) if hints else DEFAULT_LANGUAGE
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LanguageError(f"report metadata is unreadable: {meta_path} ({type(exc).__name__})") from exc
    if not isinstance(meta, dict) or META_LANGUAGE_KEY not in meta:
        raise LanguageError(f"key '{META_LANGUAGE_KEY}' missing in report metadata: {meta_path}")
    language = meta[META_LANGUAGE_KEY]
    if language not in LANGUAGES:
        raise LanguageError(f"language '{language}' is not one of {list(LANGUAGES)} in: {meta_path}")
    return language


def _upsert(records: List[dict], key: str, value: str, record: dict) -> None:
    """Replace the record whose `key` equals `value`, else append it."""
    for index, existing in enumerate(records):
        if existing.get(key) == value:
            records[index] = record
            return
    records.append(record)


def _grade_mark(record: dict) -> tuple:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the ledger mark and note of a grade line. The note is the validation code only, never a quote.

    Details:
        A record not run is blocked with its validation code (a record written before plan 12 has no
        validation field, so its comment is read as before). A rated record whose proof was refused is done
        with its code, because its score is usable; a rated record with code ok is done with no note.

    Inputs:
        record (dict): one grade record of ugs_grade.grade_item

    Outputs:
        mark_and_note (tuple): (mark, note), the mark being "x" or "!" and the note a code or None.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if record["status"] == "not_run":
        return "!", _short_code(record.get("validation", record.get("comment")))
    code = record.get("validation")
    if code in (None, "ok"):
        return "x", None
    return "x", _short_code(code)


def _figure_mark(record: dict) -> tuple:
    """The mark and note of a figure line: blocked when any criterion of it was not run."""
    for result in record.get("criteria", {}).values():
        if result.get("verdict") == "not_run":
            return "!", "not_run"
    return "x", None


SECTIONS_NAME = "sections.json"


def _ensure_sections(job: _Job) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the sections of the report: the saved `sections.json` of the loop folder, else the answer of the locate
        call, saved at once. The grader and the auditor of a loop always work on the same pages.

    Inputs:
        job (_Job): the shared state

    Outputs:
        sections (dict): the result of ugs_sections.locate_sections (headings and items).

    Raises:
        NotRun: the locate call could not run; nothing is saved, so a resume asks again.
    --------------------------------------------------------------------------
    """
    return load_or_locate_sections(job.loop_dir, job.report_id, job.services["rubric"], job.pages,
                                   job.call_for("grade"), job.ctx)


def load_or_locate_sections(loop_dir: Path, report_id: str, rubric: dict, pages: List[str], call: Callable,
                            ctx: StepContext, content_pages: Optional[List[int]] = None,
                            check_headings: Optional[Callable] = None) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the sections of one report: the saved `sections.json` of its loop folder, else the answer of the locate
        calls, saved at once. The `sections` command, the gate of `run` and the grading steps all read the same file.

    Details:
        With the content pages (plan 43) the content pages no item holds are named and each heading that opens them is
        asked about (ugs_sections.locate_uncovered), once: a saved file without the `uncovered` block gets it now, and
        a confirmation of the owner given before that is dropped, since the pages are a new question for him.

    Inputs:
        loop_dir (Path): the loop folder of the report.
        report_id (str): the report id, for the action record.
        rubric (dict): the rubric.
        pages (List[str]): the page texts.
        call (Callable): the model call of the grader role, call(prompt, schema) -> dict.
        ctx (StepContext): the step context.
        content_pages (List[int] | None): the content pages of the report; None skips the uncovered pages.
        check_headings (Callable | None): check_headings(headings, pages) -> (headings, report), the validation of the headings
            against the PDF (heading_check.validate); applied once, when the sections are located, and its report is saved
            as `heading_check`. None keeps the headings of the page texts as they are.

    Outputs:
        sections (dict): the result of ugs_sections.locate_sections, with `confirmed` when the owner confirmed it.

    Raises:
        NotRun: a locate call could not run; nothing is saved, so a resume asks again.
    --------------------------------------------------------------------------
    """
    path = loop_dir / SECTIONS_NAME
    saved = _load_json(path)
    found = saved if saved and isinstance(saved.get("items"), dict) else None
    if found is None:
        found = _earlier_sections(loop_dir)  # a calibration loop grades the same pages: the sections and the choices carry over
    created = found is None
    if created:
        checked, report = None, None
        if check_headings is not None:  # owner 2026-12-17: the headings are checked against the PDF before they open a section
            checked, report = check_headings(build_headings(pages), pages)
        found = locate_sections(rubric, pages, call, ctx, checked)
        if report is not None:
            found["heading_check"] = report
    if content_pages is not None and "uncovered" not in found:
        found = locate_uncovered(found, content_pages, rubric, call, ctx, len(pages))
        if uncovered_pages(found):
            found.pop("confirmed", None)
    elif not created and found is saved and (content_pages is None or (found.get("uncovered") or {}).get("content_pass")):
        return found
    if content_pages is not None and not (found.get("uncovered") or {}).get("content_pass"):
        # Owner 2026-12-17: the pages no item holds are read, so words under no clear heading are recognised too.
        found = locate_uncovered_pages(found, content_pages, pages, rubric, call, ctx, len(pages))
    _write_sections(path, found, ctx, report_id)
    return found


def _earlier_sections(loop_dir: Path) -> Optional[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The sections of the nearest earlier loop of the same report that has a `sections.json`, so a new loop neither
        asks the model again nor loses the professor's assignments and confirmation (review round 1, 2026-12-07).

    Inputs:
        loop_dir (Path): the loop folder of the report, `<work>/loop-N/<report id>`.

    Outputs:
        sections (dict or None): the saved file of loop N-1, else N-2, and so on down to 1; None for loop 1, a folder
        that is not named loop-N, or when no earlier loop saved one.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    match = re.fullmatch(r"loop-(\d+)", loop_dir.parent.name)
    if match is None:
        return None
    for number in range(int(match.group(1)) - 1, 0, -1):
        found = _load_json(loop_dir.parent.parent / f"loop-{number}" / loop_dir.name / SECTIONS_NAME)
        if found and isinstance(found.get("items"), dict):
            return found
    return None


def _write_sections(path: Path, result: dict, ctx: StepContext, report_id: str) -> None:
    """Write `sections.json` atomically and record the write when the step context has an emitter."""
    _write_json(path, result)
    if ctx.emit is not None:
        ctx.emit("write", path.name, report_id=report_id, detail=None)


def _complete(result: dict, work_dir: Path, report_id: str, loop_dir: Path, pages: List[str], content_pages: List[int],
              ctx: StepContext) -> dict:
    """The sections with no text of a content page outside every item (evidence_coverage.complete_sections), saved when they changed."""
    elements = {element.get("page") for element in evidence_coverage.load_elements(work_dir, report_id)}
    full = evidence_coverage.complete_sections(result, pages, content_pages, elements)
    if full != result:
        _write_sections(loop_dir / SECTIONS_NAME, full, ctx, report_id)
    return full


def prepare_report_sections(work_dir: Path, report_id: str, loop: int, rubric: dict, call: Callable, ctx: StepContext,
                            assignments: Optional[Dict[str, str]] = None, confirm: bool = False,
                            check_headings: Optional[Callable] = None, alone: bool = False, second: Optional[Callable] = None) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Settle the sections of one report before any grading (plan 41): locate them when no file exists, apply the
        owner's assignments, record the owner's confirmation, and say what is left without a section.

    Inputs:
        work_dir (Path): the work folder.
        report_id (str): the report id.
        loop (int): the loop number.
        rubric (dict): the rubric.
        call (Callable): the model call of the grader role.
        ctx (StepContext): the step context.
        assignments (dict or None): item id to a heading id or `none`, applied with ugs_sections.apply_assignments.
        confirm (bool): True records that the owner has seen what is left unresolved.
        check_headings (Callable | None): the heading validation, see load_or_locate_sections.
        alone (bool): True settles what is left with no question to the owner: the models find the pages from the text
            (ugs_sections.locate_by_text), and only then every content page is read (ugs_sections.settle_alone).
        second (Callable | None): the model asked when the first one is not sure of the pages.

    Outputs:
        summary (dict): report_id, status (`ok` when every item has a section, `confirmed` when some have none and
        the owner confirmed, `needs_review` otherwise, `failed` with a `reason` when the report has no pages),
        unresolved (the item ids), uncovered (the content pages no item holds, plan 43) and sections (the file
        content, absent when failed). No text of a page.

    Raises:
        NotRun: a locate call could not run.
        ValueError: an assignment names an unknown item, an unknown heading or a heading another item holds.
    --------------------------------------------------------------------------
    """
    loop_dir = work_dir / f"loop-{loop}" / report_id
    try:
        pages = read_pages(work_dir, report_id)
    except PromptError:
        return {"report_id": report_id, "status": "failed", "unresolved": [], "reason": f"{report_id}: pages missing"}
    loop_dir.mkdir(parents=True, exist_ok=True)
    try:
        content_pages = page_coverage.report_kinds(work_dir, report_id)["content"]
    except page_coverage.CoverageError:
        content_pages = None  # a folder with no report_meta.json (an old one) has no page kinds: the pages are not counted
    result = load_or_locate_sections(loop_dir, report_id, rubric, pages, call, ctx, content_pages, check_headings)
    if assignments:
        confirmed = result.get("confirmed")
        result = apply_assignments(result, assignments, len(pages), content_pages)
        if confirmed:
            result["confirmed"] = True
        _write_sections(loop_dir / SECTIONS_NAME, result, ctx, report_id)
    if confirm and not result.get("confirmed"):
        result["confirmed"] = True
        _write_sections(loop_dir / SECTIONS_NAME, result, ctx, report_id)
    if alone and needs_review(result):
        left, unused = unresolved(result), uncovered_pages(result)
        if left and content_pages:
            result = locate_by_text(result, rubric, pages, content_pages, [call] + ([second] if second else []), ctx)
        result = settle_alone(result, content_pages or [], len(pages))
        if content_pages and evidence_coverage.enabled():
            result = _complete(result, work_dir, report_id, loop_dir, pages, content_pages, ctx)
        _write_sections(loop_dir / SECTIONS_NAME, result, ctx, report_id)
        return {"report_id": report_id, "status": "settled", "unresolved": left, "uncovered": unused, "sections": result}
    if content_pages and evidence_coverage.enabled():
        result = _complete(result, work_dir, report_id, loop_dir, pages, content_pages, ctx)
    left = unresolved(result)
    unused = uncovered_pages(result)
    status = "ok" if not left and not unused else ("needs_review" if needs_review(result) else "confirmed")
    return {"report_id": report_id, "status": status, "unresolved": left, "uncovered": unused, "sections": result}


def _step_grade(job: _Job) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Grade every rubric item on the pages of its own section, saving the partial grade file and marking the item's
        line after each one. The sections are located first (plan 37).

    Inputs:
        job (_Job): the shared state

    Outputs:
        status (str): `blocked` when any item was not run, else `done`.
    --------------------------------------------------------------------------
    """
    if _revision_applies(job):
        return _step_revise(job)
    grade_path = job.loop_dir / "grade.json"
    existing = _load_json(grade_path)
    items = list(existing["items"]) if existing and "items" in existing else []

    announced = set()

    def on_item(item_id: str, record: dict) -> None:
        _upsert(items, "item_id", item_id, record)
        job.save(grade_path, {"report_id": job.report_id, "loop": job.loop, "items": items})
        job.mark("grade " + item_id, *_grade_mark(record))
        announced.add(item_id)

    sections = _ensure_sections(job)
    whole = evidence_coverage.enabled()
    pages, note = job.pages, job.calibration_note
    if whole:
        pages, note = _described_pages(job), "\n\n".join(p for p in (note, job.ctx.prompts[evidence_coverage.NOTE_PROMPT]) if p)
    result = grade_report(job.services["rubric"], pages, job.report_id, job.loop, job.call_for("grade"), job.ctx,
                          job.language, note, existing, on_item, sections=sections)
    job.save(grade_path, result)
    if whole:
        _search_the_rest(job, result, pages, sections, on_item)
        job.save(grade_path, result)
    for record in result["items"]:  # an item saved before an interruption still gets its mark, once
        if record["item_id"] not in announced:
            job.mark("grade " + record["item_id"], *_grade_mark(record))
    return "blocked" if any(r["status"] == "not_run" for r in result["items"]) else "done"


def _previous_dir(job: _Job) -> Path:
    """The folder of this report in the previous loop."""
    return job.work_dir / f"loop-{job.loop - 1}" / job.report_id


def _described_pages(job: _Job) -> List[str]:
    """
    Purpose: The page texts with the description of every picture on its own line, asked to the vision role once per loop 1.
    Inputs: job (_Job): the shared state.
    Outputs: list: the page texts; unchanged when the vision role was not validated.
    Raises: NotRun: the vision role could not run.
    """
    if not job.services["vision_ok"]:
        return job.pages
    report_dir, dpi = job.work_dir / job.report_id, int(figure_check.read_settings()["dpi"])
    found = ugs_revise.describe_pictures(job.loop_dir, job.pages, range(1, len(job.pages) + 1), job.call_for("figures"),
                                         lambda number: ugs_revise.render_page_image(report_dir, number, job.src_pdf, dpi),
                                         ugs_revise.load_settings(), job.ctx)
    return ugs_revise.augment_pages(job.pages, found["notes"], inline=True)


def _search_the_rest(job: _Job, result: dict, pages: List[str], sections: dict, on_item: Callable) -> None:
    """
    Purpose: Search the whole report for the proof an item with a loss is missing (evidence_coverage.search_whole_report).
    Inputs: job (_Job); result (dict): the grade document, its items replaced in place; pages (list): the described pages;
        sections (dict): the section map; on_item (Callable): saves and marks an item.
    Outputs: None.
    Raises: NotRun: the grader could not run; the items already searched are saved.
    """
    by_id = {item["id"]: item for item in job.services["rubric"]["items"]}
    for index, record in enumerate(result["items"]):
        entry = sections["items"].get(record["item_id"]) or {}
        found = evidence_coverage.search_whole_report(by_id[record["item_id"]], record, pages, entry.get("pages") or [], job.call_for("grade"),
                                                      job.ctx, job.language, job.calibration_note, job.report_id)
        if found is not record:
            result["items"][index] = found
            on_item(record["item_id"], found)


def _coverage_gap(job: _Job) -> Optional[str]:
    """
    Purpose: Check that every part of the report was given to the grader, and save the numbers in evidence_coverage.json.
    Inputs: job (_Job): the shared state, after the grade step.
    Outputs: str or None: the note of the blocked audit line (`unread=N characters`), None when nothing was left.
    Raises: OSError or ValueError: the grade or the sections cannot be read.
    """
    found = evidence_coverage.check_saved(job.work_dir, job.report_id, job.loop, job.pages)
    _write_json(job.loop_dir / evidence_coverage.COVERAGE_NAME, found)
    return None if found["complete"] else f"unread={found['characters']['unread']}"


def _revision_applies(job: _Job) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        Tell whether this loop revises the previous one instead of grading again (plans 47 and 48): the loop is 2 or later,
        the configuration enables it and the previous loop left a grade for the report.

    Inputs:
        job (_Job): the shared state.

    Outputs:
        bool: True when the grade step revises, the audit reads the revision pages and the finished steps are carried over.

    Raises:
        ugs_revise.ReviseError: the revise settings are missing or malformed (named, R3).
    --------------------------------------------------------------------------
    """
    if job.loop < 2 or not ugs_revise.load_settings()["enabled"]:
        return False
    return (_previous_dir(job) / "grade.json").is_file()


def _step_revise(job: _Job) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The grade step of loop 2 and later: describe the pictures of the report with the vision role, then revise the items
        of the previous loop that had a loss (ugs_revise.revise_report), saving the grade file and marking the item line
        after each item.

    Inputs:
        job (_Job): the shared state.

    Outputs:
        status (str): `blocked` when an item is not run, else `done`.

    Raises:
        NotRun: the model could not run; the items saved before it are kept for a resume.
    --------------------------------------------------------------------------
    """
    settings = ugs_revise.load_settings()
    previous = json.loads((_previous_dir(job) / "grade.json").read_text(encoding="utf-8"))
    report_dir = job.work_dir / job.report_id
    described = {"notes": {}}
    earlier_notes, notes_path = _previous_dir(job) / ugs_revise.PICTURE_NOTES_NAME, job.loop_dir / ugs_revise.PICTURE_NOTES_NAME
    if evidence_coverage.enabled() and earlier_notes.is_file() and not notes_path.exists():
        job.loop_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(earlier_notes, notes_path)  # the pictures did not change since loop 1
    if job.services["vision_ok"]:  # a vision role that was not validated describes nothing (the figures line says so)
        described = ugs_revise.describe_pictures(
            job.loop_dir, job.pages, range(1, len(job.pages) + 1), job.call_for("figures"),
            lambda number: ugs_revise.page_image_path(report_dir, number), settings, job.ctx)
    pages = ugs_revise.augment_pages(job.pages, described["notes"])
    note = ugs_revise.context_note(job.work_dir, job.loop - 1, job.services["rubric"], job.report_id, previous,
                                   job.calibration_note)
    grade_path = job.loop_dir / "grade.json"
    existing = _load_json(grade_path)
    items = list(existing["items"]) if existing and "items" in existing else []
    announced = set()

    def on_item(item_id: str, record: dict) -> None:
        _upsert(items, "item_id", item_id, record)
        job.save(grade_path, {"report_id": job.report_id, "loop": job.loop, "items": items})
        job.mark("grade " + item_id, *_grade_mark(record))
        announced.add(item_id)

    result = ugs_revise.revise_report(job.services["rubric"], pages, previous, job.report_id, job.loop,
                                      job.call_for("grade"), job.ctx, job.language, note, settings, _ensure_sections(job),
                                      existing, on_item)
    job.save(grade_path, result)
    for record in result["items"]:  # an item saved before an interruption still gets its mark, once
        if record["item_id"] not in announced:
            job.mark("grade " + record["item_id"], *_grade_mark(record))
    return "blocked" if any(r["status"] == "not_run" for r in result["items"]) else "done"


CARRIED = "carried"
# The review is not here: it is computed from the grade records, which a revision changes, so it is seeded (_seed_review), not carried.
CARRY_FILES = {"language": ("language.json", "language_count.json"), "figures": ("figures.json", "figure_check.json")}
# The prepared file of the report a carried step must be newer than: the page texts and roles live in the metadata file written
# last by the preparation (the language is judged on them), the pictures in the element list.
CARRY_FRESH_AGAINST = {"language": META_NAME_KEY, "figures": ELEMENTS_NAME_KEY}


def _previous_complete(step: str, previous: Path) -> bool:
    """Whether the previous loop finished a step with nothing left to run: the output exists and counts no page or figure not run."""
    try:
        if step == "language":
            return not json.loads((previous / "language.json").read_text(encoding="utf-8")).get("not_run")
        check = json.loads((previous / "figure_check.json").read_text(encoding="utf-8"))
        return bool(check.get("complete")) and (previous / "figures.json").is_file()
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _seed_review(job: _Job) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        Start the review of a revising loop from the review state of the previous loop (code review, 2026-12-18). The review
        reads the grade records, so it is never carried as a result: it runs, and the fingerprint of each saved unit decides
        what is asked again, so a unit whose item, pages and elements did not change costs no model call and a changed grade
        record is reviewed again.

    Inputs:
        job (_Job): the shared state.

    Outputs:
        bool: True when the previous state was copied; False when the loop does not revise, the previous loop has no review
            state or this loop already began its own (an interrupted run keeps its units).

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if not _revision_applies(job):
        return False
    source = _previous_dir(job) / review_step.STATE_NAME
    target = job.loop_dir / review_step.STATE_NAME
    if target.exists() or not source.is_file():
        return False
    shutil.copyfile(source, target)
    return True


def _carry_over(job: _Job, step: str) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        Carry the finished output of a step over from the previous loop (plan 48): the language and figures results do not
        depend on the grade, so a revision does not run them again. The ledger lines of the step are marked done with the
        note `carried`. The review does depend on the grade and is seeded instead (_seed_review).

    Details:
        Carried only when the loop revises, the previous output is complete, and the prepared file the step depends on is
        not newer than the main output of the step (CARRY_FRESH_AGAINST: a report prepared again, by `prepare --only`, must
        be judged again). Figures: one that was not judged is left out of the copy and judged by the step, and a figure file
        this loop already has is never copied over (a retry in loop 2 got the blocked figures of loop 1 back each time and
        judged none of them, real report, 2026-12-28).

    Inputs:
        job (_Job): the shared state.
        step (str): `language` or `figures`.

    Outputs:
        bool: True when the files were copied and the lines marked; False when the step must run, on what is left to judge.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if not _revision_applies(job):
        return False
    if step == "figures" and (job.loop_dir / "figures.json").is_file():
        return False
    previous = _previous_dir(job)
    if not _previous_complete(step, previous):
        return False
    files = [previous / name for name in CARRY_FILES[step] if (previous / name).is_file()]
    prepared = job.work_dir / job.report_id / load_config(default_config_path())[CARRY_FRESH_AGAINST[step]]
    # The main output is written last (the figure check adds pictures to the element list before the figures are judged).
    if prepared.exists() and prepared.stat().st_mtime > files[0].stat().st_mtime:
        return False
    for path in files:
        shutil.copyfile(path, job.loop_dir / path.name)
    if step == "figures":
        saved = _load_json(job.loop_dir / "figures.json") or {}
        judged = [record for record in saved.get("figures", []) if _figure_mark(record)[0] != "!"]
        if len(judged) < len(saved.get("figures", [])):
            job.save(job.loop_dir / "figures.json", dict(saved, figures=judged))
            return False
        job.ensure_figure_lines([f["figure_id"] for f in saved.get("figures", [])])
        for record in saved.get("figures", []):
            job.mark("figure " + record["figure_id"], *_figure_mark(record))
    job.mark(step, "x", CARRIED)
    return True


def _page_modes(work_dir: Path, report_id: str) -> Dict[int, str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the correction mode of each front page of a report, from the front roles recorded in its
        report_meta.json (plan 16, N3).

    Inputs:
        work_dir (Path): the work folder of the run.
        report_id (str): the report id, its folder is work_dir / report_id.

    Outputs:
        Dict[int, str]: 1-based page to mode; empty when the report has no recorded front roles.

    Raises:
        FrontMatterConfigError: when the front-matter data file is incomplete (named in the message).
    --------------------------------------------------------------------------
    """
    meta = _load_json(work_dir / report_id / "report_meta.json") or {}
    roles = meta.get("front_roles")
    if not roles:
        return {}
    return front_pages.page_modes(roles, front_pages.load_front_matter())


def _body_start(work_dir: Path, report_id: str) -> int:
    """
    Purpose: Give the first body page of a report, from the front roles recorded at preparation.
    Inputs:
        work_dir (Path): the work folder of the run.
        report_id (str): the report id.
    Outputs:
        int: the 1-based first body page, 1 when the report has no recorded front roles.
    Raises:
        None.
    """
    meta = _load_json(work_dir / report_id / "report_meta.json") or {}
    start = (meta.get("front_roles") or {}).get("body_start")
    return start if isinstance(start, int) and not isinstance(start, bool) and start >= 1 else 1


def _step_language(job: _Job) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Language findings of every page, saved page by page so a stop keeps the pages already answered.

    Details:
        The partial file `language.json` of the loop folder holds the pages answered so far under `pages`; a
        resume passes them to language_report, which sends only the other pages to the model. The step is
        blocked, with the count of pages that did not run, when some failed.

    Inputs:
        job (_Job): the shared state

    Outputs:
        status (str): `blocked` when a page did not run, else `done`.

    Raises:
        NotRun: propagates from the model call; the pages answered before it are already saved.
    --------------------------------------------------------------------------
    """
    if _carry_over(job, "language"):
        return "done"
    path = job.loop_dir / "language.json"
    saved = _load_json(path) or {}
    existing = {int(number): record for number, record in saved.get("pages", {}).items()}
    # A contents block that sits on a content page is not the student's writing: its lines are not sent to the model.
    meta = _load_json(job.work_dir / job.report_id / "report_meta.json") or {}
    pages = page_roles_check.mask_inline_contents(job.pages, meta.get("front_roles"))
    result = language_report(pages, job.call_for("language"), job.ctx, job.services["entries"], job.language,
                             existing=existing, on_page=lambda _number, partial: job.save(path, partial),
                             page_modes=_page_modes(job.work_dir, job.report_id))
    job.save(path, result)
    if result["not_run"]:
        job.mark("language", "!", "pages=%d" % len(result["not_run"]))
        return "blocked"
    job.mark("language", "x")
    return "done"


def _figure_inputs(job: _Job) -> Tuple[Optional[List[Dict[str, Any]]], Path]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find the element records and the folder that holds the figure files of one report.

    Details:
        The prepared folder is `<work_dir>/<report_id>`, where report_prepare wrote `elements.json` and the
        figure files under `figures`. When `elements.json` exists its records are given to the figure step and
        the prepared folder is the report folder of the step. Without it the figures are extracted from the PDF
        into the loop folder, as before the element records existed.

    Inputs:
        job (_Job): the shared state of the report

    Outputs:
        inputs (tuple): (elements, report_dir), where elements is the list of records or None and report_dir
        the folder given to figures_report.

    Raises:
        ugs_tables.TablesError: the elements file is not valid JSON or not a list of records.
    --------------------------------------------------------------------------
    """
    prepared = job.work_dir / job.report_id
    elements_path = prepared / load_config(default_config_path())[ELEMENTS_NAME_KEY]
    if not elements_path.exists():
        return None, job.loop_dir
    return load_elements(elements_path), prepared


def _run_figure_check(job: _Job) -> Optional[int]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The first phase of the figures step (plan 45, owner 2026-12-17): the vision model looks at every page that is not
        excluded, with the list of what the script found, and the pictures it names that the script missed join the element
        list, so the figures step judges them like any other.

    Details:
        Skipped when the vision role is not validated (the figures line is blocked for that already) or when the report has
        no element file. The state is saved after each page in `figure_check.json` of the loop, so a resume asks only the
        pages not done. The pictures added are written once to the report's elements.json, never twice.

    Inputs:
        job (_Job): the shared state of the report.

    Outputs:
        Optional[int]: None when the check is complete or skipped, else the number of pages the model could not check.

    Raises:
        NotRun: the vision model could not be reached.
        ValueError: a setting of the check or of the image size is missing (named).
    --------------------------------------------------------------------------
    """
    prepared = job.work_dir / job.report_id
    elements_path = prepared / load_config(default_config_path())[ELEMENTS_NAME_KEY]
    if not job.services["vision_ok"] or not elements_path.exists():
        return None
    elements = load_elements(elements_path)
    excluded = _excluded_pages(job)
    pages = [number for number in range(1, len(job.pages) + 1) if number not in excluded]
    state_path = job.loop_dir / figure_check.STATE_FILE
    figures_folder = load_config(default_config_path())["reports.figures_folder"]
    doc = figure_check.check_report(job.src_pdf, elements, pages, job.call_for("figures"), figure_check.read_settings(),
                                    figure_check.fit_from(job.services["criteria_doc"]), prepared / "model_images",
                                    prepared / figures_folder, state=_load_json(state_path),
                                    on_page=lambda current: job.save(state_path, current))
    job.save(state_path, doc)
    known = {element.get("element_id") for element in elements} | {element.get("vision_id") for element in elements}
    new = [record for record in doc["added"] if record["element_id"] not in known]
    if new:
        # The same rules as the preparation decide what each picture is (figure or table drawn as an image, title kind).
        new = report_prepare.classify_added_elements(job.work_dir.parent, job.work_dir, job.report_id, new)
        _write_json(elements_path, elements + new)
    return None if doc["complete"] else doc["counts"]["not_run"]


def _step_figures(job: _Job) -> str:
    """Figures: partial file saved and each figure line marked after each figure, then the `figures` line."""
    if _carry_over(job, "figures"):
        return "done"
    unchecked = _run_figure_check(job)
    if unchecked is not None:  # a page nobody looked at is a named block, never a smaller figure count (R8)
        job.mark("figures", "!", f"figure_check={unchecked}")
        return "blocked"
    figures_path = job.loop_dir / "figures.json"
    saved = _load_json(figures_path) or {}
    doc = {"report_id": job.report_id, "figures": list(saved.get("figures", [])),
           "report_criteria": saved.get("report_criteria", {})}
    existing = {f["figure_id"]: f for f in doc["figures"]}

    announced = set()

    def on_figure(figure_id: str, record: dict) -> None:
        _upsert(doc["figures"], "figure_id", figure_id, record)
        job.save(figures_path, doc)
        job.ensure_figure_lines([figure_id])
        job.mark("figure " + figure_id, *_figure_mark(record))
        announced.add(figure_id)

    elements, report_dir = _figure_inputs(job)
    result = figures_report(job.src_pdf, report_dir, job.report_id, job.pages, job.call_for("figures"), job.ctx,
                            job.services["criteria_doc"], job.language, job.services["vision_ok"],
                            existing, on_figure, elements=elements,
                            body_start=_body_start(job.work_dir, job.report_id))
    job.save(figures_path, result)
    job.ensure_figure_lines([f["figure_id"] for f in result["figures"]])
    for record in result["figures"]:
        if record["figure_id"] not in announced:
            job.mark("figure " + record["figure_id"], *_figure_mark(record))
    if not job.services["vision_ok"]:
        job.mark("figures", "!", "vision_not_ok")
        return "blocked"
    job.mark("figures", "x")
    return "done"


def _step_audit(job: _Job) -> str:
    """Audit the saved grade with the second model; the grade file is rewritten, flagged items block the line."""
    grade_path = job.loop_dir / "grade.json"
    whole = evidence_coverage.enabled()
    gap = _coverage_gap(job) if whole else None
    if gap is not None:  # a part of the report was never graded: no grade leaves this step (owner, 2026-12-27)
        job.mark("audit", "!", gap)
        return "blocked"
    grade = json.loads(grade_path.read_text(encoding="utf-8"))

    def on_item(item_id: str, record: dict) -> None:
        _upsert(grade["items"], "item_id", item_id, record)
        job.save(grade_path, grade)

    # Loop 2 and later: the auditor and the arbitration read the pages with the picture descriptions the reviser read.
    revising = _revision_applies(job)
    pages = ugs_revise.load_augmented_pages(job.loop_dir, job.pages, inline=not revising) if revising or whole else job.pages
    result = audit_report(job.services["rubric"], pages, grade, job.call_for("audit"), job.ctx, job.language,
                          job.calibration_note, on_item, sections=_ensure_sections(job),
                          grade_call=job.call_for("grade"))
    job.save(grade_path, result)
    # A disagreement counts here only on an item that was graded: an item that was not graded carries a flag too, but
    # its own grade line is already blocked and the auditor never judged it (R05 of a real batch, 2026-12-07).
    disagreements = sum(1 for item in result["items"] if item.get("flag") and item.get("status") == "rated")
    # A disagreement does not stop a note (owner, 2026-12-07): the auditor's own note sits beside the corrector's in
    # the annex and the professor decides. The line stays done and the count is only a note.
    # A rated item whose audit did not run is unaudited, not audited: it blocks the line (owner, 2026-12-06). An
    # item that was never rated has nothing to audit and is not counted. A blocked line is settled for a plain resume,
    # so `run --retry-blocked` is what opens it and audits the unaudited items again.
    unaudited = sum(1 for item in result["items"] if item.get("status") == "rated" and item.get("audit") == "not_run")
    notes = (["not_run=%d" % unaudited] if unaudited else []) + (["disagree=%d" % disagreements] if disagreements else [])
    if unaudited:
        job.mark("audit", "!", " ".join(notes))
        return "blocked"
    job.mark("audit", "x", " ".join(notes) or None)
    return "done"


def _excluded_pages(job: _Job) -> set:
    """The pages report_meta.json excludes (the cover, the signature pages, the pages the owner said hold nothing); none for an old folder."""
    try:
        return set(page_coverage.report_kinds(job.work_dir, job.report_id)["excluded"])
    except page_coverage.CoverageError:
        return set()


def _step_review(job: _Job) -> str:
    """
    Purpose: Review each item, figure, table and equation, have the auditor confirm the problems and write the general text
        (plan 44 Tasks 5 and 7). The state is saved after each unit in review.json, so a resume asks only what is left; a
        unit the model could not answer blocks the line with its count.
    """
    write(job.ledger_path, add_step_line(read(job.ledger_path), job.report_id, "review", "assemble"))
    _seed_review(job)
    state_path = job.loop_dir / review_step.STATE_NAME
    report_dir = job.work_dir / job.report_id
    elements_path = report_dir / load_config(default_config_path())[ELEMENTS_NAME_KEY]
    calls = {"grader": job.call_for("review"), "vision": job.call_for("review_vision"), "auditor": job.call_for("review_audit")}
    state = review_step.review_report(
        job.services["rubric"], job.pages, json.loads((job.loop_dir / "grade.json").read_text(encoding="utf-8")), _ensure_sections(job),
        _load_json(job.loop_dir / "figures.json"), json.loads(elements_path.read_text(encoding="utf-8")) if elements_path.exists() else None,
        _load_json(report_dir / "equations.json"), report_dir, calls, job.ctx, job.language, ugs_review.load_settings(),
        quote_match.read_quote_settings(default_config_path()), review_checks.load_checks(),
        ugs_grade._credit("partial", ugs_grade.load_grade_scale()), review_step._step_value(),
        _load_json(state_path), lambda current: job.save(state_path, current),
        skip_pages=_excluded_pages(job))
    if state["counts"]["not_run"]:
        job.mark("review", "!", "not_run=%d" % state["counts"]["not_run"])
        return "blocked"
    job.mark("review", "x", "problems=%d" % state["counts"]["confirmed"])
    return "done"


def _step_assemble(job: _Job) -> str:
    """Totals, annotations, the annotated copy and the annex; the line carries the annex page count."""
    result = assemble_report(job.src_pdf, job.loop_dir, job.report_id, job.loop, job.services["rubric"],
                             job.pages, job.language, job.services["settings"], job.fetch)
    job.mark("assemble", "x", "pages=%d" % result["annex_pages"])
    return "done"


RUNNERS = (("grade", _step_grade), ("language", _step_language), ("figures", _step_figures),
           ("audit", _step_audit), ("review", _step_review), ("assemble", _step_assemble))


def _failure_label(job: _Job, step: str) -> str:
    """The ledger line that carries a step's failure: the first unsettled grade line for the grade step."""
    if step != "grade":
        return step
    lines = _step_lines(read(job.ledger_path), job.report_id, "grade")
    open_lines = [s for s in lines if not _is_settled(s)]
    return (open_lines or lines)[0]["label"]


def run_report(
    work_dir: Path,
    report_id: str,
    loop: int,
    src_pdf: Path,
    call: Callable,
    ctx: StepContext,
    services: dict,
    calibration_note: str,
    fetch: Optional[Callable],
    on_step: Optional[Callable[[str], None]] = None,
    only_steps: Optional[List[str]] = None
) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run the grading steps of one report in one loop folder, resuming and skipping what is settled.

    Details:
        The ledger is `work_dir/ledger.md` and the loop folder is `work_dir/loop-N/R01`. A step is skipped
        when every ledger line of it is already marked done or blocked. An ordinary exception in a step
        marks that line blocked with the note `error=<ExceptionName>`, stops the report and returns
        status `failed`.

    Inputs:
        work_dir (Path): the work folder
        report_id (str): the report id, for example R01
        loop (int): the loop number
        src_pdf (Path): the source PDF
        call (Callable | dict): the model call, injected: one callable for every step, or a map from step
            (`grade`, `language`, `figures`, `audit`) to the callable of its model role
        ctx (StepContext): the step context
        services (dict): `rubric`, `entries` (language table), `criteria_doc`, `hints`, `vision_ok` and
            `settings` (for assemble_report)
        calibration_note (str): the note of the loop, empty on loop 1
        fetch (Callable | None): the URL fetcher of the reference check, injected
        on_step (Callable[[str], None] | None): called with the name of each step before it runs, so the caller
            can name the role of the actions the step records; None changes nothing

    Outputs:
        summary (dict): `report_id`, `status` (`done` or `failed`) and `steps`, a map of each step to
        `done`, `blocked` or `skipped`, and, for a step that raised, `error` (`type` and `where`, a file name and a
        line of the toolkit, never the message). It holds no text of the report. A report whose metadata is refused
        is `failed` with a `reason` naming the key or the file (never report text) and no step run. A report
        whose language cannot be decided is `failed` with the reason `<report id>: language undecidable`. A report
        with no pages folder, or an empty one, is `failed` with the reason `<report id>: pages missing`.

    Raises:
        NotRun: the model could not run; the step stays open so a resume continues there.
    --------------------------------------------------------------------------
    """
    loop_dir = work_dir / f"loop-{loop}" / report_id
    loop_dir.mkdir(parents=True, exist_ok=True)
    hints = services.get("hints") or {}
    steps: Dict[str, str] = {name: "skipped" for name in STEPS}
    try:  # a report with no pages folder stops only itself, as a refused language does (Issue 122, defect 1)
        pages = read_pages(work_dir, report_id)
    except PromptError:
        return {"report_id": report_id, "status": "failed", "steps": steps,
                "reason": f"{report_id}: pages missing"}
    try:
        language = report_language(work_dir, report_id, pages, hints)
    except LanguageError as exc:  # a bad report stops only itself: the batch goes on with the next one
        return {"report_id": report_id, "status": "failed", "steps": steps, "reason": str(exc)}
    except LanguageUndecidable:  # the reason names the report only, never its text (R8, Issue 122, defect 2)
        return {"report_id": report_id, "status": "failed", "steps": steps,
                "reason": f"{report_id}: language undecidable"}
    job = _Job(work_dir, report_id, loop, src_pdf, call, ctx, services, calibration_note, fetch, pages,
               language, work_dir / "ledger.md", loop_dir)
    for name, runner in RUNNERS:
        if only_steps is not None and name not in only_steps:
            continue  # N1: `run --steps` restricts the run; the other steps stay skipped and open
        if _settled(read(job.ledger_path), report_id, name):
            continue
        if on_step is not None:
            on_step(name)
        try:
            steps[name] = runner(job)
        except NotRun:
            raise
        except Exception as exc:  # noqa: BLE001 - an ordinary failure blocks this report only
            # Plan 29: an exception that names a code (ScoreNotReproduced) blocks the line with that code.
            # Review round 2, finding 9: GradeError, RubricError and AnnexError name their code; a ledger_note wins.
            note = getattr(exc, "ledger_note", None) or "error=" + getattr(exc, "code", type(exc).__name__)
            job.mark(_failure_label(job, name), "!", note)
            steps[name] = "blocked"
            # The type and the place of the exception, never its message (which can hold report text): the terminal
            # says what failed and where to look (owner request, 2026-12-06).
            return {"report_id": report_id, "status": "failed", "steps": steps,
                    "error": {"type": type(exc).__name__, "where": raised_in(exc)}}
    return {"report_id": report_id, "status": "done", "steps": steps}
