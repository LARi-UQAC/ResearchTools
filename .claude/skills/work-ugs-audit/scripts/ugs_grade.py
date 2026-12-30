# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

"""
Purpose: Grade rubric items using local models.

The model names, for each rubric item, the elements the item requires and a verdict on each (present, partial or
absent). The code computes the level from those verdicts (grade_levels.json) and the points from the level.
"""

import copy
import json
import math
import re
import sys
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# Add loop-engineer and its scripts to path
_LOOP_ENGINEER_ROOT = Path(__file__).resolve().parent.parent.parent / "loop-engineer"
_LOOP_ENGINEER_SCRIPTS = _LOOP_ENGINEER_ROOT / "scripts"
for _p in (_LOOP_ENGINEER_SCRIPTS, _LOOP_ENGINEER_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from ugs_text import PromptError, StepContext, fill, page_blocks, prompt_section, select_pages
from ugs_events import page_range
from ugs_bridge import NotRun
from ugs_config import default_path
from rubric_split import item_prompt_text
from rubric_check import validate, RubricError
from pdf_annotate import normalize
import quote_match
import reference_table
import ugs_sections
import crossref_checks
import parallel_units

# The one table of validation codes (R5). A code is snake_case, at most 30 characters, never report text.
# A quote that no tier verifies is no longer an item refusal (review round 2, item 2): it makes its element partial.
GRADE_CODES = (
    "ok",
    "evidence_missing",
    "elements_missing",
    "elements_too_few",
    "unknown_status",
    "unparsable_answer",
    "schema_invalid",
    "no_fit",
    "over_budget",
    "timeout",
    "not_applicable_not_allowed",
    "not_applicable_with_score",
    "elements_mismatch",
    "comment_scope",
    "elements_few",
    "evidence_weak",
)

# The codes whose record is rated and keeps its points: ok, elements_few (rated), and evidence_weak (rated after every
# attempt left no verified quote: the unverified elements are already counted down, and the owner wants no blocked
# item, 2026-12-07).
SOFT_OK_CODES = ("ok", "elements_few", "evidence_weak")

# The tier name of an element judged by script instead of by a quote (reference_table).
SCRIPT_TIER = "script"

# The soft codes whose record is still flagged for the professor's check.
FLAGGED_SOFT_CODES = ("evidence_weak",)

# The refusals asked again with a template of the prompts folder: each code names its section of
# retry_grade_item.md, in the report language.
RETRY_SECTION_BY_CODE = {
    "elements_missing": "elements",
    "elements_too_few": "elements",
    "elements_mismatch": "mismatch",
    "evidence_missing": "evidence",
    "not_applicable_not_allowed": "not_applicable",
    "not_applicable_with_score": "not_applicable",
    "comment_scope": "comment",
    "elements_few": "few",
}

# The credit of a verdict in the points (owner, 2026-11-27): present 1, partial the partial weight, absent 0.
CREDIT_FULL = Decimal(1)
COMMENT_OPENINGS_KEY = "grade.comment_forbidden_openings"

# The bridge's retryable refusals carry no answer at all; each maps to the code the record reports.
NO_ANSWER_CODES = {
    "unparsable": "unparsable_answer",
    "invalid": "schema_invalid",
    "timeout": "timeout",
}

# The verdicts the model may give an element of the rubric item.
VERDICTS = ("present", "partial", "absent")
PRESENT_VERDICTS = ("present", "partial")

# The fractions, the partial weight and the bands live in assets/grade_levels.json (R0, R4); no code holds a number.
GRADE_LEVELS_FILE = Path(__file__).resolve().parent.parent / "assets" / "grade_levels.json"
GRADE_STEP_KEY = "grade.score_step"
UNVERIFIED_KEY = "grade.unverified_present_counts_as"
EXCEPTIONAL_LEVEL = "exemplary"
FULL_LEVEL = "complete_correct"
ABSENT_LEVEL = "absent"


@dataclass(frozen=True)
class GradeScale:
    """
    Purpose: The level scale of grade_levels.json: the fraction of each level, the weight of a partial element and the
        bands, highest first, that map the share of present elements to a level.
    """

    fractions: Dict[str, Decimal]
    partial_weight: Decimal
    bands: Tuple[Tuple[Decimal, str], ...]


def _config_value(raw: Any, key: str, path: Path) -> Any:
    """
    Purpose: Read the value of one keyed entry of the levels file, a named error when it is missing (R3).
    Inputs:
        raw: Any - The parsed JSON document.
        key: str - The entry name.
        path: Path - The file, for the message.
    Outputs:
        Any - The value of the entry.
    Raises:
        ValueError: If the entry or its value is missing.
    """
    entry = raw.get(key) if isinstance(raw, dict) else None
    if not isinstance(entry, dict) or "value" not in entry:
        raise ValueError(f"missing key '{key}' in {path}")
    return entry["value"]


def _ratio(value: Any, name: str, path: Path) -> Decimal:
    """
    Purpose: Check that a value is a number from 0 to 1 and give it exactly.
    Inputs:
        value: Any - The value read from the file.
        name: str - The name, for the message.
        path: Path - The file, for the message.
    Outputs:
        Decimal - The value.
    Raises:
        ValueError: If the value is not a number from 0 to 1.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise ValueError(f"'{name}' must be a number from 0 to 1 in {path}")
    return Decimal(str(value))


def load_grade_scale(path: Path = GRADE_LEVELS_FILE) -> GradeScale:
    """
    Purpose: Read the level scale from grade_levels.json (plan 25; review rounds 1 and 2).
    Inputs:
        path: Path - The levels file, the shipped one by default.
    Outputs:
        GradeScale - The fractions, the partial weight and the bands, highest first.
    Raises:
        ValueError: If the file is unreadable or incomplete, a band names no level, or the last band does not reach
            a share of 0 (R3).
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    levels = raw.get("levels") if isinstance(raw, dict) else None
    if not isinstance(levels, dict) or not levels:
        raise ValueError(f"no 'levels' object in {path}")
    fractions = {name: _ratio(entry.get("fraction") if isinstance(entry, dict) else None,
                              f"levels.{name}.fraction", path)
                 for name, entry in levels.items()}
    partial_weight = _ratio(_config_value(raw, "partial_weight", path), "partial_weight", path)
    block = raw.get("bands") if isinstance(raw, dict) else None
    rows = block.get("list") if isinstance(block, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"no 'bands.list' in {path}")
    bands = []
    for row in rows:
        if not isinstance(row, dict) or row.get("level") not in fractions:
            raise ValueError(f"a band of 'bands.list' names no known level in {path}")
        bands.append((_ratio(row.get("min_share"), "bands.list.min_share", path), row["level"]))
    bands.sort(key=lambda band: band[0], reverse=True)
    if bands[-1][0] != 0:
        raise ValueError(f"the last band of 'bands.list' must have min_share 0 in {path}")
    return GradeScale(fractions=fractions, partial_weight=partial_weight, bands=tuple(bands))


def load_grade_levels(path: Path = GRADE_LEVELS_FILE) -> Dict[str, Decimal]:
    """
    Purpose: Give the fraction of each level of grade_levels.json (the points are fraction times maximum).
    Inputs:
        path: Path - The levels file, the shipped one by default.
    Outputs:
        Dict[str, Decimal] - The fraction of each level name, exact.
    Raises:
        ValueError: As load_grade_scale.
    """
    return load_grade_scale(path).fractions


def read_grade_step(path: Path) -> Decimal:
    """
    Purpose: Read the rounding step of the points from the configuration (plan 25, Task 1).
    Inputs:
        path: Path - The configuration JSON, normally ugs_config.default_path().
    Outputs:
        Decimal - The step in points, exact and positive.
    Raises:
        ValueError: If the file is unreadable, the key is absent or the value is not a positive number (R3).
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    entry = raw.get(GRADE_STEP_KEY) if isinstance(raw, dict) else None
    if not isinstance(entry, dict) or "value" not in entry:
        raise ValueError(f"missing key '{GRADE_STEP_KEY}' in {path}")
    value = entry["value"]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ValueError(f"'{GRADE_STEP_KEY}' must be a positive number in {path}")
    return Decimal(str(value))


@lru_cache(maxsize=None)
def _configured_step() -> Decimal:
    """
    Purpose: Read grade.score_step of the UGS configuration once per process, for the comparisons made item after item.
    Inputs:
        None.
    Outputs:
        Decimal - The score step in points.
    Raises:
        ValueError: As read_grade_step. A failure is not cached, so a repaired file is read on the next call.
    """
    return read_grade_step(default_path())


def verdict_key(record: dict, step: Optional[Decimal] = None) -> Tuple[int, Tuple[str, ...]]:
    """
    Purpose: Reduce a grade record to what a revision or an arbitration can change, so two records compare equal exactly when
        neither the score (to the score step) nor any verdict differs (code review 2026-12-18: this was written twice, with
        the rounding as a literal).
    Inputs:
        record: dict - A grade record with `score` and `elements` (each with `effective`, else `verdict`).
        step: Decimal | None - The score step in points; None reads grade.score_step of the UGS configuration.
    Outputs:
        tuple - (the score in whole steps, the sorted verdicts of the elements).
    Raises:
        ValueError: As read_grade_step, when step is None and the configuration has no valid score step.
    """
    step = _configured_step() if step is None else step
    score = Decimal(str(record.get("score") or 0))
    verdicts = (str(element.get("effective", element.get("verdict"))) for element in record.get("elements") or [])
    return int((score / step).to_integral_value(rounding=ROUND_HALF_UP)), tuple(sorted(verdicts))


def read_max_elements(path: Path) -> int:
    """
    Purpose: Read the cap on the elements verified in one item (review round 2, item 3, grade.max_elements).
    Inputs:
        path: Path - The configuration JSON.
    Outputs:
        int - A positive whole number of elements.
    Raises:
        ValueError: If the file is unreadable, the key is absent or the value is not a positive whole number (R3).
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    entry = raw.get("grade.max_elements") if isinstance(raw, dict) else None
    if not isinstance(entry, dict) or "value" not in entry:
        raise ValueError(f"missing key 'grade.max_elements' in {path}")
    value = entry["value"]
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"'grade.max_elements' must be a positive whole number in {path}")
    return value


