# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-12

"""
review_step - the review of one whole report: the technical review of each item, of each figure, table and equation, the
auditor's confirmation of the problems, the points they cost and the general text (Issue #126, plan 44 Tasks 5 and 7).

It drives the unit functions of ugs_review in three phases (items and elements by the grader and vision roles, the
confirmation by the auditor, the general text) and saves its state after every unit, so a resume asks only what is left.
The first real run is report-only: the deductions are computed and shown and the totals change only when
`review.apply_deductions` is true. A unit the model could not answer is `not_run` and named, never guessed (R8). The state
holds the text of the report (places, notes), so it stays in the report folder and is never printed.
Stage: review, between audit and assemble.
"""

import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import figure_context
import parallel_units
import quote_match
import review_checks
import review_deductions
import ugs_config
import ugs_review
import ugs_sections
from ugs_text import StepContext, page_blocks

STATE_NAME = "review.json"
STATUS_DONE, STATUS_NOT_RUN = ugs_review.STATUS_DONE, ugs_review.STATUS_NOT_RUN
CODE_TOO_LARGE = "section_too_large"
CODE_UNREADABLE = "unparsable"  # the code ugs_review gives a unit whose answer never became readable JSON
CAPTION_NUMBER_RE = re.compile(r"(\d+(?:\.\d+)*)")
FIGURE_TYPES = ("figure", "table_image")
GENERAL_KEY = "general"


def _step_value(path: Path = None) -> Any:
    """The rounding step of the points (grade.score_step), read from the configuration with its key named (R3)."""
    config = ugs_config.load(path or ugs_config.default_path())
    return config["grade.score_step"]


def _decimals_to_text(value: Any) -> Any:
    """Turn every Decimal of a nested result into its text, so the state is plain JSON and exact."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: _decimals_to_text(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_decimals_to_text(item) for item in value]
    return value


EQUATION_VERIFIED = "verified"  # the status ugs_equations gives an equation its readers confirmed
FAULT_TRANSCRIPTION = "transcription"  # the fault of the review_equation prompt that asks whether the page line matches the image


def element_jobs(pages: List[str], figures_doc: Optional[dict], elements: Optional[list], equations_doc: Optional[dict],
                 report_dir: Path, minimum_words: int, first_page: int) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        List what the vision role reviews: each figure, table and equation of the report, with its label, page, content,
        image and the passages of the report that cite it.

    Inputs:
        pages (List[str]): the page texts.
        figures_doc (dict | None): loop-N/R01/figures.json (figures with printed number, kind, model image).
        elements (list | None): elements.json (tables with their markdown and caption).
        equations_doc (dict | None): R01/equations.json (the equation records written by the equation step).
        report_dir (Path): the report folder, where `model_images/` holds the images sent to the model.
        minimum_words (int): review.citation_min_words, the shortest citing paragraph kept alone.
        first_page (int): the first page searched for a citation (the pages before are the contents).

    Outputs:
        List[dict]: per element `kind`, `label`, `number`, `page`, `title`, `figure_kind`, `content`, `status`, `image`
        (a path or None) and `passages`, in document order.

    Raises:
        None. A missing document gives no element of its kind.
    --------------------------------------------------------------------------
    """
    jobs: List[Dict[str, Any]] = []
    ranks: Dict[tuple, int] = {}

    def rank(kind: str, page: int) -> int:
        ranks[(kind, page)] = ranks.get((kind, page), -1) + 1
        return ranks[(kind, page)]

    for figure in (figures_doc or {}).get("figures", []):
        number = str(figure.get("printed_number") or "").strip()
        label = f"Figure {number or figure.get('figure_id')}"
        image = report_dir / "model_images" / figure["model_image"] if figure.get("model_image") else None
        passages = figure_context.citing_passages(pages, "figure", number, first_page, figure["page"], rank("figure", figure["page"]),
                                                  minimum_words) if number else []
        jobs.append({"kind": ugs_review.KIND_FIGURE, "label": label, "number": number, "page": figure["page"],
                     "title": figure.get("caption") or "", "figure_kind": figure.get("kind") or "figure", "content": "", "status": "",
                     "rect": figure.get("rect"),
                     "image": str(image) if image and image.is_file() else None, "passages": passages})
    for element in elements or []:
        if element.get("element_type") != "table" or not element.get("markdown"):
            continue
        caption = element.get("caption") or ""
        match = CAPTION_NUMBER_RE.search(caption)
        number = match.group(1) if match else ""
        passages = figure_context.citing_passages(pages, "table", number, first_page, element["page"], rank("table", element["page"]),
                                                  minimum_words) if number else []
        jobs.append({"kind": ugs_review.KIND_TABLE, "label": f"Table {number or element.get('element_id')}", "number": number,
                     "page": element["page"], "title": caption, "figure_kind": "", "content": element["markdown"], "status": "",
                     "rect": element.get("rect"),
                     "image": None, "passages": passages})
    for page_key, record in sorted(((int(k), v) for k, v in (equations_doc or {}).get("pages", {}).items()), key=lambda x: x[0]):
        for equation in record.get("equations", []):
            if not equation.get("after"):
                continue
            number = equation.get("number_layer") or equation.get("number_model") or ""
            near = figure_context.equation_neighbours(pages, page_key, equation["index"])
            text = "\n".join(part for part in (near["before"], near["line"], near["after"]) if part)
            passages = [{"page": page_key, "lead_in": "", "text": text}] if text else []
            if number:
                passages += figure_context.citing_passages(pages, "equation", number, first_page, page_key, rank("equation", page_key),
                                                           minimum_words)
            page_image = report_dir / "model_images" / f"equations_p{page_key:03d}_raw.png"  # made by the equation step
            jobs.append({"kind": ugs_review.KIND_EQUATION, "label": f"Equation p{page_key} #{equation['index']}", "number": number,
                         "page": page_key, "title": "", "figure_kind": "", "content": equation["after"],
                         "status": equation.get("status", ""), "rect": equation.get("rect"), "image": str(page_image) if page_image.is_file() else None,
                         "passages": passages})
    used: Dict[str, int] = {}
    for job in jobs:  # the state is keyed by label, and by label and page when a caption number is repeated (a continued table)
        key = job["label"] if job["label"] not in used else f"{job['label']} p{job['page']}"
        while key in used:
            key += "'"
        used[key] = 1
        job["key"] = key
    return jobs


