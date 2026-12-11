import json
import re
import os
from pathlib import Path
from typing import Callable, List, Dict, Any, Optional, Tuple

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))

_SKILLS_DIR = Path(__file__).resolve().parent.parent.parent
_FIGURE_REVIEW_SCRIPTS = _SKILLS_DIR / "figure-review" / "scripts"
_SHIPPED_CRITERIA = _SKILLS_DIR / "figure-review" / "assets" / "figure_criteria.json"
sys.path.insert(0, str(_FIGURE_REVIEW_SCRIPTS))

from figure_checks import failure_comment, load_criteria
from grade_total import compute, recompute
import ugs_grade
from ugs_config import default_path


class ScoreNotReproduced(ValueError):
    """Raised when a stored section score is not the one its elements give (plan 29, owner 2026-11-27).

    The ledger note carries the code, never the score, so the run is blocked with the code it names.
    """

    code = "score_not_reproduced"
    # The ledger note has at most 60 characters and names the remedy (review round 2, finding 4).
    ledger_note = "error=score_not_reproduced; run --recompute"
    REMEDY = ("re-run the section scores with grade_total.py RUBRIC GRADE --recompute --write OUT --yes, then rerun "
              "assemble on OUT")


def check_scores(rubric: dict, grade: dict) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Stop the assembly when a stored section score is not reproduced by the same recomputation the command uses
        (plan 29, Task 2). An item with no elements or no stored score is not compared.
    Inputs:
        rubric (dict): the rubric of the report.
        grade (dict): the grade of the report, as grade.json holds it.
    Outputs:
        None.
    Raises:
        ScoreNotReproduced: naming the ids of the items whose stored score differs from the recomputed one.
    --------------------------------------------------------------------------
    """
    result = recompute(rubric, grade, ugs_grade.load_grade_scale(), ugs_grade.read_grade_step(default_path()))
    differing = [item["item_id"] for item in result["items"] if item["match"] is False]
    if differing:
        raise ScoreNotReproduced("stored score not reproduced for items: " + ", ".join(differing)
                                 + "; remedy: " + ScoreNotReproduced.REMEDY)
from pdf_annotate import annotate
from pdf_annex import AnnexError, DEFAULT_LABELS, TITLE_KIND_CODES, TITLE_PLACEMENT_CHECK_ID, render_rows, build_html, append_annex, load_labels, render_checks, render_citation_tables, item_comment
from ref_check import check_all, _default_resolver
from ugs_text import REF_HEADING_RE, split_body_and_references
from ugs_tables import load_elements
import ugs_config
import element_labels
import crossref_checks
import reference_table
import citation_table
import front_matter
from crossref_checks import (TITLE_KIND_CHECK_ID, run_checks, load_settings as load_checks_settings, DEFAULT_MARKERS_PATH,
                             misplaced_citations, load_citation_rules)

REPORT_LANGUAGES = ("fr", "en")
CHECKS_FILE_NAME = "checks.json"
CITATION_CHECK_ID = crossref_checks.CITATION_CHECK_ID
FIGURE_COUNT_CHECK_ID = crossref_checks.FIGURE_COUNT_CHECK_ID
TABLE_COUNT_CHECK_ID = crossref_checks.TABLE_COUNT_CHECK_ID
UNTITLED_CHECK_ID = crossref_checks.UNTITLED_CHECK_ID
APPENDIX_CHECK_ID = crossref_checks.APPENDIX_CHECK_ID
APPENDIX_STATUS = {"ok": "ok", "not_ok": "not_ok", "not_applicable": "not_applicable"}
CITATION_CODE = "CIT"
CITATION_KIND = "citation"
META_NAME_KEY = "reports.meta_file_name"
ELEMENTS_NAME_KEY = "reports.elements_file_name"
EXCLUDED_PAGES_KEY = "excluded_pages"


def _body_pages(pages: List[str]) -> List[str]:
    """
    Purpose: Keep the pages before the reference list, the only pages a citation placement is judged on (N5).
    Details: The page holding the reference heading is kept up to that heading (F6); later pages are dropped.
    Inputs:
        pages: List[str] - the page texts of the report.
    Outputs:
        List[str] - the body pages, all of them when no reference list is found.
    Raises:
        None.
    """
    for index in range(1, len(pages) + 1):
        if split_body_and_references(pages[:index])[1]:
            kept = []
            for line in pages[index - 1].split("\n"):  # F6: the body lines before the reference heading stay
                if REF_HEADING_RE.match(line.strip()):
                    break
                kept.append(line)
            return pages[:index - 1] + ["\n".join(kept)]
    return list(pages)


def citation_placement_row(body_pages: List[str], language: str) -> dict:
    """
    Purpose: Build the check row of misplaced citations for checks.json and the annex (N5).
    Inputs:
        body_pages: List[str] - the body page texts (see _body_pages).
        language: str - the report language, selecting the abbreviations of citation_rules.json.
    Outputs:
        dict - {"id", "status" (ok or not_ok), "detail": {"count": n}}.
    Raises:
        CrossrefConfigError: the citation rules file lacks the language (R3).
    """
    found = misplaced_citations(body_pages, load_citation_rules(language))
    status = "ok" if not found else "not_ok"
    return {"id": CITATION_CHECK_ID, "status": status, "detail": {"count": len(found)}}


def citation_annotations(body_pages: List[str], language: str) -> List[dict]:
    """
    Purpose: One annotation per misplaced citation, with its quote and its comment in the report language (N5).
    Inputs:
        body_pages: List[str] - the body page texts (see _body_pages).
        language: str - the report language.
    Outputs:
        List[dict] - annotations with page, kind, code, quote, rect and comment.
    Raises:
        CrossrefConfigError: the citation rules file lacks the language (R3).
    """
    comment = load_labels(DEFAULT_LABELS, language)["citation_comment"]
    return [{"page": found["page"], "kind": CITATION_KIND, "code": CITATION_CODE, "quote": found["quote"],
             "rect": None, "comment": comment}
            for found in misplaced_citations(body_pages, load_citation_rules(language))]


COUNT_STATUS_TO_CHECK = {"ok": "ok", "mismatch": "not_ok", "not_found": "not_applicable"}


def title_kind_row(figures: Optional[dict]) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the title_kind check row of the annex (N7, plan 20): every element whose printed title contradicts its
        kind, by id.

    Details:
        The row reflects the script's flags and the annotations are built from the same field, so the two always
        agree. not_ok with the ids when any element carries a flag, whatever the vision role did; ok when the keys
        exist and nothing is flagged. not_applicable only when no element record carries the keys (an absent figures
        file, or one written before the key existed), never ok: an old run must not read as a pass.

    Inputs:
        figures (dict | None): the figures.json of the report, None when absent.

    Outputs:
        row (dict): id, status and detail (ids only).

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    records = (figures or {}).get("figures", [])
    if not any("title_kind_mismatch" in record for record in records):
        return {"id": TITLE_KIND_CHECK_ID, "status": "not_applicable", "detail": {}}
    ids = [record["figure_id"] for record in records if record.get("title_kind_mismatch")]
    if not ids:
        return {"id": TITLE_KIND_CHECK_ID, "status": "ok", "detail": {}}
    return {"id": TITLE_KIND_CHECK_ID, "status": "not_ok", "detail": {"ids": ids}}


def title_kind_annotations(figures: dict, language: str) -> List[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        One PDF annotation per element whose title contradicts its kind (N7, plan 20), with the comment of its code in
        the report language. A vision-only candidate is never annotated (review B).

    Details:
        The annotation quotes the printed caption (the title) when the record has one; otherwise it is placed on the
        element rectangle.

    Inputs:
        figures (dict): the figures.json of the report.
        language (str): "fr" or "en".

    Outputs:
        annotations (list[dict]): page, kind, code, quote (the caption), rect and comment, as the other annotations.

    Raises:
        AnnexError: from load_labels when a comment is missing from annex_labels.json (R3).
    --------------------------------------------------------------------------
    """
    comments = load_labels(DEFAULT_LABELS, language)["title_kind_comments"]
    annotations = []
    for record in figures.get("figures", []):
        code = record.get("title_kind_mismatch")
        if code not in TITLE_KIND_CODES:
            continue
        # Review round 1, finding 6: drawn on the stored title rectangle, as the placement notes are.
        rect = (record.get("title") or {}).get("rect") or record.get("rect")
        annotations.append({"page": record.get("page"), "kind": "figure", "code": code,
                            "quote": record.get("caption") or None, "rect": rect,
                            "comment": comments[code], "on_rect": True})
    return annotations