def read_unverified_as(path: Path) -> str:
    """
    Purpose: Read the verdict an element marked present takes when no tier verifies its quote (review round 2, item 2).
    Inputs:
        path: Path - The configuration JSON, normally ugs_config.default_path().
    Outputs:
        str - "partial" or "absent".
    Raises:
        ValueError: If the file is unreadable, the key is absent or its value is not partial or absent (R3).
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    entry = raw.get(UNVERIFIED_KEY) if isinstance(raw, dict) else None
    if not isinstance(entry, dict) or "value" not in entry:
        raise ValueError(f"missing key '{UNVERIFIED_KEY}' in {path}")
    if entry["value"] not in ("partial", "absent"):
        raise ValueError(f"'{UNVERIFIED_KEY}' must be partial or absent in {path}")
    return entry["value"]


def points_for_level(level: str, max_points: Any, fractions: Dict[str, Decimal], step: Decimal) -> float:
    """
    Purpose: Give the points of a level: its fraction times the maximum, rounded to the nearest multiple of the step
        (a tie going up), and never above the maximum (review round 1, decision 3).
    Inputs:
        level: str - A key of fractions.
        max_points: Any - The maximum of the item, a number.
        fractions: Dict[str, Decimal] - The fraction of each level, from load_grade_levels.
        step: Decimal - The rounding step, from read_grade_step.
    Outputs:
        float - The points, from 0 to the maximum.
    Raises:
        KeyError: If the level is not in fractions.
    """
    maximum = Decimal(str(max_points))
    value = min(fractions[level] * maximum, maximum)
    units = (value / step).to_integral_value(rounding=ROUND_HALF_UP)
    return min(float(units * step), float(maximum))


def _credit(verdict: Any, scale: GradeScale) -> Decimal:
    """
    Purpose: Give the credit of one effective verdict: present 1, partial the partial weight, absent or unknown 0.
    Inputs:
        verdict: Any - The effective verdict of an element.
        scale: GradeScale - The partial weight.
    Outputs:
        Decimal - The credit, from 0 to 1.
    Raises:
        None.
    """
    if verdict == "present":
        return CREDIT_FULL
    if verdict == "partial":
        return scale.partial_weight
    return Decimal(0)


def points_for_elements(elements: List[dict], max_points: Any, scale: GradeScale, step: Decimal) -> Decimal:
    """
    Purpose: Give the points of an item from its elements (owner, 2026-11-27): the maximum times the sum of the element
        credits over the number of elements, rounded to the nearest multiple of the step, a tie going up.
    Inputs:
        elements: List[dict] - The prepared elements, each with its effective verdict.
        max_points: Any - The maximum of the item.
        scale: GradeScale - The partial weight.
        step: Decimal - The rounding step, from read_grade_step.
    Outputs:
        Decimal - The points, from 0 to the maximum; zero when there is no element.
    Raises:
        None.
    """
    if not elements:
        return Decimal(0)
    maximum = Decimal(str(max_points))
    credit = sum(_credit(entry.get("effective"), scale) for entry in elements)
    value = min(maximum * credit / len(elements), maximum)
    units = (value / step).to_integral_value(rounding=ROUND_HALF_UP)
    return min(units * step, maximum)


def note_from_verdicts(verdicts: List[str], max_points: Any, scale: Optional[GradeScale] = None,
                       step: Optional[Decimal] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The note and the level an item gets from a list of element verdicts, with the scale, the partial weight and the
        rounding of the corrector. The auditor gives its verdicts and never a score: its note comes from here.

    Inputs:
        verdicts (List[str]): one verdict per element, each present, partial or absent.
        max_points (Any): the maximum of the item.
        scale (GradeScale | None): the level scale; the shipped one when None.
        step (Decimal | None): the rounding step; the configured one when None.

    Outputs:
        note (dict): `score` (float, from 0 to the maximum) and `level` (a level name of grade_levels.json).

    Raises:
        ValueError: a verdict is not present, partial or absent, or the scale or the step cannot be read (R3).
    --------------------------------------------------------------------------
    """
    if any(verdict not in VERDICTS for verdict in verdicts):
        raise ValueError("a verdict must be present, partial or absent")
    scale = load_grade_scale() if scale is None else scale
    step = read_grade_settings()["step"] if step is None else step
    elements = [{"effective": verdict, "verdict": verdict} for verdict in verdicts]
    return {"score": float(points_for_elements(elements, max_points, scale, step)),
            "level": level_for_elements(elements, False, scale)}


def element_losses(elements: List[dict], max_points: Any, scale: GradeScale) -> List[dict]:
    """
    Purpose: Name every element that cost points, with the points it cost (owner, 2026-11-27: the comment names each
        lost fraction). An element marked present whose quote no tier verified is listed as its partial verdict with
        unverified set, so the student sees why it cost.
    Inputs:
        elements: List[dict] - The prepared elements, each with its id, element text, verdict and effective verdict.
        max_points: Any - The maximum of the item.
        scale: GradeScale - The partial weight.
    Outputs:
        List[dict] - One entry per element that is not present: id, text, verdict (the effective one), lost (points)
            and unverified (bool). Empty when every element is present.
    Raises:
        None.
    """
    if not elements:
        return []
    maximum = Decimal(str(max_points))
    losses = []
    for entry in elements:
        effective = entry.get("effective")
        if effective == "present":
            continue
        lost = maximum * (CREDIT_FULL - _credit(effective, scale)) / len(elements)
        losses.append({"id": entry.get("id"), "text": entry.get("element"), "verdict": effective,
                       "lost": float(lost),
                       "unverified": entry.get("verdict") in PRESENT_VERDICTS and not entry.get("verified")})
    return losses


