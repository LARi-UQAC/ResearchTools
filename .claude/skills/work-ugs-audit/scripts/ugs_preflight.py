# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-06

"""
ugs_preflight - check, before any model call, that every page of every report fits the context window (2026-12-06,
owner request after a page of 92218 tokens, the badly converted copy of a table, stopped a run at its fourth item).

A page that does not fit cannot be skipped or cut without the grade silently leaving out what the student wrote, so
the run is refused up front with the report, the page and the numbers. The count is an estimate from the tokenizer of
`loop-engineer/scripts/token_count.py` times its measured margin: it needs no model and takes seconds. It holds ids,
page numbers and token figures only, never a word of a report.
"""
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

_LOOP_ENGINEER = Path(__file__).resolve().parent.parent.parent / "loop-engineer" / "scripts"
if str(_LOOP_ENGINEER) not in sys.path:
    sys.path.insert(0, str(_LOOP_ENGINEER))

from rubric_split import item_prompt_text
from ugs_text import PromptError, fill, read_pages

MARGIN_KEY = "estimate_margin"
GRADE_PROMPT = "grade_item"


class PreflightError(Exception):
    """The check cannot be made honestly (a margin missing, a template larger than the window); the message says why."""


def default_counter() -> tuple:
    """
    --------------------------------------------------------------------------
    Purpose:
        The counter and the configuration of the real check: the tokenizer of token_count.py and its token-count.json.

    Inputs:
        None.

    Outputs:
        pair (tuple): (count, config), `count(text)` returning an integer.

    Raises:
        PreflightError: token_count.py or its configuration cannot be read.
    --------------------------------------------------------------------------
    """
    try:
        import token_count
        config = token_count.load_config()
    except (ImportError, OSError, ValueError) as error:
        raise PreflightError(f"the token counter is unavailable ({type(error).__name__})") from None
    return (lambda text: token_count.count_text(text, "auto", config=config).tokens), config


def _margin(config: Dict[str, Any]) -> float:
    """The estimate margin of the configuration, or a named error naming the key (R3)."""
    entry = config.get(MARGIN_KEY)
    if not isinstance(entry, dict) or not isinstance(entry.get("value"), (int, float)) or entry["value"] <= 0:
        raise PreflightError(f"token-count.json declares no usable '{MARGIN_KEY}' entry")
    return float(entry["value"])


def estimate(text: str, count: Callable[[str], int], config: Dict[str, Any]) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        The tokens a text is expected to take in the model, the counted tokens times the measured margin, rounded up.

    Inputs:
        text (str): the text.
        count (Callable[[str], int]): the token counter.
        config (dict): token-count.json, for the margin.

    Outputs:
        tokens (int): the estimate.

    Raises:
        PreflightError: the margin is missing or not positive.
    --------------------------------------------------------------------------
    """
    return -int(-count(text) * _margin(config) // 1)


def fill_overhead(ctx: Any, item: dict, note: str, language: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The grader prompt of one item with an empty pages slot: what the prompt costs before any page is added.

    Inputs:
        ctx (StepContext): the step context, for the template and the levels.
        item (dict): the rubric item.
        note (str): the calibration note of the loop.
        language (str): the report language, a short code.

    Outputs:
        prompt (str): the filled template with `SECTIONS` empty.

    Raises:
        PromptError: the template and the values do not match.
    --------------------------------------------------------------------------
    """
    return fill(ctx.prompts[GRADE_PROMPT], {"ITEM": item_prompt_text(item), "SECTIONS": "", "LEVELS": str(ctx.levels),
                                             "LANGUAGE_OF_REPORT": language, "CALIBRATION_NOTE": note})


