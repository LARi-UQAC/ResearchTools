# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-18

"""
Purpose: Revise the grade of the previous loop instead of grading every item again (Issue #126, plans 47 and 48, owner
    2026-12-18). Loop 1 of a real batch graded too severely: the grader was shown only the pages of the section map, judged a
    picture by its title and was audited on the same pages. Loop 2 keeps every item that lost nothing and revises the others
    with the whole batch in its context, the pages before and after the section, and a text description of each picture.
Pipeline stage: work-ugs-audit, the grade step of loop 2 and later (ugs_run._step_grade), then the audit step.
Exit codes: not a command. Errors are ReviseError (R12).
"""
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import batch_stats
import ugs_ask
import ugs_config
from ugs_bridge import NotRun
from ugs_grade import _item_text, grade_item, verdict_key  # _item_text: the item as the grade prompt prints it
from ugs_text import PromptError, StepContext, fill, page_blocks

SETTING_KEYS = {"enabled": "revise.enabled", "page_margin": "revise.page_margin",
                "max_pictures_per_page": "revise.max_pictures_per_page"}


class ReviseError(ValueError):
    """A refusal of the revision: a missing or malformed setting, named by its key and file (R3)."""


def load_settings(path: Optional[Path] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the revise.* settings of the configuration (R0): whether loop 2 revises, the pages read before and after a
        section, and the pictures described on one page.

    Inputs:
        path (Path or None): the configuration file; None reads assets/ugs_config.json.

    Outputs:
        settings (dict): `enabled` (bool), `page_margin` (int of 1 or more), `max_pictures_per_page` (int of 1 or more).

    Raises:
        ReviseError: the file cannot be read, a key is missing, `enabled` is not a boolean, or a count is not a whole
        number of 1 or more. The message names the key and the file.
    --------------------------------------------------------------------------
    """
    config = Path(path) if path is not None else ugs_config.default_path()
    try:
        raw = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReviseError(f"cannot read {config.name}: {exc}") from exc
    settings: Dict[str, Any] = {}
    for name, key in SETTING_KEYS.items():
        entry = raw.get(key)
        if not isinstance(entry, dict) or "value" not in entry:
            raise ReviseError(f"missing key '{key}' in {config.name}")
        settings[name] = entry["value"]
    if not isinstance(settings["enabled"], bool):
        raise ReviseError(f"'{SETTING_KEYS['enabled']}' must be true or false in {config.name}")
    for name in ("page_margin", "max_pictures_per_page"):
        value = settings[name]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ReviseError(f"'{SETTING_KEYS[name]}' must be a whole number of 1 or more in {config.name}")
    return settings


PICTURE_MARKER = re.compile(r"==> picture \[[^\]]*\] intentionally omitted <==")
NOT_RATED = "n/a"
THIS_REPORT = "<- this report"


def _number(value: Any) -> str:
    """A score as the table prints it: no trailing zero, three decimals at most."""
    return f"{float(value):g}"


def needs_revision(record: dict, item: dict) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        Tell whether an item of the previous loop has a loss, so that loop 2 revises it (rule 1 of plan 47). A full item
        is kept as it is.

    Inputs:
        record (dict): the grade record of the previous loop.
        item (dict): the rubric item, for its `max_points`.

    Outputs:
        bool: True for an item that was not run, or rated with a score under its maximum or an element not present; False
        for a full item and for a `not_applicable` item.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    status = record.get("status")
    if status == "not_applicable":
        return False
    if status != "rated":
        return True
    if any(element.get("effective", element.get("verdict")) != "present" for element in record.get("elements") or []):
        return True
    return float(record.get("score") or 0) < float(item.get("max_points") or 0)


def batch_table(work_dir: Path, previous_loop: int, rubric: dict, report_id: str) -> Tuple[str, int]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the table of the whole batch for the context of the reviser (rule 2 of plan 47): one row per report of the
        previous loop, `score/max` for each item, the report under revision marked. Identifiers and numbers only.

    Inputs:
        work_dir (Path): the work folder.
        previous_loop (int): the loop whose grades are shown.
        rubric (dict): the rubric, for the item order and the maxima.
        report_id (str): the report under revision, marked in its row.

    Outputs:
        (table, skipped): the Markdown table, and the number of report folders with no readable grade file, which are left
        out and never invented. An item not rated shows `n/a`.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    items = rubric["items"]
    rows = ["| report | " + " | ".join(item["id"] for item in items) + " |",
            "|---|" + "---|" * len(items)]
    skipped = 0
    for folder in sorted((work_dir / f"loop-{previous_loop}").glob("R*")):
        try:
            grade = json.loads((folder / "grade.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            skipped += 1
            continue
        by_id = {record["item_id"]: record for record in grade.get("items", [])}
        cells = []
        for item in items:
            record = by_id.get(item["id"])
            if record is None or record.get("status") != "rated":
                cells.append(NOT_RATED)
            else:
                cells.append(f"{_number(record['score'])}/{_number(item['max_points'])}")
        mark = f" {THIS_REPORT}" if folder.name == report_id else ""
        rows.append(f"| {folder.name} | " + " | ".join(cells) + f" |{mark}")
    return "\n".join(rows), skipped


def grid_summary(records: List[dict], rubric: dict) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Summarise the grid of the report under revision for the context of the reviser: each item with its score and the
        elements that were not given in full.

    Inputs:
        records (list): the grade records of the previous loop for this report.
        rubric (dict): the rubric, for the maxima.

    Outputs:
        text (str): one line per item, `I03: 16.25/65, missing: element 2 (absent), ...`.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    maxima = {item["id"]: item["max_points"] for item in rubric["items"]}
    lines = []
    for record in records:
        item_id = record["item_id"]
        lost = [f"{element.get('element')} ({element.get('effective', element.get('verdict'))})"
                for element in record.get("elements") or []
                if element.get("effective", element.get("verdict")) != "present"]
        line = f"{item_id}: {_number(record.get('score') or 0)}/{_number(maxima.get(item_id, 0))}"
        lines.append(line + (", missing: " + ", ".join(lost) if lost else ""))
    return "\n".join(lines)


def window_pages(page_count: int, base_pages: List[int], fits: Callable[[List[int]], bool],
                 margin: Optional[int] = None) -> Optional[List[int]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Choose the pages the reviser reads (rule 3 of plan 47): the pages of the section and `margin` pages on each side,
        or, with no margin, every page that fits, nearest to the section first (at one distance the page before comes
        before the page after). A section that does not fit is a refusal, never fewer pages (the rule of grade_item).

    Inputs:
        page_count (int): the number of pages of the report.
        base_pages (list): the 1-based pages of the section; those outside the report are dropped.
        fits (callable): fits(pages) -> bool, whether the prompt with those pages is within the window.
        margin (int or None): pages before and after the section; None is the widest pass. A margin that does not fit
            shrinks one page at a time down to the section alone.

    Outputs:
        pages (list or None): the sorted 1-based pages, or None when the section alone does not fit or is empty.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    base = sorted({number for number in base_pages if 1 <= number <= page_count})
    if not base or not fits(base):
        return None
    low, high = base[0], base[-1]
    if margin is not None:
        for width in range(margin, 0, -1):
            candidate = sorted(set(base) | set(range(max(1, low - width), min(page_count, high + width) + 1)))
            if fits(candidate):
                return candidate
        return base
    chosen = list(base)
    for distance in range(1, page_count + 1):
        for number in (low - distance, high + distance):
            if 1 <= number <= page_count:
                candidate = sorted(chosen + [number])
                if not fits(candidate):
                    return chosen
                chosen = candidate
    return chosen


def picture_markers(page_text: str) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Count the picture markers the conversion of a PDF leaves in a page text (`picture ... intentionally omitted`).

    Inputs:
        page_text (str): the text of one page.

    Outputs:
        count (int): the number of markers, 0 for a page with no picture.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    return len(PICTURE_MARKER.findall(page_text))


def augment_pages(pages: List[str], notes: Dict[int, List[dict]], inline: bool = False) -> List[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Append the description of each picture to its page text (rule 4 of plan 47), so a quote of a description is
        verified like any quote and the auditor reads the same text.

    Inputs:
        pages (list): the page texts, not changed.
        notes (dict): 1-based page number to the list of {kind, description}, one entry per picture in page order.
        inline (bool): True writes each description on the line of its picture, so no line moves and a page cut at a
            heading keeps the descriptions of its own part.

    Outputs:
        pages (list): new page texts. A page with no note, or no picture marker, is returned as it is.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    out = []
    for number, text in enumerate(pages, start=1):
        entries = notes.get(number)
        if not entries or not picture_markers(text):
            out.append(text)
            continue
        if inline:
            left = iter(enumerate(entries, start=1))

            def described(match: Any) -> str:
                index, entry = next(left, (0, None))
                if entry is None:
                    return match.group(0)
                return (f"{match.group(0)} Picture {index} ({entry.get('kind', 'other')}, described by a vision model, not by the "
                        f"student): {' '.join(str(entry.get('description', '')).split())}")
            out.append(PICTURE_MARKER.sub(described, text))
            continue
        lines = [f"Picture {index} ({entry.get('kind', 'other')}): {entry.get('description', '').strip()}"
                 for index, entry in enumerate(entries, start=1)]
        out.append(text.rstrip() + "\n\nDescriptions of the pictures of this page (written by a vision model from the page "
                   "image, not by the student):\n" + "\n".join(lines) + "\n")
    return out


PICTURE_NOTES_NAME = "picture_notes.json"
MISSING_NO_IMAGE = "no_image"
MISSING_TOO_MANY = "too_many"
MISSING_INVALID = "invalid"


def _picture_validator(count: int, kinds: List[str]) -> Callable[[Any], Tuple[Any, Optional[str]]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the check of the answer about the pictures of one page: exactly one entry per picture marker, each with a
        kind of the schema and a description.

    Inputs:
        count (int): the number of picture markers of the page.
        kinds (list): the kinds the schema allows.

    Outputs:
        validate (callable): validate(answer) -> (entries, None) when valid, (None, a fault sentence) when not, as
        ugs_ask.ask expects.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    def validate(answer: Any) -> Tuple[Any, Optional[str]]:
        """
        Purpose: Check one answer of the picture-description call against the page's picture count and the kind list.
        Inputs:
            answer (Any): the parsed model answer.
        Outputs:
            tuple: (the cleaned entries, None) when valid, (None, a fault sentence for the retry) when not.
        """
        if not isinstance(answer, dict) or not isinstance(answer.get("pictures"), list):
            return None, "the answer needs a list `pictures`"
        entries = answer["pictures"]
        if len(entries) != count:
            return None, f"the page holds {count} pictures, give exactly {count} entries"
        cleaned = []
        for entry in entries:
            if (not isinstance(entry, dict) or entry.get("kind") not in kinds
                    or not isinstance(entry.get("description"), str) or not entry["description"].strip()):
                return None, "each entry needs a kind from the list and a description"
            cleaned.append({"kind": entry["kind"], "description": entry["description"].strip()})
        return cleaned, None
    return validate


def _read_notes(path: Path) -> Dict[str, Any]:
    """The saved picture notes of a loop folder, `{"pages": {}}` when there is none or the file is unreadable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"pages": {}}
    return data if isinstance(data.get("pages"), dict) else {"pages": {}}