def count_verdicts(elements: List[dict]) -> Dict[str, int]:
    """
    Purpose: Count the effective verdicts of an item's elements: an element marked present whose quote no tier verified
        counts as the unverified verdict (review round 2, item 2); an element never checked keeps its verdict.
    Inputs:
        elements: List[dict] - The elements of an answer.
    Outputs:
        Dict[str, int] - The count of each verdict, zero when none.
    Raises:
        None.
    """
    counts = {verdict: 0 for verdict in VERDICTS}
    for element in elements:
        if isinstance(element, dict):
            verdict = element.get("effective", element.get("verdict"))
            if verdict in counts:
                counts[verdict] += 1
    return counts


def element_summary(elements: Any) -> Optional[str]:
    """
    Purpose: Give the element summary kept in a grade record as model_score (review round 1, decision 6): the count
        of each effective verdict, as text. None when the answer names no elements.
    Inputs:
        elements: Any - The elements of an answer.
    Outputs:
        Optional[str] - The summary text, or None.
    Raises:
        None.
    """
    if not isinstance(elements, list):
        return None
    counts = count_verdicts(elements)
    return "present %d, partial %d, absent %d" % (counts["present"], counts["partial"], counts["absent"])


def level_for_elements(elements: List[dict], exceptional: bool, scale: GradeScale) -> str:
    """
    Purpose: Compute the level of an item from its effective element verdicts (review rounds 1 and 2): exemplary only
        when the claim holds (decided by the caller), complete_correct when every element is present and verified,
        absent when none is present or partial, else the first band the share of present elements reaches.
    Inputs:
        elements: List[dict] - The elements of the answer, with their effective verdicts.
        exceptional: bool - The claim of an exceptional report, already checked against the verified elements.
        scale: GradeScale - The bands and the partial weight.
    Outputs:
        str - A level name of grade_levels.json.
    Raises:
        None.
    """
    if exceptional:
        return EXCEPTIONAL_LEVEL
    counts = count_verdicts(elements)
    total = len(elements)
    if total == 0 or (counts["present"] == 0 and counts["partial"] == 0):
        return ABSENT_LEVEL
    if counts["present"] == total:
        return FULL_LEVEL
    share = (Decimal(counts["present"]) + scale.partial_weight * counts["partial"]) / total
    for min_share, level in scale.bands:
        if share >= min_share:
            return level
    return ABSENT_LEVEL


def _ids_match(elements: List[Any], rubric: List[dict]) -> bool:
    """
    Purpose: Tell whether the answer names exactly the element ids of the rubric item, each once (owner, 2026-11-27).
    Inputs:
        elements: List[Any] - The elements of the answer, as the model gave them.
        rubric: List[dict] - The rubric elements, each with its id.
    Outputs:
        bool - True when the sets of ids are equal and no id is repeated.
    Raises:
        None.
    """
    given = [entry.get("id") if isinstance(entry, dict) else None for entry in elements]
    wanted = [ref["id"] for ref in rubric]
    return len(given) == len(wanted) and sorted(given, key=str) == sorted(wanted, key=str)


def _elements_are_list_of_objects(elements: Any) -> bool:
    """
    Purpose: Tell whether an answer's elements are a non-empty list of objects, before any verdict is read.
    Inputs:
        elements: Any - The elements of an answer.
    Outputs:
        bool - True for a non-empty list in which every entry is an object.
    Raises:
        None.
    """
    return isinstance(elements, list) and bool(elements) and all(isinstance(entry, dict) for entry in elements)


def read_grade_settings(path: Path = None) -> Dict[str, Any]:
    """
    Purpose: Read every setting the grader needs from the configuration: the quote settings (quote_match), the
        verdict of an unverified present element, and the rounding step.
    Inputs:
        path: Path - The configuration JSON; None reads ugs_config.default_path().
    Outputs:
        dict - quote (the quote settings), unverified_as and step.
    Raises:
        ValueError: As the readers, each naming its key and file (R3).
    """
    config = default_path() if path is None else Path(path)
    return {"quote": quote_match.read_quote_settings(config), "unverified_as": read_unverified_as(config),
            "step": read_grade_step(config), "max_elements": read_max_elements(config),
            "comment_openings": read_comment_openings(config),
            "min_model_elements": read_min_model_elements(config)}


def read_min_model_elements(path: Path) -> int:
    """
    Purpose: Read the fewest elements a model-named item must name (review round 1, finding 7, grade.min_model_elements).
    Inputs:
        path: Path - The configuration JSON, normally ugs_config.default_path().
    Outputs:
        int - A positive whole number.
    Raises:
        ValueError: If the file is unreadable, the key is absent or the value is not a positive whole number (R3).
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    entry = raw.get("grade.min_model_elements") if isinstance(raw, dict) else None
    if not isinstance(entry, dict) or "value" not in entry:
        raise ValueError(f"missing key 'grade.min_model_elements' in {path}")
    value = entry["value"]
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"'grade.min_model_elements' must be a positive whole number in {path}")
    return value


def read_comment_openings(path: Path) -> List[str]:
    """
    Purpose: Read the openings a comment may not start with: a comment on the whole report instead of its section
        (owner, 2026-11-27), case-folded at the time of the check.
    Inputs:
        path: Path - The configuration JSON, normally ugs_config.default_path().
    Outputs:
        List[str] - The forbidden openings, case-folded, non-empty.
    Raises:
        ValueError: If the file is unreadable, the key is absent or the value is not a non-empty list of text (R3).
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    entry = raw.get(COMMENT_OPENINGS_KEY) if isinstance(raw, dict) else None
    if not isinstance(entry, dict) or "value" not in entry:
        raise ValueError(f"missing key '{COMMENT_OPENINGS_KEY}' in {path}")
    value = entry["value"]
    if not isinstance(value, list) or not value or not all(isinstance(text, str) and text.strip() for text in value):
        raise ValueError(f"'{COMMENT_OPENINGS_KEY}' must be a non-empty list of text in {path}")
    return [text.strip().casefold() for text in value]


def opens_forbidden(comment: Any, openings: List[str]) -> bool:
    """
    Purpose: Tell whether a comment opens on a forbidden opening, compared case-folded on its first words.
    Inputs:
        comment: Any - The comment of an answer; a non-text value never opens anything.
        openings: List[str] - The forbidden openings, case-folded.
    Outputs:
        bool - True when the comment starts with one of the openings.
    Raises:
        None.
    """
    if not isinstance(comment, str):
        return False
    # Review round 1, finding 9: leading punctuation, quotes, guillemets and Markdown emphasis are stripped, then the
    # opening must be a whole word ("The reported" does not open with "the report").
    head = " ".join(comment.split()).casefold().lstrip(" \t*_#>\"'«»“”‘’([{-")
    return any(re.match(re.escape(opening) + r"(?!\w)", head) for opening in openings)


# The keys of a rated answer that only the code computes (review round 1, security): the model's values are never kept.
MODEL_DERIVED_KEYS = ("level", "score", "evidence")


def _name_key(name: Any) -> str:
    """
    Purpose: Give the key of an element name, for the deduplication of repeated elements (review round 2, item 6).
    Inputs:
        name: Any - The element name as the model gave it.
    Outputs:
        str - The name in lower case with its spaces collapsed; empty for a name that is not text.
    Raises:
        None.
    """
    return " ".join(name.split()).casefold() if isinstance(name, str) else ""