def page_limit(ctx: Any, rubric: dict, note: str, count: Callable[[str], int], config: Dict[str, Any],
               language: str = "en") -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        The tokens one page may take: the window, less the reply reserve, less the largest grader prompt without pages.

    Inputs:
        ctx (StepContext): window, reserve, prompts and levels.
        rubric (dict): the rubric, whose items give the prompts.
        note (str): the calibration note of the loop.
        count (Callable[[str], int]): the token counter.
        config (dict): token-count.json, for the margin.
        language (str): a short language code, only to fill the template.

    Outputs:
        limit (int): the tokens a single page may take.

    Raises:
        PreflightError: the prompt without pages already fills the window, or the margin is missing.
    --------------------------------------------------------------------------
    """
    if not rubric["items"]:
        raise PreflightError("the rubric has no item, so no prompt can be measured")
    overhead = max(estimate(fill_overhead(ctx, item, note, language), count, config) for item in rubric["items"])
    limit = ctx.window_tokens - ctx.reserve_tokens - overhead
    if limit <= 0:
        raise PreflightError(f"the grader prompt without pages ({overhead} tokens) and the reply reserve "
                             f"({ctx.reserve_tokens}) leave nothing of the window ({ctx.window_tokens})")
    return limit


def oversize_pages(report_id: str, pages: List[str], limit: int, count: Callable[[str], int],
                   config: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        List the pages of a report whose estimated tokens exceed the limit.

    Inputs:
        report_id (str): the report id.
        pages (List[str]): the page texts, page 1 first.
        limit (int): the tokens one page may take.
        count (Callable[[str], int]): the token counter.
        config (dict): token-count.json, for the margin.

    Outputs:
        found (List[dict]): `report_id`, `page` (1-based) and `tokens` of each page over the limit, in page order.

    Raises:
        PreflightError: the margin is missing.
    --------------------------------------------------------------------------
    """
    found = []
    for number, text in enumerate(pages, start=1):
        tokens = estimate(text, count, config)
        if tokens > limit:
            found.append({"report_id": report_id, "page": number, "tokens": tokens})
    return found


def largest_page(report_id: str, pages: List[str], count: Callable[[str], int],
                 config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The page of a report with the most estimated tokens, whether or not it fits.

    Inputs:
        report_id (str): the report id.
        pages (List[str]): the page texts.
        count (Callable[[str], int]): the token counter.
        config (dict): token-count.json, for the margin.

    Outputs:
        summary (dict | None): `report_id`, `page` and `tokens`, or None for a report with no page.

    Raises:
        PreflightError: the margin is missing.
    --------------------------------------------------------------------------
    """
    best: Optional[Dict[str, Any]] = None
    for number, text in enumerate(pages, start=1):
        tokens = estimate(text, count, config)
        if best is None or tokens > best["tokens"]:
            best = {"report_id": report_id, "page": number, "tokens": tokens}
    return best


def check_reports(work_dir: Path, report_ids: List[str], ctx: Any, rubric: dict, note: str, language: str,
                  count: Callable[[str], int], config: Dict[str, Any]) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Check every page of the given reports against the page limit of the grader prompt.

    Details:
        A report whose pages folder is missing is left to the run, which already refuses it by name.

    Inputs:
        work_dir (Path): the work folder, holding `<report id>/pages`.
        report_ids (List[str]): the reports to check.
        ctx (StepContext): window, reserve, prompts and levels.
        rubric (dict): the rubric.
        note (str): the calibration note of the loop.
        language (str): a short language code, only to fill the template.
        count (Callable[[str], int]): the token counter.
        config (dict): token-count.json, for the margin.

    Outputs:
        result (dict): `limit`, `pages` (pages checked), `largest` (the biggest page, or None) and `oversize`.

    Raises:
        PreflightError: the limit cannot be computed.
    --------------------------------------------------------------------------
    """
    limit = page_limit(ctx, rubric, note, count, config, language)
    oversize: List[Dict[str, Any]] = []
    largest: Optional[Dict[str, Any]] = None
    total = 0
    for report_id in report_ids:
        try:
            pages = read_pages(work_dir, report_id)
        except PromptError:
            continue
        total += len(pages)
        oversize += oversize_pages(report_id, pages, limit, count, config)
        biggest = largest_page(report_id, pages, count, config)
        if biggest is not None and (largest is None or biggest["tokens"] > largest["tokens"]):
            largest = biggest
    return {"limit": limit, "pages": total, "largest": largest, "oversize": oversize}


def refusal_message(found: List[Dict[str, Any]], limit: int, window: int, shown: int = 5) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The sentence a refused run prints: which pages, how large, the limit, and the likely cause.

    Inputs:
        found (List[dict]): the pages over the limit, from oversize_pages.
        limit (int): the tokens one page may take.
        window (int): the context window, for the reader.
        shown (int): how many pages are named before the rest is counted.

    Outputs:
        message (str): ids and numbers only.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    named = ", ".join(f"{f['report_id']} page {f['page']} ({f['tokens']} tokens)" for f in found[:shown])
    more = f" and {len(found) - shown} more" if len(found) > shown else ""
    return (f"a page is larger than the context window allows: {named}{more}; the limit for one page is {limit} "
            f"tokens (window {window}, estimated). Such a page is almost always badly converted (a table whose merged "
            f"cells were copied, a repeated block), and it cannot be skipped or cut without leaving out what the "
            f"student wrote. Nothing was graded: fix the page text of the report, then run again")
