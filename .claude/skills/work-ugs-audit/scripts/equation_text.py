# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
equation_text - the equations of a PDF page, listed from the math fonts of its text layer and written into the page
markdown (Issue #126, plan 44 Task 0a, owner 2026-12-09).

A Word equation is in the text layer as lines in a math font (CambriaMath), while the markdown the models read turns it
into a picture mark (`**==> picture [W x H] intentionally omitted <==**`), so a review of the equation reviews nothing.
This module lists the equations by script, with no model: the lines in a math font are grouped by vertical adjacency into
equations, each with its page, rectangle, text-layer string and printed number, and each is written into the markdown in
place of the picture mark of its size, else after the text line above it. A line in a symbol font is only a candidate.
The functions take the structure of PyMuPDF `page.get_text("dict")`, so a test needs no PDF. Stage: preparation, before the
sections are located (the step `equations`, ugs_equations).
"""

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import crossref_checks

CONFIG_PATH = SCRIPTS_DIR.parent / "assets" / "ugs_config.json"
SETTING_KEYS = {"math_fonts": "equations.math_fonts", "symbol_fonts": "equations.symbol_fonts",
                "min_math_share": "equations.min_math_share", "group_gap_pt": "equations.group_gap_pt",
                "mark_size_tolerance_pt": "equations.mark_size_tolerance_pt",
                "right_zone_ratio": "checks.right_zone_ratio", "max_number": "checks.max_number"}
MARK_RE = re.compile(r"\*\*==> picture \[(\d+) x (\d+)\] intentionally omitted <==\*\*")
ANCHOR_CHARS = 40
TEXT_BLOCK = 0
PLACE_MARK, PLACE_TEXT, PLACE_END, PLACE_PRESENT = "mark", "text", "end", "present"


class EquationTextError(ValueError):
    """Raised when a setting of the equation step is missing or malformed (R3)."""


def load_settings(path: Path = CONFIG_PATH) -> Dict[str, Any]:
    """
    Purpose: Read the settings of the equation listing (data, R0 and R6) from the configuration file.
    Inputs:
        path (Path): assets/ugs_config.json by default.
    Outputs:
        Dict[str, Any]: math_fonts, symbol_fonts, min_math_share, group_gap_pt, mark_size_tolerance_pt, right_zone_ratio
        and max_number.
    Raises:
        EquationTextError: the file is unreadable or a key is missing (the key and the file are named).
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EquationTextError(f"cannot read {Path(path).name}: {exc}") from exc
    settings: Dict[str, Any] = {}
    for name, key in SETTING_KEYS.items():
        entry = raw.get(key) if isinstance(raw, dict) else None
        if not isinstance(entry, dict) or "value" not in entry:
            raise EquationTextError(f"missing key '{key}' in {Path(path).name}")
        settings[name] = entry["value"]
    return settings


def anchor_text(text: str) -> str:
    """
    Purpose: Reduce a text line to the anchor used to find it in the markdown: lower case, spaces collapsed.
    Inputs:
        text (str): the text of a line of the page.
    Outputs:
        str: the first characters of the line, ANCHOR_CHARS at most, in lower case with single spaces.
    """
    return " ".join(text.split()).lower()[:ANCHOR_CHARS]


def _line_text(line: dict) -> str:
    """The text of a PyMuPDF line: its spans joined as they come."""
    return "".join(span.get("text", "") for span in line.get("spans", []))


def _share(line: dict, fonts: List[str]) -> float:
    """
    Purpose: Give the share of the non-space characters of a line that are in one of the fonts.
    Inputs:
        line (dict): a PyMuPDF line with spans.
        fonts (List[str]): font names.
    Outputs:
        float: 0 to 1, 0 for a line with no character.
    """
    total = in_fonts = 0
    for span in line.get("spans", []):
        count = len(span.get("text", "").replace(" ", ""))
        total += count
        if span.get("font") in fonts:
            in_fonts += count
    return in_fonts / total if total else 0.0


def _number_in(lines: List[dict], rect: List[float], width: float, settings: Dict[str, Any]) -> Optional[Tuple[int, ...]]:
    """
    Purpose: Find the printed number of an equation: a token (n) or (n.m) in the right zone of the page, on the vertical
        band of the equation (crossref_checks.equation_numbers uses the same zone and the same token).
    Inputs:
        lines (List[dict]): every line of the page.
        rect (List[float]): the rectangle of the equation.
        width (float): the page width.
        settings (Dict[str, Any]): right_zone_ratio and max_number.
    Outputs:
        Tuple[int, ...] | None: the number, for example (2, 1) for "(2.1)", None when there is none.
    """
    limit = settings["right_zone_ratio"] * width
    for line in lines:
        for span in line.get("spans", []):
            x0, y0, _x1, y1 = span.get("bbox", [0, 0, 0, 0])
            match = crossref_checks.EQUATION_RE.match(span.get("text", "").strip())
            if match and x0 > limit and y0 < rect[3] and y1 > rect[1]:
                number = crossref_checks.parse_number(match.group(1), settings["max_number"])
                if number is not None:
                    return tuple(number)
    return None


def find_equations(page_dict: dict, page_number: int, settings: Dict[str, Any]) -> Dict[str, List[dict]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        List the equations of one page: the lines in a math font grouped by vertical adjacency, each with its place,
        text-layer string and printed number, and the lines in a symbol font as candidates.

    Details:
        A line is a math line when `min_math_share` of its characters are in a math font. The lines of an equation overlap
        vertically (a fraction), the closest separate equations are further apart than `group_gap_pt`. The string joins
        the lines top to bottom and each line left to right. Each equation also carries `anchor_before`, the anchor of
        the last text line above it, to place it in the markdown when no picture mark matches.

    Inputs:
        page_dict (dict): PyMuPDF `page.get_text("dict")` of the page.
        page_number (int): the 1-based page number.
        settings (Dict[str, Any]): load_settings.

    Outputs:
        dict: `equations` (page, index from 1, rect, text, number or None, lines, anchor_before) in page order and
        `candidates` (page, rect, font, text) of the symbol-font lines.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    lines = [line for block in page_dict.get("blocks", []) if block.get("type") == TEXT_BLOCK for line in block.get("lines", [])]
    lines.sort(key=lambda line: (line["bbox"][1], line["bbox"][0]))
    math, candidates, plain = [], [], []
    for line in lines:
        if _share(line, settings["math_fonts"]) >= settings["min_math_share"]:
            math.append(line)
        elif _share(line, settings["symbol_fonts"]) >= settings["min_math_share"]:
            font = next((s["font"] for s in line["spans"] if s.get("font") in settings["symbol_fonts"]), "")
            candidates.append({"page": page_number, "rect": [round(v, 1) for v in line["bbox"]], "font": font,
                               "text": " ".join(_line_text(line).split())})
        elif _line_text(line).strip():
            plain.append(line)
    groups: List[List[dict]] = []
    for line in math:
        if groups and line["bbox"][1] - max(member["bbox"][3] for member in groups[-1]) <= settings["group_gap_pt"]:
            groups[-1].append(line)
        else:
            groups.append([line])
    equations = []
    for index, group in enumerate(groups, start=1):
        rect = [min(m["bbox"][0] for m in group), min(m["bbox"][1] for m in group),
                max(m["bbox"][2] for m in group), max(m["bbox"][3] for m in group)]
        ordered = sorted(group, key=lambda m: (round(m["bbox"][1]), m["bbox"][0]))
        text = " ".join(" ".join(_line_text(m).split()) for m in ordered).strip()
        above = [line for line in plain if line["bbox"][3] <= rect[1] + 1]
        anchor = anchor_text(" ".join(_line_text(above[-1]).split())) if above else None
        equations.append({"page": page_number, "index": index, "rect": rect, "text": text,
                          "number": _number_in(lines, rect, page_dict.get("width", 0.0), settings),
                          "lines": len(group), "anchor_before": anchor})
    return {"equations": equations, "candidates": candidates}


def equation_line(equation: dict) -> str:
    """
    Purpose: Write one equation as the markdown line the models read.
    Inputs:
        equation (dict): an equation of find_equations (page, index, text).
    Outputs:
        str: `[equation p<N> #<k>] <text-layer string>`.
    """
    return f"[equation p{equation['page']} #{equation['index']}] {equation['text']}"


def apply_to_markdown(markdown: str, equations: List[dict], page_number: int,
                      settings: Dict[str, Any]) -> Tuple[str, List[dict]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Write the equations of a page into its markdown: each takes the first unused picture mark of its size (the
        converter's mark is a few points smaller than the rectangle), else it is inserted after the text line above it,
        else it goes to the end of the page.

    Details:
        An equation already written (its `[equation p<N> #<k>]` is in the markdown) is left alone, so a second run
        changes nothing (R19). A picture mark of another size is a figure and is kept. A page with no equation is
        returned unchanged.

    Inputs:
        markdown (str): the markdown of the page.
        equations (List[dict]): the equations of find_equations, in page order.
        page_number (int): the 1-based page number.
        settings (Dict[str, Any]): mark_size_tolerance_pt.

    Outputs:
        tuple: the new markdown and one report row per equation: index and placement (mark, text, end or present).

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if not equations:
        return markdown, []
    tolerance = settings["mark_size_tolerance_pt"]
    text = markdown
    report: List[dict] = []
    used: set = set()
    for equation in equations:
        row = f"[equation p{page_number} #{equation['index']}]"
        if row in text:
            report.append({"index": equation["index"], "placement": PLACE_PRESENT})
            continue
        width, height = equation["rect"][2] - equation["rect"][0], equation["rect"][3] - equation["rect"][1]
        chosen = None
        for match in MARK_RE.finditer(text):
            if match.start() in used:
                continue
            if abs(int(match.group(1)) - width) <= tolerance and abs(int(match.group(2)) - height) <= tolerance:
                chosen = match
                break
        line = equation_line(equation)
        if chosen is not None:
            text = text[:chosen.start()] + line + text[chosen.end():]
            used = {start + (len(line) - len(chosen.group(0))) if start > chosen.start() else start for start in used}
            report.append({"index": equation["index"], "placement": PLACE_MARK})
            continue
        anchor = equation.get("anchor_before")
        lines = text.split("\n")
        position = next((i for i, existing in enumerate(lines) if anchor and anchor in " ".join(existing.split()).lower()), None)
        if position is not None:
            lines.insert(position + 1, line)
            text = "\n".join(lines)
            report.append({"index": equation["index"], "placement": PLACE_TEXT})
        else:
            text = text.rstrip("\n") + "\n\n" + line
            report.append({"index": equation["index"], "placement": PLACE_END})
    return text, report
