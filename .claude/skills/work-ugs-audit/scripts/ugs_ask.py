# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
ugs_ask - ask a model one question until the answer is valid or the attempts are used (Issue #126, plan 44).

One loop shared by the steps that put a question with a forced schema (the equation step, the technical review): a retryable
refusal is asked again, an answer the validator refuses is asked again with the fault named, an unretryable refusal
propagates, and a model that never answered raises its last refusal (R8, R10). Stage: any step with a question.
"""

from typing import Any, Callable, List, Optional, Tuple

from ugs_bridge import NotRun
from ugs_text import StepContext


# What a retry says after an answer that could not be read as JSON (measured 2026-12-12: a vision answer ran to the reply reserve
# and every retry of the same prompt did the same).
UNREADABLE_NOTE = ("\n\nYour previous answer could not be read as JSON, it was cut or malformed. Answer again with the one JSON object "
                   "only, every text in it short.")


def ask(call: Callable, prompt: str, schema: dict, images: Optional[List[str]], ctx: StepContext,
        validate: Callable[[Any], Tuple[Any, Optional[str]]], retries: Optional[int] = None) -> Optional[Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Ask one question until the answer is valid or the attempts are used.

    Details:
        The attempts are `retries + 1`, by default ctx.grade_retries + 1. A retryable refusal is asked again. An invalid
        answer is asked again with the fault appended to the prompt. After the attempts a model that never answered raises
        its last refusal and one that answered only invalid things gives None.

    Inputs:
        call (Callable): call(prompt, schema, images=None) -> dict.
        prompt (str): the prompt.
        schema (dict): the schema of the answer.
        images (List[str] | None): the image paths sent with the prompt.
        ctx (StepContext): grade_retries is read when `retries` is None.
        validate (Callable): validate(answer) -> (value, None) when valid, (None, a fault sentence) when not.
        retries (int | None): the number of asks again; None reads ctx.grade_retries.

    Outputs:
        Any | None: the validated value, None when no valid answer came.

    Raises:
        NotRun: a refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    attempts = (ctx.grade_retries if retries is None else retries) + 1
    note = ""
    last: Optional[NotRun] = None
    answered = False
    for _attempt in range(attempts):
        try:
            answer = call(prompt + note, schema, images=images) if images is not None else call(prompt + note, schema)
        except NotRun as error:
            if not error.retryable:
                raise
            last = error
            if error.kind == "unparsable":  # the bridge is seeded, so the same prompt gives the same cut answer again
                note = UNREADABLE_NOTE
            elif error.kind == "invalid":
                # Same reason, measured 2026-12-18 on a real page: the bridge refused one answer three times. Its reason holds
                # schema paths and types only (never reply text), so it can go back to the model as the fault.
                note = f"\n\nYour previous answer was refused: {error.reason}. Answer again."
            continue
        answered = True
        value, fault = validate(answer)
        if fault is None:
            return value
        note = f"\n\nYour previous answer was refused: {fault}. Answer again."
    if not answered and last is not None:
        raise last
    return None


def ask_usable(call: Callable, prompt: str, schema: dict, images: Optional[List[str]], ctx: Optional[StepContext],
               validate: Callable[[Any], Tuple[Any, Optional[str]]], retries: Optional[int] = None) -> Optional[Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Ask one question of a page-level check: the answer when it is valid, None when the model gave nothing usable.

    Details:
        Same loop as `ask`. The difference is the end: a retryable refusal repeated until the attempts are used (the bridge
        refused the schema every time, the reply was cut every time, the call timed out every time) gives None here, as an
        invalid answer does, so the check names the page it could not settle and goes on. Measured 2026-12-18 on a real
        report: one page the bridge refused three times stopped the whole batch, and every resume repeated it, the bridge
        being seeded. A refusal that is not retryable (the server is gone, no model adopted) still propagates.

    Inputs:
        call, prompt, schema, images, ctx, validate, retries: as `ask`.

    Outputs:
        Any | None: the validated value, None when no usable answer came.

    Raises:
        NotRun: a refusal that is not retryable.
    --------------------------------------------------------------------------
    """
    try:
        return ask(call, prompt, schema, images, ctx, validate, retries=retries)
    except NotRun as error:
        if not error.retryable:
            raise
        return None
