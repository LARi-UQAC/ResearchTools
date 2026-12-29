# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
ugs_equations - the equations of a report made exact in its page text by the vision role (Issue #126, plan 44 Task 0b,
owner 2026-12-09), with the pdf2md technique: the text layer is the reference, the model transcribes from the page image,
and a transcription replaces the text-layer string only when the two agree and a second look agrees.

For each page with an equation (equation_text lists them from the math fonts) the vision role receives the page image and
the listed equations and answers, in a forced schema, the LaTeX of each, the printed number, and any equation the script did
not list. The rule, measured in the pdf2md skill on 2026-10-11 (a model once rewrote a correct formula into another meaning,
and its first transcription of a three-part equality kept only the last term): a LaTeX is accepted when it is sane (within
`equations.max_latex_chars` and `equations.max_length_ratio`), agrees with the text-layer string after both are normalised
(`equations.min_agreement`) and a second look at the page confirms it. Otherwise the line keeps the text-layer string and the
equation is `needs_review`. An equation seen only by the model is added and marked `vision_only`. Nothing is deleted, the
original page file is kept once, and `equations.json` records every change with its before and after. Stage: preparation,
before the sections are located (ugs_driver `equations`, and at the start of `run`).
"""

import difflib
import json
import re
import shutil
import sys
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import equation_text
import page_coverage
import ugs_ask
import ugs_config
from ugs_bridge import NotRun
from ugs_text import StepContext, fill

CONFIG_PATH = SCRIPTS_DIR.parent / "assets" / "ugs_config.json"
SYMBOLS_PATH = SCRIPTS_DIR.parent / "assets" / "latex_symbols.json"
EQUATIONS_NAME = "equations.json"
BACKUP_DIR = "equations_backup"
MODEL_IMAGES_DIR = "model_images"
SETTING_KEYS = {"min_agreement": "equations.min_agreement", "ocr_min_agreement": "equations.ocr_min_agreement",
                "qwen_reader": "equations.qwen_reader", "qwen_min_agreement": "equations.qwen_min_agreement",
                "min_confirmations": "equations.min_confirmations",
                "ocr_dpi": "equations.ocr_dpi", "ocr_pad_pt": "equations.ocr_pad_pt", "ocr_timeout_s": "equations.ocr_timeout_s",
                "ocr_start_timeout_s": "equations.ocr_start_timeout_s", "max_latex_chars": "equations.max_latex_chars",
                "max_length_ratio": "equations.max_length_ratio", "dpi": "equations.dpi"}
STATUS_VERIFIED, STATUS_REVIEW, STATUS_VISION = "verified", "needs_review", "vision_only"
PAGE_DONE, PAGE_NOT_RUN = "done", "not_run"
CODE_INVALID = "invalid_answer"
PAGE_REFUSAL_KINDS = ("unparsable", "invalid")  # the refusals that cost one page, not the run
LATEX_COMMAND_RE = re.compile(r"\\([A-Za-z]+)")
KEPT_CHARS_RE = re.compile(r"[^\w=+\-()<>·×±≤≥≠≈≡∑∏∫∂∇∞√→°]", re.UNICODE)


class EquationsError(ValueError):
    """Raised when a setting or a data file of the equation step is missing or malformed (R3)."""


def load_settings(path: Path = CONFIG_PATH) -> Dict[str, Any]:
    """
    Purpose: Read the settings of the equation step: those of equation_text and the acceptance rule (data, R0 and R6).
    Inputs:
        path (Path): assets/ugs_config.json by default.
    Outputs:
        Dict[str, Any]: the settings of equation_text.load_settings plus min_agreement, max_latex_chars,
        max_length_ratio and dpi.
    Raises:
        EquationsError: a key is missing (the key and the file are named).
    """
    try:
        settings = equation_text.load_settings(path)
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (equation_text.EquationTextError, OSError, json.JSONDecodeError) as exc:
        raise EquationsError(str(exc)) from exc
    for name, key in SETTING_KEYS.items():
        entry = raw.get(key)
        if not isinstance(entry, dict) or "value" not in entry:
            raise EquationsError(f"missing key '{key}' in {Path(path).name}")
        settings[name] = entry["value"]
    return settings


def load_symbols(path: Path = SYMBOLS_PATH) -> Dict[str, str]:
    """
    Purpose: Read the map from a LaTeX command to the character the text layer holds.
    Inputs:
        path (Path): assets/latex_symbols.json by default.
    Outputs:
        Dict[str, str]: command name (without the backslash) to the character.
    Raises:
        EquationsError: the file is unreadable or holds no `symbols` object (R3).
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EquationsError(f"cannot read {Path(path).name}: {exc}") from exc
    symbols = data.get("symbols") if isinstance(data, dict) else None
    if not isinstance(symbols, dict) or not symbols:
        raise EquationsError(f"missing key 'symbols' in {Path(path).name}")
    return symbols