def natural(item_id: str) -> list:
    """A sort key that orders I2 before I10: the digits of an id are compared as numbers."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", item_id)]


def _stamp(*parts: Any) -> str:
    """A short stamp of the inputs of one unit, so a unit done on other inputs is reviewed again."""
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def _is_skipped(unit: dict) -> bool:
    """A unit that cannot be reviewed whatever is retried (its section does not fit the window): named, never a block."""
    return unit.get("status") != STATUS_DONE and unit.get("not_run") == [CODE_TOO_LARGE]


def _item_of(page: int, sections: dict) -> Optional[str]:
    """The id of the first item whose section holds the page, or None when no item holds it."""
    for item_id, entry in sorted((sections.get("items") or {}).items(), key=lambda pair: natural(pair[0])):
        if entry.get("status") == "ok" and page in entry.get("pages", []):
            return item_id
    return None


def _kinds_on(jobs: List[Dict[str, Any]], pages_of_chunk: List[int]) -> List[str]:
    """The kinds of the elements on the pages of a chunk (figure, table, equation and the kind of a figure, for example chart)."""
    kinds = set()
    for job in jobs:
        if job["page"] in pages_of_chunk:
            kinds.add(job["kind"])
            if job.get("figure_kind"):
                kinds.add(job["figure_kind"])
    return sorted(kinds)


def _chunks(item: dict, entry: dict, headings: list, pages: List[str], ctx: StepContext, checks: list) -> List[List[int]]:
    """Cut the pages of an item's section into chunks that fit the window (review_checks.cut_chunks)."""
    overhead = ctx.count(ctx.prompts["review_chunk"]) + ctx.count(review_checks.instructions_text(checks, "en")) * 2
    budget = ctx.window_tokens - ctx.reserve_tokens - overhead
    depth = next((h["depth"] for h in headings if h.get("id") == entry.get("title_id")), 0)
    return review_checks.cut_chunks(entry["pages"], headings, depth, lambda chunk: ctx.count(page_blocks(pages, chunk)) <= budget)


