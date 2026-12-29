# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

"""
ugs_figures.py - the figure step of the grading of one report (Issue #104).

It extracts the figures of the PDF, runs the script-measured criteria, and when a vision model is validated
gives each new figure ONE model call on its fitted image, then one call on a contact sheet for the style
across figures. Only the criteria of the `undergraduate` scope are applied: a research-only criterion of the
shared criteria file is never sent to a model. A model answer naming an id that was not sent is refused and
the call repeated. Unretryable NotRun kinds propagate.
"""
import copy
import logging
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

# Add figure-review scripts to path
_FR_SCRIPTS = Path(__file__).resolve().parent.parent.parent / "figure-review" / "scripts"
if str(_FR_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_FR_SCRIPTS))

import crossref_checks
import ugs_config
import element_labels
from figure_extract import extract
from figure_checks import check, body_font_size, failure_comment, criteria_for_scope
from figure_image import fit_for_model, contact_sheet
from crossref_checks import ELEMENT_FIGURE, MAX_NUMBER_SETTING_KEY, element_numbers, load_settings
from ugs_text import StepContext, fill, prompt_section
from ugs_bridge import NotRun
from ugs_tables import figure_records

_LOG = logging.getLogger(__name__)

SCOPE = "undergraduate"
RETRYABLE_KINDS = ("unparsable", "invalid")
VERDICTS = ("pass", "fail", "not_applicable")
DEFAULT_KIND = "other"
NOT_APPLICABLE = "not_applicable"  # cited_in_text when the figure's printed number is unknown: no guess
SET_CRITERION_ID = "style_consistency"
EXTRACTION_KEYS = ("min_area_pt2", "background_threshold", "max_long_edge", "photo_colors", "jpeg_quality",
                   "vision_veto_kinds")
POINTS_PER_INCH = 72.0  # points per inch, the unit of a PDF rectangle


NEARBY_CHARS_KEY = "figures.nearby_text_chars"
RETRY_WITH_FAULT_KEY = "figures.retry_with_fault"  # None in a test is the former behaviour
NEARBY_NOTE_KEY = "figures.nearby_note"


