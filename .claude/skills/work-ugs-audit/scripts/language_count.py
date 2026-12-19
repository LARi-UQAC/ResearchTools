# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
language_count - the reproducible count of the language errors of a student report, by class, and the penalty
(Issue #126, plan 42 part C, owner 2026-12-07).

The count is a pure function of language.json: the same file gives the same numbers, with no model, no network and no
clock. The errors are counted by class O, G, V, S, P, C (the shared table of language-review), the pages judged are the
pages that have a record, the average per page picks a band of assets/language_penalty.json on its exact value (never on
the rounded one), and the penalty is a share of the maximum of the grid. Stage: assembly (ugs_assemble) and annex.

Exit codes of the command line: 0 done, 1 incomplete (a page did not run: no penalty), 2 refusal (R12).
"""

import argparse
import json
import sys
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

PENALTY_PATH = SCRIPTS_DIR.parent / "assets" / "language_penalty.json"
CATEGORIES_PATH = SCRIPTS_DIR.parent.parent / "language-review" / "assets" / "language_categories.json"
UNDERGRADUATE_SCOPE = "undergraduate"
REQUIRED_KEYS = ("provenance", "bands", "points_decimals", "average_decimals")
EXIT_DONE, EXIT_INCOMPLETE, EXIT_REFUSED = 0, 1, 2


class LanguageCountError(ValueError):
    """Raised when language.json cannot be counted: an old code, no page record, no page judged."""


def class_codes(path: Path = CATEGORIES_PATH) -> List[str]:
    """
    Purpose: Give the codes of the six classes of a student report, in the order of the shared table.
    Inputs:
        path (Path): the language categories file.
    Outputs:
        List[str]: the codes of the entries with scope undergraduate, for example O, G, V, S, P, C.
    Raises:
        LanguageCountError: the file is unreadable or holds no such entry (R3).
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LanguageCountError(f"cannot read {Path(path).name}: {exc}") from exc
    codes = [e["code"] for e in data.get("entries", []) if e.get("scope") == UNDERGRADUATE_SCOPE]
    if not codes:
        raise LanguageCountError(f"no entry with scope {UNDERGRADUATE_SCOPE} in {Path(path).name}")
    return codes


def load_bands(path: Path = PENALTY_PATH) -> Dict[str, Any]:
    """
    Purpose: Read and validate the penalty bands (data, R0 and R6).
    Inputs:
        path (Path): the bands file, assets/language_penalty.json by default.
    Outputs:
        Dict[str, Any]: `bands` as a list of {"from": Fraction, "percent": int, "label": text of the edge} in increasing order, `points_decimals`,
        `average_decimals`.
    Raises:
        ValueError: the file is unreadable, a key is missing (named), the bands are empty, do not start at 0, are not
            strictly increasing or hold an edge or a percent that is not a number.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {Path(path).name}: {exc}") from exc
    for key in REQUIRED_KEYS:
        if key not in data:
            raise ValueError(f"missing key '{key}' in {Path(path).name}")
    raw = data["bands"]
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"key 'bands' of {Path(path).name} must be a non-empty list")
    bands = []
    for index, band in enumerate(raw):
        try:
            edge = Fraction(Decimal(str(band["from"])))
            percent = band["percent"]
        except (KeyError, TypeError, InvalidOperation) as exc:
            raise ValueError(f"band {index} of {Path(path).name} needs a numeric 'from' and a 'percent'") from exc
        if isinstance(percent, bool) or not isinstance(percent, (int, float)) or percent < 0:
            raise ValueError(f"band {index} of {Path(path).name}: 'percent' must be a number of 0 or more")
        bands.append({"from": edge, "percent": percent, "label": str(band["from"])})
    if bands[0]["from"] != 0:
        raise ValueError(f"the first band of {Path(path).name} must start at 0")
    if any(later["from"] <= earlier["from"] for earlier, later in zip(bands, bands[1:])):
        raise ValueError(f"the bands of {Path(path).name} must be strictly increasing")
    for key in ("points_decimals", "average_decimals"):
        if isinstance(data[key], bool) or not isinstance(data[key], int) or data[key] < 0:
            raise ValueError(f"key '{key}' of {Path(path).name} must be an integer of 0 or more")
    return {"bands": bands, "points_decimals": data["points_decimals"], "average_decimals": data["average_decimals"]}


def _round(value: Fraction, decimals: int) -> Decimal:
    """
    Purpose: Round an exact value half up to a number of decimals (never half to even, so 1.225 gives 1.23).
    Inputs:
        value (Fraction): the exact value.
        decimals (int): the decimals to keep.
    Outputs:
        Decimal: the rounded value.
    """
    exact = Decimal(value.numerator) / Decimal(value.denominator)
    return exact.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


def _page_records(language_doc: dict) -> Dict[int, dict]:
    """
    Purpose: Read the per-page records of language.json.
    Inputs:
        language_doc (dict): the content of language.json.
    Outputs:
        Dict[int, dict]: page number to its record.
    Raises:
        LanguageCountError: the file has no per-page records (written by an older language step) or no page at all.
    """
    pages = language_doc.get("pages")
    if not isinstance(pages, dict):
        raise LanguageCountError("language.json holds no per-page records: it was written by an older language step, "
                                 "run the language step again for this report")
    if not pages:
        raise LanguageCountError("language.json holds no page: no page was judged, so no average per page can be computed")
    return {int(number): record for number, record in pages.items()}


def count_language(language_doc: dict, classes: Sequence[str], bands: Dict[str, Any]) -> Dict[str, Any]:
    """
    Purpose: Count the errors of a report by class and choose the penalty band on the exact average per page.
    Details: The errors are the findings kept in the page records, so a rejected finding is never counted and an error
        found in words completed from the next page is counted once, on the page that sent them. A page that did not
        run makes the count incomplete: what was answered is counted, no penalty is given.
    Inputs:
        language_doc (dict): the content of language.json (with its `pages`).
        classes (Sequence[str]): the class codes in table order (class_codes).
        bands (Dict[str, Any]): load_bands.
    Outputs:
        Dict[str, Any]: by_class (zeros kept, table order), total, pages_judged, pages_not_run, average (rounded, None with
        no page judged), average_exact (a ratio text), complete, band_from, penalty_percent (None when incomplete).
    Raises:
        LanguageCountError: a code outside the classes (the remedy is named), no per-page record or an empty one.
    """
    records = _page_records(language_doc)
    by_class = {code: 0 for code in classes}
    not_run = []
    judged = 0
    for number in sorted(records):
        record = records[number]
        if record.get("not_run"):
            not_run.append(number)
            continue
        judged += 1
        for note in record.get("annotations", []):
            code = note.get("code")
            if code not in by_class:
                raise LanguageCountError(f"language class {code!r} is not one of {', '.join(classes)}: language.json was "
                                         f"written with the older codes, run the language step again for this report")
            by_class[code] += 1
    total = sum(by_class.values())
    complete = not not_run
    percent = None
    band_from = None
    average = None
    average_exact = None
    if judged:
        exact = Fraction(total, judged)
        average = float(_round(exact, bands["average_decimals"]))
        average_exact = f"{total}/{judged}"
        if complete:
            chosen = [band for band in bands["bands"] if band["from"] <= exact][-1]
            percent, band_from = chosen["percent"], chosen["label"]
    # With no page judged (every record did not run) the count is incomplete with no average, so the assembly of the
    # report goes on and the annex says the penalty could not be computed (review round 1 of plan 42).
    return {"by_class": by_class, "total": total, "pages_judged": judged, "pages_not_run": not_run,
            "average": average, "average_exact": average_exact,
            "complete": complete, "band_from": band_from, "penalty_percent": percent}


def penalty_points(percent: Optional[float], maximum: Optional[Decimal], decimals: Optional[int] = None) -> Optional[Decimal]:
    """
    Purpose: Give the penalty in points: the percent of the maximum of the grid, rounded half up.
    Inputs:
        percent (float | None): the penalty percent; None when the count is incomplete.
        maximum (Decimal | None): the maximum of the grid, read from the rubric of the report; None when unknown.
        decimals (int | None): the decimals of the points; None reads points_decimals of the bands file.
    Outputs:
        Decimal | None: the points, None when the percent or the maximum is missing.
    Raises:
        ValueError: the maximum is negative.
    """
    if percent is None or maximum is None:
        return None
    if maximum < 0:
        raise ValueError("the maximum of the grid cannot be negative")
    places = decimals if decimals is not None else load_bands()["points_decimals"]
    return _round(Fraction(Decimal(str(percent))) * Fraction(maximum) / 100, places)


def _positive_decimal(text: str) -> Decimal:
    """
    Purpose: Read the --max-points argument as a strictly positive number.
    Inputs:
        text (str): the argument.
    Outputs:
        Decimal: the value.
    Raises:
        ValueError: the text is not a number, or is zero or negative.
    """
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"--max-points must be a positive number, not {text!r}") from exc
    if not value.is_finite() or value <= 0:
        raise ValueError(f"--max-points must be a positive number, not {text!r}")
    return value


def result_document(language_doc: dict, maximum: Optional[Decimal] = None) -> Dict[str, Any]:
    """
    Purpose: Build the document the annex and the totals read: the count, and the penalty in points when the maximum is known.
    Inputs:
        language_doc (dict): the content of language.json.
        maximum (Decimal | None): the maximum of the grid of the report.
    Outputs:
        Dict[str, Any]: the count (count_language) with `penalty_points` as a text or None.
    Raises:
        LanguageCountError, ValueError: see count_language and penalty_points.
    """
    bands = load_bands()
    result = count_language(language_doc, class_codes(), bands)
    points = penalty_points(result["penalty_percent"], maximum, bands["points_decimals"])
    result["penalty_points"] = None if points is None else str(points)
    result["maximum"] = None if maximum is None else str(maximum)
    return result


def main(argv: Optional[List[str]] = None) -> int:
    """
    Purpose: The command line: count the language errors of a language.json and print or write the document.
    Inputs:
        argv (List[str] | None): --language JSON [--max-points N] [--out FILE] [--json].
    Outputs:
        int: 0 done, 1 incomplete (a page did not run), 2 refusal. Prints one JSON object with --json, else a short text.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--language", required=True, type=Path, help="the language.json of a loop")
    parser.add_argument("--max-points", help="the maximum of the grid of this report, for the penalty in points")
    parser.add_argument("--out", type=Path, help="write the document to this file")
    parser.add_argument("--json", action="store_true", help="print the document as JSON")
    args = parser.parse_args(argv)
    try:
        maximum = _positive_decimal(args.max_points) if args.max_points is not None else None
        language_doc = json.loads(args.language.read_text(encoding="utf-8"))
        result = result_document(language_doc, maximum)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot read {args.language.name}: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except ValueError as exc:  # includes LanguageCountError
        print(str(exc), file=sys.stderr)
        return EXIT_REFUSED
    text = json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.out is not None:
        args.out.write_text(text, encoding="utf-8", newline="\n")
    if args.json:
        print(text, end="")
    else:
        print(f"errors {result['total']} on {result['pages_judged']} pages, average {result['average']}, "
              f"penalty {result['penalty_percent']} percent" + ("" if result["complete"] else " (incomplete)"))
    return EXIT_DONE if result["complete"] else EXIT_INCOMPLETE


if __name__ == "__main__":
    sys.exit(main())