def review_report(rubric: dict, pages: List[str], grade: dict, sections: dict, figures_doc: Optional[dict],
                  elements: Optional[list], equations_doc: Optional[dict], report_dir: Path, calls: Dict[str, Callable],
                  ctx: StepContext, language: str, settings: Dict[str, Any], quote_settings: Dict[str, Any],
                  checks: list, partial_weight: Any, step: Any, state: Optional[dict],
                  save: Callable[[dict], None], skip_pages: Optional[set] = None) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Review one report end to end and return its state: the item reviews, the element reviews, the confirmation, the
        deductions and the general text.

    Details:
        Phases run in order and each unit is saved when done: A the items (grader), B the elements (vision), C the
        confirmation of the `wrong` findings of each item with its elements (auditor), D the deductions by script, E the
        general text (grader writes, auditor audits, grader reworks). A unit already `done` in `state` is not asked again.
        A problem is charged to the element of the item it names; one that names `none` (an item with no element) is
        confirmed and shown but takes no points.

    Inputs:
        rubric, pages, grade, sections: as the audit step has them (grade has `items` with `elements`, sections has `items`
            with `pages` and `headings`).
        figures_doc, elements, equations_doc (dict | list | None): figures.json, elements.json, equations.json.
        report_dir (Path): the report folder (images of the figures).
        calls (dict): `grader`, `vision`, `auditor`: call(prompt, schema, images=None) -> dict.
        ctx (StepContext), language (str), settings (ugs_review.load_settings), quote_settings (quote_match), checks
            (review_checks.load_checks), partial_weight (credit of a partial element), step (the rounding step of the
            points).
        state (dict | None): the saved state to resume from.
        save (Callable): save(state) writes the state file; called after each unit.

    Outputs:
        dict: `items`, `elements`, `confirmation`, `deductions`, `summary`, `counts` and `complete`.

    Raises:
        NotRun: a model call could not run (unreachable): the state saved so far is kept and a resume goes on.
        ugs_review.ReviewError: the general text stays out of its word range (code `summary_out_of_range`).
    --------------------------------------------------------------------------
    """
    state = state or {}
    for key in ("items", "elements", "confirmation", "deductions"):
        state.setdefault(key, {})
    state["complete"] = False
    rubric_items = {item["id"]: item for item in rubric["items"]}
    records = {record["item_id"]: record for record in grade["items"] if record.get("status") == "rated"}
    headings = sections.get("headings") or []
    item_elements = {iid: ugs_review.item_elements(rubric_items[iid], record, partial_weight) for iid, record in records.items()}
    first_page = min((min(e["pages"]) for e in (sections.get("items") or {}).values() if e.get("status") == "ok" and e.get("pages")), default=1)
    jobs = [job for job in element_jobs(pages, figures_doc, elements, equations_doc, report_dir, settings["citation_min_words"], first_page)
            if job["page"] not in (skip_pages or set())]  # pages the owner excluded hold nothing to evaluate
    # A state seeded from the previous loop may hold units this grade and these pages no longer produce (an item not rated or with
    # no section now, an element on a page the owner excluded since): they would keep charging their findings, so they are dropped.
    reviewed_items = {item_id for item_id in records if ((sections.get("items") or {}).get(item_id) or {}).get("status") == "ok"}
    state["items"] = {key: unit for key, unit in state["items"].items() if key in reviewed_items}
    job_keys = {job["key"] for job in jobs}
    state["elements"] = {key: unit for key, unit in state["elements"].items() if key in job_keys}
    together = parallel_units.workers()

    def keep(part: str) -> Callable[[tuple, dict], None]:
        """The writer of one part of the state: puts the answer of a unit (key, ...) in place and saves."""
        def done(unit: tuple, answer: dict) -> None:
            state[part][unit[0]] = answer
            save(state)
        return done

    todo = []
    for item_id, record in sorted(records.items(), key=lambda pair: natural(pair[0])):  # phase A: the items
        entry = (sections.get("items") or {}).get(item_id)
        if not entry or entry.get("status") != "ok":
            continue
        item_pages = ugs_sections.pages_for_item(pages, sections, item_id)  # a boundary page is cut to the item's own part
        item_stamp = _stamp(rubric_items[item_id], record.get("elements"), entry.get("pages"), language,
                            [item_pages[number - 1] for number in entry.get("pages", []) if 1 <= number <= len(pages)],
                            ctx.prompts["review_chunk"], [check.get("instruction") for check in checks])
        saved_item = state["items"].get(item_id) or {}
        if saved_item.get("status") == STATUS_DONE and saved_item.get("fingerprint") == item_stamp:
            continue
        try:
            chunks = _chunks(rubric_items[item_id], entry, headings, item_pages, ctx, checks)
        except review_checks.SectionTooLarge:
            state["items"][item_id] = {"status": STATUS_NOT_RUN, "not_run": [CODE_TOO_LARGE], "pages": entry["pages"], "findings": [],
                                       "fingerprint": item_stamp}
            save(state)
            continue
        todo.append((item_id, record, chunks, item_pages, item_stamp))

    def review_item(unit: tuple) -> dict:
        """The review of one item, chunk after chunk."""
        item_id, record, chunks, item_pages, item_stamp = unit
        results = [ugs_review.review_chunk(rubric_items[item_id], record, chunk, item_pages, calls["grader"], ctx, language, quote_settings,
                                           checks, _kinds_on(jobs, chunk), partial_weight) for chunk in chunks]
        return dict(ugs_review.merge_chunks(results), fingerprint=item_stamp)

    parallel_units.run(todo, review_item, keep("items"), together)
    todo = []
    for job in jobs:  # phase B: the elements
        item_id = _item_of(job["page"], sections)
        unit_stamp = _stamp(job["label"], job["page"], job["content"], job["status"], job["passages"], job["image"],
                            item_elements.get(item_id, []), ctx.prompts[ugs_review.ELEMENT_PROMPTS[job["kind"]]],
                            [check.get("instruction") for check in checks])
        saved_unit = state["elements"].get(job["key"]) or {}
        if saved_unit.get("status") == STATUS_DONE and saved_unit.get("fingerprint") == unit_stamp:
            continue
        todo.append((job["key"], job, item_id, unit_stamp))

    def review_job(unit: tuple) -> dict:
        """The review of one element."""
        _key, job, item_id, unit_stamp = unit
        result = ugs_review.review_element(job["kind"], job, job["passages"], item_elements.get(item_id, []), job["image"],
                                           calls["vision"], ctx, language, quote_settings, pages, checks)
        return dict(result, item_id=item_id, fingerprint=unit_stamp, rect=job["rect"])

    parallel_units.run(todo, review_job, keep("elements"), together)
    pool: Dict[str, List[dict]] = {}  # phase C: the wrong findings of each item, with those of its elements
    for item_id, review in state["items"].items():
        pool.setdefault(item_id, []).extend(ugs_review.wrong_findings(review.get("findings", [])))
    verified_equations = {job["key"] for job in jobs if job["kind"] == ugs_review.KIND_EQUATION and job["status"] == EQUATION_VERIFIED}
    state["overruled"] = 0
    for key, review in state["elements"].items():
        if review.get("item_id"):
            for finding in ugs_review.wrong_findings(review.get("findings", [])):
                # The `transcription` fault asks whether the line of the page matches the image. Two independent readers
                # (MinerU2.5 and the resolver's vision model) settled that for a verified equation (owner, 2026-12-12), so the
                # reviewer is overruled by the script and the student is not charged for the pipeline's own reading.
                if key in verified_equations and finding.get("fault") == FAULT_TRANSCRIPTION:
                    state["overruled"] += 1
                    continue
                pool.setdefault(review["item_id"], []).append(dict(finding, origin=key))
    state["confirmation"] = {key: unit for key, unit in state["confirmation"].items() if key in pool}  # none for a unit dropped above
    todo = []
    for item_id, findings in sorted(pool.items(), key=lambda pair: natural(pair[0])):
        stamp = _fingerprint(findings)
        saved = state["confirmation"].get(item_id) or {}
        if saved.get("status") == STATUS_DONE and saved.get("fingerprint") == stamp:
            continue  # asked before on these very findings; new findings (an item rerun) are asked again
        todo.append((item_id, findings, stamp))
    parallel_units.run(todo, lambda unit: dict(ugs_review.confirm_findings(unit[1], pages, calls["auditor"], ctx, language,
                                                                           settings["confirm_batch"]), fingerprint=unit[2]),
                       keep("confirmation"), together)
    state["deductions"] = {}  # phase D: by script, so it is recomputed from the saved confirmation every time
    for item_id, confirmation in state["confirmation"].items():
        if item_id not in records:
            continue
        elements_of = [{"id": e["id"], "credit": e["credit"]} for e in item_elements[item_id]]
        charged = [f for f in confirmation.get("confirmed", []) if f.get("element") in {e["id"] for e in elements_of}]
        if elements_of and charged:
            state["deductions"][item_id] = _decimals_to_text(review_deductions.deduct(
                rubric_items[item_id]["max_points"], elements_of, charged, settings["penalty_share"], step))
            state["deductions"][item_id]["uncharged"] = len(confirmation.get("confirmed", [])) - len(charged)
    reviews = [{"item_id": item_id, "cohesion": review.get("cohesion", []), "project_management": review.get("project_management"),
                "findings": [f for f in review.get("findings", []) if f.get("verdict") != "sound"]}
               for item_id, review in sorted(state["items"].items(), key=lambda pair: natural(pair[0])) if review.get("status") == STATUS_DONE]
    save(state)
    state["counts"] = counts(state)
    reviews_stamp = _stamp(reviews)
    if state["counts"]["not_run"]:
        state.pop("summary", None)  # a text over an incomplete review would describe a review that is not there
    elif (state.get("summary") or {}).get("fingerprint") != reviews_stamp:  # phase E: the general text
        state["summary"] = dict(ugs_review.write_summary(reviews, calls["grader"], calls["auditor"], ctx, language, settings),
                                fingerprint=reviews_stamp)
    state["complete"] = state["counts"]["not_run"] == 0
    save(state)
    return state


def _fingerprint(findings: List[dict]) -> str:
    """A short stamp of the findings to confirm: their check, page, place and note, so a changed set is asked again."""
    text = json.dumps([[f.get("check"), f.get("page"), f.get("place"), f.get("note")] for f in findings], ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _is_unreadable(unit: dict) -> bool:
    """
    Purpose: Tell whether an element's answer stayed unreadable (the model's reply never became JSON on any attempt). The unit is
        named with its code and asked again at every review run, but it does not hold the report back: measured 2026-12-12 on R01,
        one equation made the vision model write 4096 tokens of a string that never ends on every retry.
    Inputs:
        unit (dict): a saved element or item unit.
    Outputs:
        bool
    """
    return unit.get("status") != STATUS_DONE and unit.get("code") == CODE_UNREADABLE


def counts(state: dict) -> Dict[str, int]:
    """The numbers of a review state: units reviewed, not run, findings, confirmed and disagreed problems (ids only)."""
    items, elements = state.get("items", {}), state.get("elements", {})
    units = list(items.values()) + list(elements.values())
    skipped = sum(1 for unit in units if _is_skipped(unit))
    unreadable = sum(1 for unit in units if _is_unreadable(unit))
    not_run = sum(1 for unit in units if unit.get("status") != STATUS_DONE and not _is_skipped(unit) and not _is_unreadable(unit))
    confirmations = list(state.get("confirmation", {}).values())
    not_run += sum(1 for c in confirmations if c.get("status") != STATUS_DONE)
    return {"items": len(items), "elements": len(elements), "not_run": not_run, "skipped": skipped, "unreadable": unreadable,
            "confirmed": sum(len(c.get("confirmed", [])) for c in confirmations),
            "disagreed": sum(len(c.get("notes", [])) for c in confirmations),
            "dropped": sum(unit.get("dropped", 0) for unit in list(items.values()) + list(elements.values()))}
