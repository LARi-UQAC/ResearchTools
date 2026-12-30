# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
ugs_review - the technical review of each item: evident errors found, confirmed and charged, and a general text (Issue #126,
plan 44, owner 2026-12-07).

The grader role reviews the pages of each item (a section cut into chunks when it is too large) with only the checks that
apply, and the vision role reviews each figure, equation and table with every passage of the report that cites it. Every
finding names one element of the item it is charged to, a verdict (sound, doubtful, wrong, unclear), a place and a note.
Only a `wrong` finding with a place found on the pages can cost points, and only after the auditor role agrees (confirm).
The general text of 200 to 250 words is written from the stored reviews, never from the report, audited and reworked.
Nothing here names a model tag (R2); a refusal is retried a bounded number of times and then named (R8, R10).
Stage: review, between audit and assemble.
"""

import json
import logging
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import figure_context
import quote_match
import review_checks
import ugs_ask
import ugs_config
from rubric_split import item_prompt_text
from ugs_bridge import NotRun
from ugs_text import StepContext, fill, page_blocks

_LOG = logging.getLogger(__name__)

CONFIG_KEYS = {"summary_min_words": "review.summary_min_words", "summary_max_words": "review.summary_max_words",
               "max_rewrites": "review.max_rewrites",
               "count_by_spaces": "review.count_by_spaces", "words_per_sentence": "review.words_per_sentence",
               "sentence_list": "review.sentence_list", "edit_to_length": "review.edit_to_length", "leave_out_sentence": "review.leave_out_sentence",
               "confirm_batch": "review.confirm_batch", "penalty_share": "review.penalty_share_per_problem",
               "apply_deductions": "review.apply_deductions", "citation_min_words": "review.citation_min_words"}
VERDICTS = ("sound", "doubtful", "wrong", "unclear")
WRONG, AGREE, DISAGREE = "wrong", "agree", "disagree"
STATUS_DONE, STATUS_NOT_RUN = "done", "not_run"
CODE_INVALID, CODE_OUT_OF_RANGE = "invalid_answer", "summary_out_of_range"
NO_ELEMENT = "none"
FAULTS = ("none", "variable", "unit", "notation", "sign", "term", "definition", "transcription", "other")  # what is wrong, owner 2026-12-12
KIND_FIGURE, KIND_TABLE, KIND_EQUATION = "figure", "table", "equation"
ELEMENT_PROMPTS = {KIND_FIGURE: "review_figure", KIND_TABLE: "review_table", KIND_EQUATION: "review_equation"}


EQUATION_ORIGIN_RE = re.compile(r"^Equation p(\d+) #(\d+)$")  # the key of an equation unit of the review state
UNIT_REFUSALS = ("invalid", "unparsable")  # the bridge's refusals that cost one unit, not the run (measured on R01, 2026-12-12)


def _ask_unit(call: Callable, prompt: str, schema: dict, images: Optional[List[str]], ctx: StepContext,
              validate: Callable) -> Tuple[Optional[Any], Optional[str], str]:
    """
    Purpose: Ask one question of the review. A model that never gives an answer the bridge accepts, or whose answer is invalid
        after the attempts, costs this unit only: the caller records it `not_run` with the code and the reason.
    Inputs:
        call, prompt, schema, images, ctx, validate: as ugs_ask.ask.
    Outputs:
        tuple: (the validated answer or None, the code `invalid_answer`, `invalid` or `unparsable` when there is none, the
        reason of the bridge: schema paths only, never reply text).
    Raises:
        NotRun: an unretryable refusal (the model is unreachable): the run stops and a resume goes on.
    """
    try:
        answer = ugs_ask.ask(call, prompt, schema, images, ctx, validate)
    except NotRun as error:
        if error.kind not in UNIT_REFUSALS:
            raise
        return None, error.kind, error.reason
    return answer, (None if answer is not None else CODE_INVALID), ""


class ReviewError(ValueError):
    """Raised when a setting of the review is missing or malformed (named, R3), or the summary stays out of range."""

    def __init__(self, message: str, code: Optional[str] = None):
        """Purpose: Carry a message and, for a blocked step, a short code. Inputs: message (str), code (str | None)."""
        super().__init__(message)
        self.code = code


def load_settings(path: Optional[Path] = None) -> Dict[str, Any]:
    """
    Purpose: Read the settings of the review (data, R0 and R6) from the configuration file.
    Inputs:
        path (Path | None): the configuration; None reads assets/ugs_config.json.
    Outputs:
        Dict[str, Any]: summary_min_words, summary_max_words, max_rewrites, count_by_spaces, words_per_sentence,
        sentence_list, edit_to_length, leave_out_sentence, penalty_share, apply_deductions and citation_min_words.
    Raises:
        ReviewError: a key is missing, or a count is not a positive whole number (the key is named).
    """
    config = Path(path) if path is not None else ugs_config.default_path()
    try:
        raw = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReviewError(f"cannot read {config.name}: {exc}") from exc
    settings: Dict[str, Any] = {}
    for name, key in CONFIG_KEYS.items():
        entry = raw.get(key)
        if not isinstance(entry, dict) or "value" not in entry:
            raise ReviewError(f"missing key '{key}' in {config.name}")
        settings[name] = entry["value"]
    for name in ("summary_min_words", "summary_max_words", "max_rewrites", "words_per_sentence", "citation_min_words", "confirm_batch"):
        if isinstance(settings[name], bool) or not isinstance(settings[name], int) or settings[name] < (1 if name == "confirm_batch" else 0):
            raise ReviewError(f"'{CONFIG_KEYS[name]}' must be a whole number of 0 or more in {config.name}")
    if settings["summary_min_words"] > settings["summary_max_words"] or not all(isinstance(settings[name], bool) for name in ("apply_deductions", "count_by_spaces", "sentence_list", "edit_to_length", "leave_out_sentence")):
        raise ReviewError(f"the summary words, review.apply_deductions, review.count_by_spaces, review.sentence_list, review.edit_to_length or review.leave_out_sentence are malformed in {config.name}")
    return settings


def item_elements(item: dict, record: dict, partial_weight: Any) -> List[Dict[str, Any]]:
    """
    Purpose: List the elements of an item as the review charges to them: the id, the text and the credit the element holds
        (1 present, the partial weight partial, 0 absent), from the grade record.
    Inputs:
        item (dict): the rubric item, whose `elements` carry the text when the record has none.
        record (dict): the grade record of the item, with `elements` (id, element, effective or verdict).
        partial_weight (Any): the credit of a partial element (grade levels file).
    Outputs:
        List[Dict[str, Any]]: id, text and credit for each element, in the order of the record; [] for an item with none.
    """
    texts = {e.get("id"): e.get("text", "") for e in (item.get("elements") or [])}
    found = []
    for element in record.get("elements") or []:
        verdict = element.get("effective", element.get("verdict"))
        credit = 1 if verdict == "present" else (partial_weight if verdict == "partial" else 0)
        found.append({"id": element.get("id"), "text": element.get("element") or texts.get(element.get("id"), ""), "credit": credit})
    return found


def elements_block(elements: List[Dict[str, Any]]) -> str:
    """The elements of an item as the model reads them: `id: text` per line, or a note when the item has none."""
    return "\n".join(f"{e['id']}: {e['text']}" for e in elements) or f"({NO_ELEMENT}: the item names no element, answer {NO_ELEMENT})"


def finding_schema(schema: dict, element_ids: List[str], check_ids: List[str]) -> dict:
    """
    Purpose: Fix the element and the check of a review answer to the ones of this item and these pages, so a constrained
        decoder cannot name an element the item lacks or a check that does not apply.
    Inputs:
        schema (dict): review_chunk or review_element; never changed.
        element_ids (List[str]): the ids of the elements of the item, [] for an item with none.
        check_ids (List[str]): the ids of the checks that apply.
    Outputs:
        dict: a copy with the two enums fixed on the findings.
    """
    fixed = json.loads(json.dumps(schema))
    properties = fixed["properties"]["findings"]["items"]["properties"]
    # A finding on no element in particular says "none" or gives null (R01 2026-12-12: null was refused, 7 units); _validate reads
    # null as "none". A finding on "none" is shown but charges no element.
    properties["element"] = {"type": ["string", "null"], "enum": list(element_ids) + [NO_ELEMENT, None]}
    properties["check"]["enum"] = list(check_ids)
    return fixed


def _validate(answer: Any, element_ids: List[str], check_ids: List[str], keys: Sequence[str],
              need_fault: bool = False) -> Tuple[Optional[dict], Optional[str]]:
    """
    Purpose: Check a review answer against its schema in code: the keys, the verdicts, the elements and the checks.
    Inputs:
        answer (Any): the model answer.
        element_ids (List[str]): the ids the element may take.
        check_ids (List[str]): the ids the check may take.
        keys (Sequence[str]): the keys the answer must hold besides findings.
        need_fault (bool): True for an element review: each finding names its `fault` in FAULTS, and a `wrong` one names a real
            one (variable, unit, notation, sign, term, definition, transcription or other), never `none`.
    Outputs:
        tuple: (the answer, None) when valid, (None, a fault sentence) when not.
    """
    if not isinstance(answer, dict) or not isinstance(answer.get("findings"), list) or any(k not in answer for k in keys):
        return None, "the answer must be an object with a findings list and " + ", ".join(keys)
    allowed_elements = set(element_ids) | {NO_ELEMENT}
    for finding in answer["findings"]:
        if not isinstance(finding, dict) or finding.get("verdict") not in VERDICTS:
            return None, "each finding needs a verdict among " + ", ".join(VERDICTS)
        if finding.get("element") is None:
            finding["element"] = NO_ELEMENT
        if finding.get("element") not in allowed_elements:
            return None, f"element must be one of {sorted(allowed_elements)}"
        if finding.get("check") not in check_ids:
            return None, f"check must be one of {sorted(check_ids)}"
        if not isinstance(finding.get("page"), int) or not isinstance(finding.get("place"), str) or not isinstance(finding.get("note"), str):
            return None, "each finding needs an integer page, a place and a note as text"
        if need_fault:
            if finding.get("fault") not in FAULTS:
                return None, "fault must be one of " + ", ".join(FAULTS)
            if finding.get("verdict") == WRONG and finding["fault"] == "none":
                return None, "a wrong finding says what is wrong: fault must be variable, unit, notation, sign, term, definition, transcription or other"
    return answer, None


def verify_findings(findings: List[dict], pages: List[str], quote_settings: Dict[str, Any],
                    labels: Sequence[str] = ()) -> Tuple[List[dict], int]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Keep the findings that can stand: a `wrong` finding needs a place found on the pages (the same check as the evidence
        of a grade) or, for an element, its label; a finding that is only a note (sound, doubtful, unclear) is kept as it is.

    Inputs:
        findings (List[dict]): the findings of an answer.
        pages (List[str]): the page texts of the report; the quote is searched on the page the finding names.
        quote_settings (Dict[str, Any]): quote_match.read_quote_settings.
        labels (Sequence[str]): the labels an element finding may name in its place, for example "figure 3".

    Outputs:
        tuple: the kept findings, each with `placed` (True when the place was found) and `page` corrected to the page the
        quote was found on, and the number of `wrong` findings dropped for want of a found place.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    kept: List[dict] = []
    dropped = 0
    named = [label.lower() for label in labels]
    for finding in findings:
        record = dict(finding, placed=False)
        found = quote_match.verify_element(finding.get("place"), finding.get("page"), pages, quote_settings)
        if found["verified"]:
            record.update(placed=True, page=found["page"])
        elif finding.get("verdict") == WRONG and any(label and label in str(finding.get("place", "")).lower() for label in named):
            record["placed"] = True
        if finding.get("verdict") == WRONG and not record["placed"]:
            dropped += 1
            continue
        kept.append(record)
    return kept, dropped


def review_chunk(item: dict, record: dict, chunk_pages: List[int], pages: List[str], call: Callable, ctx: StepContext,
                 language: str, quote_settings: Dict[str, Any], checks: List[Dict[str, Any]], element_kinds: Sequence[str],
                 partial_weight: Any) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Review the technical content of one chunk of the pages of an item: one grader call with the pages, the elements of
        the item and only the instructions of the checks that apply, then the verification of every place.

    Inputs:
        item (dict): the rubric item.
        record (dict): the grade record of the item (its elements are what a finding is charged to).
        chunk_pages (List[int]): the 1-based pages of this chunk.
        pages (List[str]): the page texts of the report.
        call (Callable): the grader call, call(prompt, schema) -> dict.
        ctx (StepContext): prompts and schemas `review_chunk`, grade_retries.
        language (str): the report language.
        quote_settings (Dict[str, Any]): quote_match.read_quote_settings.
        checks (List[dict]): review_checks.load_checks.
        element_kinds (Sequence[str]): the kinds of the elements on the chunk pages (elements.json).
        partial_weight (Any): the credit of a partial element.

    Outputs:
        dict: `status` (done or not_run with a `code`), `pages`, `findings` (kept, each with `placed`), `dropped`, `cohesion`,
        `project_management` (positive, improve) and `checks` (the ids that applied).

    Raises:
        NotRun: a refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    text = page_blocks(pages, chunk_pages)
    chosen = review_checks.applicable_checks(text, element_kinds, checks, review_checks.SCOPE_CHUNK)
    elements = item_elements(item, record, partial_weight)
    element_ids = [e["id"] for e in elements]
    check_ids = [c["id"] for c in chosen]
    prompt = fill(ctx.prompts["review_chunk"], {
        "LANGUAGE_OF_REPORT": language, "ITEM": item_prompt_text(item), "ELEMENTS": elements_block(elements),
        "INSTRUCTIONS": review_checks.instructions_text(chosen, language), "PAGES": text})
    schema = finding_schema(ctx.schemas["review_chunk"], element_ids, check_ids)
    answer, code, reason = _ask_unit(call, prompt, schema, None, ctx, lambda a: _validate(a, element_ids, check_ids, ("cohesion", "project_management")))
    if answer is None:
        return {"status": STATUS_NOT_RUN, "code": code, "reason": reason, "pages": list(chunk_pages), "findings": [], "dropped": 0,
                "cohesion": "", "project_management": {"positive": [], "improve": []}, "checks": check_ids}
    kept, dropped = verify_findings(answer["findings"], pages, quote_settings)
    management = answer.get("project_management") or {}
    return {"status": STATUS_DONE, "pages": list(chunk_pages), "findings": kept, "dropped": dropped,
            "cohesion": str(answer.get("cohesion", "")), "checks": check_ids,
            "project_management": {"positive": list(management.get("positive", [])), "improve": list(management.get("improve", []))}}


def merge_chunks(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Purpose: Merge the chunk reviews of one item into the item's `content_review`: the findings in page order, the pages
        reviewed, the counts and the cohesion notes; one chunk that did not run makes the item not run.
    Inputs:
        results (List[dict]): the chunk results of review_chunk, in page order.
    Outputs:
        dict: status, pages, findings, dropped, cohesion (a list of notes), project_management and the `not_run` codes.
    """
    merged: Dict[str, Any] = {"status": STATUS_DONE, "pages": [], "findings": [], "dropped": 0, "cohesion": [],
                              "project_management": {"positive": [], "improve": []}, "not_run": [], "reasons": []}
    for result in results:
        merged["pages"].extend(result["pages"])
        merged["findings"].extend(result["findings"])
        merged["dropped"] += result["dropped"]
        if result.get("cohesion"):
            merged["cohesion"].append(result["cohesion"])
        for key in ("positive", "improve"):
            merged["project_management"][key].extend(result["project_management"][key])
        if result["status"] != STATUS_DONE:
            merged["status"] = STATUS_NOT_RUN
            merged["not_run"].append(result.get("code", CODE_INVALID))
            if result.get("reason"):
                merged["reasons"].append(result["reason"])  # the bridge's schema paths, never reply text
    merged["findings"].sort(key=lambda f: (f.get("page", 0), f.get("check", "")))
    return merged