def describe_pictures(loop_dir: Path, pages: List[str], page_numbers: Iterable[int], vision_call: Callable,
                      image_for_page: Callable[[int], Optional[Path]], settings: Dict[str, Any],
                      ctx: StepContext) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Describe, with the vision role, the pictures of the pages the reviser reads (rule 4 of plan 47): one call per page
        that has picture markers, validated to give one entry per marker, saved after each page so a resume asks only what
        is left.

    Details:
        A page with more markers than `max_pictures_per_page`, with no image, or whose answers stay unusable (invalid, or a
        retryable refusal repeated) is recorded as missing with its reason and goes on without a note: no description is
        ever invented. A settled page, described or missing, is not asked again on a resume.

    Inputs:
        loop_dir (Path): the loop folder of the report, where picture_notes.json is written.
        pages (list): the page texts.
        page_numbers (iterable): the 1-based pages to describe; a page with no picture marker is skipped.
        vision_call (callable): call(prompt, schema, images=None) -> dict of the vision role.
        image_for_page (callable): image_for_page(number) -> the image path of the page, or None.
        settings (dict): from load_settings.
        ctx (StepContext): the prompts, the schemas and the retries.

    Outputs:
        result (dict): `notes` (page number -> list of {kind, description}) and `missing` (page number -> reason).

    Raises:
        NotRun: a refusal that is not retryable (the server is gone, no model adopted).
    --------------------------------------------------------------------------
    """
    path = loop_dir / PICTURE_NOTES_NAME
    saved = _read_notes(path)
    kinds = ctx.schemas["picture_notes"]["properties"]["pictures"]["items"]["properties"]["kind"]["enum"]
    notes: Dict[int, List[dict]] = {}
    missing: Dict[int, str] = {}
    for number in sorted(set(page_numbers)):
        if not 1 <= number <= len(pages):
            continue
        count = picture_markers(pages[number - 1])
        if count == 0:
            continue
        entry = saved["pages"].get(str(number))
        if entry is None:
            entry = _describe_page(number, count, kinds, vision_call, image_for_page, settings, ctx)
            saved["pages"][str(number)] = entry
            batch_stats.write_json_atomic(path, saved)
        if "pictures" in entry:
            notes[number] = entry["pictures"]
        else:
            missing[number] = entry["missing"]
    return {"notes": notes, "missing": missing}


def _describe_page(number: int, count: int, kinds: List[str], vision_call: Callable,
                   image_for_page: Callable[[int], Optional[Path]], settings: Dict[str, Any],
                   ctx: StepContext) -> Dict[str, Any]:
    """The saved entry of one page: its pictures, or `{"missing": reason}`; the body of describe_pictures."""
    if count > settings["max_pictures_per_page"]:
        return {"missing": MISSING_TOO_MANY}
    image = image_for_page(number)
    if image is None:
        return {"missing": MISSING_NO_IMAGE}
    prompt = fill(ctx.prompts["picture_notes"], {"PICTURE_COUNT": str(count), "PAGE_NUMBER": str(number)})
    answer = ugs_ask.ask_usable(vision_call, prompt, ctx.schemas["picture_notes"], [str(image)], ctx,
                                _picture_validator(count, kinds))
    return {"pictures": answer} if answer is not None else {"missing": MISSING_INVALID}


REVISE_PROMPT = "revise_item"
SKIP_NOT_RATED = "not_rated"
SKIP_OVER_BUDGET = "over_budget"
SKIP_SECTION_TOO_LARGE = "section_too_large"
SKIP_SECTION_NOT_FOUND = "section_not_found"


def _effective(element: dict) -> str:
    """The verdict an element counts for: the verified one when the record has it, else the model's."""
    return element.get("effective", element.get("verdict"))