def normalise(text: str, symbols: Dict[str, str]) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Reduce a text-layer string or a LaTeX to the characters that carry its meaning, so the two can be compared: the
        LaTeX commands of the symbol map become their character, every other command (\\frac, \\left, \\mathrm) is dropped
        with its backslash and its argument kept, and spaces, braces, carets, underscores and slashes are removed.

    Inputs:
        text (str): a text-layer string (Unicode) or a LaTeX.
        symbols (Dict[str, str]): load_symbols.

    Outputs:
        str: the reduced text, for example "a=b+c".

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    reduced = LATEX_COMMAND_RE.sub(lambda match: symbols.get(match.group(1), ""), text)
    reduced = unicodedata.normalize("NFKC", reduced)
    return KEPT_CHARS_RE.sub("", reduced).replace("_", "")


def agreement(layer_text: str, latex: str, symbols: Dict[str, str]) -> float:
    """
    Purpose: Measure how much a LaTeX and a text-layer string say the same, from 0 to 1 (the ratio of the longest
        matching blocks of their normalised forms).
    Inputs:
        layer_text (str): the text-layer string of the equation.
        latex (str): the LaTeX the model read.
        symbols (Dict[str, str]): load_symbols.
    Outputs:
        float: 1.0 for the same reduced text, 0.0 when nothing is shared or both are empty.
    """
    left, right = normalise(layer_text, symbols), normalise(latex, symbols)
    if not left and not right:
        return 0.0
    return difflib.SequenceMatcher(None, left, right).ratio()


def sane(layer_text: str, latex: str, settings: Dict[str, Any], symbols: Dict[str, str]) -> bool:
    """
    Purpose: Tell whether a transcription is sane (the pdf2md rule): not empty, within the character limit, and not more
        than `max_length_ratio` times longer than the text-layer string once both are normalised.
    Inputs:
        layer_text (str): the text-layer string.
        latex (str): the transcription.
        settings (Dict[str, Any]): max_latex_chars and max_length_ratio.
        symbols (Dict[str, str]): load_symbols.
    Outputs:
        bool: True when it is sane.
    """
    if not latex.strip() or len(latex) > settings["max_latex_chars"]:
        return False
    return len(normalise(latex, symbols)) <= settings["max_length_ratio"] * max(len(normalise(layer_text, symbols)), 1)


def _validate_transcription(answer: Any, indexes: List[int]) -> Tuple[Optional[dict], Optional[str]]:
    """
    Purpose: Check the answer of the transcription question: each listed index once at most, an extra list, all texts.
    Inputs:
        answer (Any): the model answer.
        indexes (List[int]): the indexes of the equations listed by the script.
    Outputs:
        tuple: (the answer, None) when valid, (None, a fault sentence) when not.
    """
    if not isinstance(answer, dict) or not isinstance(answer.get("equations"), list) or not isinstance(answer.get("extra"), list):
        return None, "the answer needs the keys equations and extra, both lists"
    seen = []
    for entry in answer["equations"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("latex"), str) or entry.get("index") not in indexes:
            return None, "each equation needs an index of the list and a latex text"
        if not isinstance(entry.get("number", ""), (str, type(None))):
            return None, "number must be a text, empty when the equation has none"
        if entry["index"] in seen:
            return None, f"equation {entry['index']} is answered twice"
        seen.append(entry["index"])
    for entry in answer["extra"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("latex"), str) or not isinstance(entry.get("after_text", ""), str):
            return None, "each extra equation needs a latex text and an after_text"
        if not isinstance(entry.get("number", ""), (str, type(None))):
            return None, "number must be a text, empty when the equation has none"
    return answer, None


def _equation_block(equations: List[dict]) -> str:
    """The listed equations as the model reads them: one line each, `index: text`, or a note when none was listed."""
    return "\n".join(f"{e['index']}: {e['text']}" for e in equations) or "(none listed)"


