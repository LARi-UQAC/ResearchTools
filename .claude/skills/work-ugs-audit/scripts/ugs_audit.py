# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

import hashlib
import json
import logging
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

# Add loop-engineer and its scripts to path
_LOOP_ENGINEER_ROOT = Path(__file__).resolve().parent.parent.parent / "loop-engineer"
_LOOP_ENGINEER_SCRIPTS = _LOOP_ENGINEER_ROOT / "scripts"
for _p in (_LOOP_ENGINEER_SCRIPTS, _LOOP_ENGINEER_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

# Ensure local scripts are also on path for direct imports if needed
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from ugs_text import StepContext, PromptError, fill, page_blocks, select_pages
from ugs_ask import UNREADABLE_NOTE
from ugs_bridge import NotRun
from ugs_grade import VERDICTS, grade_item, note_from_verdicts, verdict_key
import parallel_units
import ugs_sections
from rubric_split import item_prompt_text

# The slot of the report language, the same name the grading prompt uses (grade_item.md).
LANGUAGE_SLOT = "LANGUAGE_OF_REPORT"
# The keys of the auditor's own note in a grade record (plan 35): its verdicts, then the note and level computed from them.
NOTE_KEYS = ("audit_elements", "audit_score", "audit_level")
_LOG = logging.getLogger(__name__)


LEFT_OUT_NOTE = ("\n\nPages not shown here for lack of room: {pages}. The reader of the grade read them. Never call an element absent or a quote "
                 "false because of what they may hold.")


def _fitting_pages(numbers: List[int], anchors: set, max_share: float, fits: Callable[[List[int]], bool]) -> Optional[List[int]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The pages an audit prompt keeps when all of them do not fit: the fewest are left out, the farthest from the item first.

    Inputs:
        numbers (List[int]): the pages the grader read, ascending.
        anchors (set): the pages of the section of the item and the quoted pages; none of them is ever left out.
        max_share (float): the largest share of `numbers` that may be left out.
        fits (Callable): whether the prompt with these pages is within the window.

    Outputs:
        pages (List[int] or None): the pages kept, ascending; None when no allowed choice fits or there is no anchor.
    --------------------------------------------------------------------------
    """
    near = [n for n in numbers if n in anchors]
    if not near:
        return None
    others = sorted((n for n in numbers if n not in anchors), key=lambda n: (-min(abs(n - a) for a in near), n))
    most = min(len(others), int(len(numbers) * max_share))
    if not most or not fits(sorted(set(numbers) - set(others[:most]))):
        return None
    low, high = 0, most  # `high` pages left out fit, `low` do not
    while high - low > 1:
        middle = (low + high) // 2
        if fits(sorted(set(numbers) - set(others[:middle]))):
            high = middle
        else:
            low = middle
    kept = sorted(set(numbers) - set(others[:high]))
    return kept if fits(kept) else None  # asked last, so the note of the prompt names the pages of this choice


def _schema_for(schema: dict, wanted: int) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        The audit schema of one item: the number of verdicts is fixed to the number of elements of the grade, so a
        constrained decoder cannot return one too many or too few (review round 1 of plans 35 and 36).

    Inputs:
        schema (dict): the shared audit_item schema; it is never changed.
        wanted (int): the number of elements of the grade; zero leaves the schema as it is.

    Outputs:
        schema (dict): a copy with minItems and maxItems on `elements`, or the schema itself when wanted is zero or
        the schema has no `elements` array.
    --------------------------------------------------------------------------
    """
    properties = schema.get("properties") or {}
    if not wanted or not isinstance(properties.get("elements"), dict):
        return schema
    fixed = json.loads(json.dumps(schema))
    fixed["properties"]["elements"].update(minItems=wanted, maxItems=wanted)
    return fixed


def audit_item(
    item: dict,
    record: dict,
    pages: List[str],
    call: Callable,
    ctx: StepContext,
    language: Optional[str] = None,
    section_pages: Optional[List[int]] = None,
    anchor_pages: Optional[List[int]] = None
) -> dict:
    """
    Purpose: Audit a single graded item.
    Inputs:
        item: dict - The rubric item.
        record: dict - The grade record.
        pages: List[str] - The page texts.
        call: Callable - The model call function.
        ctx: StepContext - The context for the step.
        language: Optional[str] - The report language ('fr' or 'en'), filled into LANGUAGE_OF_REPORT when the
            audit prompt holds that slot; None when the prompt has no such slot.
        section_pages: Optional[List[int]] - The 1-based pages of the section of the item (plan 37). The auditor sees
            exactly the pages the grader saw, then the quotes. A prompt that does not fit is not run, unless
            `ctx.audit_max_left_out` allows the few farthest pages to be left out (see _fitting_pages); the prompt names
            them. None keeps the earlier choice of cited and keyword pages.
        anchor_pages: Optional[List[int]] - The 1-based pages of the section of the item, never left out with the quoted ones.
    Outputs:
        dict - The audit result {verdict, reason, pages_sent}: the pages the auditor was shown (plan 43), absent from a result that did not run.
    Raises:
        NotRun: If the model fails with an unretryable error.
        PromptError: If the audit prompt holds the language slot and no language is given.
    """
    # The auditor judges the grade, not the bookkeeping of its validation (plan 12, R12): these keys stay in the
    # saved record, which audit_report copies, and never reach the prompt.
    record_for_prompt = {k: v for k, v in record.items()
                         if k not in ("audit", "flag", "validation", "attempts", "model_score", "audit_reason",
                                      "audit_regrade_reason", "audit_score", "audit_level", "audit_elements",
                                      "pages_sent", "audit_pages_sent")}

    prompt_template = ctx.prompts["audit_item"]
    schema = _schema_for(ctx.schemas["audit_item"], len(record.get("elements") or []))
    values = {
        "ITEM": item_prompt_text(item),
        "GRADE_RECORD": json.dumps(record_for_prompt)
    }
    if "{{%s}}" % LANGUAGE_SLOT in prompt_template:
        if not language:
            raise PromptError(f"audit prompt needs the report language for slot {LANGUAGE_SLOT}")
        values[LANGUAGE_SLOT] = language

    # Plan 34 (2026-12-06): the budget is what the WHOLE prompt may hold, as grade_item budgets its own. The template,
    # the record and the quotes are counted once and taken off the window first; the pages get the rest.
    budget = ctx.window_tokens - ctx.reserve_tokens
    count = ctx.audit_count or ctx.count
    quotes = _quotes_block(record)

    left_out_note = ""

    def build(numbers: List[int]) -> str:
        """
        --------------------------------------------------------------------------
        Purpose:
            The audit prompt with the given 1-based page numbers in its evidence slot, followed by the quotes.
        Inputs:
            numbers (List[int]): the pages to show, in the order given.
        Outputs:
            prompt (str): the filled audit prompt.
        Raises:
            PromptError: If the template and the values do not match.
        --------------------------------------------------------------------------
        """
        evidence = (page_blocks(pages, numbers) if numbers else "") + quotes + left_out_note
        return fill(prompt_template, {**values, "EVIDENCE_PAGES": evidence})

    overhead = _count_or_none(count, build([]))
    if overhead is None or overhead > budget:
        _LOG.warning("[AUDIT] item %s over budget: %s tokens for the grade and its quotes alone, for %d", item["id"], overhead, budget)
        return _not_run_over_budget()
    page_budget = budget - overhead

    if section_pages is not None:
        numbers = sorted({n for n in section_pages if 1 <= n <= len(pages)})
        if not numbers:  # no page of the section is in the report: a different fault from a prompt that is too large
            _LOG.warning("[AUDIT] item %s not audited: section_pages_missing", item["id"])
            return {"verdict": "not_run", "reason": "section_pages_missing"}
        tokens = _count_or_none(count, build(numbers))
        if (tokens is None or tokens > budget) and ctx.audit_max_left_out > 0:
            # The quotes are listed after the pages: they need not be in the record too.
            values["GRADE_RECORD"] = json.dumps({k: v for k, v in record_for_prompt.items() if k != "evidence"} if quotes else record_for_prompt)
            tokens = _count_or_none(count, build(numbers))
            if tokens is None or tokens > budget:
                def fits(kept: List[int]) -> bool:
                    """Whether the prompt with these pages and the note on the others is within the window."""
                    nonlocal left_out_note
                    left_out_note = LEFT_OUT_NOTE.format(pages=", ".join(str(n) for n in numbers if n not in kept))
                    size = _count_or_none(count, build(kept))
                    return size is not None and size <= budget
                kept = _fitting_pages(numbers, set(_cited_pages(record)) | set(anchor_pages or []), ctx.audit_max_left_out, fits)
                if kept:
                    _LOG.warning("[AUDIT] item %s audited on %d pages of %d", item["id"], len(kept), len(numbers))
                    numbers, tokens = kept, _count_or_none(count, build(kept))
        if tokens is None or tokens > budget:
            _LOG.warning("[AUDIT] item %s over budget: %s tokens for %d, %d of them for the grade and its quotes, %d pages",
                         item["id"], tokens, budget, overhead, len(numbers))  # ids and numbers only
            return _not_run_over_budget()
        cited_kept, extra = numbers, []
    else:
        whole = _count_or_none(count, page_blocks(pages, list(range(1, len(pages) + 1))))
        if whole is not None and whole <= page_budget:
            cited_kept, extra = [], list(range(1, len(pages) + 1))
        else:
            cited_kept, extra = _budgeted_pages(item, record, pages, page_budget, ctx)

    # The final prompt is counted once. A few tokens of joins can separate the sum of the parts from the whole, so
    # the least important page goes first: a keyword page, then the highest cited page, until the prompt fits.
    while True:
        prompt_tokens = _count_or_none(count, build(sorted(cited_kept + extra)))
        if prompt_tokens is not None and prompt_tokens <= budget:
            break
        if extra:
            extra.pop()
        elif cited_kept:
            cited_kept.pop()
        else:
            return _not_run_over_budget()
    prompt = build(sorted(cited_kept + extra))

    last_error, fault = None, ""
    for attempt in range(ctx.audit_retries + 1):
        try:
            answer = call(prompt + fault, schema)
            verdict = answer.get("verdict")
            if verdict not in ("agree", "disagree"):
                raise NotRun("invalid", f"Unknown verdict: {verdict}")
            result = {"verdict": verdict, "reason": answer.get("reason", ""), "pages_sent": sorted(cited_kept + extra)}
            wanted = len(record.get("elements") or [])
            if wanted:
                # Plan 35: one verdict of the auditor per element of the grade, in its order. A wrong number or an
                # unknown word is asked again, never completed or cut (the note would be a guess).
                verdicts = answer.get("elements")
                if not isinstance(verdicts, list) or len(verdicts) != wanted or any(v not in VERDICTS for v in verdicts):
                    raise NotRun("invalid", f"the auditor must give one verdict per element of the grade, {wanted} in all")
                result["elements"] = list(verdicts)
            return result
        except NotRun as e:
            # The bridge refused the prompt as over_budget (the window of the model): asking again sends the same
            # prompt, so the item is recorded not_run and the run goes on, as grade_item does (plan 34).
            if e.kind == "over_budget":
                _LOG.warning("[AUDIT] item %s not audited: over_budget, refused by the bridge", item["id"])
                return _not_run_over_budget()
            if not e.retryable:
                raise
            last_error = e
            # The model server is seeded: the same prompt gives the same refused answer, so the fault goes back with it, as in
            # ugs_ask.ask (an audit of 4 reports of 5 stayed not run after 3 complete tries, 2026-12-28).
            if e.kind == "unparsable":
                fault = UNREADABLE_NOTE
            elif e.kind == "invalid":
                fault = f"\n\nYour previous answer was refused: {e.reason}. Answer again."
            continue

    _LOG.warning("[AUDIT] item %s not audited: %s", item["id"], last_error.kind if last_error else "no attempt")  # ids and codes only
    return {
        "verdict": "not_run",
        "reason": last_error.reason if last_error else "exhausted retries"
    }


def _quotes_block(record: dict) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The "Quotes by element" block of an audit prompt, one line per quote, each paired with its element name.
    Inputs:
        record (dict): a grade record whose evidence entries may carry an element, a page and a quote.
    Outputs:
        block (str): the block with its leading blank lines, or "" when no evidence entry holds a quote.
    Raises:
        None.
    --------------------------------------------------------------------------
    """
    quotes = []
    for ev in record.get("evidence") or []:
        if isinstance(ev, dict) and isinstance(ev.get("quote"), str):
            quotes.append(f"- {ev.get('element', '(element)')} (page {ev.get('page')}): {ev['quote']}")
    return ("\n\nQuotes by element:\n" + "\n".join(quotes)) if quotes else ""


def _cited_pages(record: dict) -> List[int]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The pages the evidence of a grade record cites, in ascending order, without duplicates.
    Inputs:
        record (dict): a grade record; an evidence page that is not an int, or is a bool, is ignored.
    Outputs:
        pages (List[int]): the cited page numbers, ascending.
    Raises:
        None.
    --------------------------------------------------------------------------
    """
    cited = set()
    for ev in record.get("evidence") or []:
        page = ev.get("page") if isinstance(ev, dict) else None
        if isinstance(page, int) and not isinstance(page, bool):
            cited.add(page)
    return sorted(cited)


def _count_or_none(count: Callable[[str], int], text: str) -> Optional[int]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The token count of a text, or None when the bridge refuses the text as over_budget (the truncation signature).
    Inputs:
        count (Callable[[str], int]): the token counter of the step context.
        text (str): the text to count.
    Outputs:
        tokens (int or None): the count, or None for an over_budget refusal.
    Raises:
        NotRun: For any refusal other than over_budget (an unreachable daemon, for example).
    --------------------------------------------------------------------------
    """
    try:
        return count(text)
    except NotRun as e:
        if e.kind == "over_budget":
            return None
        raise


def _not_run_over_budget() -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        The audit result of an item whose prompt cannot fit the window, whatever pages are kept.
    Inputs:
        None.
    Outputs:
        result (dict): {verdict: "not_run", reason: "over_budget"}.
    Raises:
        None.
    --------------------------------------------------------------------------
    """
    return {"verdict": "not_run", "reason": "over_budget"}


def _budgeted_pages(item: dict, record: dict, pages: List[str], page_budget: int, ctx: StepContext) -> tuple:
    """
    --------------------------------------------------------------------------
    Purpose:
        Choose the pages of an audit prompt that does not fit whole: the cited pages first, in page order, until the
        first one that no longer fits; then the keyword pages with the budget left.
    Details:
        The keyword pages come from select_pages run on the pages not yet kept, so its own block labels can differ
        by a few characters from the final prompt. The caller counts the final prompt and trims if needed.
    Inputs:
        item (dict): the rubric item, for its keywords.
        record (dict): the grade record, for its cited pages.
        pages (List[str]): the page texts.
        page_budget (int): the tokens the pages may use, after the template, the record and the quotes.
        ctx (StepContext): the context of the step.
    Outputs:
        result (tuple): (cited_kept, extra), two ascending lists of 1-based page numbers.
    Raises:
        NotRun: For any refusal other than over_budget, from the counter.
    --------------------------------------------------------------------------
    """
    cited_kept: List[int] = []
    used = 0
    for number in _cited_pages(record):
        if not 1 <= number <= len(pages):
            continue
        tokens = _count_or_none(ctx.audit_count or ctx.count, page_blocks(pages, [number]))
        if tokens is None or used + tokens > page_budget:
            break
        cited_kept.append(number)
        used += tokens
    rest = [n for n in range(1, len(pages) + 1) if n not in cited_kept]
    chosen = select_pages(item, [pages[n - 1] for n in rest], page_budget - used, ctx.audit_count or ctx.count, ctx.min_word_len)
    return cited_kept, sorted(rest[i - 1] for i in chosen)

def _unflagged(record: Dict[str, Any]) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        A copy of a grade record with the outcome of an earlier audit removed: the flag is False and the reasons and
        the fingerprint of the earlier audit are dropped, so the verdict about to be written is the only one the record carries.
    Details:
        A record saved flagged without a reason is audited again (plan 30); without this, an auditor that now agrees
        would leave `audit: agree` beside `flag: true`, and the audit line would block on a contradiction.
    Inputs:
        record (dict): a grade record.
    Outputs:
        copy (dict): the record with `flag` False and no `audit_reason` or `audit_regrade_reason`.
    Raises:
        None.
    --------------------------------------------------------------------------
    """
    copy = dict(record)
    copy["flag"] = False
    copy.pop("audit_reason", None)
    copy.pop("audit_regrade_reason", None)
    copy.pop("audit_fingerprint", None)
    for key in NOTE_KEYS:
        copy.pop(key, None)
    return copy


def _with_note(record: Dict[str, Any], audit_result: Dict[str, Any], item: dict) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Add the auditor's note to a grade record: its verdicts, and the note and level the code computes from them
        with the scale of the corrector. The corrector's `score` is never touched.

    Inputs:
        record (dict): the grade record the audit was made on.
        audit_result (dict): the result of audit_item; without `elements` the record gets no note.
        item (dict): the rubric item, for its maximum.

    Outputs:
        record (dict): the same record with `audit_elements`, `audit_score` and `audit_level` when the auditor gave
        its verdicts.

    Raises:
        ValueError: the scale cannot be read.
    --------------------------------------------------------------------------
    """
    verdicts = audit_result.get("elements")
    if verdicts:
        note = note_from_verdicts(verdicts, item.get("max_points", 0))
        record["audit_elements"] = list(verdicts)
        record["audit_score"] = note["score"]
        record["audit_level"] = note["level"]
    return record


def audit_fingerprint(record: Dict[str, Any]) -> str:
    """
    Purpose: The fingerprint of a graded record as it stood when it was audited: its score and the ids and effective
        verdicts of its elements (plan 30, Task 1). A record whose fingerprint changed since its audit is audited again.
    Inputs:
        record: dict - a grade record.
    Outputs:
        str - a short hexadecimal digest.
    Raises:
        None.
    """
    elements = record.get("elements") or []
    keys = [[entry.get("id"), entry.get("effective", entry.get("verdict"))] for entry in elements
            if isinstance(entry, dict)]
    text = json.dumps({"score": record.get("score"), "elements": keys}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


ARBITRATE_PROMPT = "arbitrate_item"
REVISION_KEYS = ("revision", "revision_pass", "revised_from")  # what a loop 2 revision leaves in a record


def _effective(element: dict) -> str:
    """The verdict an element counts for: the verified one when the record has it, else the model's."""
    return element.get("effective", element.get("verdict"))


def disagreement_note(item: dict, record: dict, audit_result: dict) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The dossier of a disagreement for the grader (owner, 2026-12-18): the grader's grade, its verdict and the auditor's
        verdict for each element, the note the code computes from the auditor's verdicts, and the auditor's justification.

    Inputs:
        item (dict): the rubric item, for its maximum.
        record (dict): the grade record the auditor disagreed with.
        audit_result (dict): the auditor's result: `reason` and, when it gave them, `elements`.

    Outputs:
        text (str): the Markdown section handed to the grader in the note slot of the prompt.

    Raises:
        ValueError: the scale cannot be read (note_from_verdicts).
    --------------------------------------------------------------------------
    """
    maximum = item.get("max_points", 0)
    lines = [f"- {element.get('element')}: you {_effective(element)}, auditor {auditor_verdict}"
             + ("" if _effective(element) == auditor_verdict else "  <- differs")
             for element, auditor_verdict in zip(record.get("elements") or [], audit_result.get("elements") or [])]
    parts = ["## Disagreement of the auditor",
             f"Your grade: {record.get('score')}/{maximum}, level {record.get('level')}."]
    if lines:
        note = note_from_verdicts(audit_result["elements"], maximum)
        parts += ["Your verdict and the auditor's verdict for each element:", *lines,
                  f"The note the auditor's verdicts give: {note['score']}/{maximum}, level {note['level']}."]
    parts.append(f"The auditor's justification: {audit_result.get('reason', '')}")
    return "\n".join(parts)


def arbitrate_item(item: dict, record: dict, audit_result: dict, pages: List[str], call: Callable, ctx: StepContext,
                   language: str, calibration_note: str, report_id: Optional[str] = None,
                   section_pages: Optional[List[int]] = None) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Put an auditor's disagreement to the grader in one call (owner, 2026-12-18). The prompt says the auditor is not
        perfect and must be challenged, and that the disagreement must be checked seriously; the answer is a full grade
        under the same schema, so every present or partial verdict still needs a quote the code verifies.

    Inputs:
        item (dict): the rubric item.
        record (dict): the grade record the auditor disagreed with.
        audit_result (dict): the auditor's result.
        pages (list): the page texts the auditor read.
        call (callable): the model call of the GRADE role.
        ctx (StepContext): prompts, schemas, window, counter and retries.
        language (str): the language of the report.
        calibration_note (str): the note of the loop; the dossier of the disagreement is added to it.
        report_id (str or None): the report, for the action records only.
        section_pages (list or None): the 1-based pages the auditor read.

    Outputs:
        record (dict): the grade record of the grader's final answer (status `not_run` when it gave none).

    Raises:
        NotRun: a refusal that is not retryable.
        PromptError: ctx holds no arbitration prompt (R8).
    --------------------------------------------------------------------------
    """
    dossier = disagreement_note(item, record, audit_result)
    note = f"{calibration_note}\n\n{dossier}" if calibration_note else dossier
    return grade_item(item, pages, call, ctx, language, note, report_id=report_id, section_pages=section_pages,
                      prompt_name=ARBITRATE_PROMPT)


def _finish_arbitration(record: dict, decided: dict, audit_result: dict, item: dict) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the record that follows an arbitration: the grader's final grade, the auditor's note beside it, and the
        outcome. The verdicts equal to the auditor's end the disagreement; verdicts that still differ keep the flag, with the
        auditor's reason, for the professor.

    Inputs:
        record (dict): the grade record before the arbitration.
        decided (dict): the grader's final record, rated.
        audit_result (dict): the auditor's result of the first audit.
        item (dict): the rubric item.

    Outputs:
        record (dict): `arbitration` is `changed` or `maintained`; `audit` is `agree` or `disagree`; a revision's keys
        (`revision`, `revision_pass`, `revised_from`) are carried over.

    Raises:
        ValueError: the scale cannot be read (_with_note).
    --------------------------------------------------------------------------
    """
    final = dict(decided)
    for key in REVISION_KEYS:
        if key in record:
            final[key] = record[key]
    auditor = audit_result.get("elements")
    agrees = bool(auditor) and sorted(str(_effective(e)) for e in final.get("elements") or []) == sorted(auditor)
    new_record = _with_note(_unflagged(final), audit_result, item)
    new_record["arbitration"] = "changed" if verdict_key(final) != verdict_key(record) else "maintained"
    new_record["audit_fingerprint"] = audit_fingerprint(final)
    new_record["audit_pages_sent"] = audit_result["pages_sent"]
    if agrees:
        new_record["audit"] = "agree"
    else:
        new_record["audit"] = "disagree"
        new_record["flag"] = True
        new_record["audit_reason"] = audit_result["reason"]
    return new_record


def audit_report(
    rubric: dict,
    pages: List[str],
    grade: dict,
    call: Callable,
    ctx: StepContext,
    language: str,
    calibration_note: str,
    on_item: Optional[Callable] = None,
    sections: Optional[dict] = None,
    grade_call: Optional[Callable] = None
) -> dict:
    """
    Purpose: Audit all items in a grade report.
    Details: A disagreement of the auditor goes to the grader once (arbitrate_item) and the grader decides the final grade
        (owner, 2026-12-18): the item is `agree` when the final verdicts equal the auditor's, else `disagree` with the flag,
        the auditor's reason and both notes for the professor. A record revised in loop 2 (`revised_from`) is audited and
        arbitrated on the pages the reviser read, `pages_sent`, not on the section map.
    Inputs:
        rubric: dict - The rubric.
        pages: List[str] - The page texts.
        grade: dict - The grade report.
        call: Callable - The model call function.
        ctx: StepContext - The context for the step.
        language: str - The language of the report.
        calibration_note: str - The current calibration note.
        on_item: Optional[Callable] - Callback for each audited item.
        sections: Optional[dict] - The result of ugs_sections.locate_sections. The auditor and the arbitration see the pages
            of the section of each item; a rated item whose section is not ok has nothing to audit on and is not_run.
            None audits as before.
        grade_call: Optional[Callable] - The model call of the grade role, used for the arbitration; None uses `call`.
    Outputs:
        dict - The new grade report.
    Raises:
        NotRun: If the model fails with an unretryable error during audit.
    """
    rubric_items = {item["id"]: item for item in rubric["items"]}
    
    def audit_one(record: dict) -> tuple:
        """The new record of one item, and whether it was audited in this call (then it is saved and marked)."""
        item_id = record["item_id"]
        item = rubric_items.get(item_id)
        
        # Skip if not rated
        if record["status"] != "rated":
            new_record = dict(record)
            new_record["audit"] = "not_run"
            return new_record, False
            
        if not item:
            # Should not happen if grade is valid against rubric
            new_record = dict(record)
            new_record["audit"] = "not_run"
            return new_record, False

        # Plan 30, Task 1: an item audited before (agree or disagree) on this same grade is not audited again; a
        # not_run audit is retried.
        # A disagreement saved without its reason (a grade written before the reason was kept) is audited again,
        # once, so the flag explains itself.
        settled = record.get("audit") == "agree" or (record.get("audit") == "disagree" and record.get("audit_reason"))
        # Plan 35: a record audited before the auditor gave a note is audited once more, so it gets its note; a record
        # with no elements cannot have one.
        if record.get("elements") and "audit_score" not in record:
            settled = False
        if settled and record.get("audit_fingerprint") == audit_fingerprint(record):
            return dict(record), False

        # Audit
        section_pages = None
        section_entry = ((sections or {}).get("items") or {}).get(item_id) or {}
        item_pages = pages  # a boundary page of the section is cut to the part that belongs to the item (owner, 2026-12-17)
        if record.get("revised_from") is not None:
            section_pages = list(record.get("pages_sent") or [])  # plan 48: the pages the reviser read, descriptions included
        elif sections is not None:
            item_pages = ugs_sections.pages_for_item(pages, sections, item_id)
            entry = (sections.get("items") or {}).get(item_id)
            if entry is None or entry.get("status") != "ok":
                _LOG.warning("[AUDIT] item %s not audited: no pages for its section", item_id)
                new_record = _unflagged(record)
                new_record["audit"] = "not_run"
                return new_record, True
            section_pages = entry["pages"]
        audit_result = audit_item(item, record, item_pages, call, ctx, language, section_pages=section_pages,
                                  anchor_pages=section_entry.get("pages"))
        shown = audit_result.get("pages_sent")
        if section_pages and shown and len(shown) < len(set(section_pages)):
            section_pages = shown  # the decision holds the same pages and a longer note: all of them would not fit either
        
        if audit_result["verdict"] == "agree":
            new_record = _with_note(_unflagged(record), audit_result, item)
            new_record["audit"] = "agree"
            new_record["audit_fingerprint"] = audit_fingerprint(record)
            new_record["audit_pages_sent"] = audit_result["pages_sent"]
            return new_record, True
                
        elif audit_result["verdict"] == "disagree":
            # Owner, 2026-12-18: the disagreement goes to the grader in ONE call and the grader decides the final grade;
            # there is no second audit. The call is the grade role's, never the auditor's own.
            try:
                decided = arbitrate_item(
                    item, record, audit_result, item_pages, grade_call or call, ctx, language, calibration_note,
                    report_id=grade.get("report_id"), section_pages=section_pages)
                if decided.get("status") != "rated":
                    _LOG.warning("[AUDIT] item %s disagreement not decided: %s", item_id, decided.get("validation"))
            except NotRun as e:
                if not e.retryable:
                    raise
                _LOG.warning("[AUDIT] item %s disagreement not decided: %s", item_id, e.kind)
                decided = None
            if decided is None or decided.get("status") != "rated":
                new_record = _unflagged(record)
                new_record["audit"] = "not_run"
                return new_record, True
            new_record = _finish_arbitration(record, decided, audit_result, item)
            return new_record, True

        else:
            # not_run
            new_record = _unflagged(record)
            new_record["audit"] = "not_run"
            return new_record, True

    records = grade["items"]
    items = [None] * len(records)

    def audited(index: int, result: tuple) -> None:
        """Keep one record and save it."""
        items[index], new = result
        if new and on_item:
            on_item(records[index]["item_id"], items[index])

    parallel_units.run(range(len(records)), lambda index: audit_one(records[index]), audited, parallel_units.workers())
    return {
        "report_id": grade["report_id"],
        "loop": grade["loop"],
        "items": items
    }