def _earlier_grade_text(record: dict, item: dict) -> str:
    """The earlier grade of one item as the reviser reads it: score over maximum and one line per element."""
    if record.get("status") != "rated":
        return "Earlier grade of this item: it was not graded."
    lines = [f"- {e.get('element')}: {_effective(e)}" for e in record.get("elements") or []]
    return (f"Earlier grade of this item, {_number(record.get('score') or 0)}/{_number(item.get('max_points') or 0)}, "
            "one verdict per element:\n" + "\n".join(lines))


def _kept(record: dict, label: str, **extra: Any) -> dict:
    """The record of the previous loop, copied, with the word that says what the revision did and its extras."""
    result = dict(record)
    result["revision"] = label
    result.update(extra)
    return result


def revise_item(item: dict, record: dict, pages: List[str], section_pages: List[int], call: Callable, ctx: StepContext,
                language: str, note: str, settings: Dict[str, Any], report_id: Optional[str] = None) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Revise one item with a loss (rules 3, 5 and 6 of plan 47): the reviser reads the section and the pages around it,
        then, for an element still not present, every page that fits, and answers in the grade schema so the quotes are
        verified as in loop 1.

    Details:
        Pass 1 reads the section with `page_margin` pages on each side. When an element is still not present and a wider
        window exists, pass 2 reads the widest window once, and its record replaces the first only when its score is
        higher. A revision that changes no verdict and no score returns the record of the previous loop as it was. A
        changed record keeps the previous one under `revised_from`. A section that does not fit, or an answer the model
        never gave in a usable form, keeps the previous record with `revision` set to `skipped` and its code.

    Inputs:
        item (dict): the rubric item.
        record (dict): the grade record of the previous loop.
        pages (list): the page texts, with the picture descriptions appended.
        section_pages (list): the 1-based pages of the section of the item.
        call (callable): call(prompt, schema, images=None) -> dict of the grader role.
        ctx (StepContext): prompts, schemas, window and counter.
        language (str): the language of the report.
        note (str): the batch table, the grid summary and the note of the loop; the earlier verdicts of the item are added.
        settings (dict): from load_settings.
        report_id (str or None): the report, for the action records only.

    Outputs:
        record (dict): the previous record with `revision` `unchanged` or `skipped`, or the new record with `revision`
        `revised`, `revision_pass` (1 or 2) and `revised_from`.

    Raises:
        NotRun: a refusal that is not retryable (the server is gone).
        PromptError: ctx holds no revision prompt (R8, never another prompt).
    --------------------------------------------------------------------------
    """
    template = ctx.prompts.get(REVISE_PROMPT)
    if template is None:
        raise PromptError(f"unknown prompt '{REVISE_PROMPT}'")
    full_note = note + "\n\n" + _earlier_grade_text(record, item)
    budget = ctx.window_tokens - ctx.reserve_tokens
    try:
        overhead = ctx.count(fill(template, {"ITEM": _item_text(item), "SECTIONS": "", "LEVELS": str(ctx.levels),
                                             "LANGUAGE_OF_REPORT": language, "CALIBRATION_NOTE": full_note}))
    except NotRun as error:
        if error.kind != "over_budget":
            raise
        return _kept(record, "skipped", revision_skipped=SKIP_OVER_BUDGET)

    def fits(numbers: List[int]) -> bool:
        """Whether the prompt with these pages is within the window, counted as grade_item counts it."""
        try:
            return ctx.count(page_blocks(pages, numbers)) <= budget - overhead
        except NotRun as error:
            if error.kind == "over_budget":
                return False
            raise

    def ask(window: List[int]) -> dict:
        """
        Purpose: Grade the item once more with the revise prompt, over a window of pages.
        Inputs:
            window (List[int]): the 1-based page numbers the grader reads.
        Outputs:
            dict: the grade record (status `rated` or `not_run`).
        """
        return grade_item(item, pages, call, ctx, language, full_note, report_id, section_pages=window,
                          prompt_name=REVISE_PROMPT)

    window = window_pages(len(pages), section_pages, fits, margin=settings["page_margin"])
    if window is None:
        return _kept(record, "skipped", revision_skipped=SKIP_SECTION_TOO_LARGE)
    chosen = ask(window)
    if chosen.get("status") != "rated":
        return _kept(record, "skipped", revision_skipped=chosen.get("validation") or SKIP_NOT_RATED)
    chosen_pass = 1
    if any(_effective(e) != "present" for e in chosen.get("elements") or []):
        widest = window_pages(len(pages), section_pages, fits, margin=None)
        if widest is not None and len(widest) > len(window):
            wider = ask(widest)
            if wider.get("status") == "rated" and float(wider.get("score") or 0) > float(chosen.get("score") or 0):
                chosen, chosen_pass = wider, 2
    if verdict_key(chosen) == verdict_key(record):
        return _kept(record, "unchanged")
    result = dict(chosen)
    result["revision"] = "revised"
    result["revision_pass"] = chosen_pass
    result["revised_from"] = {key: value for key, value in record.items() if key != "revised_from"}
    return result


def revise_report(rubric: dict, pages: List[str], previous: dict, report_id: str, loop: int, call: Callable,
                  ctx: StepContext, language: str, note: str, settings: Dict[str, Any], sections: Optional[dict],
                  existing: Optional[dict] = None, on_item: Optional[Callable[[str, dict], None]] = None) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Revise the grade of a whole report from the previous loop (rule 1 of plan 47): an item with no loss is kept as it
        is, an item with a loss goes through revise_item, an item saved by an interrupted run is not done again.

    Inputs:
        rubric (dict): the rubric.
        pages (list): the page texts, with the picture descriptions appended.
        previous (dict): the grade document of the previous loop.
        report_id (str): the report.
        loop (int): the current loop.
        call, ctx, language, note, settings: as revise_item.
        sections (dict or None): the section map of the report; an item with no usable section is skipped with its status.
        existing (dict or None): the grade document already saved in this loop, whose items are kept.
        on_item (callable or None): on_item(item_id, record) after each item done in this call.

    Outputs:
        document (dict): `report_id`, `loop` and `items` in the order of the rubric, each with `revision`.

    Raises:
        NotRun, PromptError: as revise_item.
    --------------------------------------------------------------------------
    """
    earlier = {record["item_id"]: record for record in previous.get("items", [])}
    saved = {record["item_id"]: record for record in (existing or {}).get("items", [])}
    items = []
    for item in rubric["items"]:
        item_id = item["id"]
        if item_id in saved:
            items.append(saved[item_id])
            continue
        prior = earlier.get(item_id) or {"item_id": item_id, "status": "not_run", "score": 0, "elements": []}
        if not needs_revision(prior, item):
            record = _kept(prior, "kept")
        else:
            entry = ((sections or {}).get("items") or {}).get(item_id)
            if entry is None or entry.get("status") != "ok":
                code = SKIP_SECTION_NOT_FOUND if entry is None else entry.get("status", SKIP_SECTION_NOT_FOUND)
                record = _kept(prior, "skipped", revision_skipped=code)
            else:
                record = revise_item(item, prior, pages, entry["pages"], call, ctx, language, note, settings, report_id)
        items.append(record)
        if on_item is not None:
            on_item(item_id, record)
    return {"report_id": report_id, "loop": loop, "items": items}