def settle_page(page_dict: dict, page_number: int, markdown: str, image: str, call: Callable, ctx: StepContext,
                language: str, settings: Dict[str, Any], symbols: Dict[str, str],
                ocr: Optional[Dict[int, str]] = None, second: Optional[Dict[int, str]] = None) -> Tuple[str, dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Make the equations of one page exact in its markdown with the vision role: list them from the text layer, ask for
        their LaTeX, apply the acceptance rule and write the result into the page text.

    Details:
        Two calls at most: the transcription, and the second look at the transcriptions that passed the first checks. A
        page the model never answered validly is not changed and is recorded `not_run` with its code. Equation records
        keep the text-layer string (`before`) and what the page now says (`after`).

    Inputs:
        page_dict (dict): PyMuPDF `page.get_text("dict")` of the page.
        page_number (int): the 1-based page number.
        markdown (str): the markdown of the page.
        image (str): the path of the page image shown to the model.
        call (Callable): the vision call, call(prompt, schema, images=None) -> dict.
        ctx (StepContext): prompts and schemas `equation_transcribe` and `equation_check`, grade_retries.
        language (str): the report language.
        settings (Dict[str, Any]): load_settings.
        symbols (Dict[str, str]): load_symbols.
        ocr (Dict[int, str] | None): the independent reading of each listed equation by the specialised model (formula_ocr),
            index to LaTeX; an index absent from it was not read. When given, it replaces the second look: the same model
            no longer confirms itself. An equation is `verified` when the OCR reading agrees with the text layer or with the
            transcription at `equations.ocr_min_agreement`, and then the OCR reading is what the page says; otherwise the
            text layer string stays and the equation is `needs_review`. None keeps the second look (no OCR available).
        second (Dict[int, str] | None): the reading of a second independent reader, a vision model chosen by the resolver
            (second_reader), index to LaTeX. It is judged like the OCR at `equations.qwen_min_agreement`, and an equation is
            verified when `equations.min_confirmations` of the readers given agree (never more than the readers given). The
            page then says the MinerU reading when MinerU agreed, otherwise the second reader's. None means no second reader.

    Outputs:
        tuple: the new markdown (unchanged when nothing was written) and the page record: status (`done` or `not_run`
        with a code), the equation records (index, rect, before, after, latex, status, number_layer, number_model,
        placement) and the number of symbol-font candidates.

    Raises:
        NotRun: a refusal that is not retryable, or a retryable one repeated until the attempts are used.
    --------------------------------------------------------------------------
    """
    found = equation_text.find_equations(page_dict, page_number, settings)
    equations, candidates = found["equations"], found["candidates"]
    if not equations and not candidates:
        return markdown, {"status": PAGE_DONE, "equations": [], "candidates": 0}
    indexes = [e["index"] for e in equations]
    prompt = fill(ctx.prompts["equation_transcribe"], {"EQUATIONS": _equation_block(equations), "LANGUAGE_OF_REPORT": language})
    code = None
    try:
        answer = ugs_ask.ask(call, prompt, ctx.schemas["equation_transcribe"], [image], ctx, lambda a: _validate_transcription(a, indexes))
    except NotRun as error:
        if error.kind not in PAGE_REFUSAL_KINDS or not (ocr or second):
            raise
        answer = None
    if answer is None and equations and (ocr or second):
        # Measured 2026-12-28 on 3 dense pages of 19: the transcription of the whole page is unusable, the readings of each
        # equation by the independent readers are not. They settle the page alone, with the same confirmations as always.
        answer, code = {"equations": [], "extra": []}, CODE_INVALID
    if answer is None:
        return markdown, {"status": PAGE_NOT_RUN, "code": CODE_INVALID, "equations": [], "candidates": len(candidates)}
    by_index = {entry["index"]: entry for entry in answer["equations"]}
    passed = []
    for equation in equations:
        latex = " ".join(((by_index.get(equation["index"]) or {}).get("latex", "")).split())
        if latex and sane(equation["text"], latex, settings, symbols) \
                and agreement(equation["text"], latex, symbols) >= settings["min_agreement"]:
            passed.append((equation["index"], latex))
    confirmed = set()
    final: Dict[int, str] = {}
    readers = [(name, readings, settings[key]) for name, readings, key in (("mineru", ocr, "ocr_min_agreement"),
                                                                           ("qwen", second, "qwen_min_agreement"))
               if readings is not None]
    reading_info: Dict[Tuple[str, int], Tuple[Optional[str], Optional[float]]] = {}
    confirmed_by: Dict[int, List[str]] = {}
    if readers:  # independent readers are the check: the transcription alone never verifies an equation
        needed = max(1, min(settings["min_confirmations"], len(readers)))
        for equation in equations:
            latex = " ".join(((by_index.get(equation["index"]) or {}).get("latex", "")).split())
            agreeing: Dict[str, str] = {}
            for name, readings, threshold in readers:
                reading = " ".join((readings.get(equation["index"]) or "").split())  # one line: an equation is one line of the page
                if not reading:
                    reading_info[(name, equation["index"])] = (None, None)
                    continue
                scores = [agreement(equation["text"], reading, symbols)] + ([agreement(latex, reading, symbols)] if latex else [])
                reading_info[(name, equation["index"])] = (reading, round(max(scores), 3))
                if max(scores) >= threshold and len(reading) <= settings["max_latex_chars"]:
                    agreeing[name] = reading
            confirmed_by[equation["index"]] = list(agreeing)
            if len(agreeing) >= needed:
                confirmed.add(equation["index"])
                final[equation["index"]] = agreeing.get("mineru") or agreeing["qwen"]
    elif passed:
        block = "\n".join(f"{index}: {latex}" for index, latex in passed)
        check_prompt = fill(ctx.prompts["equation_check"], {"TRANSCRIPTIONS": block})
        wanted = [index for index, _latex in passed]

        def validate_check(value: Any) -> Tuple[Optional[dict], Optional[str]]:
            checks = value.get("checks") if isinstance(value, dict) else None
            if not isinstance(checks, list) or any(not isinstance(c, dict) or c.get("index") not in wanted
                                                   or not isinstance(c.get("matches"), bool) for c in checks):
                return None, "the answer needs a list checks with an index of the list and a true or false matches"
            return value, None

        second = ugs_ask.ask(call, check_prompt, ctx.schemas["equation_check"], [image], ctx, validate_check)
        if second is not None:
            confirmed = {c["index"] for c in second["checks"] if c["matches"]}
        final = dict(passed)
    records, written = [], []
    for equation in equations:
        entry = by_index.get(equation["index"]) or {}
        latex = " ".join(entry.get("latex", "").split())
        verified = equation["index"] in confirmed
        after = final.get(equation["index"], latex) if verified else equation["text"]
        number_model = (entry.get("number") or "").strip() or None
        records.append({"index": equation["index"], "rect": [round(v, 1) for v in equation["rect"]], "before": equation["text"],
                        "after": after, "latex": latex or None, "status": STATUS_VERIFIED if verified else STATUS_REVIEW,
                        "number_layer": ".".join(map(str, equation["number"])) if equation["number"] else None,
                        "number_model": number_model,
                        "ocr_latex": reading_info.get(("mineru", equation["index"]), (None, None))[0],
                        "ocr_agreement": reading_info.get(("mineru", equation["index"]), (None, None))[1]})
        if second is not None:
            records[-1].update(qwen_latex=reading_info.get(("qwen", equation["index"]), (None, None))[0],
                               qwen_agreement=reading_info.get(("qwen", equation["index"]), (None, None))[1])
        if readers:
            records[-1]["confirmed_by"] = confirmed_by.get(equation["index"], [])
        written.append(dict(equation, text=after))
    next_index = max(indexes, default=0)
    for extra in answer["extra"]:
        latex = " ".join(extra["latex"].split())
        if not latex or len(latex) > settings["max_latex_chars"]:
            continue  # an empty or too long transcription of an equation the script did not list is dropped
        next_index += 1
        records.append({"index": next_index, "rect": None, "before": None, "after": latex, "latex": latex, "status": STATUS_VISION,
                        "number_layer": None, "number_model": (extra.get("number") or "").strip() or None})
        written.append({"page": page_number, "index": next_index, "rect": [0.0, 0.0, 0.0, 0.0], "text": latex, "number": None,
                        "lines": 0, "anchor_before": equation_text.anchor_text(extra.get("after_text", "")) or None})
    new_markdown, placements = equation_text.apply_to_markdown(markdown, written, page_number, settings)
    for record, placement in zip(records, placements):
        record["placement"] = placement["placement"]
    record = {"status": PAGE_DONE, "equations": records, "candidates": len(candidates)}
    if code:
        record["transcription"] = code  # the page was settled without the transcription of the vision role
    return new_markdown, record


def second_reader(call: Callable, ctx: StepContext, settings: Dict[str, Any], pdf_path: Path, report_dir: Path,
                  crop: Optional[Callable] = None) -> Callable[[int, List[dict]], Dict[int, str]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the reader of the second independent model (owner, 2026-12-12): for each equation of a page it crops the equation from
        the PDF, as formula_ocr does for MinerU, shows that crop alone to a vision model and takes the LaTeX it reads. The model
        is the one the resolver names for the role `roles.equation_reader`; nothing here names a tag (R2).

    Details:
        One call per equation, so the reading never sees the text layer or the other readers' answers. An equation the model
        answers in no usable form after the retries is left unread (None), and the others go on. An unreachable or unadopted
        model is not a refusal of one equation and stops the step.

    Inputs:
        call (Callable): call(prompt, schema, images=None) -> dict, the call of the equation reader role.
        ctx (StepContext): the prompt and schema `equation_read` and grade_retries.
        settings (Dict[str, Any]): ocr_dpi and ocr_pad_pt, the crop of the OCR being reused.
        pdf_path (Path): the report PDF.
        report_dir (Path): the report folder; the crops go to model_images/second/.
        crop (Callable | None): crop_equation, injected by tests; None imports formula_ocr.crop_equation.

    Outputs:
        Callable: reader(page, equations) -> {index: LaTeX}, the equations having an `index` and a `rect`.

    Raises:
        NotRun: (from the reader) a refusal that is not retryable, such as an unreachable or unadopted model.
    --------------------------------------------------------------------------
    """
    if crop is None:
        import formula_ocr
        crop = formula_ocr.crop_equation

    def validate(answer: Any) -> Tuple[Optional[dict], Optional[str]]:
        if not isinstance(answer, dict) or not isinstance(answer.get("latex"), str):
            return None, "the answer needs the key latex, a text"
        return answer, None

    def reader(page: int, equations: List[dict]) -> Dict[int, str]:
        readings: Dict[int, str] = {}
        for equation in equations:
            if not equation.get("rect"):
                continue
            target = report_dir / MODEL_IMAGES_DIR / "second" / f"eq_p{page:03d}_{equation['index']}.png"
            image = crop(pdf_path, page, equation["rect"], target, settings["ocr_dpi"], settings["ocr_pad_pt"])
            try:
                answer = ugs_ask.ask(call, ctx.prompts["equation_read"], ctx.schemas["equation_read"], [str(image)], ctx, validate)
            except NotRun as error:
                if error.kind not in PAGE_REFUSAL_KINDS:
                    raise
                continue
            if answer is not None and answer["latex"].strip():
                readings[equation["index"]] = answer["latex"].strip()
        return readings
    return reader


def load_document(path: Path) -> dict:
    """Purpose: Read the saved equations.json of a report. Inputs: path (Path). Outputs: dict, an empty document when none."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("pages"), dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"pages": {}}


def settle_report(work_dir: Path, report_id: str, src_pdf: Path, call: Callable, ctx: StepContext, language: str,
                  settings: Dict[str, Any], symbols: Dict[str, str], fit: Dict[str, Any],
                  only_pages: Optional[List[int]] = None, on_page: Optional[Callable[[int, dict], None]] = None,
                  ocr_reader: Optional[Callable[[int, List[dict]], Dict[int, str]]] = None,
                  second_reader: Optional[Callable[[int, List[dict]], Dict[int, str]]] = None,
                  after_ocr: Optional[Callable[[], None]] = None) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run the equation step on a report: for each page of the PDF that has an equation, ask the vision role and rewrite
        the page file, saving `equations.json` after each page so a stop resumes at the next page.

    Details:
        The original markdown of a page is copied once into `equations_backup/` before its first change. A page already
        in equations.json is not asked again. Pages the sections of the report excluded (the cover) are not read. A page
        the model could not answer stays unchanged and is recorded `not_run`, and is asked again on the next run.

    Inputs:
        work_dir (Path): the work folder.
        report_id (str): the report id.
        src_pdf (Path): the report PDF.
        call (Callable): the vision call.
        ctx (StepContext): the step context.
        language (str): the report language.
        settings (Dict[str, Any]): load_settings.
        symbols (Dict[str, str]): load_symbols.
        fit (Dict[str, Any]): max_long_edge, photo_colors and jpeg_quality of the images sent to a model.
        only_pages (List[int] | None): restrict the step to these pages (a measure on one page); None runs them all.
        on_page (Callable | None): called with the page number and its record after each page asked.
        ocr_reader (Callable | None): ocr_reader(page number, the listed equations with their `index` and `rect`) -> index to
            LaTeX, the independent reading of the specialised model (formula_ocr). When given, a page settled before the OCR
            existed (an equation with a rectangle and no `ocr_latex`) is settled again from its original markdown, and every
            equation is validated by the OCR. None keeps the second look of the vision model.
        second_reader (Callable | None): the same shape as ocr_reader for the second independent reader (second_reader()); a page
            settled before it existed is settled again.
        after_ocr (Callable | None): called once when ocr_reader has read every page and before any model is asked, to stop the
            OCR server.

    Outputs:
        dict: the equations.json document: `report_id`, `pages` (page number as text to its record) and `complete`.

    Raises:
        NotRun: a refusal that is not retryable, or a retryable one repeated until the attempts are used.
        equation_text.EquationTextError, EquationsError: a setting is missing.
    --------------------------------------------------------------------------
    """
    import fitz  # the PDF reader of the toolkit, imported here so the pure functions need no PDF library
    from figure_image import fit_for_model

    report_dir = work_dir / report_id
    path = report_dir / EQUATIONS_NAME
    document = load_document(path)
    page_digits = ugs_config.load(ugs_config.default_path())["reports.page_digits"]
    kinds = page_coverage.report_kinds(work_dir, report_id)
    skip = set(kinds["excluded"])
    pdf = fitz.open(str(src_pdf))
    try:
        todo = []  # the pages to settle: (number, text layer, listed equations, the page file, the record settled before)
        for number in range(1, pdf.page_count + 1):
            if number in skip or (only_pages is not None and number not in only_pages):
                continue
            saved = document["pages"].get(str(number), {})
            if saved.get("status") == PAGE_DONE and not ((ocr_reader or second_reader) and lacks_ocr(saved, second_reader is not None)):
                continue
            page_dict = pdf[number - 1].get_text("dict")
            found = equation_text.find_equations(page_dict, number, settings)
            if not found["equations"] and not found["candidates"]:
                continue
            page_file = report_dir / "pages" / f"p{number:0{page_digits}d}.md"
            if not page_file.is_file():
                continue
            todo.append((number, page_dict, found, page_file, saved))
        # Pass 1: MinerU reads every page's equations with the server up once and the big models unloaded; the server is stopped
        # before pass 2, where the vision and the second reader load their models again (review round 1: one server per page
        # unloaded and reloaded them for every page, and MinerU cannot share the card with them).
        mineru = {}
        if ocr_reader:
            for number, _page_dict, found, _page_file, _saved in todo:
                mineru[number] = ocr_reader(number, [{"index": e["index"], "rect": e["rect"]} for e in found["equations"]])
            if after_ocr is not None:
                after_ocr()
        for number, page_dict, found, page_file, saved in todo:
            raw_image = report_dir / MODEL_IMAGES_DIR / f"equations_p{number:03d}_raw.png"
            raw_image.parent.mkdir(parents=True, exist_ok=True)
            pdf[number - 1].get_pixmap(dpi=settings["dpi"]).save(str(raw_image))
            fitted = fit_for_model(raw_image, report_dir / MODEL_IMAGES_DIR, fit["max_long_edge"], fit["photo_colors"], fit["jpeg_quality"])
            image = str(report_dir / MODEL_IMAGES_DIR / fitted["file"])
            current = page_file.read_text(encoding="utf-8")
            backup = report_dir / BACKUP_DIR / page_file.name
            markdown = backup.read_text(encoding="utf-8") if saved and backup.is_file() else current  # settled again: from the original
            try:
                second_readings = second_reader(number, [{"index": e["index"], "rect": e["rect"]} for e in found["equations"]]) if second_reader else None
                new_markdown, record = settle_page(page_dict, number, markdown, image, call, ctx, language, settings, symbols,
                                                   ocr=mineru.get(number) if ocr_reader else None, second=second_readings)
            except NotRun as error:
                if error.kind not in PAGE_REFUSAL_KINDS:
                    raise
                # A page the model never answered in a usable form (measured 2026-12-11 on a page of 13 equations) is not
                # run and unchanged: the other pages and the later steps go on, and a resume asks this page again.
                new_markdown, record = markdown, {"status": PAGE_NOT_RUN, "code": error.kind, "equations": [],
                                                  "candidates": len(found["candidates"])}
            if new_markdown != current:
                backup.parent.mkdir(parents=True, exist_ok=True)
                if not backup.exists():
                    shutil.copyfile(page_file, backup)
                page_file.write_text(new_markdown, encoding="utf-8", newline="\n")
            document["pages"][str(number)] = record
            document["report_id"] = report_id
            path.write_text(json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
            if on_page is not None:
                on_page(number, record)
    finally:
        pdf.close()
    document["report_id"] = report_id
    # A run restricted to some pages (a measure) never settles the report: the pages it did not visit are still to do.
    document["complete"] = only_pages is None and all(record.get("status") == PAGE_DONE for record in document["pages"].values())
    path.write_text(json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return document


def lacks_ocr(record: dict, second: bool = False) -> bool:
    """
    Purpose: Tell whether a settled page holds an equation with a rectangle that a reader never read (it was settled before that
        reader existed).
    Inputs:
        record (dict): the page record of equations.json.
        second (bool): True when a second reader is in use, so an equation with no `qwen_latex` key was never read by it
            (a key holding None means it was asked and could not read). A page whose settled text holds a line break was
            written before an equation was one line of the page, and is settled again.
    Outputs:
        bool
    """
    return any((e.get("rect") and ("ocr_latex" not in e or (second and "qwen_latex" not in e))) or "\n" in (e.get("after") or "")
               for e in record.get("equations", []))


def check_markdown(work_dir: Path, report_id: str, document: dict, digits: int) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read back what the equation step wrote (R9, owner 2026-12-12): every equation of equations.json must stand in the
        markdown of its page, once, as `[equation p<N> #<k>] <text>` with the text the step settled on.

    Details:
        `missing` is an equation with no line, `different` one whose line carries other text, `duplicated` one with more than
        one line. `marks_left` counts the picture marks still on the pages that hold equations: informational, since a mark
        of another size is a figure that stays. Numbers only, so the result holds no text of the report.

    Inputs:
        work_dir (Path): the work folder.
        report_id (str): the report.
        document (dict): the equations document (load_document).
        digits (int): the page number digits of the page file names (reports.page_digits).

    Outputs:
        Dict[str, Any]: equations, written, missing, different, duplicated, marks_left, needs_review, pages_not_run and `ok`
        (no missing, different or duplicated equation and no page not run).

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    result = {"equations": 0, "written": 0, "missing": 0, "different": 0, "duplicated": 0, "marks_left": 0, "needs_review": 0,
              "pages_not_run": 0}
    for number, record in document.get("pages", {}).items():
        if record.get("status") == PAGE_NOT_RUN:
            result["pages_not_run"] += 1
        equations = [e for e in record.get("equations", []) if e.get("after")]
        if not equations:
            continue
        path = work_dir / report_id / "pages" / f"p{int(number):0{digits}d}.md"
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []
        result["marks_left"] += sum(1 for line in lines if equation_text.MARK_RE.search(line))
        for equation in equations:
            result["equations"] += 1
            result["needs_review"] += equation.get("status") == STATUS_REVIEW
            prefix = f"[equation p{int(number)} #{equation['index']}]"
            found = [line for line in lines if line.startswith(prefix)]
            if not found:
                result["missing"] += 1
            elif len(found) > 1:
                result["duplicated"] += 1
            elif found[0] != f"{prefix} {equation['after']}":
                result["different"] += 1
            else:
                result["written"] += 1
    result["ok"] = not (result["missing"] or result["different"] or result["duplicated"] or result["pages_not_run"])
    return result


def counts(document: dict) -> Dict[str, int]:
    """
    Purpose: The numbers of an equations.json, the only thing the cloud agent reads: pages asked, equations by status.
    Inputs:
        document (dict): the equations document.
    Outputs:
        Dict[str, int]: pages, not_run, equations, verified, needs_review, vision_only.
    """
    pages = document.get("pages", {})
    equations = [e for record in pages.values() for e in record.get("equations", [])]
    return {"pages": len(pages), "not_run": sum(1 for r in pages.values() if r.get("status") == PAGE_NOT_RUN),
            "equations": len(equations), "verified": sum(1 for e in equations if e["status"] == STATUS_VERIFIED),
            "needs_review": sum(1 for e in equations if e["status"] == STATUS_REVIEW),
            "vision_only": sum(1 for e in equations if e["status"] == STATUS_VISION)}