def prepare_elements(elements: List[dict], pages: List[str], settings: Dict[str, Any],
                     unverified_as: str, max_elements: int, by_id: bool = False) -> Tuple[List[dict], int]:
    """
    Purpose: Verify each present or partial element's quote and give every element its effective verdict (review
        round 2, items 1 and 2). A repeated element name is counted once (item 6).
    Details: A present element whose quote no tier verifies takes the verdict unverified_as in the level. The verified
        page and tier replace the named ones, and page_corrected says the match is not on the named page.
    Inputs:
        elements: List[dict] - The elements of the answer, as the model gave them.
        pages: List[str] - The page texts of the report.
        settings: dict - The quote settings, from read_quote_settings.
        unverified_as: str - "partial" or "absent".
        max_elements: int - The most elements verified in one item (grade.max_elements); the rest are ignored.
    Outputs:
        Tuple[List[dict], int] - The verified elements (at most max_elements), and the number ignored beyond the cap.
            Each entry: element, verdict, effective, verified, tier, page, page_corrected,
            tiers_tried and quote; a present or partial entry also carries quote_words (the accent-folded word
            count of its quote), quote_chars (its length) and quote_short (the word count is under
            settings["min_words"], plan 31).
    Raises:
        None.
    """
    distinct: List[dict] = []
    seen = set()
    for element in elements:
        # Review round 1, finding 5: rubric elements are one per id, so two identical checklist lines are two elements.
        key = element.get("id") if by_id else _name_key(element.get("element"))
        if key in seen:
            continue
        seen.add(key)
        distinct.append(element)
    # Review round 2, item 3: the elements beyond the cap are ignored and counted, never verified.
    kept = distinct[:max_elements]
    prepared: List[dict] = []
    for element in kept:
        verdict = element.get("verdict")
        entry = {"id": element.get("id"), "element": element.get("element"), "verdict": verdict,
                 "page": element.get("page"),
                 "quote": element.get("quote"), "verified": False, "tier": None, "page_corrected": False,
                 "tiers_tried": []}
        if element.get("script"):
            # 2026-12-08: a verdict given by script (reference_table) is a count over the whole report. It has no
            # quote to verify and no floor to meet; it is verified by construction.
            entry.update(verified=True, tier=SCRIPT_TIER, script=True, quote=None, page=None,
                         quote_words=0, quote_chars=0, quote_short=False)
        elif verdict in PRESENT_VERDICTS:
            # Plan 31, Task 1: the word count of the quote, accent-folded, so the check can refuse an answer whose
            # present or partial element carries a quote under grade.quote_min_words. Absent elements carry no quote,
            # so their count is 0 and never checked.
            quote_value = element.get("quote")
            entry["quote_words"] = words = quote_match.word_count(quote_value)
            entry["quote_chars"] = len(quote_value) if isinstance(quote_value, str) else 0
            # Plan 31, Task 1: the floor of grade.quote_min_words words, decided at preparation so the check needs
            # no settings of its own (a word count is not a character count; the schema cannot express it).
            entry["quote_short"] = words < settings["min_words"]
            found = quote_match.verify_element(element.get("quote"), element.get("page"), pages, settings)
            entry.update(verified=found["verified"], tier=found["tier"], tiers_tried=found["tiers_tried"],
                         page_corrected=found["page_corrected"])
            if found["verified"]:
                entry["page"] = found["page"]
        # An unverified present element takes unverified_as (review round 2, item 2); an unverified partial is absent
        # (review round 2 security, item 1): no credit is given for a quote that no tier verifies.
        if verdict == "present" and not entry["verified"]:
            entry["effective"] = unverified_as
        elif verdict == "partial" and not entry["verified"]:
            entry["effective"] = "absent"
        else:
            entry["effective"] = verdict
        prepared.append(entry)
    return prepared, len(distinct) - len(kept)


def checklist_count(item: dict) -> int:
    """
    Purpose: Give the number of elements the rubric item asks for, from its checklist or else its criteria (review
        round 2, item 6). Repeated entries count once.
    Inputs:
        item: dict - The rubric item.
    Outputs:
        int - The number of distinct checklist (or criteria) entries, zero when there are none.
    Raises:
        None.
    """
    for key in ("checklist", "criteria"):
        entries = item.get(key)
        if isinstance(entries, list) and entries:
            return len({_name_key(entry) for entry in entries if isinstance(entry, str) and entry.strip()})
    return 0


def apply_script_verdicts(source: List[dict], script_verdicts: Optional[dict], markers: Optional[dict]) -> List[dict]:
    """
    Purpose: Replace the verdict of each element the script judges (the reference elements) by the script's verdict.
    Inputs:
        source: List[dict] - the elements of the answer, as the model gave them.
        script_verdicts: Optional[dict] - reference_table.element_verdicts; None or empty changes nothing.
        markers: Optional[dict] - reference_table.load_markers of the report language.
    Outputs:
        List[dict] - the elements, with `script` True and the script's verdict on the matching ones; the others as given.
    Raises:
        None.
    """
    if not script_verdicts or not markers:
        return source
    result = []
    for element in source:
        key = reference_table.match_script_element(element.get("element"), markers)
        if key in script_verdicts:
            element = dict(element, verdict=script_verdicts[key]["verdict"], script=True)
        result.append(element)
    return result


def with_level_score(answer: dict, item: dict, scale: GradeScale, step: Decimal, pages: List[str],
                     settings: Dict[str, Any], unverified_as: str, max_elements: int,
                     script_verdicts: Optional[dict] = None, markers: Optional[dict] = None) -> dict:
    """
    Purpose: Verify the elements of a rated answer and compute its level, points and evidence from the verified verdicts
        (review round 2, items 1, 2 and 4). The model's level, score and evidence are never kept (security review).
        An exceptional claim holds only when every element is present and verified; otherwise it is dropped.
    Inputs:
        answer: dict - The model's answer.
        item: dict - The rubric item; its max_points is used.
        scale: GradeScale - The level scale.
        step: Decimal - The rounding step.
        pages: List[str] - The page texts of the report.
        settings: dict - The quote settings, from read_quote_settings.
        unverified_as: str - "partial" or "absent".
    Outputs:
        dict - The answer, with prepared elements, and level, score and evidence when the elements are usable. A
            not_applicable answer is returned unchanged, so check_grade_answer can refuse its payload.
    Raises:
        None.
    """
    if answer.get("status") != "rated":
        return answer
    answer = {key: value for key, value in answer.items() if key not in MODEL_DERIVED_KEYS}
    if not _elements_are_list_of_objects(answer.get("elements")):
        return answer
    source, cap = answer["elements"], max_elements
    rubric = item.get("elements") or []
    if rubric:
        # The rubric defines the elements (owner, 2026-11-27): each answer element is matched by id, its name is the
        # rubric text, and the cap of model-named elements does not apply. A mismatch is left for check_grade_answer.
        if not _ids_match(source, rubric):
            return answer
        by_id = {entry.get("id"): entry for entry in source}
        source = [dict(by_id[ref["id"]], element=ref["text"], id=ref["id"]) for ref in rubric]
        cap = len(rubric)
    source = apply_script_verdicts(source, script_verdicts, markers)
    elements, ignored = prepare_elements(source, pages, settings, unverified_as, cap, by_id=bool(rubric))
    claimed = answer.get("exceptional") is True and all(entry["effective"] == "present" for entry in elements)
    level = level_for_elements(elements, claimed, scale)
    computed = dict(answer)
    computed["elements"] = elements
    computed["exceptional"] = claimed
    computed["elements_ignored"] = ignored
    computed["level"] = level
    computed["score"] = float(points_for_elements(elements, item.get("max_points", 0), scale, step))
    computed["losses"] = element_losses(elements, item.get("max_points", 0), scale)
    computed["evidence"] = [{"element": entry["element"], "page": entry["page"], "quote": entry["quote"]}
                            for entry in elements
                            if entry["verified"] and entry["effective"] in PRESENT_VERDICTS and not entry.get("script")]
    return computed