def _figure_words() -> List[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the figure marker words from figure-review's element markers file, longest first.

    Inputs:
        None

    Outputs:
        words (list[str]): the marker words, such as Figure, Fig. and Fig, so that the longest one is tried first.

    Raises:
        element_labels.MarkerError: the markers file is missing, unreadable or lacks figure_prefixes.
    --------------------------------------------------------------------------
    """
    markers = element_labels.load_markers(crossref_checks.DEFAULT_MARKERS_PATH)
    return sorted((str(word) for word in markers["figure_prefixes"]), key=len, reverse=True)


def citing_text(pages: List[str], number: Union[int, str], first_page: int = 1) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find the first paragraph that cites a figure without being its caption.

    Details:
        A caption is a line that opens with a marker word and the number, then a colon, a hyphen, an en dash or a period.
        Such a line is left out of the paragraph before the search, so a body sentence that opens with the figure
        reference is a citation, and a caption is not. The number must not be the first part of a longer one
        (2 does not match 2.1), and the marker words come from element_markers.json, never from this module.

    Inputs:
        pages (list[str]): the page texts
        number (int | str): the number printed in the figure title, such as 2 or "2.1"
        first_page (int): the first page searched (1-based); the pages before it, the contents and the lists of figures
            and tables, are never a citation (measured 2026-12-08 on R01: the list of figures was read as the
            paragraph that cites every figure)

    Outputs:
        text (str): the first blank-line paragraph that cites the figure outside its caption, or an empty string.

    Raises:
        element_labels.MarkerError: the markers file is missing, unreadable or lacks figure_prefixes.
    --------------------------------------------------------------------------
    """
    words = "|".join(re.escape(word) for word in _figure_words())
    printed = re.escape(str(number))
    cited = re.compile(rf"\b(?:{words})\s*{printed}(?!\.\d)(?!\d)\b")
    caption = re.compile(rf"(?:{words})\s*{printed}(?!\.\d)(?!\d)\s*[:\-–.]")
    for page in pages[max(first_page, 1) - 1:]:
        for paragraph in page.split("\n\n"):
            body = "\n".join(line for line in paragraph.splitlines()
                             if not caption.match(line.strip().lstrip("*_ ")))
            if cited.search(body):
                return paragraph.strip()
    return ""


def nearby_text(pages: List[str], page: int, max_chars: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the running text of the page of an element, for the figure whose number the text never prints ("the
        figure below", "the graph that follows").

    Details:
        Captions, picture marks, headings and table rows are left out. Paragraphs are kept in order and the result is
        cut to max_chars. Nothing is judged here: the model reads the text and says whether it presents the element.

    Inputs:
        pages (list[str]): the page texts
        page (int): the 1-based page of the element
        max_chars (int): the longest text returned

    Outputs:
        text (str): the nearby text, an empty string when the page does not exist or holds no running text.

    Raises:
        element_labels.MarkerError: the markers file is missing or malformed.
    --------------------------------------------------------------------------
    """
    if not 1 <= page <= len(pages):
        return ""
    is_caption = crossref_checks.caption_line_test(element_labels.load_markers(crossref_checks.DEFAULT_MARKERS_PATH))
    kept = []
    for paragraph in pages[page - 1].split("\n\n"):
        lines = [line.strip() for line in paragraph.splitlines()
                 if line.strip() and not line.strip().startswith(("|", "#", "**==>", "==>")) and not is_caption(line)]
        if lines:
            kept.append(" ".join(lines))
    return "\n\n".join(kept)[:max_chars]


def printed_number(record: Dict[str, Any], max_number: int) -> Optional[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the number printed in the title of one figure element, the number a reader sees, which is not
        the element counter (an untitled drawing before a figure shifts the counter).

    Inputs:
        record (dict): an element record of type figure, carrying its `title` (a dict with `text`, or None)
        max_number (int): the largest number read, from the cross-reference settings (checks.max_number)

    Outputs:
        number (str | None): the printed number, dotted for a chapter number ("2.1"), or None when the
        element has no title that opens with a figure marker and a number.

    Raises:
        CrossrefConfigError: the figure marker words are missing from the markers file.
    --------------------------------------------------------------------------
    """
    numbers = element_numbers([record], ELEMENT_FIGURE, max_number)
    if not numbers:
        return None
    return ".".join(str(part) for part in numbers[0])


def _setting(criteria_doc: Dict[str, Any], key: str) -> Any:
    """Read one value of the `extraction` block; a missing key is named (R3)."""
    try:
        return criteria_doc["extraction"][key]["value"]
    except KeyError:
        raise KeyError(f"missing extraction.{key} in the figure criteria") from None


def _effective_dpi(figure: Dict[str, Any]) -> Optional[float]:
    """Pixel width over the displayed width in inches, one decimal, for a raster figure; else None."""
    size, rect = figure.get("pixel_size"), figure.get("rect")
    if not size or not rect or rect[2] <= rect[0]:
        return None
    return round(size[0] / ((rect[2] - rect[0]) / POINTS_PER_INCH), 1)


TABLE_IMAGE_TYPE = "table_image"


def title_kind_from_answer(element_type: str, answer_kind: str) -> Optional[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Tell whether the vision kind of an element contradicts the kind its printed title announces (N7, plan 20).

    Details:
        A figure the model calls a table has a table printed under a figure title. A table_image (a table title over a
        picture) the model calls anything but a table or other has a figure printed under a table title. The
        mismatch is a fact about the title, so the caller keeps a script verdict over this one.

    Inputs:
        element_type (str): the element type of the record: figure or table_image
        answer_kind (str): the kind named by the vision model, one of the figure schema kinds

    Outputs:
        mismatch (str | None): table_titled_figure, figure_titled_table, or None when the title fits.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if element_type == "figure" and answer_kind == "table":
        return "table_titled_figure"
    if element_type == "table_image" and answer_kind not in ("table", "other"):
        return "figure_titled_table"
    return None


def figure_item_schema(base: Dict[str, Any], sent_ids: List[str]) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the schema of one figure call: when criteria are sent, a copy of the static figure schema in which
        criteria carries minItems = maxItems = the sent count and each id is one of the sent ids (plan 31, task 2).

    Details:
        The same defect class the per-item grading schema closed for element ids (review round 3, fa518f7), closed
        here for figure criteria: an answer omitting a sent criterion can no longer validate. The static schema file
        stays unchanged for every other caller; a call with no sent criteria (a table_image judged on its kind
        alone) keeps the base schema. When criteria are sent, a base with no criteria array to constrain is an
        explicit error (R3, as item_schema does), never a silent return: the constraint would vanish unnoticed.
        _valid_figure_answer remains the acceptance gate beside the schema.

    Inputs:
        base (dict): the figure schema of schemas.json; never changed.
        sent_ids (list[str]): the ids of the criteria sent to the model for this figure; empty keeps the base.

    Outputs:
        schema (dict): the schema to send with this figure's call.

    Raises:
        ValueError: when criteria are sent and the base schema has no properties.criteria.items.properties to
            constrain.
    --------------------------------------------------------------------------
    """
    if not sent_ids:
        return base
    try:
        copied = copy.deepcopy(base)
        criteria = copied["properties"]["criteria"]
        entry = criteria["items"]
        entry["properties"]
    except (KeyError, TypeError):
        raise ValueError("the figure schema has no properties.criteria.items.properties: "
                         "the sent criteria cannot be forced (prompts/schemas.json, key figure)") from None
    criteria["minItems"] = len(sent_ids)
    criteria["maxItems"] = len(sent_ids)
    required = list(entry.get("required", []))
    if "id" not in required:
        required.append("id")
    entry["required"] = required
    entry["properties"]["id"] = {"type": "string", "enum": list(sent_ids)}
    return copied


def _valid_figure_answer(answer: Any, sent_ids: List[str]) -> bool:
    """True when the answer has a kind and exactly the criteria that were sent, each once, each with a known verdict.

    Plan 31, Task 2: an answer holding a subset of the sent criteria is refused (the same defect class the per-item
    grading schema closed for element ids, never closed for figures), and so is one that answers an id twice.
    """
    if not isinstance(answer, dict) or not isinstance(answer.get("kind"), str):
        return False
    items = answer.get("criteria")
    if not isinstance(items, list):
        return False
    if "borrowed" in answer and not isinstance(answer["borrowed"], bool):
        return False
    answered_ids = [i.get("id") for i in items if isinstance(i, dict)]
    if len(answered_ids) != len(sent_ids) or sorted(str(x) for x in answered_ids) != sorted(sent_ids):
        return False
    return all(isinstance(i, dict) and i.get("id") in sent_ids and i.get("verdict") in VERDICTS for i in items)


def _retry_with_fault() -> bool:
    """Say whether a refused answer is asked again with its fault (figures.retry_with_fault); a missing key is an error (R3)."""
    return bool(RETRY_WITH_FAULT_KEY and ugs_config.load(ugs_config.default_path())[RETRY_WITH_FAULT_KEY])


def _figure_fault(answer: Any, sent_ids: List[str]) -> str:
    """Say in one sentence what a refused figure answer lacks: criterion ids only, never report text."""
    items = answer.get("criteria") if isinstance(answer, dict) else None
    ids = [str(i.get("id")) for i in items if isinstance(i, dict)] if isinstance(items, list) else []
    missing = [i for i in sent_ids if i not in ids]
    return f"it must hold each criterion exactly once, {len(sent_ids)} in all, also those that do not apply" + (
        "; missing: " + ", ".join(missing) if missing else "")


def _ask(call: Callable, prompt: str, schema: Any, images: List[str], retries: int,
         accepts: Callable[[Any], bool], fault: Optional[Callable[[Any], str]] = None) -> Optional[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Call the model until its answer is accepted, at most `retries` + 1 times.

    Inputs:
        call (Callable): the injected model call
        prompt, schema, images: the call arguments
        retries (int): the number of repeats after the first call
        accepts (Callable): the check an answer must pass to be kept
        fault (Callable | None): fault(answer) -> what the refused answer lacks; when given, the next ask says it, because the
            bridge is seeded and the same prompt gives the same refused answer. None asks the same question again.

    Outputs:
        answer (dict | None): the accepted answer, or None when every attempt was invalid.

    Raises:
        NotRun: a kind that is not retryable propagates.
    --------------------------------------------------------------------------
    """
    note = ""
    for _ in range(retries + 1):
        try:
            answer = call(prompt + note, schema, images)
        except NotRun as exc:
            if exc.kind in RETRYABLE_KINDS:
                _LOG.warning("[FIGURE] answer refused by the bridge: %s, %s", exc.kind, exc.reason)  # schema paths and types only
                if fault is not None:  # the reason holds schema paths and types only, never reply text
                    note = f"\n\nYour previous answer was refused: {exc.reason}; {fault(None)}. Answer again."
                continue
            raise
        if accepts(answer):
            return answer
        if fault is not None:
            _LOG.warning("[FIGURE] answer refused: %s", fault(answer))  # criterion ids only
            note = f"\n\nYour previous answer was refused: {fault(answer)}. Answer again."
    return None


def _judge_figure(record: Dict[str, Any], fig: Dict[str, Any], criteria: List[Dict[str, Any]], pages: List[str],
                  report_dir: Path, call: Callable, ctx: StepContext, language: str, settings: Dict[str, int],
                  printed: Optional[str]) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Fit the image, ask the model once about the figure and write the verdicts, the kind and the title keys into the
        record.

    Details:
        The kind is the model's, except a script-flagged table_titled_figure, judged as "table" (review H). Title keys:
        a titled figure whose answer is a table gets title_kind_candidate "table_titled_figure" and no flag (review B);
        a table_image whose answer is not table or other, with no grid reading (title_grid not True), gets
        title_kind_mismatch "figure_titled_table" with title_kind_source "vision" (review C). A script verdict is
        never overwritten. The citing paragraph is searched with the printed number only; without one it is empty.

    Inputs:
        record (dict): the figure record, changed in place (kind, criteria, model_image, title keys)
        fig (dict): the checked figure, with its file and its script criteria
        criteria (list[dict]): the criteria to send; empty for a table_image (kind only)
        pages (list[str]): the page texts of the report, for the citing paragraph
        report_dir (Path): the report folder (figures and model_images)
        call (Callable): the model call of the figure role
        ctx (StepContext): the prompts, schemas and retry counts
        language (str): the report language, for the criteria comments
        settings (dict): the extraction settings (max_long_edge and the JPEG settings)
        printed (str | None): the printed number of the element, None when untitled

    Outputs:
        None. The record is changed in place.

    Raises:
        NotRun: a model call that is not retryable propagates.
    --------------------------------------------------------------------------
    """
    figure_id = record["figure_id"]
    fitted = fit_for_model(report_dir / "figures" / fig["file"], report_dir / "model_images", settings["max_long_edge"],
                           settings["photo_colors"], settings["jpeg_quality"])
    record["model_image"] = fitted["file"]
    sent = []
    for crit in criteria:
        script_verdict = fig["criteria"].get(crit["id"], {}).get("verdict")
        if crit["level"] == "figure" and (crit["judged_by"] == "model" or
                                          (crit.get("model_when_script_not_run") and script_verdict == "not_run")):
            sent.append(crit)
    sent_ids = [c["id"] for c in sent]
    citing = citing_text(pages, printed) if printed else ""
    record["citing_source"] = "number" if citing else "none"
    if not citing and printed:
        # Owner, 2026-12-08: no paragraph names the figure, so the model reads the text near it, which may say "the
        # figure below". A model that finds nothing there is the only one that may say the text is absent.
        near_settings = ugs_config.load(ugs_config.default_path())
        citing = nearby_text(pages, record["page"], near_settings[NEARBY_CHARS_KEY])
        if citing:
            record["citing_source"] = "nearby"
            citing = near_settings[NEARBY_NOTE_KEY][language] + "\n\n" + citing
    prompt = fill(prompt_section(ctx.prompts["figure"], "single"), {
        "LANGUAGE_OF_REPORT": language,
        "CAPTION": record["caption"] or "",
        "CITING_TEXT": citing,
        "SCRIPT_VERDICTS": "\n".join(f"{cid}: {v['verdict']} ({v['reason']})" for cid, v in fig["criteria"].items()),
        "CRITERIA": "\n".join(f"{c['id']} | {c[f'label_{language}']} | applies to: {', '.join(c['applies_to'])}"
                              for c in sent),
    })
    answer = _ask(call, prompt, figure_item_schema(ctx.schemas["figure"], sent_ids),
                  [str(report_dir / "model_images" / fitted["file"])],
                  ctx.grade_retries, lambda a: _valid_figure_answer(a, sent_ids),
                  (lambda a: _figure_fault(a, sent_ids)) if _retry_with_fault() else None)
    if answer is None:
        for cid in sent_ids:
            record["criteria"][cid] = {"verdict": "not_run", "reason": "invalid_answer"}
        return
    record["kind"] = answer["kind"]
    if (record.get("title_kind_source") == "script" and record.get("title_kind_mismatch") == "table_titled_figure"
            and answer["kind"] in settings["vision_veto_kinds"]):
        # Plan 40 (owner, 2026-12-07): the grid rule read an architecture diagram, a console output or a chart in a scope
        # window as a table. A model that names a graphical kind clears the flag; table, gantt and other never do.
        record["title_kind_script_flag"] = record["title_kind_mismatch"]
        record["title_kind_mismatch"] = None
        record["title_kind_source"] = None
        record["title_kind_cleared_by"] = "vision"
    if record.get("title_kind_mismatch") == "table_titled_figure":  # H: a script-flagged table is judged as a table
        record["kind"] = "table"
    if record.get("title_kind_source") != "script":  # N7: a script verdict on the title is never overwritten
        mismatch = title_kind_from_answer(record.get("element_type") or "figure", answer["kind"])
        # Review 6 (F7 rule): the vision answer flags unless the region is clearly below the weak grid ("none"), and
        # an unreadable region ("None") or a weak one lets vision decide. A strong grid is a script flag already.
        reading = record.get("title_grid_reading")
        if record.get("element_type") == TABLE_IMAGE_TYPE:  # C: flagged by vision unless a grid or a veto says no
            if mismatch and record.get("titled") and record.get("title_grid") is not True and reading != "none":
                record["title_kind_mismatch"] = mismatch
                record["title_kind_source"] = "vision"
        elif mismatch and record.get("titled") and reading != "none":
            record["title_kind_mismatch"] = mismatch
            record["title_kind_source"] = "vision"
        elif mismatch and record.get("titled"):  # vetoed: the answer stays a candidate, unflagged
            record["title_kind_candidate"] = mismatch
    answered = {item["id"]: item for item in answer["criteria"]}
    for crit in sent:
        cid, item = crit["id"], answered.get(crit["id"])
        # Plan 31, Task 2: the applicability check precedes the no_answer check. A criterion that does not apply
        # to the kind the model named is not_applicable whatever the answer holds (the F5 case: chart-only criteria
        # sent for a table titled "Figure" are not_applicable, never no_answer); no_answer remains only for an
        # applicable criterion the answer omits.
        if "all" not in crit["applies_to"] and record["kind"] not in crit["applies_to"]:
            record["criteria"][cid] = {"verdict": "not_applicable", "reason": "not_applicable_to_kind"}
        elif item is None:
            # Defensive only: an accepted answer holds every sent id exactly once (_valid_figure_answer), so this
            # branch is not reachable from a model answer; it stays so a future relaxation fails visibly, not silently.
            record["criteria"][cid] = {"verdict": "not_run", "reason": "no_answer"}
        else:
            reason = item.get("reason", "")
            result = {"verdict": item["verdict"], "reason": reason}
            if item["verdict"] == "fail":
                result["comment"] = f"{failure_comment(cid, criteria, language)} {reason}"
            record["criteria"][cid] = result
    _apply_source_rule(record, answer, criteria, language)


def _apply_source_rule(record: Dict[str, Any], answer: Dict[str, Any], criteria: List[Dict[str, Any]],
                       language: str) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Fail source_cited for a figure the model reads as borrowed (borrowed true) whose title cites no source. A
        cited source passes whatever the model says, and an own figure stays not applicable (plan 21, R01 case 2).

    Inputs:
        record (dict): the figure record, changed in place (criteria).
        answer (dict): the accepted model answer for this figure; its borrowed key may be absent (unknown).
        criteria (list[dict]): the criteria of the run; the rule does nothing when source_cited is not among them.
        language (str): the report language, for the failure comment.

    Outputs:
        None. The record is changed in place when the figure is borrowed without a source.

    Raises:
        ValueError: when the source_cited criterion has no reason_fr in the criteria file (R3).
    --------------------------------------------------------------------------
    """
    crit = next((c for c in criteria if c["id"] == "source_cited"), None)
    if crit is None or answer.get("borrowed") is not True:
        return
    if record["criteria"].get("source_cited", {}).get("verdict") == "pass":
        return
    if "reason_fr" not in crit:
        raise ValueError("criterion 'source_cited' has no reason_fr in the criteria file")
    reason = crit["reason_fr"]
    record["criteria"]["source_cited"] = {"verdict": "fail", "reason": reason,
                                          "comment": f"{failure_comment('source_cited', criteria, language)} {reason}"}


def _judge_style(figures: List[Dict[str, Any]], criteria: List[Dict[str, Any]], report_dir: Path, call: Callable,
                 ctx: StepContext, language: str, max_long_edge: int) -> Dict[str, Any]:
    """One call on a contact sheet of every fitted figure; returns the `report_criteria` mapping."""
    crit = next((c for c in criteria if c["id"] == SET_CRITERION_ID), None)
    files = [report_dir / "model_images" / f["model_image"] for f in figures if f.get("model_image")]
    if crit is None or len(files) < 2:
        return {}
    sheet = contact_sheet(files, report_dir / "model_images" / "sheet.png", max_long_edge)
    prompt = fill(prompt_section(ctx.prompts["figure"], "set"),
                  {"FIGURE_COUNT": str(len(files)), "CRITERION": crit[f"label_{language}"],
                   "LANGUAGE_OF_REPORT": language})
    answer = _ask(call, prompt, ctx.schemas["figure_set"], [str(report_dir / "model_images" / sheet["file"])],
                  ctx.grade_retries,
                  lambda a: isinstance(a, dict) and a.get("verdict") in VERDICTS)
    if answer is None:
        return {SET_CRITERION_ID: {"verdict": "not_run", "reason": "invalid_answer"}}
    return {SET_CRITERION_ID: {"verdict": answer["verdict"], "reason": answer.get("reason", ""),
                               "figures_involved": answer.get("figures_involved", [])}}


def figures_report(
    pdf: Path,
    report_dir: Path,
    report_id: str,
    pages: List[str],
    call: Callable,
    ctx: StepContext,
    criteria_doc: Dict[str, Any],
    language: str,
    vision_ok: bool,
    existing: Optional[Dict[str, Any]] = None,
    on_figure: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    elements: Optional[List[Dict[str, Any]]] = None,
    body_start: int = 1
) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Extract and judge the figures of one report.

    Details:
        Script criteria are always recorded. With a validated vision model each figure not already in
        `existing` gets one call, and two or more figures get one more call on a contact sheet for the
        style across figures, written to `report_criteria` and never to a figure. Without it the model
        criteria are `not_run` with reason `vision_not_validated` and no call is made. A criterion that
        does not apply to the kind the model named becomes `not_applicable` whatever it said, one it did
        not answer is `not_run` with reason `no_answer`, and a failed one carries the ready comment and the
        reason. Only criteria of the undergraduate scope are applied.
        The citing paragraph is searched with the number printed in the figure title, never the element
        counter; a figure with no printed number has `cited_in_text` "not_applicable" and no search.
        `body_start` is the first body page: the pages before it are never searched for a citing text.
        When `elements` is given (the records of elements.json), those figure records are the raw list and
        the PDF is not extracted again: the figure files must already be in `report_dir / "figures"`.

    Inputs:
        pdf (Path): the report PDF
        report_dir (Path): the report folder, where `figures` and `model_images` are written
        report_id (str): the report id
        pages (list[str]): the page texts
        call (Callable): the model call, injected
        ctx (StepContext): prompts (`figure`), schemas (`figure`, `figure_set`) and `grade_retries`
        criteria_doc (dict): the figure criteria file
        language (str): `fr` or `en`
        vision_ok (bool): whether the vision model was validated
        existing (dict | None): records already judged, by figure id, not judged again
        on_figure (Callable | None): called with the id and the record after each figure
        elements (list[dict] | None): the element records of the report; when given, only their figure
            records are judged and no extraction runs (None keeps the extraction)

    Outputs:
        report (dict): `report_id`, `figures` (a record per figure and per table image, with element_type, title_grid,
            titled, title_kind_mismatch, title_kind_source and title_kind_candidate), `report_criteria` and
            `vision_validated` (whether the vision role was validated for this run).

    Raises:
        NotRun: a model kind that is not retryable.
        KeyError: an `extraction` key is missing from the criteria file.
        TablesError: an element record of a figure has no id, page or rect.
    --------------------------------------------------------------------------
    """
    existing = existing or {}
    settings = {key: _setting(criteria_doc, key) for key in EXTRACTION_KEYS}
    criteria = criteria_for_scope(criteria_doc, SCOPE)
    figures_dir = report_dir / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    if elements is None:
        raw = extract(pdf, figures_dir, settings["min_area_pt2"], settings["background_threshold"])
    else:
        raw = figure_records(elements)
    checked = check(raw, pages, body_font_size(pdf), criteria_doc)
    max_number = load_settings()[MAX_NUMBER_SETTING_KEY]
    # The pages before the body (contents, lists of figures and tables) are never a citation or a nearby text.
    body_start = max(body_start, 1)
    pages = ["" if index + 1 < body_start else text for index, text in enumerate(pages)]
    elements_by_id = {element["figure_id"]: element for element in raw}

    figures = []
    for fig in checked:
        figure_id = fig["figure_id"]
        if figure_id in existing:
            figures.append(existing[figure_id])
            if on_figure:
                on_figure(figure_id, existing[figure_id])
            continue
        printed = printed_number(elements_by_id[figure_id], max_number)
        record = {
            "figure_id": figure_id, "page": fig["page"], "rect": fig["rect"], "file": fig["file"],
            "kind": DEFAULT_KIND, "drawing_area_ratio": fig.get("drawing_area_ratio"),
            "effective_dpi": _effective_dpi(fig), "caption": fig.get("caption"),
            "printed_number": printed,
            "cited_in_text": bool(citing_text(pages, printed, body_start)) if printed else NOT_APPLICABLE,
            "citing_source": None,
            "criteria": dict(fig["criteria"]), "model_image": None,
            "element_type": elements_by_id.get(figure_id, {}).get("element_type"),
            "title_kind_mismatch": elements_by_id.get(figure_id, {}).get("title_kind_mismatch"),
            "title_kind_source": elements_by_id.get(figure_id, {}).get("title_kind_source"),
            "title_grid": elements_by_id.get(figure_id, {}).get("title_grid"),
            "title_grid_reading": elements_by_id.get(figure_id, {}).get("title_grid_reading"),
            "titled": elements_by_id.get(figure_id, {}).get("title") is not None,
            "title_kind_candidate": None,
        }
        if vision_ok:
            _judge_figure(record, fig, criteria, pages, report_dir, call, ctx, language, settings, printed)
        else:
            for crit in criteria:
                if crit["level"] == "figure" and crit["judged_by"] == "model":
                    record["criteria"][crit["id"]] = {"verdict": "not_run", "reason": "vision_not_validated"}
        for criterion_id, result in record["criteria"].items():
            if result.get("verdict") == "not_run":  # its reason is a fixed text of the toolkit, never of the model or the report
                _LOG.warning("[FIGURE] %s not judged on %s: %s", figure_id, criterion_id, result.get("reason"))
        figures.append(record)
        if on_figure:
            on_figure(figure_id, record)

    # C (review): a table drawn as an image goes to the vision role for its kind only; it has no criteria to judge.
    for element in elements or []:
        if element.get("element_type") != TABLE_IMAGE_TYPE:
            continue
        element_id = element["element_id"]
        if element_id in existing:
            figures.append(existing[element_id])
            if on_figure:
                on_figure(element_id, existing[element_id])
            continue
        record = {
            "figure_id": element_id, "page": element["page"], "rect": element["rect"], "file": element["file"],
            "element_type": TABLE_IMAGE_TYPE, "kind": DEFAULT_KIND, "drawing_area_ratio": None,
            "effective_dpi": None, "caption": (element.get("title") or {}).get("text"), "printed_number": None,
            "cited_in_text": NOT_APPLICABLE, "criteria": {}, "model_image": None,
            "title_kind_mismatch": None, "title_kind_source": None, "title_kind_candidate": None,
            "title_grid": element.get("title_grid"), "titled": element.get("title") is not None,
            "title_grid_reading": element.get("title_grid_reading"),
        }
        if vision_ok:
            _judge_figure(record, {"file": element["file"], "criteria": {}}, [], pages, report_dir, call, ctx,
                          language, settings, None)
        figures.append(record)
        if on_figure:
            on_figure(element_id, record)

    report_criteria = {}
    if vision_ok:
        figure_only = [f for f in figures if f.get("element_type") != TABLE_IMAGE_TYPE]
        report_criteria = _judge_style(figure_only, criteria, report_dir, call, ctx, language, settings["max_long_edge"])
    return {"report_id": report_id, "figures": figures, "report_criteria": report_criteria,
            "vision_validated": vision_ok}
