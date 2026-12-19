# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-17

"""
figure_check - the vision model validates, page by page, the pictures the script found (Issue #126, plan 45, owner 2026-12-17).

Pipeline stage: work-ugs-audit, first phase of the figures step. PyMuPDF finds the pictures of a report by geometry, and a rule
of a script can miss one (measured 2026-12-17: a page-background rectangle hid the pictures of three reports). An evaluation
item may rest on that one picture, so the vision model looks at EVERY page that is not excluded, text pages included, with the
list of what the script found, and names any picture that is missing. A picture it names becomes an element found by vision,
cropped from the page and judged like any other. Nothing the script found is ever removed, an element the model does not see is
only counted, and a page the model cannot answer is `not_run` with its code (R8): no page is skipped silently. Nothing here
names a model tag (R2) and no report text leaves the work folder.
"""
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

SCRIPTS_DIR = Path(__file__).resolve().parent
FIGURE_SCRIPTS = SCRIPTS_DIR.parent.parent / "figure-review" / "scripts"
for _folder in (SCRIPTS_DIR, FIGURE_SCRIPTS):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

import json

import ugs_ask
import ugs_config

PROMPT_FILE = SCRIPTS_DIR.parent / "prompts" / "figure_check.md"
SCHEMAS_FILE = SCRIPTS_DIR.parent / "prompts" / "schemas.json"
SETTING_KEYS = ("dpi", "crop_dpi", "overlap_max_share", "pad_fraction", "min_box_share", "retries")
STATE_FILE = "figure_check.json"
UNTITLED_FOLDER = "untitled"  # the files of the elements with no title live here, as the preparation does
ID_PREFIX = "F-uv"  # starts with F-u, so the untitled-region rule of the preparation applies to it
FOUND_BY = "vision"
LOGO_KIND = "logo"
DONE, NOT_RUN = "done", "not_run"
CODE_INVALID = "invalid"
SPACES_RE = re.compile(r"\s+")