PAGE_IMAGE_PATTERN = "figure_check_p{number:03d}_raw.png"


def render_page_image(report_dir: Path, number: int, pdf: Path, dpi: int) -> Optional[Path]:
    """
    Purpose: The image of a page for the vision role, drawn from the PDF when the figure check has not made it yet (loop 1).
    Inputs: report_dir (Path): the prepared folder; number (int): the 1-based page; pdf (Path): the report; dpi (int): the
        resolution of the figure check, so both write the same image.
    Outputs: Path or None: the image, None when the page is not in the PDF.
    Raises: RuntimeError or ValueError of the PDF library when the file cannot be opened.
    """
    path = page_image_path(report_dir, number)
    if path is not None:
        return path
    import fitz  # imported here: only this function draws a page
    with fitz.open(str(pdf)) as document:
        if not 1 <= number <= document.page_count:
            return None
        path = report_dir / "model_images" / PAGE_IMAGE_PATTERN.format(number=number)
        path.parent.mkdir(parents=True, exist_ok=True)
        document[number - 1].get_pixmap(dpi=dpi).save(str(path))
    return path


def page_image_path(report_dir: Path, number: int) -> Optional[Path]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The image of one page that the figure check wrote in the prepared folder of the report, for the vision pass that
        describes the pictures. No page is rendered again here.

    Inputs:
        report_dir (Path): the prepared folder of the report (`<work>/<report id>`).
        number (int): the 1-based page.

    Outputs:
        path (Path or None): the image, or None when the figure check made none for that page (an excluded page).

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    path = report_dir / "model_images" / PAGE_IMAGE_PATTERN.format(number=number)
    return path if path.is_file() else None


