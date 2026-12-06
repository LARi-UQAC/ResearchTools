import hashlib
import json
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
from ugs_bridge import NotRun
from ugs_grade import grade_item
from rubric_split import item_prompt_text

# The slot of the report language, the same name the grading prompt uses (grade_item.md).
LANGUAGE_SLOT = "LANGUAGE_OF_REPORT"

def audit_item(
    item: dict,
    record: dict,
    pages: List[str],
    call: Callable,
    ctx: StepContext,
    language: Optional[str] = None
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
    Outputs:
        dict - The audit result {verdict, reason}.
    Raises:
        NotRun: If the model fails with an unretryable error.
        PromptError: If the audit prompt holds the language slot and no language is given.
    """
    # Review round 2, item 5: the cited pages are always joined with the pages the selection keeps within the budget,
    # so an auditor never judges a grade on the cited pages alone; each quote is paired with its element name.
    budget = ctx.window_tokens - ctx.reserve_tokens
    cited = []
    for ev in record.get("evidence") or []:
        page = ev.get("page") if isinstance(ev, dict) else None
        if isinstance(page, int) and not isinstance(page, bool):
            cited.append(page)
    selected = select_pages(item, pages, budget, ctx.count, ctx.min_word_len)
    evidence_pages = sorted(set(cited) | set(selected))
    evidence_text = page_blocks(pages, evidence_pages) if evidence_pages else ""
    quotes = []
    for ev in record.get("evidence") or []:
        if isinstance(ev, dict) and isinstance(ev.get("quote"), str):
            quotes.append(f"- {ev.get('element', '(element)')} (page {ev.get('page')}): {ev['quote']}")
    if quotes:
        evidence_text = evidence_text + "\n\nQuotes by element:\n" + "\n".join(quotes)

    # The auditor judges the grade, not the bookkeeping of its validation (plan 12, R12): these keys stay in the
    # saved record, which audit_report copies, and never reach the prompt.
    record_for_prompt = {k: v for k, v in record.items()
                         if k not in ("audit", "flag", "validation", "attempts", "model_score", "audit_reason",
                                      "audit_regrade_reason")}
    
    prompt_template = ctx.prompts["audit_item"]
    schema = ctx.schemas["audit_item"]
    values = {
        "ITEM": item_prompt_text(item),
        "GRADE_RECORD": json.dumps(record_for_prompt),
        "EVIDENCE_PAGES": evidence_text
    }
    if "{{%s}}" % LANGUAGE_SLOT in prompt_template:
        if not language:
            raise PromptError(f"audit prompt needs the report language for slot {LANGUAGE_SLOT}")
        values[LANGUAGE_SLOT] = language

    last_error = None
    for attempt in range(ctx.audit_retries + 1):
        prompt = fill(prompt_template, values)
        
        try:
            answer = call(prompt, schema)
            verdict = answer.get("verdict")
            if verdict not in ("agree", "disagree"):
                raise NotRun("invalid", f"Unknown verdict: {verdict}")
            return {
                "verdict": verdict,
                "reason": answer.get("reason", "")
            }
        except NotRun as e:
            if not e.retryable:
                raise
            last_error = e
            continue
            
    return {
        "verdict": "not_run",
        "reason": last_error.reason if last_error else "exhausted retries"
    }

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


def audit_report(
    rubric: dict,
    pages: List[str],
    grade: dict,
    call: Callable,
    ctx: StepContext,
    language: str,
    calibration_note: str,
    on_item: Optional[Callable] = None
) -> dict:
    """
    Purpose: Audit all items in a grade report.
    Details: An item flagged after the regrade keeps the reasons of both audits, `audit_reason` and
        `audit_regrade_reason`; a disagreement saved without its reason is audited again once.
    Inputs:
        rubric: dict - The rubric.
        pages: List[str] - The page texts.
        grade: dict - The grade report.
        call: Callable - The model call function.
        ctx: StepContext - The context for the step.
        language: str - The language of the report.
        calibration_note: str - The current calibration note.
        on_item: Optional[Callable] - Callback for each audited item.
    Outputs:
        dict - The new grade report.
    Raises:
        NotRun: If the model fails with an unretryable error during audit.
    """
    items = []
    rubric_items = {item["id"]: item for item in rubric["items"]}
    
    for record in grade["items"]:
        item_id = record["item_id"]
        item = rubric_items.get(item_id)
        
        # Skip if not rated
        if record["status"] != "rated":
            new_record = dict(record)
            new_record["audit"] = "not_run"
            items.append(new_record)
            continue
            
        if not item:
            # Should not happen if grade is valid against rubric
            new_record = dict(record)
            new_record["audit"] = "not_run"
            items.append(new_record)
            continue

        # Plan 30, Task 1: an item audited before (agree or disagree) on this same grade is not audited again; a
        # not_run audit is retried.
        # A disagreement saved without its reason (a grade written before the reason was kept) is audited again,
        # once, so the flag explains itself.
        settled = record.get("audit") == "agree" or (record.get("audit") == "disagree" and record.get("audit_reason"))
        if settled and record.get("audit_fingerprint") == audit_fingerprint(record):
            items.append(dict(record))
            continue

        # Audit
        audit_result = audit_item(item, record, pages, call, ctx, language)
        
        if audit_result["verdict"] == "agree":
            new_record = dict(record)
            new_record["audit"] = "agree"
            new_record["audit_fingerprint"] = audit_fingerprint(record)
            items.append(new_record)
            if on_item:
                on_item(item_id, new_record)
                
        elif audit_result["verdict"] == "disagree":
            # Regrade with auditor reason
            regrade_note = f"{calibration_note}\nAuditor disagreement: {audit_result['reason']}" if calibration_note else f"Auditor disagreement: {audit_result['reason']}"
            
            try:
                regraded_record = grade_item(
                    item, pages, call, ctx, language, regrade_note
                )
            except NotRun as e:
                if not e.retryable:
                    raise
                # If regrade fails with retryable error, we might want to mark as not_run or keep original?
                # Spec: "a second disagreement sends the item back to the grader once... if it disagrees again the first record is kept"
                # If regrade fails (NotRun), what then?
                # "The auditor call fails after its retries: the audit field is not_run and the flag stays false."
                # This applies to auditor call. What about regrade?
                # Let's assume if regrade fails, we treat it as if the auditor disagreed and we couldn't regrade, so we keep original and flag?
                # Or mark as not_run?
                # Plan says: "on disagree the grader regrades the item once... if it agrees the new record replaces the first... if it disagrees again the first record is kept with audit disagree and flag true."
                # It doesn't explicitly say what happens if regrade fails with NotRun.
                # Given "Local models only", and "NotRun" is a failure, let's propagate if unretryable.
                # If retryable, we've already used our retry budget in grade_item? No, grade_item has its own retries.
                # If grade_item raises NotRun, it means it failed completely.
                # Let's mark as not_run and flag? Or just not_run?
                # Let's mark as not_run to be safe, as we don't have a valid regrade.
                new_record = dict(record)
                new_record["audit"] = "not_run"
                items.append(new_record)
                if on_item:
                    on_item(item_id, new_record)
                continue

            # Audit the regraded record
            audit_result_2 = audit_item(item, regraded_record, pages, call, ctx, language)
            
            if audit_result_2["verdict"] == "agree":
                new_record = dict(regraded_record)
                new_record["audit"] = "agree"
                new_record["audit_fingerprint"] = audit_fingerprint(regraded_record)
                items.append(new_record)
                if on_item:
                    on_item(item_id, new_record)
            else:
                # Disagree again
                new_record = dict(record)
                new_record["audit"] = "disagree"
                new_record["audit_fingerprint"] = audit_fingerprint(record)
                new_record["flag"] = True
                # The reasons of the auditor stay in the record (model text, grade.json only, never the ledger): the
                # first is about the record kept, the second about the regrade that was dropped.
                new_record["audit_reason"] = audit_result["reason"]
                new_record["audit_regrade_reason"] = audit_result_2["reason"]
                items.append(new_record)
                if on_item:
                    on_item(item_id, new_record)
                
        else:
            # not_run
            new_record = dict(record)
            new_record["audit"] = "not_run"
            items.append(new_record)
            if on_item:
                on_item(item_id, new_record)

    return {
        "report_id": grade["report_id"],
        "loop": grade["loop"],
        "items": items
    }
