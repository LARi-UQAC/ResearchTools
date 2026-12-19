# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-17

"""
heading_check - validate the headings of a report against the PDF itself (Issue #126, owner 2026-12-17).

Pipeline stage: work-ugs-audit, before the sections are located. The converter gives the headings of a report, and a converter
sometimes takes a body sentence for a title or misses a title. Two checks, the first with no model. The layout check reads the
text layer of the PDF: a heading is printed larger or bolder than the body text, a body sentence is not. A heading the layout
confirms is kept. A heading the layout doubts (a line in the body style, or a title the text layer does not hold) and a line
that looks like a heading and is not in the list are put to the vision model, one call per page, on the image of the page. A
heading the model rejects is dropped, a line it confirms is added. Nothing here names a model tag (R2) and no report text
leaves the work folder.
"""
import math
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

SCRIPTS_DIR = Path(__file__).resolve().parent
FIGURE_SCRIPTS = SCRIPTS_DIR.parent.parent / "figure-review" / "scripts"
for _folder in (SCRIPTS_DIR, FIGURE_SCRIPTS):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

import difflib
import json

import ugs_ask
import ugs_config
import ugs_sections

PROMPT_FILE = SCRIPTS_DIR.parent / "prompts" / "heading_check.md"
SCHEMAS_FILE = SCRIPTS_DIR.parent / "prompts" / "schemas.json"
SETTING_KEYS = ("size_ratio", "max_words", "edge_share", "repeat_share", "max_candidates", "dpi", "match_ratio")
# The tolerances of the text layer that no caller injects: they are read once from the shipped configuration (R0).
TOLERANCE_KEYS = ("row_overlap", "similar_length", "min_prefix_chars", "line_shown_chars", "retries")
_SHIPPED: Dict[str, Any] = {}
VERDICT_LAYOUT, VERDICT_SUSPECT, VERDICT_ABSENT = "layout", "suspect", "absent"
BOLD_FLAG = 16  # the bold bit of a PyMuPDF span
SENTENCE_END = (".", ";", ",", ":")
NON_WORD_RE = re.compile(r"[^0-9a-z]+")


def _setting(key: str) -> Any:
    """One tolerance of the shipped configuration (headings.<key>), read once; the tolerances of the text layer live in the file (R0)."""
    if not _SHIPPED:
        _SHIPPED.update(read_tolerances())
    return _SHIPPED[key]


def read_tolerances(path: Optional[Path] = None) -> Dict[str, Any]:
    """
    Purpose: Read the tolerances of the text layer (TOLERANCE_KEYS) from the configuration file.
    Inputs:
        path (Path or None): the configuration JSON; None reads ugs_config.default_path().
    Outputs:
        dict: row_overlap, similar_length (shares), min_prefix_chars, line_shown_chars and retries (numbers).
    Raises:
        ValueError: the file is unreadable or a key is absent, not a number or not positive (the message names the key).
    """
    return _read_keys(TOLERANCE_KEYS, path)