def read_settings(path: Optional[Path] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the settings of the figure check from the configuration file (the `figure_check.*` keys).

    Inputs:
        path (Path or None): the configuration JSON; None reads ugs_config.default_path().

    Outputs:
        settings (dict): dpi, crop_dpi, retries (numbers) and overlap_max_share, pad_fraction, min_box_share (shares).

    Raises:
        ValueError: the file is unreadable or a key is absent, not a number or not positive (R3, the message names the key).
    --------------------------------------------------------------------------
    """
    config_path = ugs_config.default_path() if path is None else Path(path)
    try:
        config = ugs_config.load(config_path)
    except (OSError, ValueError) as exc:
        raise ValueError(f"the figure check settings are unreadable ({config_path.name}): {exc}") from None
    settings: Dict[str, Any] = {}
    for key in SETTING_KEYS:
        value = config.get(f"figure_check.{key}")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise ValueError(f"key 'figure_check.{key}' is missing or not a positive number in {config_path.name}")
        settings[key] = value
    return settings


FIT_KEYS = ("max_long_edge", "photo_colors", "jpeg_quality")


def fit_from(criteria_doc: Dict[str, Any]) -> Dict[str, Any]:
    """
    Purpose: Read the size of the image sent to the model from the figure criteria (`extraction` block), as the other steps do.
    Inputs:
        criteria_doc (dict): the figure criteria document of figure_checks.load_criteria.
    Outputs:
        dict: max_long_edge, photo_colors and jpeg_quality.
    Raises:
        ValueError: a key is missing (R3, the message names it).
    """
    extraction = (criteria_doc or {}).get("extraction") or {}
    try:
        return {key: extraction[key]["value"] for key in FIT_KEYS}
    except (KeyError, TypeError):
        raise ValueError("the figure criteria lack one of extraction." + ", extraction.".join(FIT_KEYS)) from None


def _normal(text: str) -> str:
    """
    Purpose: Collapse the white space of a text, to compare a caption with a line of the page.
    Inputs:
        text (str): any text.
    Outputs:
        str: the text with runs of white space made one space, trimmed.
    """
    return SPACES_RE.sub(" ", text).strip()


def _fractions(rect: List[float], width: float, height: float) -> List[float]:
    """
    Purpose: Give a rectangle in points as fractions of the page, rounded to two decimals, for the prompt.
    Inputs:
        rect (List[float]): x0, y0, x1, y1 in points. width, height (float): the page size in points.
    Outputs:
        List[float]: the four fractions.
    """
    return [round(rect[0] / width, 2), round(rect[1] / height, 2), round(rect[2] / width, 2), round(rect[3] / height, 2)]


def _listed(elements: List[Dict[str, Any]], page: int) -> List[Dict[str, Any]]:
    """
    Purpose: Select the elements of the script on one page, in the order of the list the model is shown (top to bottom).
    Inputs:
        elements (List[dict]): the element records. page (int): the 1-based page.
    Outputs:
        List[dict]: the records of that page that have a rectangle.
    """
    on_page = [element for element in elements if element.get("page") == page and element.get("rect")]
    return sorted(on_page, key=lambda element: (element["rect"][1], element["rect"][0]))


def _validator(count: int) -> Callable[[Any], Tuple[Any, Optional[str]]]:
    """
    Purpose: Build the check of an answer: confirmed numbers inside the list, every missing picture with a kind and a box inside the page.
    Inputs:
        count (int): the number of elements the model was shown.
    Outputs:
        Callable: validate(answer) -> (value, None) when valid, (None, a fault sentence) when not, as ugs_ask.ask expects.
    """
    schema = json.loads(SCHEMAS_FILE.read_text(encoding="utf-8"))["figure_check"]
    kinds = schema["properties"]["visuals"]["items"]["properties"]["kind"]["enum"]

    def validate(answer: Any) -> Tuple[Any, Optional[str]]:
        """
        Purpose: Check one answer of the model against the list it was shown.
        Inputs:
            answer (Any): the decoded JSON answer.
        Outputs:
            tuple: ({confirmed: sorted numbers, visuals: kind, box, caption, reason}, None) or (None, the fault).
        """
        if not isinstance(answer, dict) or not isinstance(answer.get("confirmed"), list) or not isinstance(answer.get("visuals"), list):
            return None, "the answer needs a list `confirmed` and a list `visuals`"
        confirmed = answer["confirmed"]
        if any(isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= count for n in confirmed):
            return None, f"`confirmed` holds numbers from 1 to {count} only"
        visuals = []
        for entry in answer["visuals"]:
            box = entry.get("box") if isinstance(entry, dict) else None
            if (not isinstance(box, list) or len(box) != 4 or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in box)
                    or any(not 0 <= v <= 1 for v in box) or not box[0] < box[2] or not box[1] < box[3]):
                return None, "every missing picture needs a box of four fractions of the page, x0 < x1 and y0 < y1"
            if entry.get("kind") not in kinds:
                return None, "every missing picture needs a kind from the list"
            visuals.append({"kind": entry["kind"], "box": [float(v) for v in box], "caption": str(entry.get("caption") or ""),
                            "reason": str(entry.get("reason") or "")})
        return {"confirmed": sorted(set(confirmed)), "visuals": visuals}, None
    return validate


def _overlap_share(box: List[float], rect: List[float]) -> float:
    """
    Purpose: Measure how much of a box lies inside a rectangle.
    Inputs:
        box (List[float]): x0 y0 x1 y1. rect (List[float]): x0 y0 x1 y1, in the same unit.
    Outputs:
        float: the share of the area of `box` inside `rect`, 0.0 for an empty box or no overlap.
    """
    width = min(box[2], rect[2]) - max(box[0], rect[0])
    height = min(box[3], rect[3]) - max(box[1], rect[1])
    area = (box[2] - box[0]) * (box[3] - box[1])
    return 0.0 if width <= 0 or height <= 0 or area <= 0 else width * height / area


def _next_number(elements: List[Dict[str, Any]], added: List[Dict[str, Any]]) -> int:
    """
    Purpose: Give the number after the highest F-uvNN id already in the element list or among the elements added.
    Inputs:
        elements (List[dict]): the element records. added (List[dict]): the records added by this check.
    Outputs:
        int: the next number; an id the rules renamed is still counted through its `vision_id`.
    """
    numbers = []
    for element in list(elements) + list(added):
        for key in ("element_id", "vision_id"):  # the id the model's picture had before the preparation rules renamed it
            text = str(element.get(key, ""))
            if text.startswith(ID_PREFIX) and text[len(ID_PREFIX):].isdigit():
                numbers.append(int(text[len(ID_PREFIX):]))
    return max(numbers, default=0) + 1


def _page_lines(page: Any) -> List[str]:
    """
    Purpose: List the text lines of a page, to confirm a caption the model read.
    Inputs:
        page (fitz.Page): the page.
    Outputs:
        List[str]: each line with its white space collapsed.
    """
    lines = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            lines.append(_normal("".join(span["text"] for span in line["spans"])))
    return lines


def _crop(page: Any, rect: List[float], path: Path, dpi: int) -> Tuple[int, int]:
    """
    Purpose: Write the part of a page inside a rectangle as a PNG.
    Inputs:
        page (fitz.Page): the page. rect (List[float]): x0 y0 x1 y1 in points. path (Path): the PNG to write. dpi (int): the resolution.
    Outputs:
        Tuple[int, int]: the width and height in pixels.
    """
    import fitz
    path.parent.mkdir(parents=True, exist_ok=True)
    pixmap = page.get_pixmap(dpi=int(dpi), clip=fitz.Rect(*rect))
    pixmap.save(str(path))
    return pixmap.width, pixmap.height


def check_report(pdf_path: Path, elements: List[Dict[str, Any]], pages: List[int], call: Callable, settings: Dict[str, Any],
                 fit: Dict[str, Any], image_dir: Path, figures_dir: Path, state: Optional[Dict[str, Any]] = None,
                 on_page: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Show every given page to the vision model with the list of what the script found, and add the pictures it names that
        the script missed.

    Details:
        A page already `done` in `state` is not asked again, so a stopped run resumes, and the pictures it added keep their
        ids. A named picture is ignored when it is a logo or a speck (under min_box_share of the page) and is a duplicate
        when an element of the script covers overlap_max_share of it, the script's rectangle winning. Anything else is
        padded, cropped from the page into `figures_dir/untitled/F-vNN.png` and added with `found_by: vision`, no title, and
        a caption only when a line of the page holds it exactly (the model never invents one). An element of the script that
        the model does not confirm is kept and counted as unconfirmed. An answer that stays unusable after the asks again
        makes the page `not_run` with its code. A refusal that is not retryable propagates, after `on_page` saved the pages
        done so far.

    Inputs:
        pdf_path (Path): the PDF of the report.
        elements (List[dict]): the element records of the report (elements.json), the ones of earlier loops included.
        pages (List[int]): the 1-based pages to check, normally every page that is not excluded.
        call (Callable): the vision call, call(prompt, schema, images=None) -> dict.
        settings (dict): the result of read_settings.
        fit (dict): max_long_edge, photo_colors and jpeg_quality of the image sent to the model.
        image_dir (Path): where the images of the pages are written.
        figures_dir (Path): the figures folder of the report, where a cropped picture is written.
        state (dict | None): the state saved by an earlier call, to resume.
        on_page (Callable | None): called with the state after each page, to save it.

    Outputs:
        state (dict): `pages` (per page: status, code, confirmed, unconfirmed, duplicates, ignored, added ids), `added` (the
        element records to append to elements.json), `counts` (pages_done, not_run, added, duplicates, ignored, unconfirmed),
        `complete` (true when no page is not run).

    Raises:
        ValueError: a page number is outside the PDF (the number is named).
        NotRun: the model could not be reached (see ugs_ask.ask).
    --------------------------------------------------------------------------
    """
    import fitz
    from figure_image import fit_for_model

    doc: Dict[str, Any] = {"pages": dict((state or {}).get("pages", {})), "added": list((state or {}).get("added", []))}
    # A picture saved by an earlier call whose crop is gone (the report was prepared again) is not trusted: its page is asked
    # again. One whose crop was moved by the rules of the preparation is in the element list by its vision id and stays.
    placed = {element.get("vision_id") for element in elements}
    kept, stale = [], set()
    for record in doc["added"]:
        if (figures_dir / record["file"]).is_file() or record["element_id"] in placed:
            kept.append(record)
        else:
            stale.add(str(record["page"]))
    doc["added"] = kept
    for number in stale:
        doc["pages"].pop(number, None)
    doc["requested"] = list(pages)
    template = PROMPT_FILE.read_text(encoding="utf-8")
    schema = json.loads(SCHEMAS_FILE.read_text(encoding="utf-8"))["figure_check"]
    document = fitz.open(str(pdf_path))
    try:
        for number in pages:
            if not 1 <= number <= document.page_count:
                raise ValueError(f"page {number} is outside the PDF, which has {document.page_count} pages")
        for number in pages:
            if doc["pages"].get(str(number), {}).get("status") == DONE:
                continue
            page = document[number - 1]
            width, height = page.rect.width, page.rect.height
            listed = _listed(list(elements) + doc["added"], number)
            lines = [f"{index}: {element.get('element_type')} {element.get('element_id', '')}, {_fractions(element['rect'], width, height)}, "
                     f"{(element.get('title') or {}).get('text', '') if isinstance(element.get('title'), dict) else (element.get('caption') or '')}".rstrip(" ,")
                     for index, element in enumerate(listed, start=1)]
            prompt = template.replace("{{LIST}}", "\n".join(lines) if lines else "(the program found nothing on this page)")
            raw = image_dir / f"figure_check_p{number:03d}_raw.png"
            raw.parent.mkdir(parents=True, exist_ok=True)
            page.get_pixmap(dpi=int(settings["dpi"])).save(str(raw))
            fitted = fit_for_model(raw, image_dir, fit["max_long_edge"], fit["photo_colors"], fit["jpeg_quality"])
            image = str(image_dir / fitted["file"])
            answer = ugs_ask.ask_usable(call, prompt, schema, [image], None, _validator(len(listed)), retries=int(settings["retries"]))
            if answer is None:
                doc["pages"][str(number)] = {"status": NOT_RUN, "code": CODE_INVALID}
            else:
                doc["pages"][str(number)] = _settle_page(page, number, listed, answer, doc, elements, settings, figures_dir)
            if on_page is not None:
                on_page(_with_counts(doc))
    finally:
        document.close()
    return _with_counts(doc)


def _settle_page(page: Any, number: int, listed: List[Dict[str, Any]], answer: Dict[str, Any], doc: Dict[str, Any],
                 elements: List[Dict[str, Any]], settings: Dict[str, Any], figures_dir: Path) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Turn the validated answer of one page into its record and the elements it adds to `doc["added"]`.

    Inputs:
        page (fitz.Page): the page.
        number (int): its 1-based number.
        listed (List[dict]): the elements the model was shown.
        answer (dict): the validated answer, confirmed and visuals.
        doc (dict): the state, whose `added` list receives the new element records.
        elements (List[dict]): the element records of the report, for the next id.
        settings (dict): the figure check settings.
        figures_dir (Path): where a cropped picture is written.

    Outputs:
        dict: status done, confirmed, unconfirmed, duplicates, ignored and the ids added on this page.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    width, height = page.rect.width, page.rect.height
    rects = [[element["rect"][0] / width, element["rect"][1] / height, element["rect"][2] / width, element["rect"][3] / height]
             for element in listed]
    record = {"status": DONE, "confirmed": len(answer["confirmed"]), "unconfirmed": len(listed) - len(answer["confirmed"]),
              "duplicates": 0, "ignored": 0, "added": []}
    page_lines = None
    for visual in answer["visuals"]:
        box = visual["box"]
        if visual["kind"] == LOGO_KIND or (box[2] - box[0]) * (box[3] - box[1]) < settings["min_box_share"]:
            record["ignored"] += 1
        elif any(_overlap_share(box, rect) >= settings["overlap_max_share"] for rect in rects):
            record["duplicates"] += 1
        else:
            pad = settings["pad_fraction"]
            crop = [max(0.0, box[0] - pad) * width, max(0.0, box[1] - pad) * height,
                    min(1.0, box[2] + pad) * width, min(1.0, box[3] + pad) * height]
            element_id = f"{ID_PREFIX}{_next_number(elements, doc['added']):02d}"
            file_name = f"{UNTITLED_FOLDER}/{element_id}.png"
            pixels = _crop(page, crop, figures_dir / file_name, settings["crop_dpi"])
            if page_lines is None:
                page_lines = _page_lines(page)
            caption = _normal(visual["caption"]) if _normal(visual["caption"]) in page_lines else ""
            doc["added"].append({"element_id": element_id, "vision_id": element_id, "figure_id": element_id, "element_type": "figure", "page": number,
                                 "rect": [round(v, 2) for v in crop], "file": file_name, "title": None, "caption": caption,
                                 "legend": "", "notes": [], "source": "raster", "found_by": FOUND_BY,
                                 "found_kind": visual["kind"], "drawing_area_ratio": 1.0, "pixel_size": list(pixels),
                                 "title_kind_mismatch": None, "title_kind_source": None})
            record["added"].append(element_id)
            rects.append(box)  # a second box over the same picture, in the same answer, is a duplicate
    return record


def _with_counts(doc: Dict[str, Any]) -> Dict[str, Any]:
    """The state with its totals and `complete`; numbers only, so the cloud agent may read it."""
    pages = doc["pages"].values()
    done = [p for p in pages if p["status"] == DONE]
    counts = {"pages_done": len(done), "not_run": sum(1 for p in pages if p["status"] == NOT_RUN),
              "added": len(doc["added"]), "duplicates": sum(p["duplicates"] for p in done),
              "ignored": sum(p["ignored"] for p in done), "unconfirmed": sum(p["unconfirmed"] for p in done)}
    requested = doc.get("requested") or []
    every_page = all(doc["pages"].get(str(number), {}).get("status") == DONE for number in requested)
    return {"pages": doc["pages"], "added": doc["added"], "counts": counts, "requested": requested,
            "complete": counts["not_run"] == 0 and every_page}