# Plan 24 Task 3: the title the house rule expects, per element type (figure: centred below; table: left above).
EXPECTED_PLACEMENT = {"figure": ("below", "center"), "table": ("above", "left"), "table_image": ("above", "left")}
IN_IMAGE_POSITION_PREFIX = "in_image"


def placement_code(element: dict) -> Optional[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the placement finding of one element's title (plan 24, Task 3), or None when the element is untitled or
        its title follows the house rule.

    Details:
        A title drawn inside the image is always a finding ("in_image"). A figure title must lie below the figure and
        be centred; a table title above the table and left-aligned. Notes below a table are not checked here.

    Inputs:
        element (dict): an element record of elements.json (title, element_type).

    Outputs:
        str | None: "in_image", "figure_misplaced", "table_misplaced", or None.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    title = element.get("title")
    if not title:
        return None
    position = str(title.get("position") or "")
    if position.startswith(IN_IMAGE_POSITION_PREFIX):
        return "in_image"
    kind = element.get("element_type")
    if kind not in EXPECTED_PLACEMENT:
        return None
    expected_position, expected_alignment = EXPECTED_PLACEMENT[kind]
    if position == expected_position and title.get("alignment") == expected_alignment:
        return None
    return "figure_misplaced" if kind == "figure" else "table_misplaced"


def title_placement_row(elements: Optional[List[dict]]) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the title_placement check row of the annex (plan 24, Task 3): every titled element whose title is placed
        against the house rule, by id.

    Details:
        not_applicable when no element carries a title (or no element file exists), never ok in that case. not_ok with
        the ids of the findings, ok when every title follows the rule.

    Inputs:
        elements (list[dict] | None): the records of elements.json, None when the file is absent.

    Outputs:
        dict: id, status and detail (ids only).

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    records = elements or []
    if not any(record.get("title") for record in records):
        return {"id": TITLE_PLACEMENT_CHECK_ID, "status": "not_applicable", "detail": {}}
    ids = [str(record.get("element_id")) for record in records if placement_code(record) is not None]
    if not ids:
        return {"id": TITLE_PLACEMENT_CHECK_ID, "status": "ok", "detail": {}}
    return {"id": TITLE_PLACEMENT_CHECK_ID, "status": "not_ok", "detail": {"ids": ids}}


def title_placement_annotations(elements: List[dict], language: str) -> List[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        One PDF annotation per title placed against the house rule (plan 24, Task 3), with the comment of its code in
        the report language.

    Details:
        A text title is quoted so the annotation sits on its words; a title drawn inside the image has no text layer,
        so its annotation carries no quote and is placed on the element rectangle.

    Inputs:
        elements (list[dict]): the records of elements.json.
        language (str): "fr" or "en".

    Outputs:
        list[dict]: page, kind, code, quote, rect and comment, as the other annotations.

    Raises:
        AnnexError: from load_labels when a comment is missing from annex_labels.json (R3).
    --------------------------------------------------------------------------
    """
    comments = load_labels(DEFAULT_LABELS, language)["title_placement_comments"]
    annotations = []
    for record in elements:
        code = placement_code(record)
        if code is None:
            continue
        quote = None if code == "in_image" else (record["title"].get("text") or None)
        # The note sits on the title rectangle when it is stored (plan 28), else on the element rectangle; a quote no
        # page holds is drawn on that rectangle by pdf_annotate, so no finding goes without its note.
        rect = record["title"].get("rect") or record.get("rect")
        # The annotation colours have no table kind (annotation.colors): a table is annotated as a figure, as title_kind does.
        annotations.append({"page": record.get("page"), "kind": "figure", "code": code, "quote": quote,
                            "rect": rect, "comment": comments[code], "on_rect": True})
    return annotations


def count_rows(meta: dict) -> List[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Turn the declared against extracted counts of a report (report_meta.json, plan 6, E2) into two check rows,
        one for the figures and one for the tables, shown in the annex.

    Details:
        A mismatch is `not_ok` and shows the declared and the extracted count; a list not found, or a report prepared
        before the counts existed, is `not_applicable` with no number. The printed numbers that differ stay in
        report_meta.json: the annex shows the counts only.

    Inputs:
        meta (dict): the report_meta.json of the report ({} when the file is absent).

    Outputs:
        List[dict]: the rows figure_counts, table_counts and untitled_elements, each with id, status and detail.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    rows = []
    for check_id, kind in ((FIGURE_COUNT_CHECK_ID, "figure"), (TABLE_COUNT_CHECK_ID, "table")):
        status = COUNT_STATUS_TO_CHECK.get(meta.get(f"{kind}_count_status"), "not_applicable")
        detail: dict = {}
        if status in ("ok", "not_ok"):
            detail = {"declared": meta[f"declared_{kind}s"], "extracted": meta[f"extracted_{kind}s"]}
        rows.append({"id": check_id, "status": status, "detail": detail})
    if "untitled_figures" in meta or "untitled_tables" in meta:
        untitled = meta.get("untitled_figures", {}).get("count", 0) + meta.get("untitled_tables", {}).get("count", 0)
        rows.append({"id": UNTITLED_CHECK_ID, "status": "not_ok" if untitled else "ok", "detail": {"count": untitled}})
    else:  # a report prepared before this check existed: not applicable, never zero
        rows.append({"id": UNTITLED_CHECK_ID, "status": "not_applicable", "detail": {}})
    return rows


def _plain_line(line: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Remove the markup of a Markdown line (heading marks, bold, italics, table bars) before a heading test.

    Inputs:
        line (str): one line of a page text.

    Outputs:
        str: the stripped line.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    return re.sub(r"[#*_|]", "", line).strip()


def appendix_row(pages: List[str], meta: dict) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the annex row that checks the appendices of a report (plan 15, N4): each appendix listed in the
        contents is found after the references, and each one found there is listed.

    Details:
        The reference heading is searched from the body start (review round 1 I3), so a contents line 'Références'
        does not start the end. The heading test is the one of ugs_text, after the Markdown markup is removed.

    Inputs:
        pages (List[str]): the text of each page, index 0 for page 1.
        meta (dict): report_meta.json; its front_roles give the contents pages and body_start the search start.

    Outputs:
        dict: id, status and detail; the detail holds missing (listed, not found) and extra (found, not listed) ids.

    Raises:
        FrontMatterEntryError: when the appendix settings are missing from the data file.
    --------------------------------------------------------------------------
    """
    roles = meta.get("front_roles") or {}
    body_start = roles.get("body_start") or 1
    end_start = next((index + 1 for index in range(max(body_start, 1) - 1, len(pages))
                      if any(REF_HEADING_RE.match(_plain_line(line)) for line in pages[index].splitlines())), None)
    result = crossref_checks.appendix_check(pages, roles.get("table_of_contents"), end_start,
                                            front_matter.load_appendix_settings())
    status = APPENDIX_STATUS[result["status"]]
    detail: dict = {}
    if status in ("ok", "not_ok"):
        detail = {"missing": result["listed_missing"], "extra": result["unlisted_present"]}
    return {"id": APPENDIX_CHECK_ID, "status": status, "detail": detail}


def _read_report_meta(path: Path) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the report_meta.json of a report; a file that is absent gives an empty dict (no count is then judged).

    Inputs:
        path (Path): the metadata file of the report.

    Outputs:
        dict: the parsed object, or {} when the file does not exist.

    Raises:
        ValueError: when the file exists but is not a JSON object.
    --------------------------------------------------------------------------
    """
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must hold a JSON object")
    return data


def _title_annotations(rubric: dict, grade: dict, language: str, sections: dict) -> List[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The notes of the rated items placed on the title of the section of each item (owner, 2026-12-07): one
        highlight on the title, and the page fallback of the same note in case the PDF does not hold the title text.

    Inputs:
        rubric (dict): the rubric definition.
        grade (dict): the grade data.
        language (str): the report language, fr or en.
        sections (dict): the result of ugs_sections.locate_sections.

    Outputs:
        annotations (List[dict]): per rated item with an ok section, the title annotation then its fallback; nothing
        for an item without an ok section. The evidence quotes are not annotated.

    Raises:
        ValueError: when two items would put their note on the same heading, naming both items. Two different
            headings with the same text on one page are allowed: the second item's note goes to the page.
    --------------------------------------------------------------------------
    """
    labels = load_labels(DEFAULT_LABELS, language)
    max_points = {item.get("id"): item.get("max_points") for item in rubric.get("items", [])}
    annotations: List[dict] = []
    owner_of_title: Dict[tuple, tuple] = {}
    for item in grade.get("items", []):
        item_id = item.get("item_id")
        entry = (sections.get("items") or {}).get(item_id)
        if item.get("status") != "rated" or max_points.get(item_id) is None:
            continue
        if not isinstance(entry, dict) or entry.get("status") != "ok":
            continue
        key = (entry["page"], " ".join(entry["title"].split()).lower())
        first = owner_of_title.get(key)
        if first is not None and first[1] == entry.get("title_id"):
            raise ValueError(f"items {first[0]} and {item_id} would share the section title of page {key[0]}")
        # Two different headings with the same text on one page (two "Conclusion" subsections): a quote search finds the
        # first one, so the second item's note goes to the page, never on the title already carrying another note.
        on_title = first is None
        owner_of_title.setdefault(key, (item_id, entry.get("title_id")))
        note = item_comment(item, max_points[item_id], labels)
        base = {"page": entry["page"], "kind": "technical", "code": item_id, "rect": None, "comment": note,
                "note": note, "note_group": item_id}
        if on_title:
            annotations.append(dict(base, quote=entry["title"]))
        annotations.append(dict(base, quote=None, fallback=True))
    return annotations


def grade_annotations(rubric: dict, grade: dict, language: str, sections: Optional[dict] = None) -> List[dict]:
    """
    Purpose: Generate annotations for rated items with evidence. The note carries the same comment as the annex row
        (item_comment, owner 2026-11-27).
    Details: With a section map (plan 37) the note of each item is placed on the title of its section and the evidence
        quotes are not annotated (owner, 2026-12-07). Without one, the note sits on the earliest quote as before.
    Inputs:
        rubric: dict - The rubric definition.
        grade: dict - The grade data.
        language: str - The report language, fr or en, which selects the labels of the comment.
        sections: Optional[dict] - The result of ugs_sections.locate_sections, or None.
    Outputs:
        List[dict] - List of annotation dictionaries.
    Raises:
        ValueError: with a section map, when two items would share a section title.
    """
    if sections is not None:
        return _title_annotations(rubric, grade, language, sections)
    annotations = []
    labels = load_labels(DEFAULT_LABELS, language)
    for item in grade.get("items", []):
        if item.get("status") != "rated":
            continue
        item_id = item.get("item_id")
        max_points = None
        for r_item in rubric.get("items", []):
            if r_item.get("id") == item_id:
                max_points = r_item.get("max_points")
                break
        
        if max_points is None:
            continue

        # One note per item (owner, 2026-11-27): the earliest quote, in page then document order, carries the comment.
        # The other quotes are passed with no comment so pdf_annotate can move the note to the next placeable one;
        # once the note is placed they are not drawn at all (owner, 2026-11-28).
        ordered = sorted(enumerate(item.get("evidence", [])), key=lambda pair: (pair[1].get("page") or 0, pair[0]))
        note = item_comment(item, max_points, labels)
        for position, (_, evidence) in enumerate(ordered):
            annotations.append({
                "page": evidence.get("page"),
                "kind": "technical",
                "code": item_id,
                "quote": evidence.get("quote"),
                "rect": None,
                "comment": note if position == 0 else "",
                "note": note,
                "note_group": item_id,
            })
        if ordered:
            # Review round 1, finding 1: when no quote of the item can be placed, its note goes on the first page.
            annotations.append({
                "page": ordered[0][1].get("page"),
                "kind": "technical",
                "code": item_id,
                "quote": None,
                "rect": None,
                "comment": note,
                "note": note,
                "note_group": item_id,
                "fallback": True,
            })
    return annotations


def _check_language(language: str) -> None:
    """
    Purpose: Refuse a report language other than the two the annex and the prompts are written in.
    Inputs:
        language: str - Language code read from the report.
    Outputs:
        None.
    Raises:
        ValueError: If the language is neither "fr" nor "en" (named in the message, no silent English).
    """
    if language not in REPORT_LANGUAGES:
        raise ValueError(f"Unknown report language: {language!r}; expected one of {', '.join(REPORT_LANGUAGES)}")


def figure_annotations(figures: dict, criteria: Optional[List[dict]] = None, language: str = "en") -> List[dict]:
    """
    Purpose: Generate annotations for failed figure criteria, with the comment in the report language
        when the criterion is judged by a script.
    Details: A criterion judged by a script takes its comment from the criteria data (failure_comment). A
        criterion judged by a model keeps the reason the model wrote. Without criteria, every comment is
        the reason, as before.
    Inputs:
        figures: dict - The figures data.
        criteria: Optional[List[dict]] - Criteria of figure-review (each with id, judged_by and comments).
        language: str - Report language, "fr" or "en".
    Outputs:
        List[dict] - List of annotation dictionaries.
    Raises:
        ValueError: If the language is neither "fr" nor "en".
    """
    _check_language(language)
    criteria_list = criteria or []
    by_id = {crit["id"]: crit for crit in criteria_list}
    annotations = []
    for figure in figures.get("figures", []):
        page = figure.get("page")
        rect = figure.get("rect")
        criteria_results = figure.get("criteria", {})
        for criterion_id, result in criteria_results.items():
            if result.get("verdict") == "fail":
                comment = result.get("reason", "")
                criterion = by_id.get(criterion_id)
                if criterion is not None and criterion.get("judged_by") == "script":
                    comment = failure_comment(criterion_id, criteria_list, language)
                if comment:
                    annotations.append({
                        "page": page,
                        "kind": "figure",
                        "code": criterion_id,
                        "quote": None,
                        "rect": rect,
                        "comment": comment
                    })
    return annotations


def reference_annotations(results: List[dict], entries: List[dict], comments: dict, language: str, quote_chars: int) -> List[dict]:
    """
    Purpose: Generate annotations for problematic references.
    Inputs:
        results: List[dict] - Results from ref_check.
        entries: List[dict] - Reference entries with page and text.
        comments: dict - Mapping of code to comments by language.
        language: str - Language code ('en' or 'fr').
        quote_chars: int - Max characters for quote.
    Outputs:
        List[dict] - List of annotation dictionaries.
    """
    annotations = []
    for i, result in enumerate(results):
        status = result.get("status")
        cited = result.get("cited")
        code = None
        if status in ("malformed", "unreachable", "blocked"):
            code = status
        elif cited is False:
            code = "uncited"
        
        if code:
            entry = entries[i] if i < len(entries) else {}
            text = entry.get("text", "")
            quote = text[:quote_chars] if quote_chars > 0 else text
            comment_text = comments.get(code, {}).get(language, code)
            annotations.append({
                "page": entry.get("page"),
                "kind": "reference",
                "code": code,
                "quote": quote,
                "rect": None,
                "comment": comment_text
            })
    return annotations


def _atomic_write_text(path: Path, text: str) -> None:
    """
    Purpose: Write a text file in one step: the content goes to a temporary file beside it, then replaces it.
    Inputs:
        path: Path - The destination file.
        text: str - The content, written as UTF-8.
    Outputs:
        None.
    Raises:
        OSError: If the file cannot be written or replaced.
    """
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _read_excluded(meta_path: Path) -> List[dict]:
    """
    Purpose: Read the pages excluded from evaluation from the report metadata (spec R7).
    Details: A report folder with no metadata file was not prepared, and its excluded pages are unknown. That is
        refused rather than read as "no excluded page" (R8): the preparation step writes the file for every
        report, so its absence is a missing preparation to be run again.
    Inputs:
        meta_path: Path - The report metadata file (reports.meta_file_name of ugs_config.json).
    Outputs:
        List[dict] - The records {"page": int, "reason": str} in file order.
    Raises:
        ValueError: If the file is missing, naming the file and the report folder; if it is not JSON, or
            excluded_pages is not a list of records with a page number and a reason. The message names the file
            and the key, never its content.
    """
    if not meta_path.exists():
        raise ValueError(
            f"report metadata file {meta_path.name} is missing in report folder {meta_path.parent}: "
            "the report was not prepared, run the preparation step again")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"report metadata is not readable JSON: {meta_path.name}") from exc
    if not isinstance(meta, dict) or not isinstance(meta.get(EXCLUDED_PAGES_KEY, []), list):
        raise ValueError(f"key {EXCLUDED_PAGES_KEY} must be a list in {meta_path.name}")
    excluded = meta.get(EXCLUDED_PAGES_KEY, [])
    for record in excluded:
        if not isinstance(record, dict) or not isinstance(record.get("page"), int) \
                or not isinstance(record.get("reason"), str):
            raise ValueError(f"each {EXCLUDED_PAGES_KEY} record needs a page number and a reason in {meta_path.name}")
    return excluded


def build_excluded_note(excluded: List[dict], labels: dict) -> str:
    """
    Purpose: Write the excluded-page note of the annex: each page with its reason, in the report language.
    Inputs:
        excluded: List[dict] - The records {"page": int, "reason": str}, the reason being a code (cover,
            signature_table, version_table).
        labels: dict - The labels of one language, from load_labels.
    Outputs:
        str - For example "page 1 : cover page ; page 5 : signature table"; an empty string when there is none.
    Raises:
        ValueError: If a reason code has no label; the message names the code.
    """
    items = []
    for record in excluded:
        reason = record.get("reason")
        if reason not in labels["excluded_reason_values"]:
            raise ValueError(f"no label for the excluded reason {reason!r}")
        items.append(labels["excluded_item"].format(
            page=record.get("page"), reason=labels["excluded_reason_values"][reason]))
    return labels["excluded_separator"].join(items)


def run_report_checks(src_pdf: Path, source_dir: Path, pages: List[str]) -> Tuple[List[dict], List[dict]]:
    """
    Purpose: Run the five cross-reference checks of the last step on one report (spec R9).
    Details: The element file and the report metadata are read from the report folder of the work folder, whose
        file names come from ugs_config.json. With no element file the figure and table checks are not
        applicable. The equation check reads the PDF, and the excluded pages are not searched.
    Inputs:
        src_pdf: Path - The PDF of the report, read for the equation numbers.
        source_dir: Path - The report folder of the work folder (<work>/<report_id>).
        pages: List[str] - The text of each page, index 0 for page 1.
    Outputs:
        Tuple[List[dict], List[dict]] - The five check entries, and the excluded-page records.
    Raises:
        ugs_config.ConfigError: If a configuration key is missing or malformed (R3).
        crossref_checks.CrossrefConfigError: If a check setting or a marker list is missing (R3).
        element_labels.MarkerError: If the markers file is missing or malformed.
        ugs_tables.TablesError: If the element file is not a list of records.
        ValueError: If the metadata file is missing or not usable.
    """
    config = ugs_config.load(ugs_config.default_path())
    elements = load_elements(source_dir / config[ELEMENTS_NAME_KEY])
    excluded = _read_excluded(source_dir / config[META_NAME_KEY])
    markers = element_labels.load_markers(DEFAULT_MARKERS_PATH)
    settings = load_checks_settings()
    skipped = [record["page"] for record in excluded]
    # 2026-12-08: the pages before the body (contents, lists of figures and tables) are never searched for a citation.
    meta = _read_report_meta(source_dir / config[META_NAME_KEY])
    body_start = ((meta.get("front_roles") or {}).get("body_start") or 1) if isinstance(meta, dict) else 1
    checks = run_checks(src_pdf, pages, elements, markers, settings, skipped + list(range(1, max(body_start, 1))))
    return checks, excluded


CITATIONS_FILE_NAME = "citations.json"


CITING_VERDICT_CRITERION = "cited_with_content"
MODEL_VERDICTS = ("pass", "fail")


def citation_model_verdicts(figures_data: Optional[dict]) -> Dict[str, Dict[str, str]]:
    """
    Purpose: Collect the model's verdict on whether the text presents each figure (criterion cited_with_content),
        by printed number, for the "Non" of the citation table.
    Details: Only a record written by the fixed figures step counts: it carries a citing_source "number" or "nearby",
        so the model really saw the citing text or the text near the figure. A record of the earlier step, or one
        whose source is "none", is ignored, because its model saw the list of figures or nothing. Only pass and fail
        are kept; not_run and not_applicable say nothing.
    Inputs:
        figures_data: Optional[dict] - the figures.json of the report, None when absent.
    Outputs:
        Dict[str, Dict[str, str]] - {"figure": {number: "pass" | "fail"}}, empty when nothing is usable.
    Raises:
        None.
    """
    found: Dict[str, str] = {}
    for record in (figures_data or {}).get("figures", []):
        if record.get("citing_source") not in ("number", "nearby") or record.get("element_type") != "figure":
            continue
        verdict = ((record.get("criteria") or {}).get(CITING_VERDICT_CRITERION) or {}).get("verdict")
        number = record.get("printed_number")
        if verdict in MODEL_VERDICTS and number:
            found[str(number)] = verdict
    return {"figure": found} if found else {}


def citation_tables_document(pages: List[str], elements: Optional[List[dict]], excluded: List[dict], language: str,
                             body_start: int = 1, figures_data: Optional[dict] = None) -> dict:
    """
    Purpose: Build the validation of every citation of a report (references, figures, tables), at least one
        sentence each (2026-12-08, owner order).
    Inputs:
        pages: List[str] - The text of each page, index 0 for page 1.
        elements: Optional[List[dict]] - The element records, None when the report has no element file.
        excluded: List[dict] - The excluded-page records of run_report_checks.
        language: str - "fr" or "en", selecting the abbreviations of citation_rules.json.
        body_start: int - The first body page (1-based, from the front roles of the report): the pages before it, the
            contents and the lists of figures and tables, are never searched for a citation.
        figures_data: Optional[dict] - The figures.json of the report, for the model's verdict on the figures.
    Outputs:
        dict - The document of citation_table.build: numbers and flags only.
    Raises:
        crossref_checks.CrossrefConfigError: A marker list or a check setting is missing (R3).
        citation_table.CitationTableError: The minimum of words is missing (R3).
        reference_table.ReferenceTableError: A reference setting is missing (R3).
    """
    records = elements or []
    markers = element_labels.load_markers(DEFAULT_MARKERS_PATH)
    settings = dict(reference_table.load_settings(), max_number=crossref_checks._max_number(load_checks_settings()))
    skipped = [record["page"] for record in excluded] + list(range(1, max(body_start, 1)))
    prepared = crossref_checks.prepared_pages(pages, records, skipped)
    return citation_table.build(prepared, records, markers, load_citation_rules(language),
                                citation_table.load_min_words(), settings, citation_model_verdicts(figures_data))


MODELS_FILE_NAME = "models.json"


def _read_models(folder: Path, loop: int) -> Optional[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The models file of one loop folder, None when the loop ran before the file existed.

    Inputs:
        folder (Path): the loop folder, work/loop-N, where the driver writes the file once for every report.
        loop (int): the loop number, for the message.

    Outputs:
        models (dict | None): corrector and auditor with their role and model, or None without a file.

    Raises:
        AnnexError: the file cannot be read or does not hold an object.
    --------------------------------------------------------------------------
    """
    path = folder / MODELS_FILE_NAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise AnnexError(f"the models file of loop {loop} cannot be read ({MODELS_FILE_NAME})") from error
    if not isinstance(data, dict):
        raise AnnexError(f"the models file of loop {loop} must hold an object ({MODELS_FILE_NAME})")
    return data


def load_loop_history(report_dir: Path, report_id: str, loop: int, rubric: dict, grade: dict,
                      totals: dict) -> List[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The loops the annex shows, from the first to the current: each with its grade, its totals and its models, read
        from the loop's own folder, so the annex lists the notes of every loop side by side (owner, 2026-12-07).

    Details:
        The current loop is the grade and totals already in memory. An earlier loop is read from its own folder, next
        to the current one, and its totals are computed again from its grade. A loop that ran before the models file
        existed has none. A missing earlier grade is a named error, never an empty column.

    Inputs:
        report_dir (Path): the loop folder of the report, work/loop-N/Rxx.
        report_id (str): the report id.
        loop (int): the current loop number, one or more.
        rubric (dict): the rubric of the report.
        grade (dict): the grade of the current loop.
        totals (dict): the totals of the current loop.

    Outputs:
        history (list[dict]): one {loop, grade, totals, models} per loop, in loop order.

    Raises:
        AnnexError: when the grade of an earlier loop is missing or unreadable, or a models file is unreadable.
    --------------------------------------------------------------------------
    """
    work = report_dir.parent.parent
    history = []
    for earlier in range(1, loop):
        folder = work / f"loop-{earlier}" / report_id
        grade_path = folder / "grade.json"
        try:
            earlier_grade = json.loads(grade_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise AnnexError(f"the grade of loop {earlier} cannot be read, so the annex of loop {loop} cannot "
                             f"show it (loop-{earlier}/{report_id}/grade.json)") from error
        try:
            earlier_totals = compute(rubric, earlier_grade)
        except (ValueError, KeyError, TypeError) as error:
            raise AnnexError(f"the grade of loop {earlier} cannot be totalled, so the annex of loop {loop} cannot "
                             f"show it (loop-{earlier}/{report_id}/grade.json)") from error
        history.append({"loop": earlier, "grade": earlier_grade, "totals": earlier_totals,
                        "models": _read_models(work / f"loop-{earlier}", earlier)})
    history.append({"loop": loop, "grade": grade, "totals": totals, "models": _read_models(report_dir.parent, loop)})
    return history


def assemble_report(src_pdf: Path, report_dir: Path, report_id: str, loop: int, rubric: dict, pages: List[str], language: str, settings: dict, fetch: Optional[Callable], criteria: Optional[List[dict]] = None) -> dict:
    """
    Purpose: Assemble the annotated report PDF with annex and compute totals.
    Inputs:
        src_pdf: Path - Path to source PDF.
        report_dir: Path - Directory for report outputs.
        report_id: str - Report ID.
        loop: int - Loop number.
        rubric: dict - Rubric definition.
        pages: List[str] - Page texts.
        language: str - Language code, "fr" or "en".
        settings: dict - Settings including colors, author, etc.
        fetch: Optional[Callable] - Fetch function for ref_check.
        criteria: Optional[List[dict]] - Figure criteria; None loads the shipped figure-review criteria.
    Outputs:
        dict - Summary of the assembly process.
    Raises:
        ValueError: If a required setting is missing, or the language is neither "fr" nor "en".
    """
    _check_language(language)
    required_settings = ["colors", "author", "quote_chars", "url_timeout_s", "max_retries", "patterns", "ref_comments", "annex_template"]
    for key in required_settings:
        if key not in settings:
            raise ValueError(f"Missing setting: {key}")

    # Read grade
    grade_path = report_dir / "grade.json"
    grade = json.loads(grade_path.read_text(encoding="utf-8"))

    # Plan 29, Task 2: a stored score the elements do not give stops the run before any output is written.
    check_scores(rubric, grade)

    # Compute totals
    totals = compute(rubric, grade)
    _atomic_write_text(report_dir / "totals.json", json.dumps(totals, indent=2))  # plan 30: atomic step write

    # Read optional files
    language_path = report_dir / "language.json"
    language_data = json.loads(language_path.read_text(encoding="utf-8")) if language_path.exists() else None

    figures_path = report_dir / "figures.json"
    figures_data = json.loads(figures_path.read_text(encoding="utf-8")) if figures_path.exists() else None
    elements_name = ugs_config.load(ugs_config.default_path())[ELEMENTS_NAME_KEY]
    elements_path = report_dir.parent.parent / report_id / elements_name
    elements = load_elements(elements_path) if elements_path.exists() else None

    # Generate annotations
    annotations = []
    sections_path = report_dir / "sections.json"  # plan 37: absent for a loop graded before the locate step
    sections = json.loads(sections_path.read_text(encoding="utf-8")) if sections_path.exists() else None
    annotations.extend(grade_annotations(rubric, grade, language, sections=sections))
    
    if language_data:
        # ugs_language.py returns "annotations" key
        findings = language_data.get("annotations", language_data.get("findings", []))
        for finding in findings:
            annotations.append({
                "page": finding.get("page"),
                "kind": "language",
                "code": finding.get("code"),
                "quote": finding.get("quote"),
                "rect": None,
                "comment": finding.get("comment", "")
            })

    if figures_data:
        figure_criteria = criteria if criteria is not None else load_criteria(_SHIPPED_CRITERIA)["criteria"]
        annotations.extend(figure_annotations(figures_data, figure_criteria, language))
        annotations.extend(title_kind_annotations(figures_data, language))
    if elements is not None:
        annotations.extend(title_placement_annotations(elements, language))

    # N5: misplaced citations on the body pages, one annotation each and one row of the checks table.
    body_pages = _body_pages(pages)
    annotations.extend(citation_annotations(body_pages, language))

    # Reference annotations
    body_text, refs = split_body_and_references(pages)
    if refs:
        ref_results = check_all(
            [r["text"] for r in refs],
            body_text,
            settings["patterns"],
            fetch,
            settings["url_timeout_s"],
            settings["max_retries"],
            _default_resolver,
            0
        )
        annotations.extend(reference_annotations(ref_results, refs, settings["ref_comments"], language, settings["quote_chars"]))

    _atomic_write_text(report_dir / "annotations.json", json.dumps(annotations, indent=2))  # plan 30: atomic

    # 2026-12-08 (owner): the table of the reference list against the text, one row per reference with a cited flag.
    # Numbers, pages and flags only, so it holds no text of the report.
    references_doc = reference_table.table_document(pages, reference_table.load_settings())
    if references_doc is not None:
        _atomic_write_text(report_dir / "references.json", json.dumps(references_doc, indent=2))

    # Annotate PDF
    dst_pdf = report_dir / "annotated.pdf"
    annotate_result = annotate(
        src_pdf,
        annotations,
        dst_pdf,
        settings["colors"],
        settings["author"]
    )

    # Cross-reference checks (spec R9): saved in the loop folder and printed in the annex.
    checks, excluded = run_report_checks(src_pdf, report_dir.parent.parent / report_id, pages)
    checks.append(citation_placement_row(body_pages, language))
    meta_name = ugs_config.load(ugs_config.default_path())[META_NAME_KEY]
    report_meta = _read_report_meta(report_dir.parent.parent / report_id / meta_name)
    checks.extend(count_rows(report_meta))
    checks.append(title_kind_row(figures_data))
    checks.append(title_placement_row(elements))  # plan 24 task 3
    checks.append(appendix_row(pages, report_meta))
    _atomic_write_text(report_dir / CHECKS_FILE_NAME, json.dumps(checks, indent=2))
    body_start = ((report_meta.get("front_roles") or {}).get("body_start") or 1) if isinstance(report_meta, dict) else 1
    citations_doc = citation_tables_document(pages, elements, excluded, language, body_start, figures_data)
    _atomic_write_text(report_dir / CITATIONS_FILE_NAME, json.dumps(citations_doc, indent=2))

    # Append annex
    template = settings["annex_template"]
    # The labels come from the report language, through the same label file pdf_annex.main reads.
    labels = load_labels(DEFAULT_LABELS, language)
    # Plan 36: the annex shows the corrector's and the auditor's note of every loop up to this one.
    history = load_loop_history(report_dir, report_id, loop, rubric, grade, totals)
    rows = render_rows(rubric, grade, totals, labels, history=history)
    html_text = build_html(template, rows, report_id, loop, totals.get("total"), labels,
                           excluded_note=build_excluded_note(excluded, labels),
                           checks_html=render_checks(checks, labels) + "\n" + render_citation_tables(citations_doc, labels),
                           history=history)
    annex_pages = append_annex(dst_pdf, html_text)

    return {
        "report_id": report_id,
        "placed": annotate_result["placed"],
        "not_found": annotate_result["not_found"],
        "duplicates": annotate_result["duplicates"],
        "annex_pages": annex_pages,
        "complete": totals["complete"],
        "percent": totals["percent"]
    }


if __name__ == "__main__":
    pass