def read_settings(path: Optional[Path] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the settings of the heading check from the configuration file (the `headings.*` keys).

    Inputs:
        path (Path or None): the configuration JSON; None reads ugs_config.default_path().

    Outputs:
        settings (dict): size_ratio (float), max_words, max_candidates (ints), edge_share, repeat_share (floats), dpi (int).

    Raises:
        ValueError: the file is unreadable or a key is absent, not a number or not positive (R3, the message names the file).
    --------------------------------------------------------------------------
    """
    return _read_keys(SETTING_KEYS, path)


def _read_keys(keys: Tuple[str, ...], path: Optional[Path]) -> Dict[str, Any]:
    """The `headings.<key>` values of `keys` from the configuration file, each a positive number (R3: a missing one is named)."""
    config_path = ugs_config.default_path() if path is None else Path(path)
    try:
        config = ugs_config.load(config_path)
    except (OSError, ValueError) as exc:
        raise ValueError(f"the heading check settings are unreadable ({config_path.name}): {exc}") from None
    settings: Dict[str, Any] = {}
    for key in keys:
        value = config.get(f"headings.{key}")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise ValueError(f"key 'headings.{key}' is missing or not a positive number in {config_path.name}")
        settings[key] = value
    return settings


def _normal(text: str) -> str:
    """The text with accents, case and every non-alphanumeric character removed, so two spellings of a title compare."""
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(char for char in plain if not unicodedata.combining(char)).lower()
    return NON_WORD_RE.sub("", plain)


def _line_record(line: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        One text line of a PyMuPDF page dictionary as the piece the row merge works on: its text read left to right, its largest
        size, its bold characters and its place.

    Details:
        The spans of a line are read in their place on the page, not in the order of the content stream. Measured 2026-12-17
        on a real report: a generator wrote the letters with a descender (q, g, p, y) out of order, the text read from the
        stream had them in the wrong place, and four titles that were plainly printed in bold were not recognised.

    Inputs:
        line (dict): a line of `page.get_text("dict")`, with spans and bbox.

    Outputs:
        record (dict or None): text, size, bold_chars, y0, y1, x0, chars; None when the line holds no visible text.
    --------------------------------------------------------------------------
    """
    spans = sorted((span for span in line.get("spans", []) if span.get("text", "").strip()), key=lambda span: span["bbox"][0])
    if not spans:
        return None
    text = " ".join("".join(span["text"] for span in spans).split())
    chars = sum(len(span["text"].strip()) for span in spans)
    bold_chars = sum(len(span["text"].strip()) for span in spans
                     if span.get("flags", 0) & BOLD_FLAG or "bold" in span.get("font", "").lower())
    return {"text": text, "size": max(span["size"] for span in spans), "bold_chars": bold_chars,
            "y0": line["bbox"][1], "y1": line["bbox"][3], "x0": line["bbox"][0], "chars": chars}


def _page_lines(pdf_path: Path) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The text lines of every page of the PDF with their layout: size, weight and place.

    Inputs:
        pdf_path (Path): the PDF.

    Outputs:
        pages (List[dict]): one per page with `height` and `lines`, each line a dict with text, norm (the compared form),
        size (the largest size of its text), bold (most of its characters are bold), words, y0 and y1.
    --------------------------------------------------------------------------
    """
    import fitz  # the PDF reader of the toolkit, imported here so the pure helpers need no PDF library

    pages: List[Dict[str, Any]] = []
    document = fitz.open(str(pdf_path))
    try:
        for page in document:
            lines: List[Dict[str, Any]] = []
            for block in page.get_text("dict").get("blocks", []):
                for line in block.get("lines", []):
                    record = _line_record(line)
                    if record is not None:
                        lines.append(record)
            pages.append({"height": page.rect.height, "lines": [_finish(group) for group in _same_row(lines)]})
    finally:
        document.close()
    return pages


def _same_row(lines: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """
    The pieces of text that sit on one row of the page, left to right: a numbered title is often printed as the number and the
    words in two pieces (measured 2026-12-17 on a real report: 42 of 78 titles were two pieces on one row), and a piece
    belongs to the row when it overlaps the row vertically by more than half of the smaller height.
    """
    rows: List[List[Dict[str, Any]]] = []
    for line in sorted(lines, key=lambda item: (item["y0"], item["x0"])):
        for row in rows:
            top, bottom = max(row[0]["y0"], line["y0"]), min(row[0]["y1"], line["y1"])
            if bottom - top > _setting("row_overlap") * min(row[0]["y1"] - row[0]["y0"], line["y1"] - line["y0"]):
                row.append(line)
                break
        else:
            rows.append([line])
    return [sorted(row, key=lambda item: item["x0"]) for row in rows]


def _finish(row: List[Dict[str, Any]]) -> Dict[str, Any]:
    """One line record from the pieces of a row: the text joined, the largest size, bold when most characters are bold."""
    text = " ".join(" ".join(piece["text"] for piece in row).split())
    chars = sum(piece["chars"] for piece in row)
    return {"text": text, "norm": _normal(text), "size": max(piece["size"] for piece in row),
            "bold": sum(piece["bold_chars"] for piece in row) * 2 > chars, "words": len(text.split()),
            "y0": min(piece["y0"] for piece in row), "y1": max(piece["y1"] for piece in row), "chars": chars}


def _body_size(pages: List[Dict[str, Any]]) -> float:
    """The most common text size by characters, 0.0 when the text layer is empty."""
    counts: Counter = Counter()
    for page in pages:
        for line in page["lines"]:
            counts[round(line["size"], 1)] += line["chars"]
    return counts.most_common(1)[0][0] if counts else 0.0


def body_size(pdf_path: Path) -> float:
    """
    --------------------------------------------------------------------------
    Purpose:
        The size of the body text of a PDF: the size that most of its characters are printed in.

    Inputs:
        pdf_path (Path): the PDF.

    Outputs:
        size (float): the modal size in points rounded to one decimal, 0.0 when the PDF has no text layer.
    --------------------------------------------------------------------------
    """
    return _body_size(_page_lines(pdf_path))


def _same_text(norm_line: str, norm_title: str, ratio: float) -> bool:
    """
    A line is the title when equal after normalisation, when one is the start of the other (a wrapped title), or when they are
    alike (similarity at least `ratio` and lengths within a quarter): the text layer of a PDF and the text a converter read
    from the picture of the page differ by a letter or two (measured 2026-12-17, four titles of one report, similarity 0.90
    to 0.96).
    """
    if not norm_line or not norm_title:
        return False
    if norm_line == norm_title:
        return True
    shorter, longer = sorted((norm_line, norm_title), key=len)
    if len(shorter) >= _setting("min_prefix_chars") and longer.startswith(shorter):
        return True
    return (len(shorter) >= _setting("min_prefix_chars") and len(shorter) >= _setting("similar_length") * len(longer)
            and difflib.SequenceMatcher(None, norm_line, norm_title).ratio() >= ratio)


def _heading_like(line: Dict[str, Any], body: float, settings: Dict[str, Any]) -> bool:
    """A short line printed larger than the body text or in bold."""
    return line["words"] <= settings["max_words"] and (line["size"] >= body * settings["size_ratio"] or line["bold"])


def classify(headings: List[Dict[str, Any]], pdf_path: Path, settings: Dict[str, Any]) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Judge each listed heading by the layout of the PDF, and find the lines that look like a heading and are not listed.

    Details:
        A heading is `layout` when a line of its page has its text and is printed heading-like, `suspect` when a line has its
        text but in the body style, `absent` when no line of the page has its text. A candidate is a short line larger than
        the body text, or bold and numbered, that no heading matches, outside the top and bottom bands of the page
        (`edge_share`), not repeated on `repeat_share` of the pages (a running header), not a caption (the not-a-section
        patterns), not ending as a sentence, at most `max_candidates` in document order.

    Inputs:
        headings (List[dict]): the headings, each with id, page and title.
        pdf_path (Path): the PDF.
        settings (dict): the result of read_settings.

    Outputs:
        found (dict): verdicts (heading id to layout, suspect or absent), candidates (list of page, title) and
        no_text_layer (True when the PDF holds no text, every verdict is then `absent` and nothing is judged).
    --------------------------------------------------------------------------
    """
    pages = _page_lines(pdf_path)
    body = _body_size(pages)
    if body == 0.0:
        return {"verdicts": {heading["id"]: VERDICT_ABSENT for heading in headings}, "candidates": [], "no_text_layer": True}
    verdicts: Dict[str, str] = {}
    listed: Dict[int, List[str]] = {}
    for heading in headings:
        norm = _normal(heading["title"])
        listed.setdefault(heading["page"], []).append(norm)
        lines = pages[heading["page"] - 1]["lines"] if 1 <= heading["page"] <= len(pages) else []
        matched = [line for line in lines if _same_text(line["norm"], norm, settings["match_ratio"])]
        if any(_heading_like(line, body, settings) for line in matched):
            verdicts[heading["id"]] = VERDICT_LAYOUT
        else:
            verdicts[heading["id"]] = VERDICT_SUSPECT if matched else VERDICT_ABSENT
    repeats: Counter = Counter()
    for page in pages:
        for norm in {line["norm"] for line in page["lines"]}:
            repeats[norm] += 1
    repeat_floor = max(2, math.ceil(settings["repeat_share"] * len(pages)))
    skip_patterns = ugs_sections.read_settings()["not_section_patterns"]
    candidates: List[Dict[str, Any]] = []
    for number, page in enumerate(pages, start=1):
        edge = page["height"] * settings["edge_share"]
        for line in page["lines"]:
            if len(candidates) >= settings["max_candidates"]:
                break
            numbered = ugs_sections.NUMBER_RE.match(line["text"]) is not None
            looks = line["words"] <= settings["max_words"] and (line["size"] >= body * settings["size_ratio"]
                                                                or (line["bold"] and numbered))
            if (not looks or line["y0"] < edge or line["y1"] > page["height"] - edge or repeats[line["norm"]] >= repeat_floor
                    or line["text"].endswith(SENTENCE_END) or len(line["norm"]) < 2
                    or any(_same_text(line["norm"], norm, settings["match_ratio"]) for norm in listed.get(number, []))
                    or any(pattern.search(line["text"]) for pattern in skip_patterns)):
                continue
            candidates.append({"page": number, "title": line["text"]})
    return {"verdicts": verdicts, "candidates": candidates, "no_text_layer": False}


def _schema() -> dict:
    """The answer schema of the heading question, read from prompts/schemas.json."""
    return json.loads(SCHEMAS_FILE.read_text(encoding="utf-8"))["heading_check"]


def _validator(count: int) -> Callable[[Any], Tuple[Any, Optional[str]]]:
    """The check of an answer: every numbered line once, each with a true or false."""
    def validate(answer: Any) -> Tuple[Any, Optional[str]]:
        lines = answer.get("lines") if isinstance(answer, dict) else None
        if not isinstance(lines, list):
            return None, "the answer has no list `lines`"
        seen: Dict[int, bool] = {}
        for entry in lines:
            index = entry.get("index") if isinstance(entry, dict) else None
            flag = entry.get("is_heading") if isinstance(entry, dict) else None
            if isinstance(index, bool) or not isinstance(index, int) or not 1 <= index <= count or not isinstance(flag, bool):
                return None, f"every entry needs an index from 1 to {count} and a true or false is_heading"
            if index in seen:
                return None, f"line {index} is answered twice"
            seen[index] = flag
        if len(seen) != count:
            return None, f"the answer must hold each of the {count} lines exactly once"
        return seen, None
    return validate


def _place(candidate: Dict[str, Any], pages_md: List[str], snippet_chars: int, ratio: float) -> Optional[Dict[str, Any]]:
    """The heading dict of a confirmed candidate, at the line of its page text that has its words, None when there is none."""
    if not 1 <= candidate["page"] <= len(pages_md):
        return None
    lines = pages_md[candidate["page"] - 1].split("\n")
    norm = _normal(candidate["title"])
    index = next((i for i, line in enumerate(lines)
                  if _same_text(_normal(ugs_sections.EMPHASIS_RE.sub("", line.lstrip("# "))), norm, ratio)), None)
    if index is None:
        return None
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    following = next((line for line in lines[index + 1:] if line.strip()), "")
    snippet = " ".join(ugs_sections.EMPHASIS_RE.sub("", "" if ugs_sections.HEADING_RE.match(following) else following).split())
    return {"id": "", "page": candidate["page"], "line": index, "level": 2, "title": candidate["title"],
            "first_on_page": index == first, "snippet": snippet[:snippet_chars]}


def validate(headings: List[Dict[str, Any]], pages_md: List[str], pdf_path: Path, call: Callable, settings: Dict[str, Any],
             image_dir: Path, fit: Dict[str, Any], retries: Optional[int] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Settle the headings of a report: keep the ones the layout confirms, put the ones printed in the body style and the
        lines that look like a heading to the vision model, one call per page, and return the corrected list.

    Details:
        A heading the model rejects is dropped. A candidate it confirms is added at the line of the page text that has its
        words, or reported as `unplaced` when no line does. An answer that stays unusable after `retries` asks again keeps
        every heading of that page and adds nothing (`unanswered`). A PDF with no text layer judges nothing. The ids and
        the depths are given again at the end.

    Inputs:
        headings (List[dict]): the headings of build_headings.
        pages_md (List[str]): the page texts, the first one being page 1.
        pdf_path (Path): the PDF of the report.
        call (Callable): the vision call, call(prompt, schema, images=None) -> dict.
        settings (dict): the result of read_settings.
        image_dir (Path): where the images of the pages are written.
        fit (dict): max_long_edge, photo_colors and jpeg_quality of the image sent to the model.
        retries (int | None): the number of asks again after an unusable answer; None reads headings.retries.

    Outputs:
        result (tuple): the kept headings and a report with layout, asked, dropped, added, unplaced (lists of page and
        title), unanswered, absent (the titles the text layer lacks, kept) and no_text_layer.

    Raises:
        NotRun: the model could not be reached (see ugs_ask.ask).
    --------------------------------------------------------------------------
    """
    report: Dict[str, Any] = {"layout": 0, "asked": 0, "dropped": [], "added": [], "unplaced": [], "unanswered": 0,
                              "absent": 0, "no_text_layer": False}
    found = classify(headings, pdf_path, settings)
    if found["no_text_layer"]:
        report["no_text_layer"] = True
        return headings, report
    verdicts = found["verdicts"]
    report["layout"] = sum(1 for verdict in verdicts.values() if verdict == VERDICT_LAYOUT)
    # A title the text layer does not hold at all (a page that is a picture, a spelling the converter chose) can be neither
    # confirmed nor refuted by the layout, so it is kept and counted: the model never removes a section on that evidence
    # (2026-12-17: it dropped the title that opened the section of an item, and the item lost its section).
    report["absent"] = sum(1 for verdict in verdicts.values() if verdict == VERDICT_ABSENT)
    doubtful = [heading for heading in headings if verdicts[heading["id"]] == VERDICT_SUSPECT]
    pages = sorted({heading["page"] for heading in doubtful} | {candidate["page"] for candidate in found["candidates"]})
    if not pages:
        return headings, report
    import fitz
    from figure_image import fit_for_model

    template = PROMPT_FILE.read_text(encoding="utf-8")
    schema = _schema()
    snippet_chars = ugs_sections.read_settings()["heading_text_chars"]
    dropped_ids: set = set()
    added: List[Dict[str, Any]] = []
    document = fitz.open(str(pdf_path))
    try:
        for number in pages:
            asked = [("heading", heading) for heading in doubtful if heading["page"] == number]
            asked += [("candidate", candidate) for candidate in found["candidates"] if candidate["page"] == number]
            titles = [item["title"][:int(_setting("line_shown_chars"))] for _kind, item in asked]
            prompt = template.replace("{{LINES}}", "\n".join(f"{i}: {title}" for i, title in enumerate(titles, start=1)))
            image = None
            if 1 <= number <= document.page_count:
                raw = image_dir / f"headings_p{number:03d}_raw.png"
                raw.parent.mkdir(parents=True, exist_ok=True)
                document[number - 1].get_pixmap(dpi=int(settings["dpi"])).save(str(raw))
                fitted = fit_for_model(raw, image_dir, fit["max_long_edge"], fit["photo_colors"], fit["jpeg_quality"])
                image = str(image_dir / fitted["file"])
            report["asked"] += 1
            answer = ugs_ask.ask_usable(call, prompt, schema, [image] if image else None, None, _validator(len(asked)),
                                 retries=int(_setting("retries")) if retries is None else retries)
            if answer is None:
                report["unanswered"] += 1
                continue
            for index, (kind, item) in enumerate(asked, start=1):
                if kind == "heading" and not answer[index]:
                    dropped_ids.add(item["id"])
                    report["dropped"].append({"page": item["page"], "title": item["title"]})
                elif kind == "candidate" and answer[index]:
                    placed = _place(item, pages_md, snippet_chars, settings["match_ratio"])
                    if placed is None:
                        report["unplaced"].append({"page": item["page"], "title": item["title"]})
                    else:
                        added.append(placed)
                        report["added"].append({"page": item["page"], "title": item["title"]})
    finally:
        document.close()
    kept = [heading for heading in headings if heading["id"] not in dropped_ids] + added
    return ugs_sections.renumber(kept), report
