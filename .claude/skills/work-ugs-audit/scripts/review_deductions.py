# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
review_deductions - the deduction rule of the technical review as a pure function (Issue #126, plan 44 Task 3, owner
2026-12-07).

An evident error found by the review takes points off the item, even when the grid does not name it. A problem is charged
to one element of the item, and each problem takes `penalty_share` (20 percent) of the VALUE of that element, the value being
the maximum of the item divided by its number of elements. An element cannot go below 0: it loses at most what it still
has. The owner's example: an item out of 4 with two elements of 2 points, one problem takes 0.4, five take the whole 2 and
that element is 0 out of 2, the other is untouched. Decimal arithmetic, no model, no clock: the same result on every run.
Stage: grading (ugs_review, ugs_grade) and the recomputation of the totals (grade_total).
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Sequence


class DeductionError(ValueError):
    """Raised when a problem is charged to an element the item lacks, or an input is not usable."""


def _decimal(value: Any, name: str) -> Decimal:
    """
    Purpose: Read a number as an exact Decimal, from its text so a float never adds noise.
    Inputs:
        value (Any): an int, a float, a Decimal or a numeric text.
        name (str): what the value is, for the message.
    Outputs:
        Decimal: the value.
    Raises:
        DeductionError: the value is not a finite number.
    """
    try:
        number = Decimal(str(value))
    except Exception as exc:  # noqa: BLE001 - decimal raises InvalidOperation, a subclass of ArithmeticError
        raise DeductionError(f"{name} is not a number") from exc
    if not number.is_finite():
        raise DeductionError(f"{name} is not a finite number")
    return number


def element_value(item_max: Any, element_count: int) -> Decimal:
    """
    Purpose: Give the value in points of one element: the maximum of the item shared equally between its elements.
    Inputs:
        item_max (Any): the maximum of the item, in points.
        element_count (int): the number of elements of the item, at least 1.
    Outputs:
        Decimal: the value of one element.
    Raises:
        DeductionError: the maximum is negative or there is no element.
    """
    maximum = _decimal(item_max, "the maximum of the item")
    if element_count < 1 or maximum < 0:
        raise DeductionError("an item needs at least one element and a maximum of 0 or more")
    return maximum / element_count


def deduct(item_max: Any, elements: Sequence[Dict[str, Any]], problems: Sequence[Dict[str, Any]], penalty_share: Any,
           step: Any) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Apply the problems of the review to an item: the points each element loses and the score of the item after.

    Details:
        Each element is worth item_max / number of elements. It holds `credit` of that value (1 present, the partial
        weight for a partial element, 0 absent). A problem takes penalty_share of the VALUE, so an element at 0 loses
        nothing, and one with less than a problem's worth loses what it has. Each deduction is rounded half up to `step`
        (the grade step), so the sum is exact and reproducible.

    Inputs:
        item_max (Any): the maximum of the item, in points.
        elements (Sequence[dict]): the elements of the item, each {"id": text, "credit": 0 to 1}.
        problems (Sequence[dict]): the confirmed problems, each {"element": id of an element of the item}; other keys
            (place, comment) are carried by the caller, not read here.
        penalty_share (Any): the share of an element's value one problem takes (review.penalty_share_per_problem, 0.2).
        step (Any): the rounding step of the points (grade.score_step, 0.001).

    Outputs:
        dict: `score_before`, `score_after`, `points` (the total taken) and `deductions`, one per element charged, in the
        order of the elements: {element, problems, requested, points} where `requested` is what the problems asked
        and `points` what the element could give. Values are Decimal.

    Raises:
        DeductionError: a problem names an element the item lacks, an element id is repeated, a credit is outside 0 to 1,
            or a number is not usable.
    --------------------------------------------------------------------------
    """
    share, quantum = _decimal(penalty_share, "the penalty share"), _decimal(step, "the step")
    if share < 0 or quantum <= 0:
        raise DeductionError("the penalty share must be 0 or more and the step above 0")
    value = element_value(item_max, len(elements))
    ids = [element.get("id") for element in elements]
    if len(set(ids)) != len(ids):
        raise DeductionError("two elements of the item have the same id")
    credits: Dict[str, Decimal] = {}
    for element in elements:
        credit = _decimal(element.get("credit"), f"the credit of element {element.get('id')}")
        if not Decimal(0) <= credit <= Decimal(1):
            raise DeductionError(f"the credit of element {element.get('id')} is outside 0 to 1")
        credits[element["id"]] = credit
    counts: Dict[str, int] = {}
    for problem in problems:
        target = problem.get("element")
        if target not in credits:
            raise DeductionError(f"a problem is charged to element {target!r}, which the item does not have")
        counts[target] = counts.get(target, 0) + 1
    deductions: List[Dict[str, Any]] = []
    total = Decimal(0)
    before = sum((value * credit for credit in credits.values()), Decimal(0)).quantize(quantum, rounding=ROUND_HALF_UP)
    for element_id in ids:
        if element_id not in counts:
            continue
        have = (value * credits[element_id]).quantize(quantum, rounding=ROUND_HALF_UP)
        requested = (counts[element_id] * share * value).quantize(quantum, rounding=ROUND_HALF_UP)
        taken = min(have, requested)
        deductions.append({"element": element_id, "problems": counts[element_id], "requested": requested, "points": taken})
        total += taken
    return {"score_before": before, "score_after": before - total, "points": total, "deductions": deductions}