# The configuration key of the longest `missing` kept in a grade record (D2). Its value and provenance live in
# assets/ugs_config.json; the code holds no literal for it.
MISSING_MAX_CHARS_KEY = "grade.missing_max_chars"


def read_missing_max_chars(path: Path) -> int:
    """
    Purpose: Read the character limit of the missing-element text from the configuration file (D2).
    Details: The file is read on its own, not through ugs_config.load, which demands its whole key set. A
        missing key, a missing entry or a value that is not a positive integer is a named error.
    Inputs:
        path: Path - The configuration JSON file, normally ugs_config.default_path().
    Outputs:
        int - The limit in characters.
    Raises:
        ValueError: If the file is unreadable, the key is absent or its value is not a positive integer (R3).
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    entry = raw.get(MISSING_MAX_CHARS_KEY) if isinstance(raw, dict) else None
    if not isinstance(entry, dict) or "value" not in entry:
        raise ValueError(f"missing key '{MISSING_MAX_CHARS_KEY}' in {path}")
    value = entry["value"]
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"'{MISSING_MAX_CHARS_KEY}' must be a positive integer in {path}")
    return value


def normalize_rubric(
    rubric_text: str,
    assessment_type: str,
    call: Callable,
    ctx: StepContext
) -> dict:
    """
    Purpose: Normalize rubric text into a structured rubric dict.
    Inputs:
        rubric_text: str - The text of the rubric.
        assessment_type: str - The type of assessment.
        call: Callable - The model call function.
        ctx: StepContext - The context for the step.
    Outputs:
        dict - The normalized rubric.
    Raises:
        NotRun: If the model fails or returns invalid data after retries.
    """
    prompt_template = ctx.prompts["rubric_normalize"]
    schema = ctx.schemas["rubric"]

    last_error = None
    for attempt in range(ctx.grade_retries + 1):
        prompt = fill(prompt_template, {
            "RUBRIC_TEXT": rubric_text,
            "ASSESSMENT_TYPE": assessment_type
        })

        try:
            answer = call(prompt, schema)
            # Validate answer
            validate(answer)
            return answer
        except NotRun as e:
            if not e.retryable:
                raise
            last_error = e
        except (RubricError, Exception) as e:
            # Treat validation errors as retryable invalid answers
            last_error = NotRun("invalid", str(e))

    raise last_error


def _is_number(value: Any) -> bool:
    """
    Purpose: Tell a usable number from anything else, a boolean included.
    Inputs:
        value: Any - The value to test.
    Outputs:
        bool - True for an int or a float that is not a boolean.
    """
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_page_number(value: Any) -> bool:
    """
    Purpose: Tell a usable page number from anything else, a boolean included.
    Inputs:
        value: Any - The value to test.
    Outputs:
        bool - True for an int that is not a boolean.
    """
    return isinstance(value, int) and not isinstance(value, bool)


def check_grade_answer(
    answer: dict,
    item: dict,
    pages: List[str]
) -> Tuple[str, str]:
    """
    Purpose: Check one prepared answer against its rubric item, and name the first defect.
    Details: The answer must have been prepared by with_level_score, so each element carries its verified flag and its
        effective verdict. An item needs at least one verified present or partial element; when no element is present
        or partial, the item is accepted only with a non-empty missing text (review round 2, item 3). The elements must
        cover the checklist or criteria of the item (item 6). A quote no tier verifies is not a refusal here: it only
        leaves its element unverified. A quote under the word floor is: an element the model marked present or
        partial with fewer than grade.quote_min_words words refuses the item (evidence_missing), tested on the
        model's verdict before the effective one (plan 31). The message names a count, never a quote.
    Inputs:
        answer: dict - The prepared answer.
        item: dict - The rubric item, with its max_points, its optional flag and its checklist or criteria.
        pages: List[str] - The page texts (the verification is done by with_level_score, not here).
    Outputs:
        Tuple[str, str] - The code, and a short message: "ok" with an empty message on success.
    Raises:
        None.
    """
    status = answer.get("status")
    if status not in ("rated", "not_applicable"):
        return "unknown_status", "status must be rated or not_applicable"
    if status == "not_applicable":
        if answer.get("score") is not None or answer.get("evidence"):
            return "not_applicable_with_score", "not_applicable must carry no score and no evidence"
        if not item.get("optional"):
            return "not_applicable_not_allowed", "not_applicable is allowed only for an optional item"
        return "ok", ""

    elements = answer.get("elements")
    if elements is None or elements == []:
        return "elements_missing", "a rated item names the elements it requires"
    if not isinstance(elements, list):
        return "schema_invalid", "elements must be a list"
    if item.get("elements") and not _ids_match(elements, item["elements"]):
        return "elements_mismatch", "the answer must give a verdict for exactly the element ids of the item"
    for entry in elements:
        if not isinstance(entry, dict) or not isinstance(entry.get("element"), str) \
                or entry.get("verdict") not in VERDICTS:
            return "schema_invalid", "each element needs its name and a verdict: present, partial or absent"
    if len(elements) < checklist_count(item):
        return "elements_too_few", "the item asks for more elements than the answer names"

    # Plan 31, Task 1 (review round 1, finding 1): an element the model marked present or partial must carry a quote
    # of at least grade.quote_min_words words. The test reads the model's verdict, never the effective one: an
    # unverified partial is effectively absent and an unverified present may be too (unverified_as), and neither
    # would reach `engaged`. A short quote never verifies, so the refusal stands even when another element verifies,
    # and it precedes the all-absent exit so an all-partial item with no quotes and a missing text is refused too.
    if any(entry.get("quote_short") for entry in elements if entry.get("verdict") in PRESENT_VERDICTS):
        return "evidence_missing", "a present or partial element has no quote of the minimum length"
    engaged = [entry for entry in elements if entry.get("effective") in PRESENT_VERDICTS]
    if not engaged:
        if isinstance(answer.get("missing"), str) and answer["missing"].strip():
            return "ok", ""
        return "evidence_missing", "every element is absent: the item needs its missing text"
    if not any(entry.get("verified") for entry in engaged):
        return "evidence_missing", "no present or partial element has a quote found on its page"
    return "ok", ""


def _validate_grade_answer(
    answer: dict,
    item: dict,
    pages: List[str]
) -> Optional[str]:
    """
    Purpose: Give the message of the check of one answer, or None when it passes.
    Inputs:
        answer: dict - The prepared answer.
        item: dict - The rubric item.
        pages: List[str] - The page texts.
    Outputs:
        Optional[str] - None if valid, else the message of check_grade_answer.
    Raises:
        None.
    """
    code, message = check_grade_answer(answer, item, pages)
    return None if code == "ok" else message


def _missing_text(answer: dict, max_points: Any, points: Any, max_chars: int) -> str:
    """
    Purpose: Give the `missing` value of a grade record: the element that cost the points, or "".
    Details: Empty at the maximum points or when every element is present and verified, when the answer has no
        `missing`, or when it is not a string. Otherwise the text is kept as the model gave it, stripped and cut to
        max_chars. It is model text saved in grade.json only: it never reaches the ledger note, a log or the dashboard
        (see ugs_run._grade_mark).
    Inputs:
        answer: dict - The prepared answer.
        max_points: Any - The maximum of the rubric item.
        points: Any - The points of the item, None when there are none.
        max_chars: int - The character limit, from grade.missing_max_chars (D2).
    Outputs:
        str - The missing text, possibly empty.
    Raises:
        None.
    """
    if _is_number(points) and points == max_points:
        return ""
    elements = answer.get("elements")
    if isinstance(elements, list) and elements and all(entry.get("effective") == "present" for entry in elements):
        return ""
    value = answer.get("missing")
    if not isinstance(value, str):
        return ""
    return value.strip()[:max_chars]


def _record_from_answer(
    item_id: str,
    answer: dict,
    code: str,
    attempts: int,
    max_points: Any,
    missing_max_chars: Optional[int] = None
) -> dict:
    """
    Purpose: Build the grade record of an answer, with its validation code (review round 2, item 2).
    Details: Only a rated answer whose level the code computed keeps its points, its evidence (verified quotes only)
        and its elements. Any refusal is status not_run with no score. The model_score is the element summary of the
        effective verdicts; the elements keep their verified flags and tiers and no quote (the quotes are in evidence).
    Inputs:
        item_id: str - The rubric item identifier.
        answer: dict - The prepared answer, or the raw answer of a refusal that no preparation reached.
        code: str - The code of check_grade_answer, "ok" for a success.
        attempts: int - The number of model calls made, this one included.
        max_points: Any - The maximum of the rubric item.
        missing_max_chars: Optional[int] - The limit of the missing text; None reads it from the configuration.
    Outputs:
        dict - The grade record, flagged unless the code is "ok".
    Raises:
        ValueError: If the configuration has no positive missing limit and none is given (R3).
    """
    if missing_max_chars is None:
        missing_max_chars = read_missing_max_chars(default_path())
    usable = answer.get("status") == "rated" and "level" in answer
    if code in SOFT_OK_CODES:
        status = answer.get("status")
        score = answer.get("score") if usable else None
    else:
        status = "not_run"
        score = None
    elements = answer.get("elements") if usable else []
    keep_evidence = code in SOFT_OK_CODES and usable
    evidence = answer.get("evidence") if keep_evidence else []
    record = {
        "item_id": item_id,
        "status": status,
        "score": score,
        "comment": answer.get("comment", ""),
        "evidence": [] if evidence is None else evidence,
        "missing": _missing_text(answer, max_points, score, missing_max_chars),
        "audit": "not_run",
        "flag": code not in SOFT_OK_CODES or code in FLAGGED_SOFT_CODES,
        "model_score": element_summary(elements) if usable else None,
        "validation": code,
        "attempts": attempts,
        "level": answer.get("level") if usable else None,
        "elements_ignored": answer.get("elements_ignored", 0) if usable else 0,
        "losses": answer.get("losses", []) if usable else [],
        "elements": [] if not isinstance(elements, list) else [
            {"id": entry.get("id"), "element": entry.get("element"), "verdict": entry.get("verdict"),
             "effective": entry.get("effective"), "verified": entry.get("verified"), "tier": entry.get("tier"),
             "tiers_tried": entry.get("tiers_tried", []), "page": entry.get("page"),
             "page_corrected": entry.get("page_corrected", False),
             # The size of the quote, never the quote (plan 31): a block must be explainable from the record.
             "quote_words": entry.get("quote_words"), "quote_chars": entry.get("quote_chars"),
             "script": bool(entry.get("script"))}
            for entry in elements if isinstance(entry, dict)],
    }
    return record


def _no_answer_record(
    item_id: str,
    code: str,
    attempts: int,
    comment: str
) -> dict:
    """
    Purpose: Build the grade record of an item the model gave no usable answer for.
    Inputs:
        item_id: str - The rubric item identifier.
        code: str - The validation code of the refusal (no_fit, over_budget, unparsable_answer, schema_invalid).
        attempts: int - The number of model calls made, the refused one included.
        comment: str - The comment of the record: the refusal name for no_fit or over_budget, "" otherwise.
    Outputs:
        dict - The grade record, status not_run, score and model_score null, missing empty, flagged.
    Raises:
        None.
    """
    return {
        "item_id": item_id,
        "status": "not_run",
        "score": None,
        "comment": comment,
        "evidence": [],
        "missing": "",
        "audit": "not_run",
        "flag": True,
        "model_score": None,
        "validation": code,
        "attempts": attempts,
        "level": None,
        "elements": [],
    }


def _retry_note(ctx: StepContext, code: str, language: str, min_words: Optional[int] = None) -> str:
    """
    Purpose: Build the note that asks the model again after a refusal that names its missing part. The wording lives in
        the retry_grade_item prompt file, never in code (R6).
    Inputs:
        ctx: StepContext - The step context; its prompts hold retry_grade_item.
        code: str - The refusal code, a key of RETRY_SECTION_BY_CODE.
        language: str - The report language, fr or en; it selects the section.
    Outputs:
        str - The note, stripped.
    Raises:
        PromptError: When the template or its section for this language is missing (R3).
    """
    section = RETRY_SECTION_BY_CODE[code]
    template = prompt_section(ctx.prompts["retry_grade_item"], f"{language}_{section}")
    # The evidence note names the configured quote floor (review round 1, finding 3); a section with no slot takes
    # no value, and a slot with no value is a PromptError (R3), never a guessed number.
    values = {"MIN_WORDS": str(min_words)} if "{{MIN_WORDS}}" in template and min_words is not None else {}
    return fill(template, values).strip()


def _verified_count(answer: dict) -> int:
    """
    Purpose: Count the verified elements of a prepared answer, to keep the best answer across attempts (review round 2,
        item 2).
    Inputs:
        answer: dict - The prepared answer, or a raw one (then zero).
    Outputs:
        int - The number of elements whose quote a tier verified.
    Raises:
        None.
    """
    elements = answer.get("elements")
    if not isinstance(elements, list):
        return 0
    return sum(1 for entry in elements if isinstance(entry, dict) and entry.get("verified"))


def _scope_record(item_id: str, answer: dict, attempts: int, max_points: Any, missing_max_chars: int) -> dict:
    """
    Purpose: Build the record of a rated answer whose comment opens on the whole report, after the retry: the model
        sentence is dropped and the code justification stays (review round 1, finding 3).
    Inputs:
        item_id: str - The rubric item identifier.
        answer: dict - The prepared answer.
        attempts: int - The number of model calls made.
        max_points: Any - The maximum of the rubric item.
        missing_max_chars: int - The limit of the missing text.
    Outputs:
        dict - The grade record, validation ok, with comment_code comment_scope and an empty comment.
    Raises:
        None.
    """
    record = _record_from_answer(item_id, dict(answer, comment=""), "ok", attempts, max_points, missing_max_chars)
    record["comment_code"] = "comment_scope"
    return record


def _few_record(item_id: str, answer: dict, attempts: int, max_points: Any, missing_max_chars: int,
                openings: List[str]) -> dict:
    """
    Purpose: Build the record of a model-named answer with too few elements (elements_few), with the comment-scope
        check applied as on every other path (review round 2, finding 2): a comment on the whole report loses its
        sentence and gets comment_code comment_scope.
    Inputs:
        item_id: str - The rubric item identifier.
        answer: dict - The prepared answer.
        attempts: int - The number of model calls made.
        max_points: Any - The maximum of the rubric item.
        missing_max_chars: int - The limit of the missing text.
        openings: List[str] - The forbidden openings of a comment, case-folded.
    Outputs:
        dict - The grade record, rated, validation elements_few.
    Raises:
        None.
    """
    if opens_forbidden(answer.get("comment"), openings):
        record = _record_from_answer(item_id, dict(answer, comment=""), "elements_few", attempts, max_points,
                                     missing_max_chars)
        record["comment_code"] = "comment_scope"
        return record
    return _record_from_answer(item_id, answer, "elements_few", attempts, max_points, missing_max_chars)


def item_schema(base: dict, rubric_elements: list) -> dict:
    """
    Purpose: The schema an item is answered under: for an item with rubric elements, a copy of the grade_item schema
        in which each element must carry an id, the id is one of the given ids, and the elements number exactly the
        given count (review round 3). An item without rubric elements gets the base schema itself.
    Inputs:
        base: dict - the grade_item schema of schemas.json; never changed.
        rubric_elements: list - the rubric elements of the item, each with an id (empty for a model-named item).
    Outputs:
        dict - the schema to send with the item's call.
    Raises:
        ValueError: if the base schema has no elements array to constrain (R3).
    """
    if not rubric_elements:
        return base
    try:
        copied = copy.deepcopy(base)
        elements = copied["properties"]["elements"]
        entry = elements["items"]
        entry["properties"]
    except (KeyError, TypeError) as exc:
        raise ValueError("the grade_item schema has no elements array to constrain") from exc
    ids = [ref["id"] for ref in rubric_elements]
    elements["minItems"] = len(ids)
    elements["maxItems"] = len(ids)
    required = list(entry.get("required", []))
    if "id" not in required:
        required.append("id")
    entry["required"] = required
    entry["properties"]["id"] = {"type": "string", "enum": ids}
    return copied


def _id_check(item: dict, answer: dict) -> dict:
    """
    Purpose: The ids an answer gave and the ids its item expects, as sorted lists of ids only (review round 3, finding 4).
    Inputs:
        item: dict - the rubric item, with its elements.
        answer: dict - the raw answer of the refused attempt.
    Outputs:
        dict - {"given": [...], "expected": [...]}, ids only, never text.
    Raises:
        None.
    """
    elements = answer.get("elements") if isinstance(answer, dict) else None
    given = [str(entry.get("id")) for entry in elements if isinstance(entry, dict)] if isinstance(elements, list) else []
    expected = [str(ref["id"]) for ref in item.get("elements") or []]
    return {"given": sorted(given), "expected": sorted(expected)}


def _item_text(item: dict) -> str:
    """
    Purpose: The ITEM text of the grader prompt: the rubric section, then its elements with their ids when the rubric
        lists them (owner, 2026-11-27), so the model answers each id.
    Inputs:
        item: dict - The rubric item, with its optional elements (id and text).
    Outputs:
        str - The text of the item for the prompt.
    Raises:
        None.
    """
    text = item_prompt_text(item)
    rubric = item.get("elements") or []
    if not rubric:
        return text
    lines = ["%s: %s" % (ref["id"], ref["text"]) for ref in rubric]
    return text + "\n\nElements to judge, one verdict for each id:\n" + "\n".join(lines)


def _grade_item(
    item: dict,
    pages: List[str],
    call: Callable,
    ctx: StepContext,
    language: str,
    calibration_note: str,
    report_id: Optional[str] = None,
    missing_max_chars: Optional[int] = None,
    settings: Optional[Dict[str, Any]] = None,
    section_pages: Optional[List[int]] = None,
    sent: Optional[List[int]] = None,
    prompt_name: str = "grade_item"
) -> dict:
    """
    Purpose: Grade a single rubric item (the body of grade_item; `sent` receives the pages shown to the model).
    Details: When ctx.emit is set, one `read` record gives the page range selected and one `call` record each model
        call, both with identifiers only (R11). With no emitter nothing is recorded. Each answer is verified element by
        element; an answer refused for a structural reason is asked again (retry_grade_item), and the record is built
        from the answer with the most verified elements across the attempts (review round 2, item 2).
    Inputs:
        item: dict - The rubric item.
        pages: List[str] - The page texts.
        call: Callable - The model call function.
        ctx: StepContext - The context for the step.
        language: str - The language of the report.
        calibration_note: str - The current calibration note.
        report_id: str or None - The identifier of the report, for the action records only.
        missing_max_chars: int or None - The limit of the missing text; None reads grade.missing_max_chars once.
        settings: dict or None - The grade settings from read_grade_settings; None reads the configuration.
        section_pages: list of int or None - The 1-based pages of the section of the item (ugs_sections, plan 37). The
            model is shown exactly these pages and no other, and a quote is verified on them only. A section whose
            pages do not fit the window gives a not_run record `section_too_large`, never fewer pages. None keeps the
            earlier selection (the whole report when it fits, else the pages with a matching heading).
        sent: list of int or None - Filled in place with the 1-based pages shown to the model, empty when none was sent.
        prompt_name: str - The template of ctx.prompts used for the question; the grade prompt by default, the revision
            prompt of loop 2 (plan 47) otherwise. It must take the same five slots.
    Outputs:
        dict - The grade record: item_id, status, score, comment, evidence, missing, audit, flag, model_score,
            validation, attempts, level and elements.
    Raises:
        NotRun: If the model fails with an unretryable error (an unreachable daemon, for example).
        PromptError: If ctx.prompts holds no template of the name prompt_name (R8: no silent fallback to another prompt).
    """
    item_id = item["id"]
    if prompt_name not in ctx.prompts:
        raise PromptError(f"unknown prompt '{prompt_name}'")
    if missing_max_chars is None:
        missing_max_chars = read_missing_max_chars(default_path())
    settings = read_grade_settings() if settings is None else settings

    # Determine pages to send
    budget_tokens = ctx.window_tokens - ctx.reserve_tokens

    # Estimate overhead: token count of filled prompt with empty sections
    prompt_template = ctx.prompts[prompt_name]
    overhead_prompt = fill(prompt_template, {
        "ITEM": _item_text(item),
        "SECTIONS": "",
        "LEVELS": str(ctx.levels),
        "LANGUAGE_OF_REPORT": language,
        "CALIBRATION_NOTE": calibration_note
    })
    overhead = ctx.count(overhead_prompt)

    effective_budget = budget_tokens - overhead

    verified_pages = pages  # the pages a quote is verified on: the section only when one is given
    if section_pages is not None:
        selected_pages = sorted({number for number in section_pages if 1 <= number <= len(pages)})
        sections_text = page_blocks(pages, selected_pages)
        try:
            too_large = not selected_pages or ctx.count(sections_text) > effective_budget
        except NotRun as e:
            if e.kind != "over_budget":
                raise
            too_large = True
        if too_large:
            return _no_answer_record(item_id, "section_too_large", 0, "section_too_large")
        chosen = set(selected_pages)
        verified_pages = [text if number in chosen else "" for number, text in enumerate(pages, start=1)]
    else:
        all_blocks = page_blocks(pages, list(range(1, len(pages) + 1)))
        try:
            fits = ctx.count(all_blocks) <= effective_budget
        except NotRun as e:
            # Whole report exceeds the window (truncation guard of the bridge): treat as "does not fit"
            # and continue to keyword page selection; per-page counts are small enough to answer.
            if e.kind == "over_budget":
                fits = False
            else:
                raise
        if fits:
            selected_pages = list(range(1, len(pages) + 1))
            sections_text = all_blocks
        else:
            selected_pages = select_pages(item, pages, effective_budget, ctx.count, ctx.min_word_len)
            if not selected_pages:
                return _no_answer_record(item_id, "no_fit", 0, "no_fit")
            sections_text = page_blocks(pages, selected_pages)

    if sent is not None:
        sent[:] = selected_pages
    if ctx.emit is not None:
        ctx.emit("read", page_range(selected_pages), report_id=report_id)
    # Review round 3 (defect on the real R01 run): an item with rubric elements is answered under a schema that forces
    # its ids; the static file stays unchanged, and the id check of check_grade_answer remains the final check.
    schema = item_schema(ctx.schemas["grade_item"], item.get("elements") or [])
    scale = load_grade_scale()
    quote_settings = settings["quote"]
    unverified_as = settings["unverified_as"]
    max_elements = settings["max_elements"]
    step = settings["step"]
    openings = settings["comment_openings"]

    # 2026-12-08: the reference elements are judged by script over the whole report, once per item.
    script_markers = reference_table.load_markers(language)
    script_verdicts = reference_table.element_verdicts(
        pages, language, reference_table.load_settings(), crossref_checks.load_citation_rules(language))

    last_error_reason = None
    last_retry_note = ""
    code = "schema_invalid"
    scope_asked = False  # a comment on the whole report is asked again once, then its sentence is dropped
    few_asked = False  # a model-named item with too few elements is asked again once (review round 1, finding 7)
    soft = None  # (answer, code): the fallback of a comment-scope or few-elements answer, kept over a refusal (finding 3)
    best = None  # (answer, code, verified count): the answer with the most verified elements across the attempts
    for attempt in range(ctx.grade_retries + 1):
        current_note = calibration_note
        if last_retry_note:
            current_note = f"{calibration_note}\n{last_retry_note}" if calibration_note else last_retry_note
        elif last_error_reason:
            current_note = f"{calibration_note}\nPrevious refusal: {last_error_reason}" if calibration_note else f"Previous refusal: {last_error_reason}"

        prompt = fill(prompt_template, {
            "ITEM": _item_text(item),
            "SECTIONS": sections_text,
            "LEVELS": str(ctx.levels),
            "LANGUAGE_OF_REPORT": language,
            "CALIBRATION_NOTE": current_note
        })

        if ctx.emit is not None:
            ctx.emit("call", item_id, report_id=report_id)
        try:
            answer = call(prompt, schema)
        except NotRun as e:
            if e.kind == "over_budget":
                return _no_answer_record(item_id, "over_budget", attempt + 1, "over_budget")
            if not e.retryable:
                raise
            last_error_reason = e.reason
            last_retry_note = ""
            code = NO_ANSWER_CODES.get(e.kind, "schema_invalid")
            continue

        answer = with_level_score(answer, item, scale, step, verified_pages, quote_settings, unverified_as, max_elements,
                                  script_verdicts, script_markers)
        code, message = check_grade_answer(answer, item, verified_pages)
        if (code == "ok" and answer.get("status") == "rated" and not item.get("elements")
                and len(answer["elements"]) < settings["min_model_elements"]):
            if not few_asked:
                few_asked = True
                soft = (answer, "elements_few")
                last_error_reason = message = "the item names fewer elements than the minimum"
                last_retry_note = _retry_note(ctx, "elements_few", language)
                continue
            return _few_record(item_id, answer, attempt + 1, item.get("max_points", 0), missing_max_chars, openings)
        if code == "ok" and opens_forbidden(answer.get("comment"), openings):
            if not scope_asked:
                scope_asked = True
                soft = (answer, "comment_scope")
                last_error_reason = message = "the comment opens on the whole report, not on this section"
                last_retry_note = _retry_note(ctx, "comment_scope", language)
                continue
            # Asked again and still on the whole report: the model sentence is dropped, the code justification stays.
            return _scope_record(item_id, answer, attempt + 1, item.get("max_points", 0), missing_max_chars)
        if code == "ok":
            return _record_from_answer(item_id, answer, "ok", attempt + 1, item.get("max_points", 0), missing_max_chars)
        support = _verified_count(answer)
        if best is None or support >= best[2]:
            best = (answer, code, support)
        last_error_reason = message
        last_retry_note = _retry_note(ctx, code, language, quote_settings["min_words"]) if code in RETRY_SECTION_BY_CODE else ""

    attempts = ctx.grade_retries + 1
    # Review round 1, finding 3: an answer that fails only on the comment scope or on the minimum elements is kept as
    # the fallback over any refusal, so the item is never not_run for a sentence or a count alone.
    if soft is not None:
        answer, soft_code = soft
        if soft_code == "comment_scope":
            return _scope_record(item_id, answer, attempts, item.get("max_points", 0), missing_max_chars)
        return _few_record(item_id, answer, attempts, item.get("max_points", 0), missing_max_chars, openings)
    if best is None:
        return _no_answer_record(item_id, code, attempts, "")
    best_code = best[1]
    if best_code == "evidence_missing" and best[0].get("status") == "rated" and "level" in best[0]:
        # The owner wants no blocked item: every attempt left no verified quote, so the answer is kept with its
        # unverified elements already counted down, and the record is flagged for the professor's check.
        best_code = "evidence_weak"
    record = _record_from_answer(item_id, best[0], best_code, attempts, item.get("max_points", 0), missing_max_chars)
    if best[1] == "elements_mismatch":
        # Review round 3, finding 4: the ids the model gave and the ids the item expects, ids only, for the next diagnosis.
        record["id_check"] = _id_check(item, best[0])
    return record


def grade_item(
    item: dict,
    pages: List[str],
    call: Callable,
    ctx: StepContext,
    language: str,
    calibration_note: str,
    report_id: Optional[str] = None,
    missing_max_chars: Optional[int] = None,
    settings: Optional[Dict[str, Any]] = None,
    section_pages: Optional[List[int]] = None,
    prompt_name: str = "grade_item"
) -> dict:
    """
    Purpose: Grade a single rubric item and record the pages shown to the model (plan 43), so nothing about what the
        model saw has to be guessed afterwards.
    Details: The record gains `pages_sent`, the sorted 1-based pages of the prompt: the section pages, the whole report
        when it fits, or the pages chosen by keyword; empty when the item sent nothing (a section too large, no fit). An
        item that had no section and made no call has no record from here and no `pages_sent`.
    Inputs:
        Same as _grade_item.
    Outputs:
        dict - The grade record of _grade_item with `pages_sent`.
    Raises:
        NotRun: If the model fails with an unretryable error (an unreachable daemon, for example).
    """
    sent: List[int] = []
    record = _grade_item(item, pages, call, ctx, language, calibration_note, report_id, missing_max_chars, settings,
                         section_pages, sent, prompt_name)
    record["pages_sent"] = list(sent)
    return record


def grade_report(
    rubric: dict,
    pages: List[str],
    report_id: str,
    loop: int,
    call: Callable,
    ctx: StepContext,
    language: str,
    calibration_note: str,
    existing: Optional[dict] = None,
    on_item: Optional[Callable] = None,
    sections: Optional[dict] = None
) -> dict:
    """
    Purpose: Grade all items in a rubric.
    Inputs:
        rubric: dict - The rubric.
        pages: List[str] - The page texts.
        report_id: str - The report ID.
        loop: int - The loop number.
        call: Callable - The model call function.
        ctx: StepContext - The context for the step.
        language: str - The language of the report.
        calibration_note: str - The current calibration note.
        existing: Optional[dict] - Existing grade records to skip.
        on_item: Optional[Callable] - Callback for each new item.
        sections: Optional[dict] - The result of ugs_sections.locate_sections. Each item is graded on the pages of its
            section; an item whose section is not ok, or absent from the map, is a not_run record carrying the status
            (`section_not_found`, `section_conflict`, `section_invalid`) as its validation code. None grades as before.
    Outputs:
        dict - The full grade report.
    """
    existing_items = {}
    missing_max_chars = read_missing_max_chars(default_path())
    if existing and "items" in existing:
        for item in existing["items"]:
            existing_items[item["item_id"]] = item

    def grade_one(item: dict) -> dict:
        """The record of one item: graded on its own pages, or not run when its section is not settled."""
        entry = None if sections is None else (sections.get("items") or {}).get(item["id"])
        if sections is not None and (entry is None or entry.get("status") != "ok"):
            code = "section_not_found" if entry is None else entry.get("status", "section_not_found")
            return _no_answer_record(item["id"], code, 0, code)
        return grade_item(
            item, pages if sections is None else ugs_sections.pages_for_item(pages, sections, item["id"]),
            call, ctx, language, calibration_note, report_id, missing_max_chars,
            section_pages=None if entry is None else entry["pages"]
        )

    def graded(item: dict, record: dict) -> None:
        """Keep one record and save it."""
        existing_items[item["id"]] = record
        if on_item:
            on_item(item["id"], record)

    parallel_units.run([item for item in rubric["items"] if item["id"] not in existing_items], grade_one, graded, parallel_units.workers())
    return {
        "report_id": report_id,
        "loop": loop,
        "items": [existing_items[item["id"]] for item in rubric["items"]]
    }