def passages_block(passages: List[Dict[str, Any]]) -> str:
    """The citing passages as the model reads them: `[p<N>] <lead-in> <paragraph>` each, in document order."""
    return "\n\n".join(f"[p{p['page']}] " + (f"{p['lead_in']}\n" if p.get("lead_in") else "") + p["text"] for p in passages)


def review_element(kind: str, element: Dict[str, Any], passages: List[Dict[str, Any]], elements: List[Dict[str, Any]],
                   image: Optional[str], call: Callable, ctx: StepContext, language: str, quote_settings: Dict[str, Any],
                   pages: List[str], checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Review one figure, equation or table with every passage of the report that cites it (plan 44 Tasks 2b to 2d): the
        vision role sees the image when there is one, and the text decides whether what is shown is what the report says.

    Details:
        A element cited nowhere is reviewed on its own content and the prompt says so. The finding schema is the one of a
        chunk, so these findings join the deductions and the auditor's confirmation by the same path. `coherence` is the
        verdict on the whole (sound, doubtful, unclear, wrong), read by the annex tables of the citations and the equations.

    Inputs:
        kind (str): `figure`, `table` or `equation`.
        element (dict): label (`Figure 3`), number, page, title, kind of figure, content (table rows, or the LaTeX of an
            equation), status of an equation, and the lines the prompt names.
        passages (List[dict]): figure_context.citing_passages (and the neighbours of an equation), in document order.
        elements (List[dict]): the elements of the item that holds the page of the element (id, text, credit).
        image (str | None): the path of the image sent with the prompt.
        call (Callable): the vision call, call(prompt, schema, images=None) -> dict.
        ctx (StepContext): prompts `review_figure`, `review_table`, `review_equation`; schema `review_element`.
        language (str): the report language.
        quote_settings (Dict[str, Any]): quote_match.read_quote_settings.
        pages (List[str]): the page texts of the report.
        checks (List[dict]): review_checks.load_checks.

    Outputs:
        dict: `status`, `kind`, `label`, `page`, `findings`, `dropped`, `coherence`, `explained` (an equation), `cited`
        (the number of passages) and `code` when not run.

    Raises:
        NotRun: a refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    scope = review_checks.SCOPE_FIGURE if kind == KIND_FIGURE else review_checks.SCOPE_CHUNK
    chosen = review_checks.applicable_checks(passages_block(passages) + " " + str(element.get("content", "")),
                                             [kind], checks, scope) or [c for c in checks if c["id"] == kind]
    element_ids = [e["id"] for e in elements]
    check_ids = [c["id"] for c in chosen] or [kind]
    values = {"LANGUAGE_OF_REPORT": language, "NUMBER": str(element.get("number") or ""), "PAGE": str(element["page"]),
              "KIND": str(element.get("figure_kind", kind)), "TITLE": str(element.get("title", "")),
              "CONTENT": str(element.get("content", "")), "EQUATION": str(element.get("content", "")),
              "STATUS": str(element.get("status", "")),
              "STATUS_NOTE": "It was read from the text layer of the PDF only." if element.get("status") == "needs_review" else "",
              "CITED_NOTE": "" if passages else "No passage of the report cites it: say so in your answer.",
              "PASSAGES": passages_block(passages) or "(none)", "ELEMENTS": elements_block(elements),
              "INSTRUCTIONS": review_checks.instructions_text(chosen, language)}
    template = ctx.prompts[ELEMENT_PROMPTS[kind]]
    wanted = set(re.findall(r"\{\{([A-Z_]+)\}\}", template))  # each kind's prompt names only the slots it uses
    prompt = fill(template, {name: value for name, value in values.items() if name in wanted})
    schema = finding_schema(ctx.schemas["review_element"], element_ids, check_ids)
    answer, code, reason = _ask_unit(call, prompt, schema, [image] if image else None, ctx,
                                     lambda a: _validate(a, element_ids, check_ids, ("coherence",), need_fault=True))
    base = {"kind": kind, "label": element["label"], "number": str(element.get("number") or ""), "page": element["page"],
            "cited": len(passages), "rect": element.get("rect")}
    if answer is None or answer.get("coherence") not in VERDICTS:
        return dict(base, status=STATUS_NOT_RUN, code=code or CODE_INVALID, reason=reason, findings=[], dropped=0, coherence=None,
                    explained=None)
    kept, dropped = verify_findings(answer["findings"], pages, quote_settings, [element["label"]])
    return dict(base, status=STATUS_DONE, findings=kept, dropped=dropped, coherence=answer["coherence"],
                explained=answer.get("explained"))


def wrong_findings(findings: List[dict]) -> List[dict]:
    """The findings that could cost points: a `wrong` verdict with a place found (the others are notes)."""
    return [f for f in findings if f.get("verdict") == WRONG and f.get("placed")]


def passage_of(finding: dict, pages: List[str]) -> str:
    """
    Purpose: Give the paragraph of the report that holds the place of a finding, for the auditor to read; the place itself
        when no paragraph holds it.
    Inputs:
        finding (dict): a finding with `page` and `place`.
        pages (List[str]): the page texts.
    Outputs:
        str: the paragraph, or the place.
    """
    page = finding.get("page")
    match = EQUATION_ORIGIN_RE.match(str(finding.get("origin", "")))
    if match and 1 <= int(match.group(1)) <= len(pages):  # an equation: the paragraphs around its line, where its symbols are defined
        near = figure_context.equation_neighbours(pages, int(match.group(1)), int(match.group(2)))
        if near["line"]:
            return "\n\n".join(part for part in (near["before"], near["line"], near["after"]) if part)
    if isinstance(page, int) and 1 <= page <= len(pages):
        for paragraph in pages[page - 1].split("\n\n"):
            if quote_match.word_count(finding.get("place")) and " ".join(str(finding["place"]).split()).lower() in " ".join(paragraph.split()).lower():
                return paragraph.strip()
    return str(finding.get("place", ""))


def confirm_findings(findings: List[dict], pages: List[str], call: Callable, ctx: StepContext,
                     language: str, batch_size: Optional[int] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Have the auditor role confirm each `wrong` finding before it costs a point (plan 44 Task 4): one call with the passage
        and the finding of each, one verdict per finding.

    Details:
        Only `agree` makes a confirmed problem. A `disagree` keeps the finding as a note, takes no point and flags the item.
        The schema fixes the number of verdicts, so a wrong number is asked again. A refusal retried a bounded number of
        times and then named leaves the findings unconfirmed and the item not run, with no deduction.

    Inputs:
        findings (List[dict]): the findings to confirm, from wrong_findings.
        pages (List[str]): the page texts, for the passage of each.
        call (Callable): the auditor call, call(prompt, schema) -> dict.
        ctx (StepContext): prompt `review_confirm`, schema `review_confirm`, grade_retries.
        language (str): the report language.

    Outputs:
        dict: `status` (done or not_run), `confirmed` (findings with the reason), `notes` (the disagreed findings with the
        reason), `flag` (True when one is disagreed) and `code` when not run.

    Raises:
        NotRun: a refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    if not findings:
        return {"status": STATUS_DONE, "confirmed": [], "notes": [], "flag": False}
    size = batch_size or len(findings)  # a long list in one answer was cut and unparsable (R01, 65 findings)
    confirmed, notes = [], []
    for start in range(0, len(findings), size):
        batch = findings[start:start + size]
        lines = [f"{number} | {f.get('check')} | {passage_of(f, pages)} | {f.get('note')}" for number, f in enumerate(batch, start=1)]
        prompt = fill(ctx.prompts["review_confirm"], {"LANGUAGE_OF_REPORT": language, "FINDINGS": "\n".join(lines)})
        schema = json.loads(json.dumps(ctx.schemas["review_confirm"]))
        schema["properties"]["verdicts"]["minItems"] = schema["properties"]["verdicts"]["maxItems"] = len(batch)

        def validate(answer: Any, expected: int = len(batch)) -> Tuple[Optional[dict], Optional[str]]:
            verdicts = answer.get("verdicts") if isinstance(answer, dict) else None
            if not isinstance(verdicts, list) or len(verdicts) != expected:
                return None, f"give exactly {expected} verdicts, one per finding, in order"
            if any(not isinstance(v, dict) or v.get("verdict") not in (AGREE, DISAGREE) for v in verdicts):
                return None, "each verdict must be agree or disagree"
            return answer, None

        answer, code, reason = _ask_unit(call, prompt, schema, None, ctx, validate)
        if answer is None:  # one batch lost leaves the whole confirmation to do again, never a half answer
            return {"status": STATUS_NOT_RUN, "code": code, "reason": reason, "confirmed": [], "notes": [], "flag": False}
        for finding, verdict in zip(batch, answer["verdicts"]):
            entry = dict(finding, auditor=verdict["verdict"], auditor_reason=str(verdict.get("reason", "")))
            (confirmed if verdict["verdict"] == AGREE else notes).append(entry)
    return {"status": STATUS_DONE, "confirmed": confirmed, "notes": notes, "flag": bool(notes)}


def reviews_block(reviews: List[Dict[str, Any]]) -> str:
    """
    Purpose: Write the stored reviews as the summary prompts read them: one block per item, with the cohesion notes, the
        findings by verdict and the project management points. No page of the report is in it.
    Inputs:
        reviews (List[dict]): {"item_id", "cohesion" (list), "findings", "project_management"} per item.
    Outputs:
        str: the blocks joined by a blank line.
    """
    blocks = []
    for review in reviews:
        lines = [f"Item {review['item_id']}:"]
        lines += [f"- cohesion: {note}" for note in review.get("cohesion", [])]
        lines += [f"- {f['verdict']} ({f['check']}, p{f.get('page', '?')}): {f['note']}" for f in review.get("findings", [])]
        management = review.get("project_management") or {}
        lines += [f"- project management, positive: {p}" for p in management.get("positive", [])]
        lines += [f"- project management, to improve: {p}" for p in management.get("improve", [])]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


MIN_SENTENCES = 3  # below, it is no longer a text
SENTENCES_ASK = ("The answer has one key only, sentences, instead of text: a list of exactly {count} strings, one sentence of about {words} words "
                 "each, which read one after the other as one running text.")


def _sentences_schema(count: int) -> Dict[str, Any]:
    """Purpose: The schema of a text given as a list of sentences. Inputs: count (int). Outputs: dict, exactly `count` strings under `sentences`."""
    return {"type": "object", "required": ["sentences"],
            "properties": {"sentences": {"type": "array", "items": {"type": "string"}, "minItems": count, "maxItems": count}}}


EDIT_ASK = ("You have already written the text below, one sentence per line, each with its number of words and the number it must have. It has {count} words in all and must have between "
            "{low} and {high}. Do not write another text: give the same sentences again in the same order, with the same facts, and {what} about {gap} words "
            "in all, sentence by sentence as written at the start of each line. The answer has one key only, sentences: a list of exactly {n} strings.\n{lines}")


ONE_ASK = ("Rewrite the sentence below in its own language with about {wanted} words instead of {words}. Keep its facts and its meaning, add no fact, no comment and no advice. "
           "The answer has one key only, sentences: a list of exactly one string.\n{sentence}")


def _spaces_count(text: str) -> int:
    """Purpose: Count the words as a word processor does. Inputs: text (str). Outputs: int, the parts between spaces that hold a letter or a digit."""
    return sum(any(c.isalnum() for c in word) for word in text.split())


def _edit_request(sentences: List[str], low: int, high: int, count: int) -> str:
    """
    Purpose: Ask for the same text at the right length instead of a new one.
    Inputs:
        sentences (list[str]): the closest text so far.
        low, high (int): the accepted range of words.
        count (int): the words of this text.
    Outputs:
        str: the request, which names the words of each sentence, the words it must have, and how many to remove or add in all.
    """
    long, middle = count > high, (low + high) / 2
    return EDIT_ASK.format(count=count, low=low, high=high, what="remove" if long else "add", gap=abs(count - round(middle)),
                           n=len(sentences), lines="\n".join(f"({_spaces_count(s)} words, must have {max(1, round(_spaces_count(s) * middle / count))}) {s}" for s in sentences))


def _best_versions(before: List[str], after: List[str], middle: float) -> List[str]:
    """
    Purpose: Keep, for each sentence, the version that brings the whole text nearest to the length asked.
    Details: The model corrects some sentences and lengthens others, so the total hardly moves. Sentences are taken from
        the largest change to the smallest. The result is never farther from the target than `before`.
    Inputs:
        before (list[str]): the sentences of the closest text.
        after (list[str]): the same sentences corrected by the model, in the same order and number.
        middle (float): the number of words wanted for the whole text.
    Outputs:
        list[str]: the sentences kept, in the same order. Nothing is cut: each one is whole, as the model wrote it.
    """
    kept, total = list(before), sum(_spaces_count(s) for s in before)
    change = [_spaces_count(b) - _spaces_count(a) for a, b in zip(before, after)]
    for i in sorted(range(len(before)), key=lambda i: -abs(change[i])):
        if after[i] and abs(total + change[i] - middle) < abs(total - middle):
            kept[i], total = after[i], total + change[i]
    return kept


def _one_by_one(sentences: List[str], low: int, high: int, call: Callable, ctx: StepContext) -> List[str]:
    """
    Purpose: Bring a text into its range of words by asking for one sentence at a time, the longest first when the text is too long.
    Details: Added 2026-12-27. Asked to correct the whole text, the real model kept its length (326, 326 then 259, 259 words for a
        limit of 250), because it sees many sentences and one total. One sentence with one number is a request it can follow.
    Inputs:
        sentences (list[str]): the closest text.
        low, high (int): the accepted range of words.
        call (Callable): the model call.
        ctx (StepContext): the prompts and schemas.
    Outputs:
        list[str]: the sentences in the same order. A sentence changes only when the text comes nearer to its range. Nothing is cut.
    """
    kept, middle = list(sentences), (low + high) / 2
    total = sum(_spaces_count(s) for s in kept)
    for i in sorted(range(len(kept)), key=lambda i: -_spaces_count(kept[i]) if total > high else _spaces_count(kept[i])):
        if low <= total <= high:
            break
        words = _spaces_count(kept[i])
        # Never less than half of a sentence nor more than twice: beyond, facts are lost or invented.
        wanted = round(min(max(words + middle - total, words / 2), words * 2))
        answer = ugs_ask.ask(call, ONE_ASK.format(words=words, wanted=wanted, sentence=kept[i]), _sentences_schema(1), None, ctx,
                             lambda a: (a, None) if isinstance(a, dict) and isinstance(a.get("sentences"), list) and len(a["sentences"]) == 1 and isinstance(a["sentences"][0], str)
                             else (None, "the answer needs the key sentences, a list of one string"))
        new = answer["sentences"][0].strip() if answer else ""
        change = _spaces_count(new) - words
        if new and abs(total + change - middle) < abs(total - middle):
            kept[i], total = new, total + change
    return kept


LEAVE_OUT_ASK = ("The text below is a little too long, so one of its sentences must be left out. Its sentences are numbered. Choose, among the numbers {numbers} only, the "
                 "sentence the reader loses the least without, so that the others still read one after the other as one running text. Do not rewrite anything. "
                 "The answer has one key only, sentence: the number chosen.\n{lines}")


def _leave_out(sentences: List[str], low: int, high: int, call: Callable, ctx: StepContext) -> Optional[List[str]]:
    """
    Purpose: Bring a text that stayed too long into its range by leaving out whole sentences, each one chosen by the model.
    Details: A sentence is offered only when the text stays long enough without it. The range is wider than a sentence, so this ends
        in the range where rewriting may stop a few words above it (252 words for 250 at most, real report, 2026-12-28).
    Inputs:
        sentences (list[str]): the sentences of a text above `high` words.
        low, high (int): the accepted number of words.
        call (Callable): the model call.
        ctx (StepContext): the retries.
    Outputs:
        list[str] or None: the sentences kept, unchanged and in order; None when no sentence can be left out or the model names none.
    """
    kept = list(sentences)
    while sum(_spaces_count(s) for s in kept) > high:
        total = sum(_spaces_count(s) for s in kept)
        numbers = [i + 1 for i, s in enumerate(kept) if total - _spaces_count(s) >= low]
        if not numbers or len(kept) <= MIN_SENTENCES:
            return None
        schema = {"type": "object", "required": ["sentence"], "properties": {"sentence": {"type": "integer", "enum": numbers}}}
        prompt = LEAVE_OUT_ASK.format(numbers=", ".join(map(str, numbers)), lines="\n".join(f"{i + 1}. {s}" for i, s in enumerate(kept)))
        chosen = ugs_ask.ask(call, prompt, schema, None, ctx,
                             lambda a: (a["sentence"], None) if isinstance(a, dict) and type(a.get("sentence")) is int and a["sentence"] in numbers
                             else (None, "the answer needs the key sentence, one of the numbers offered"))
        if chosen is None:
            return None
        del kept[chosen - 1]
    return kept


def _write_text(prompt_name: str, values: Dict[str, str], call: Callable, ctx: StepContext, settings: Dict[str, Any],
                text_key: str = "text") -> Tuple[str, int, int]:
    """
    Purpose: Ask for a text until its word count is in range, naming the count in the next prompt (the count is by script).
    Inputs:
        prompt_name (str): `review_summary` or `review_rework`.
        values (dict): the slots of the prompt except COUNT_NOTE.
        call (Callable): the model call.
        ctx (StepContext): the prompts and schemas.
        settings (dict): load_settings.
        text_key (str): the key of the answer that holds the text.
    Outputs:
        tuple: the text, its word count and the number of asks again.
    Raises:
        ReviewError: the text is still out of range after `max_rewrites` asks again, and leaving out whole sentences chosen by the
            model (`leave_out_sentence`) did not help; code `summary_out_of_range`. The script itself never cuts a text.
    """
    low, high = settings["summary_min_words"], settings["summary_max_words"]
    note, text, count, scale = "", "", 0, 1.0
    middle, per_sentence, as_list = (low + high) / 2, settings["words_per_sentence"], settings["sentence_list"]
    if as_list and not per_sentence:
        raise ReviewError("review.sentence_list needs review.words_per_sentence above 0")
    sentences = max(MIN_SENTENCES, round(middle / per_sentence)) if as_list else 0
    closest: Optional[Tuple[int, List[str]]] = None  # the words and the sentences of the text nearest to the range
    above: Optional[Tuple[int, List[str]]] = None  # the shortest text above the range
    planned, stuck, tries = sentences, False, []  # sentences of the next new text; the last correction did not help; words of each try
    for attempt in range(settings["max_rewrites"] + 1):
        prompt = fill(ctx.prompts[prompt_name], dict(values, COUNT_NOTE=note, MIN_WORDS=str(round(low * scale)), MAX_WORDS=str(round(high * scale))))
        if as_list:
            # A model holds a number of sentences better than a number of words (measured 2026-12-27).
            # A new text at each try varies as much as the first one and may circle around the range (4 of 18 blocked, 2026-12-27):
            # from the second try on, the closest text is corrected. Correction alone blocked 3 reports of 3 for the third time
            # (real model, 2026-12-27): after one that does not help, a new text is asked, with a corrected number of sentences.
            editing = settings["edit_to_length"] and closest is not None and not stuck
            sentences = len(closest[1]) if editing else planned
            prompt += "\n" + (_edit_request(closest[1], low, high, closest[0]) if editing else SENTENCES_ASK.format(count=sentences, words=per_sentence))
            answer = ugs_ask.ask(call, prompt, _sentences_schema(sentences), None, ctx,
                                 lambda a: (a, None) if isinstance(a, dict) and isinstance(a.get("sentences"), list) and all(isinstance(s, str) for s in a["sentences"])
                                 else (None, "the answer needs the key sentences, a list of strings"))
            if answer and editing and len(answer["sentences"]) == len(closest[1]):
                answer = dict(answer, sentences=_one_by_one(_best_versions(closest[1], [s.strip() for s in answer["sentences"]], middle), low, high, call, ctx))
            text = " ".join(s.strip() for s in answer["sentences"]) if answer else ""
        else:
            answer = ugs_ask.ask(call, prompt, ctx.schemas["review_summary"], None, ctx,
                                 lambda a: (a, None) if isinstance(a, dict) and isinstance(a.get(text_key), str) else (None, "the answer needs a text"))
            text = answer[text_key].strip() if answer else ""
        # By spaces, as a word processor and the model count: the other count makes two words of "l'analyse", so a French
        # text of the right length was refused as too long.
        count = _spaces_count(text) if settings["count_by_spaces"] else quote_match.word_count(text)
        tries.append(count)
        if low <= count <= high:
            return text, count, attempt
        if as_list and settings["edit_to_length"]:
            better = bool(count) and (closest is None or abs(count - middle) < abs(closest[0] - middle))
            # A gain of a few words is not progress: at this pace, the tries left must reach the range, else a new text is asked
            # (2 reports of 9 blocked at 267 and 285 words after gains of 5, 1 and 4 words, 2026-12-28).
            gap, left = max(count - high, low - count), settings["max_rewrites"] - attempt
            stuck = editing and (not better or abs(closest[0] - count) * left < gap)
            if count and not editing:
                planned = max(MIN_SENTENCES, round(sentences * middle / count))
            if better:
                closest = (count, [s.strip() for s in answer["sentences"] if s.strip()])
            if count > high and (above is None or count < above[0]):
                above = (count, [s.strip() for s in answer["sentences"] if s.strip()])
        elif as_list and count:
            note = f"Your previous sentences had {count / sentences:.0f} words on average."
            planned = max(MIN_SENTENCES, round(sentences * middle / count))
        elif per_sentence and count:
            # A model misjudges a length by about the same factor each time: ask for less, or more, by that factor. The accepted range stays.
            scale *= middle / count
            note = f"Write exactly {max(1, int(middle * scale / per_sentence))} sentences."
        else:
            note = f"Your previous text had {count} words. It must have between {low} and {high} words."
    kept = _leave_out(above[1], low, high, call, ctx) if above is not None and settings["leave_out_sentence"] else None
    if kept:
        text = " ".join(kept)
        return text, _spaces_count(text), settings["max_rewrites"]
    _LOG.warning("[REVIEW] %s out of range, words at each try: %s", prompt_name, tries)  # numbers only, never the text
    raise ReviewError(f"the general text stays out of range ({count} words)", CODE_OUT_OF_RANGE)


def write_summary(reviews: List[Dict[str, Any]], grader_call: Callable, auditor_call: Callable, ctx: StepContext,
                  language: str, settings: Dict[str, Any]) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Write the general text of 200 to 250 words (plan 44 Task 6): the grader writes it from the stored reviews only, the
        auditor says what could be improved, the grader reworks it with those notes.

    Details:
        The word count is by script after each text and a text outside the range is asked again up to `review.max_rewrites`
        times, the count named in the prompt. A text still out of range blocks the step with the code
        `summary_out_of_range`; the model text is never cut by hand. No page of the report is in any of the three prompts.

    Inputs:
        reviews (List[dict]): the stored reviews, one per item (see reviews_block).
        grader_call, auditor_call (Callable): the model calls of the two roles, call(prompt, schema) -> dict.
        ctx (StepContext): prompts and schemas review_summary, review_audit, review_rework.
        language (str): the report language.
        settings (Dict[str, Any]): load_settings.

    Outputs:
        dict: `text` (the final text), `words`, `first_words`, `notes` (the auditor's), `rewrites` (asks again of both
        texts together).

    Raises:
        ReviewError: a text stays out of the word range (code `summary_out_of_range`).
        NotRun: a refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    block = reviews_block(reviews)
    first, first_words, again_first = _write_text("review_summary", {"LANGUAGE_OF_REPORT": language, "REVIEWS": block}, grader_call, ctx, settings)
    notes_answer = ugs_ask.ask(auditor_call, fill(ctx.prompts["review_audit"], {"LANGUAGE_OF_REPORT": language, "REVIEWS": block, "TEXT": first}),
                               ctx.schemas["review_audit"], None, ctx,
                               lambda a: (a, None) if isinstance(a, dict) and isinstance(a.get("notes"), str) else (None, "the answer needs notes"))
    notes = notes_answer["notes"].strip() if notes_answer else ""
    final, words, again_final = _write_text("review_rework", {"LANGUAGE_OF_REPORT": language, "REVIEWS": block, "TEXT": first, "NOTES": notes or "(no note)"},
                                            grader_call, ctx, settings)
    return {"text": final, "words": words, "first_words": first_words, "notes": notes, "rewrites": again_first + again_final}