def load_augmented_pages(loop_dir: Path, pages: List[str], inline: bool = False) -> List[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The page texts with the saved picture descriptions appended, with no model call: what the auditor and the
        arbitration read, the same text the reviser read.

    Inputs:
        loop_dir (Path): the loop folder of the report, holding picture_notes.json when the revision described pictures.
        pages (list): the page texts.

    Outputs:
        pages (list): new page texts; the pages unchanged when there is no saved description. A page recorded as missing
        has no description.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    saved = _read_notes(loop_dir / PICTURE_NOTES_NAME)
    notes = {int(number): entry["pictures"] for number, entry in saved["pages"].items()
             if str(number).isdigit() and isinstance(entry, dict) and "pictures" in entry}
    return augment_pages(pages, notes, inline)


def context_note(work_dir: Path, previous_loop: int, rubric: dict, report_id: str, previous_grade: dict,
                 calibration_note: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The context of the reviser for one report (rule 2 of plan 47): the note of the loop, the table of the whole batch of
        the previous loop and the grid of this report with its losses. Identifiers and numbers only, besides the element
        names of the rubric.

    Inputs:
        work_dir (Path): the work folder.
        previous_loop (int): the loop whose grades are shown.
        rubric (dict): the rubric.
        report_id (str): the report under revision.
        previous_grade (dict): the grade document of this report in the previous loop.
        calibration_note (str): the note of the loop, empty when there is none.

    Outputs:
        text (str): the note handed to revise_item.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    table, skipped = batch_table(work_dir, previous_loop, rubric, report_id)
    batch = f"## Batch grades of loop {previous_loop}, score/max per item\n{table}"
    if skipped:
        batch += f"\n({skipped} report folders had no readable grade and are left out.)"
    grid = f"## Grid of this report in loop {previous_loop}\n{grid_summary(previous_grade.get('items', []), rubric)}"
    return "\n\n".join(part for part in (calibration_note, batch, grid) if part)
