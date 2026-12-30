# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

"""
ugs_driver.py - the command line of the grading driver of work-ugs-audit (Issue #104).

Subcommands: prepare (ids, pages, rubric, ledger), run (the five steps of every report), batch (the spread of the
totals and the next loop) and status (the ledger counts). The program that runs it reads only what it prints:
every printed line is a JSON object whose values are ids, step labels, statuses, kinds and numbers, never text of a
report. The work folder `_correction` lies inside the reports folder (owner decision 2026-11-15).

EXIT CODES (R12): 0 done, 1 a model step could not run (stop, resume later), 2 refusal, 3 batch out of band.
"""
import argparse
import atexit
import contextlib
import io
import json
import re
import shutil
import subprocess
import time
import batch_stats
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

_SKILLS = Path(__file__).resolve().parent.parent.parent
for _folder in (_SKILLS / "figure-review" / "scripts",):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

import file_replace
import ugs_config
import report_prepare
from rubric_check import validate as validate_rubric, RubricError
from ugs_grade import normalize_rubric
import rubric_split
from ugs_run import STEPS, DEFAULT_LANGUAGE, run_report, prepare_report_sections
import formula_ocr
import figure_check
import page_coverage
import page_roles_check
import page_scope
import pdf_annex
import ugs_assemble
import heading_check
import ugs_equations
import ugs_sections
from ugs_blocked import blocked_lines, format_entry
import ugs_preflight
import page_check
from ugs_retry import reopen_blocked
from ugs_ledger import (new_ledger, add_report, set_mark, reopen_all, reopen_report, add_note, read as read_ledger,
                        write as write_ledger, counts as ledger_counts, first_open, parse as parse_ledger)
from batch_stats import main as batch_stats_main
from ugs_text import StepContext, load_prompts, load_schemas, load_hints, fill
from ugs_language import load_table
from ugs_tables import TablesError
from ugs_bridge import OllamaDeps, Residency, NotRun, call as bridge_call
import vision_probe
from ugs_events import make_emitter
from figure_checks import load_criteria

EXIT_OK, EXIT_NOT_RUN, EXIT_REFUSAL, EXIT_OUT_OF_BAND = 0, 1, 2, 3
SKILL_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = Path(__file__).resolve().parents[4]
PROMPTS_DIRS = (SKILL_DIR / "prompts", _SKILLS / "figure-review" / "prompts")
SCHEMAS_FILE = SKILL_DIR / "prompts" / "schemas.json"
ASSETS = SKILL_DIR / "assets"
CRITERIA_FILE = _SKILLS / "figure-review" / "assets" / "figure_criteria.json"
LANGUAGE_TABLE = _SKILLS / "language-review" / "assets" / "language_categories.json"
WORK_FOLDER_NAME = "_correction"
SCHEMA_NAMES = ["rubric", "grade_item", "audit_item", "language", "figure", "figure_set", "vision_probe", "sections",
                "sections_similar", "sections_uncovered", "sections_item_pages", "equation_transcribe", "equation_check", "equation_read", "review_chunk", "review_element",
                "review_confirm", "review_summary", "review_audit", "heading_check", "picture_notes"]
STEP_KIND = {"grade": "grader", "language": "grader", "figures": "vision", "audit": "auditor", "equations": "vision",
             "review": "grader", "review_vision": "vision", "review_audit": "auditor", "equation_reader": "equation_reader"}
SECTIONS_MAP_NAME = "sections_map.md"
SECTION_STEPS = ("grade", "audit", "review", "assemble")  # the steps that read the sections of a report
ASSIGN_TOKEN = r"(?:S\d+|[pP]?\d+(?:-\d+)?)"  # a heading id, or pages (7, p7, p7-12)
ASSIGN_RE = re.compile(rf"^(R\d+):(I\d+)=({ASSIGN_TOKEN}(?:,{ASSIGN_TOKEN})*|none)$")
OWNER_FILE_NAME = "sections_owner.txt"  # the owner's section choices of a loop, never rewritten by a run
LAUNCHER = "report-ugs-correction"  # the .bat of scripts/, which also runs the driver subcommands
TEXT_RUBRIC_SUFFIXES = (".md", ".txt", ".pdf")
REQUIRED_CONFIG_KEYS = [
    "driver.unreachable_retries", "driver.unreachable_pause_s",
    "roles.grader", "roles.auditor", "roles.vision", "roles.equation_reader", "driver.reply_reserve_tokens", "driver.request_timeout_s",
    "driver.audit_retries", "audit.max_left_out_share", "driver.max_image_bytes", "driver.image_tokens_fallback",
    "grade.invalid_answer_retries", "select.min_word_len", "references.quote_chars", "references.url_timeout_s",
    "references.max_retries", "batch.outlier_z", "annotation.colors",
]


class DriverError(Exception):
    """A refusal: the message names a key or a rule, never a file name or text of a report."""


# auto without --json prints plain progress lines for a person instead of the JSON lines (owner, 2026-11-28).
_PLAIN = {"on": False, "last": None}


def _emit(record: Dict[str, Any]) -> None:
    """Print one JSON line, except in the plain-text mode of auto, where the person reads _say lines instead."""
    if _PLAIN["on"]:
        return
    print(json.dumps(record, ensure_ascii=False))


def _say(text: str) -> None:
    """
    Purpose: Print one progress line for a person, stamped with the local time, in the plain-text mode of auto only.
    Details: A line equal to the previous one is not printed again (a model call is recorded before and after).
        The stamp is for the reader only and never reaches a file (R19).
    Inputs: text (str) - ids, step labels and numbers only, never text of a report.
    Outputs: None. Writes to stdout and flushes, so a long step shows where the run is.
    """
    if not _PLAIN["on"] or text == _PLAIN["last"]:
        return
    _PLAIN["last"] = text
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {text}", flush=True)


def _read_json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise DriverError(f"{what} is missing or unreadable") from None


def _load_config() -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Load the configuration and check every key the driver reads.

    Inputs:
        None

    Outputs:
        config (dict): dotted key to value.

    Raises:
        DriverError: the file cannot be read or a required key is missing; the message names the key (R3).
    --------------------------------------------------------------------------
    """
    try:
        config = ugs_config.load(ugs_config.default_path())
    except ugs_config.ConfigError as error:
        raise DriverError(str(error)) from None
    for key in REQUIRED_CONFIG_KEYS:
        if key not in config:
            raise DriverError(f"missing configuration key: {key}")
    return config


def _assessment_types() -> List[str]:
    return list(_read_json(ASSETS / "calibration_targets.json", "calibration targets"))


def _work_dir(work: Path) -> Path:
    """The work folder of run, batch and status: it must hold a rubric and a ledger."""
    work = work.resolve()
    if not (work / "rubric.json").is_file() or not (work / "ledger.md").is_file():
        raise DriverError("not a prepared work folder (run prepare first)")
    return work


def _current_loop(work: Path) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the loop counter of the work folder; a missing state file means loop 1.

    Inputs:
        work (Path): the work folder.

    Outputs:
        int: the loop number.

    Raises:
        DriverError: when loop_state.json exists but is unreadable or does not hold a loop counter (never reset).
    --------------------------------------------------------------------------
    """
    state = work / "loop_state.json"
    if not state.is_file():
        return 1
    data = _read_json(state, "loop state")
    if not isinstance(data, dict) or not isinstance(data.get("loop", 1), int):
        raise DriverError("loop state is not a loop counter (loop_state.json)")
    return data.get("loop", 1)


def _residency(config: Dict[str, Any]) -> Optional[Residency]:
    """
    Purpose: Build the guard that keeps one model on the card at a time (owner, 2026-12-17), so the voice panel of the dashboard can
        load its own models between two runs and a run never loads a model beside another one.
    Inputs:
        config (dict): the driver.evict_* keys and driver.keep_models_loaded.
    Outputs:
        Residency: the guard, the daemon address coming from the bridge that owns it (R2). None when the models stay loaded together.
    """
    if config["driver.keep_models_loaded"]:
        return None
    import ollama_bridge
    import model_server
    bounds = [config[f"driver.evict_{key}_s"] for key in ("request_timeout", "wait", "poll")]
    guard = Residency(ollama_bridge.OLLAMA_HOST, *bounds, notify=lambda text: _say(text),
                      others=lambda: model_server.release(ollama_bridge.OLLAMA_HOST, *bounds))
    atexit.register(_release_card, guard)  # the card is left free when the process ends, whatever the way it ends
    return guard


def _release_card(guard: Residency) -> None:
    """Purpose: Unload what the run left on the card. Inputs: guard (Residency). Outputs: None; a refusal is said, never raised at exit."""
    try:
        guard.release()
    except NotRun as error:
        _say(f"the card was not freed: {error}")


def _real_deps(config: Dict[str, Any]) -> Dict[str, Any]:
    """The real window and token counter, from the resolver and the daemon; NotRun when a role is unadopted."""
    deps = OllamaDeps(config["driver.count_timeout_s"], _residency(config))
    windows, tags = {}, {}
    for kind in ("grader", "auditor"):
        role = config[f"roles.{kind}"]
        tags[kind] = deps.tag(role)
        windows[kind] = deps.window(tags[kind], role)
    window = min(windows.values())
    return {"deps": deps, "window": window, "count": lambda text: deps.count(text, tags["grader"], window),
            # The bridge counts each prompt with the model that receives it: an audit prompt counted with the grader's model
            # passed here and was refused there (4 items of a real report, 2026-12-28).
            "audit_count": lambda text: deps.count(text, tags["auditor"], window)}


def _auditor_count(config: Dict[str, Any]) -> Callable[[str], int]:
    """
    Purpose: The token counter of the auditor's model, built at its first use: a run with no audit asks the server for nothing.
    Inputs: config (dict): the configuration.
    Outputs: count (callable): count(text) -> tokens. It raises NotRun as the counter of _real_deps does.
    """
    built: List[Callable[[str], int]] = []

    def count(text: str) -> int:
        """The tokens of one text for the auditor's model."""
        if not built:
            built.append(_real_deps(config)["audit_count"])
        return built[0](text)
    return count


def write_loop_models(work: Path, loop: int, config: Dict[str, Any],
                      tag_of: Optional[Callable[[str], str]]) -> Path:
    """
    --------------------------------------------------------------------------
    Purpose:
        Record, once per loop, which model corrected and which audited, so the annex can name them above the two
        notes of each item (owner, 2026-12-07).

    Details:
        The file is `loop-N/models.json`. It is written the first time a loop runs and kept afterwards: a resume of
        the same loop must not rewrite it with a model that was swapped in between. An injected run (tests) has no
        tag, so it records the role names and a null model.

    Inputs:
        work (Path): the work folder.
        loop (int): the loop number.
        config (dict): the driver configuration, with `roles.grader` and `roles.auditor`.
        tag_of (callable or None): role name to model tag (the resolver), or None for an injected run.

    Outputs:
        path (Path): the models file, which is not written when the loop already holds a grade (it would name the
        models adopted now) or when the resolver could not give a tag (the next run tries again).

    Raises:
        DriverError: a role key is missing from the configuration (named).
    --------------------------------------------------------------------------
    """
    path = work / f"loop-{loop}" / "models.json"
    if path.is_file():
        return path
    if any((work / f"loop-{loop}").glob("*/grade.json")):
        # A loop already graded before this file existed: the models adopted now are not the ones that graded it.
        return path
    entries = {}
    for name, key in (("corrector", "roles.grader"), ("auditor", "roles.auditor")):
        if key not in config:
            raise DriverError(f"configuration key {key} is missing (needed for {path.name})")
        role = config[key]
        model = None
        if tag_of is not None:
            try:
                model = tag_of(role)
            except NotRun:
                # A lookup that fails must neither abort the run nor store a null model for the whole loop: nothing is
                # written, and the next run of the loop tries again.
                return path
        entries[name] = {"role": role, "model": model}
    path.parent.mkdir(parents=True, exist_ok=True)
    batch_stats.write_json_atomic(path, {"loop": loop, **entries})
    return path


def _real_call(config: Dict[str, Any], work: Path, deps: OllamaDeps) -> Callable:
    """The model call `call(kind, prompt, schema, images)`, one role per kind, the limits from the configuration."""
    def call(kind: str, prompt: str, schema: dict, images: Optional[List[str]] = None) -> dict:
        probe = work / "vision_probe.json"
        image_tokens = config["driver.image_tokens_fallback"]
        if probe.is_file():
            measured = _read_json(probe, "vision probe").get("image_tokens")
            image_tokens = measured if isinstance(measured, int) and measured > 0 else image_tokens
        return bridge_call(config[f"roles.{kind}"], prompt, schema, images, deps=deps,
                           timeout=config["driver.request_timeout_s"], reserve=config["driver.reply_reserve_tokens"],
                           image_tokens=image_tokens, max_image_bytes=config["driver.max_image_bytes"])
    return call


def _stamp() -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The clock of the action records: a UTC ISO 8601 stamp to the millisecond, the format of the bridge log.

    Inputs:
        None

    Outputs:
        stamp (str): for example 2026-11-16T10:00:00.000+00:00

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _step_role(config: Dict[str, Any], step: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Name the local role that acts in a grading step, for the action records of the dashboard.

    Inputs:
        config (dict): the configuration, with the roles.* keys
        step (str): one of the steps of ugs_run; a step with no model call acts as the grader

    Outputs:
        role (str): the configured role name, for example the grader role.

    Raises:
        KeyError: the configuration lacks the roles.* key; cmd_run checks the keys before it calls this.
    --------------------------------------------------------------------------
    """
    return config[f"roles.{STEP_KIND.get(step, 'grader')}"]


def _action_emitter(deps: Any, role_for: Callable[[], str], clock: Callable[[], str]) -> Optional[Callable[..., None]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the emitter of the grading steps on the bridge log writer, or None when there is no real log.

    Details:
        The records go through deps.log, the writer the bridge uses, so no second log file is opened. A test that
        injects its own model call passes no deps, which gives None and keeps the machine's log untouched.

    Inputs:
        deps (object or None): an object with a log(record) method, None when there is no real log
        role_for (callable): returns the role of the acting step at the time of the call
        clock (callable): returns the stamp of a record

    Outputs:
        emit (callable or None): the make_emitter function, which never raises, or None.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if deps is None:
        return None
    return make_emitter(deps.log, role_for, clock)


def _context(config: Dict[str, Any], window: int, count: Callable,
             emit: Optional[Callable[..., None]] = None, audit_count: Optional[Callable] = None) -> StepContext:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the step context of the grading steps from the prompts, the schemas and the configuration.

    Inputs:
        config (dict): the configuration
        window (int): the context window in tokens
        count (callable): the token counter
        emit (callable or None): the action emitter, None for a silent run
        audit_count (callable or None): the token counter of the auditor's model, None when `count` serves both

    Outputs:
        ctx (StepContext): the context shared by the steps of one run.

    Raises:
        PromptError: a missing prompt or schema, raised by ugs_text as before.
    --------------------------------------------------------------------------
    """
    prompts: Dict[str, str] = {}
    for folder in PROMPTS_DIRS:
        prompts.update(load_prompts(folder))
    return StepContext(prompts=prompts, schemas=load_schemas(SCHEMAS_FILE, SCHEMA_NAMES), levels=prompts["levels"],
                       window_tokens=window, reserve_tokens=config["driver.reply_reserve_tokens"], count=count,
                       grade_retries=config["grade.invalid_answer_retries"],
                       audit_retries=config["driver.audit_retries"], min_word_len=config["select.min_word_len"],
                       emit=emit, audit_count=audit_count, audit_max_left_out=float(config["audit.max_left_out_share"]))


def _inputs(call: Optional[Callable], window: Optional[int], count: Optional[Callable], config: dict, work: Path):
    """The model call, the window and the counter: injected together (tests) or built from the real ones."""
    if call is not None:
        if window is None or count is None:
            raise DriverError("an injected call needs an injected window and counter")
        return call, window, count
    real = _real_deps(config)
    return _real_call(config, work, real["deps"]), real["window"], real["count"]


def _rubric_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        import fitz
        with fitz.open(str(path)) as doc:
            return "\n\n".join(page.get_text() for page in doc)
    return path.read_text(encoding="utf-8")


def _items_markdown(rubric: dict) -> str:
    """The sections of the rubric as the professor wrote them: each item's exact text, else its title and criteria."""
    # The exact text starts with the professor's own heading, so the id the ledger and the grades use is added
    # above it: the orchestrating agent reads only this file and must map a ledger line `I07` to its section.
    return "\n\n".join(("[%s]\n%s" % (item["id"], rubric_split.item_markdown(item))) if item.get("text")
                       else rubric_split.item_markdown(item) for item in rubric["items"])


def _rubric_for(args: argparse.Namespace, config: dict, work: Path, call, window, count, dry: bool) -> Optional[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the professor's rubric file: JSON is validated and used as it is. A Markdown or text file with
        numbered sections is split by the code (every section keeps its exact text, no model call). Any other text,
        Markdown or PDF text goes through the grader model, which may restructure it but not remove a line (checked
        for Markdown and text, reported as unverified for PDF). Any other extension is refused.

    Inputs:
        args (Namespace): `rubric` and `type`
        config, work, call, window, count: the context for a model call
        dry (bool): True for a dry run, which never calls a model

    Outputs:
        rubric (dict | None): the validated rubric, None in a dry run of a rubric that needs the model.

    Raises:
        DriverError: unsupported extension, missing file, invalid rubric, a type that differs from the rubric's.
        NotRun: the grader model could not run.
    --------------------------------------------------------------------------
    """
    path = Path(args.rubric)
    suffix = path.suffix.lower()
    if suffix != ".json" and suffix not in TEXT_RUBRIC_SUFFIXES:
        raise DriverError("unsupported rubric file type: convert it to JSON, Markdown, text or PDF text")
    if not path.is_file():
        raise DriverError("rubric file not found")
    if suffix == ".json":
        rubric = _read_json(path, "rubric file")
    else:
        source = _rubric_text(path)
        rubric = None
        if suffix != ".pdf":
            # A rubric with numbered sections is split by the code: no sentence is removed or shortened.
            try:
                rubric = rubric_split.split_rubric(source, args.type, config["rubric.section_heading_regex"],
                                                   config["rubric.total_regex"],
                                                   config["rubric.loose_heading_regex"],
                                                   config["rubric.element_regexes"])
            except rubric_split.RubricSplitError as error:
                raise DriverError(f"invalid rubric: {error}") from None
        if rubric is None:
            if dry:
                return None
            model_call, model_window, model_count = _inputs(call, window, count, config, work)
            ctx = _context(config, model_window, model_count)
            rubric = normalize_rubric(source, args.type,
                                      lambda prompt, schema, images=None: model_call("grader", prompt, schema, images), ctx)
            _emit({"warning": "rubric_model_split"})
            if rubric.get("preamble"):
                for item in rubric.get("items", []):
                    item.setdefault("preamble", rubric["preamble"])
            if suffix == ".pdf":
                # PDF text carries running headers, page numbers and hyphenation that no model copies, so a line
                # check would refuse a faithful split: say it was not verified instead.
                _emit({"warning": "rubric_pdf_text_unverified"})
            else:
                missing = rubric_split.check_text_kept(source, rubric, config["rubric.min_check_words"])
                if missing is not None:
                    raise DriverError(f"the model removed a line of the rubric: {missing}")
    try:
        validate_rubric(rubric)
    except RubricError as error:
        raise DriverError(f"invalid rubric: {error}") from None
    if rubric["assessment_type"] != args.type:
        raise DriverError("the rubric assessment type differs from --type")
    return rubric


def _prepare_token_warnings(config: dict, work: Path, results: list, rubric: dict, call, window, count) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        After the conversion, estimate the tokens of every page and warn of each page that does not fit the context
        window. It only warns: the run refuses the same pages before it grades (ugs_preflight).

    Inputs:
        config (dict): the configuration.
        work (Path): the work folder, holding the pages just written.
        results (list): the results of report_prepare.prepare.
        rubric (dict): the rubric, for the size of the grader prompt.
        call, window, count: injected (tests), or None.

    Outputs:
        None. One JSON line `step: token_check` and one `Warning:` line per page over the limit. When the window or
        the counter is not available the check is skipped and a line says so, with the error type only.

    Raises:
        None: a failure of the check is reported, never raised.
    --------------------------------------------------------------------------
    """
    ready = [result["report_id"] for result in results if "refused" not in result]
    try:
        _model_call, model_window, model_count = _inputs(call, window, count, config, work)
        ctx = _context(config, model_window, model_count, None)
        counter, token_config = ugs_preflight.default_counter()
        check = ugs_preflight.check_reports(work, ready, ctx, rubric, "", "en", counter, token_config)
    except Exception as error:  # noqa: BLE001 - a warning step never stops the preparation; the type is printed
        _say(f"Token check skipped: {type(error).__name__}")
        return
    for found in check["oversize"]:
        _emit({"report_id": found["report_id"], "step": "token_check", "status": "warning", "page": found["page"],
               "tokens": found["tokens"], "limit": check["limit"]})
        _say(f"Warning: {found['report_id']} page {found['page']}: about {found['tokens']} tokens, over the "
             f"{check['limit']} one page may take (window {ctx.window_tokens}); it cannot be graded as it is")


def _page_roles_call(config: dict, work: Path, call: Optional[Callable]) -> Optional[Callable]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the vision check of the first pages of a report for a real preparation (owner, 2026-12-18: the model, not a
        threshold, says where the content begins). The vision role is probed first, once per work folder, and the check is
        offered only when the probe succeeded.

    Inputs:
        config (dict): the driver configuration.
        work (Path): the work folder, created here because the probe verdict lives in it.
        call (Callable | None): the injected model call of a test; a test never reaches a model, so None is returned for it.

    Outputs:
        Callable | None: call(pdf_path, texts, image_dir) -> the document of page_roles_check.check_report, or None for an
            injected call or a vision role that is not validated (a failed probe is printed, the report keeps the script's
            roles and says so in its metadata and the run line).

    Raises:
        DriverError: the vision probe fixture is missing (run_vision_probe), or a setting of the check or of the image size is
            missing or malformed (named by its key).
    --------------------------------------------------------------------------
    """
    if call is not None:
        return None
    work.mkdir(parents=True, exist_ok=True)
    status, reason = run_vision_probe(work)
    if status == "failed":
        _emit({"step": "vision_probe", "status": "failed", "reason": reason})
        return None
    model_call, _window, _count = _inputs(None, None, None, config, work)
    try:
        settings = page_roles_check.read_settings()
        fit = figure_check.fit_from(load_criteria(CRITERIA_FILE))
    except ValueError as error:  # only these two readers: a missing or malformed setting names its key (R3)
        raise DriverError(str(error)) from None

    def check(pdf_path: Path, texts: List[str], image_dir: Path) -> Dict[str, Any]:
        return page_roles_check.check_report(pdf_path, texts, lambda prompt, schema, images=None: model_call("vision", prompt, schema, images),
                                             settings, fit, image_dir)
    return check


def cmd_prepare(args, call, window, count) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give every report an id and its pages, write the rubric (JSON and Markdown) and the ledger.

    Details:
        Idempotent: a second run adds no ledger section. The rubric is validated (split by the code when it has
        numbered sections, restructured by the model otherwise) before any page is extracted, so a refusal leaves
        nothing behind. The loop state
        is not touched.

    Inputs:
        args (Namespace): `reports`, `rubric`, `type`, `work`, `dry_run`, and `only` (optional): a comma list of report
            ids to prepare again, the others being left as they are
        call, window, count: injected model call, window and counter (tests), or None

    Outputs:
        code (int): 0, after one JSON line per report prepared.

    Raises:
        DriverError: a refusal. NotRun: the grader could not run (a text rubric).
    --------------------------------------------------------------------------
    """
    config = _load_config()
    reports = Path(args.reports).resolve()
    if not reports.is_dir():
        raise DriverError("reports folder not found")
    work = Path(args.work).resolve() if args.work else reports / WORK_FOLDER_NAME
    try:
        report_prepare._check_work_dir(reports, work)
    except report_prepare.PrepareError as error:
        raise DriverError(str(error)) from None
    if args.type not in _assessment_types():
        raise DriverError("unknown assessment type")
    rubric = _rubric_for(args, config, work, call, window, count, args.dry_run)
    if args.dry_run:
        _emit({"dry_run": True, "step": "prepare", "reports": len([p for p in reports.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"])})
        return EXIT_OK
    only = [part.strip() for part in args.only.split(",") if part.strip()] if getattr(args, "only", None) else None
    try:
        results = report_prepare.prepare(reports, work, page_roles_call=_page_roles_call(config, work, call), only=only)
    except (report_prepare.PrepareError, TablesError) as error:  # TablesError names the missing key (R3)
        raise DriverError(str(error)) from None
    work.mkdir(parents=True, exist_ok=True)
    (work / "rubric.json").write_text(json.dumps(rubric, indent=2, ensure_ascii=False), encoding="utf-8")
    template = (ASSETS / "rubric.template.md").read_text(encoding="utf-8")
    (work / "rubric.md").write_text(fill(template, {
        "ASSESSMENT_TYPE": rubric["assessment_type"], "TOTAL_POINTS": str(rubric["total_points"]),
        "PREAMBLE": rubric.get("preamble", ""), "ITEMS": _items_markdown(rubric)}), encoding="utf-8")
    ledger_path = work / "ledger.md"
    ledger = read_ledger(ledger_path) if ledger_path.is_file() else new_ledger("Ledger - grading steps")
    item_ids = [item["id"] for item in rubric["items"]]
    for result in results:
        ledger = add_report(ledger, result["report_id"], item_ids)
        if "refused" not in result:  # a refused report stays open: its prepare line is not done (Issue 122, defect 1)
            ledger = set_mark(ledger, result["report_id"], "prepare", "x")
    write_ledger(ledger_path, ledger)
    for result in results:
        if "refused" in result:
            _emit({"report_id": result["report_id"], "step": "prepare", "status": "refused",
                   "reason": result["refused"]})
        else:
            line = {"report_id": result["report_id"], "pages": result["pages"], "step": "prepare", "status": "done"}
            if result.get("page_roles", {}).get("status", "not_applicable") != "not_applicable":
                line["page_roles"] = result["page_roles"]  # numbers only: where the content begins, the pages that changed
            _emit(line)
        for warning in result.get("warnings", []):  # owner, 2026-12-06: a converted page that does not match its PDF
            _emit({"report_id": result["report_id"], "step": "page_check", "status": "warning", **warning})
            _say("Warning: " + page_check.warning_text(result["report_id"], warning))
    _prepare_token_warnings(config, work, results, rubric, call, window, count)
    return EXIT_OK


def _services(config: dict, work: Path, rubric: dict) -> Dict[str, Any]:
    patterns = _read_json(ASSETS / "undergrad_references.json", "reference patterns")
    try:
        author = ugs_config.annotation_author(REPO_ROOT)
    except ugs_config.ConfigError as error:
        raise DriverError(str(error)) from None
    probe = work / "vision_probe.json"
    return {
        "rubric": rubric,
        "entries": load_table(LANGUAGE_TABLE),
        "criteria_doc": load_criteria(CRITERIA_FILE),
        "hints": load_hints(ASSETS / "language_hints.json"),
        "vision_ok": probe.is_file() and _read_json(probe, "vision probe").get("ok") is True,
        "settings": {
            "colors": config["annotation.colors"], "author": author, "quote_chars": config["references.quote_chars"],
            "url_timeout_s": config["references.url_timeout_s"], "max_retries": config["references.max_retries"],
            "patterns": patterns["standard_patterns"], "ref_comments": patterns["comments"],
            "annex_template": (ASSETS / "annex.template.html").read_text(encoding="utf-8"),
        },
    }


def _calibration_note(work: Path, loop: int, prompts: Dict[str, str]) -> str:
    """The note of the previous loop's batch, empty on loop 1 (band written `83 to 93`, reasons joined by `; `)."""
    if loop <= 1:
        return ""
    batch = _read_json(work / f"loop-{loop - 1}" / "batch.json", "previous batch")
    band = lambda b: f"{b[0]} to {b[1]}"
    return fill(prompts["calibration_note"], {
        "LOOP": str(loop), "MEAN": str(batch["mean"]), "MEAN_BAND": band(batch["mean_band"]),
        "SD": str(batch["sd"]), "SD_BAND": band(batch["sd_band"]), "VERDICT": str(batch["verdict"]),
        "REASONS": "; ".join(batch.get("reasons", []))})


RUN_DONE_NAME = "run_done.json"
RUN_DONE_KEYS = ("loop", "exit_code", "reports", "open_steps", "blocked_steps", "stopped_at", "unreachable_retries",
                 "continued_from")
RUN_STATE_NAME = "run_state.json"  # plan 30: the arguments of the run, read back by --continue


def write_run_done(work: Path, record: Dict[str, Any]) -> Path:
    """
    --------------------------------------------------------------------------
    Purpose:
        Write the completion marker of a run atomically, so a session that was stopped reads the outcome once.

    Details:
        The file holds ids, counts and codes only, never a timestamp (R19) and never report text. It is written
        through a sibling temporary file and os.replace, so a reader sees the old marker or the new one, never a
        half-written file.

    Inputs:
        work (Path): the work folder
        record (dict): the keys of RUN_DONE_KEYS, all present

    Outputs:
        target (Path): the marker file written.

    Raises:
        DriverError: a key of RUN_DONE_KEYS is missing from the record.
    --------------------------------------------------------------------------
    """
    missing = [key for key in RUN_DONE_KEYS if key not in record]
    if missing:
        raise DriverError(f"completion marker without {', '.join(missing)}")
    target = work / RUN_DONE_NAME
    temporary = work / (RUN_DONE_NAME + ".tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    try:
        file_replace.replace(temporary, target)
    except OSError:
        temporary.unlink(missing_ok=True)  # G: no half-written marker and no temporary file left behind
        raise
    return target


def _finish_run(work: Path, record: Dict[str, Any]) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Count the open and blocked steps of the ledger into the record and write the completion marker.

    Inputs:
        work (Path): the work folder holding ledger.md
        record (dict): the run record, its exit_code and stopped_at already set

    Outputs:
        None. Writes run_done.json in the work folder.

    Raises:
        DriverError: from write_run_done when the record is incomplete.
    --------------------------------------------------------------------------
    """
    steps = parse_ledger(read_ledger(work / "ledger.md"))
    record["open_steps"] = sum(1 for step in steps if step["mark"] == " ")
    record["blocked_steps"] = sum(1 for step in steps if step["mark"] == "!")
    write_run_done(work, record)


def _stopped_step(ledger_path: Path, report_id: str, step: Optional[str]) -> Optional[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Name the step that raised a NotRun: the step on_step announced last, a grade step narrowed to its open item.

    Details:
        The first open line of the whole ledger is not the answer: a figure line can be open before the language
        step that failed. A grade stop keeps the label of the grade item still open, as the run has always named it.

    Inputs:
        ledger_path (Path): the work ledger
        report_id (str): the report whose step raised
        step (str | None): the step announced by on_step, None when no step was active

    Outputs:
        label (str | None): None when no step was active; the open grade line when a grade step stopped on one;
        otherwise the step name.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if step != "grade":
        return step
    open_items = [s["label"] for s in parse_ledger(read_ledger(ledger_path))
                  if s["report_id"] == report_id and s["label"].startswith("grade ") and s["mark"] == " "]
    return open_items[0] if open_items else step


def parse_steps(value: Optional[str]) -> Optional[List[str]]:
    """
    Purpose: Read the comma list of `run --steps` and refuse a step name the grading run does not have (N1).
    Inputs:
        value (str or None): the comma-separated step names, None for every step.
    Outputs:
        Optional[List[str]]: the names in the order given, or None when no list was given.
    Raises:
        DriverError: a name is not one of ugs_run.STEPS; the message names it.
    """
    if value is None:
        return None
    names = [part.strip() for part in value.split(",") if part.strip()]
    if not names:  # F5: an empty list would read as every step, so it is refused
        raise DriverError("the --steps list names no step")
    for name in names:
        if name not in STEPS:
            raise DriverError(f"unknown step '{name}', expected one of {', '.join(STEPS)}")
    return names


VISION_VERDICT_NAME = "vision_probe.json"
VISION_FIXTURE_IMAGE = ASSETS / "vision_probe_fixture.png"
VISION_FIXTURE_EXPECTED = ASSETS / "vision_probe_fixture.json"


def run_vision_probe(work: Path, call_usage=None) -> Tuple[str, str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Probe the vision role once per work folder, with the shipped fictitious figure, so the figures step knows
        whether a model reads figures (plan 22 task 3). A verdict that already exists is kept, never probed again.

    Details:
        The probe needs its image and its expected file inside the work folder (R24), so both are copied into
        work/vision_probe/. A probe that the model cannot answer still writes a verdict with ok false, and the figures
        step then runs with vision not validated.

    Inputs:
        work (Path): the work folder.
        call_usage (callable or None): the model call of vision_probe.main; None means the real vision role.

    Outputs:
        Tuple[str, str]: (status, reason). The status is "present" when an ok verdict already existed, "ran" when the
            probe answered ok, and "failed" otherwise; the reason is empty unless the probe failed, and then names the
            failure: the verdict's kind, the exit code, or the exception type (never its message).

    Raises:
        DriverError: the fixture files are missing from the skill (R3).
    --------------------------------------------------------------------------
    """
    verdict = work / VISION_VERDICT_NAME
    if verdict.is_file():
        try:
            if json.loads(verdict.read_text(encoding="utf-8")).get("ok") is True:
                return "present", ""
        except (OSError, ValueError, AttributeError):
            pass  # an unreadable or not-ok verdict is probed again (review round 1, decision 5)
    for source in (VISION_FIXTURE_IMAGE, VISION_FIXTURE_EXPECTED):
        if not source.is_file():
            raise DriverError(f"the vision probe fixture is missing: {source.name}")
    folder = work / "vision_probe"
    folder.mkdir(parents=True, exist_ok=True)
    image = folder / VISION_FIXTURE_IMAGE.name
    expected = folder / VISION_FIXTURE_EXPECTED.name
    shutil.copyfile(VISION_FIXTURE_IMAGE, image)
    shutil.copyfile(VISION_FIXTURE_EXPECTED, expected)
    try:
        code = vision_probe.main(["--work", str(work), "--image", str(image), "--expected", str(expected)],
                                 call_usage=call_usage)
    except Exception as error:  # noqa: BLE001 - reported by name: a probe that raises is one failed probe
        return "failed", type(error).__name__
    if code != 0 or not verdict.is_file():
        return "failed", f"exit {code}"
    try:
        answer = json.loads(verdict.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return "failed", f"verdict unreadable: {type(error).__name__}"
    if answer.get("ok") is True:
        return "ran", ""
    return "failed", str(answer.get("kind") or "not_ok")


def _read_run_state(work: Path) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the arguments of the interrupted run from run_state.json (plan 30, Task 2).
    Inputs:
        work (Path): the work folder.
    Outputs:
        saved (dict): loop, only, steps and reports.
    Raises:
        DriverError: naming the file when it is absent or does not hold the four arguments.
    --------------------------------------------------------------------------
    """
    path = work / RUN_STATE_NAME
    if not path.is_file():
        raise DriverError(f"no {RUN_STATE_NAME} in the work folder: start the run once without --continue")
    saved = _read_json(path, RUN_STATE_NAME)
    if not isinstance(saved, dict) or any(key not in saved for key in ("loop", "only", "steps", "reports")):
        raise DriverError(f"{RUN_STATE_NAME} does not hold the arguments of a run")
    return saved


def _previous_stop(work: Path) -> Optional[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The stopped_at of the completion marker of the previous run, read before a new run removes the marker.
    Inputs:
        work (Path): the work folder.
    Outputs:
        stop (dict | None): the stop of the previous run, or None when there was none or no marker.
    --------------------------------------------------------------------------
    """
    try:
        marker = json.loads((work.resolve() / RUN_DONE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return marker.get("stopped_at") if isinstance(marker, dict) else None


def _emit_retry(report_id: str, reopened: Dict[str, Any], dry_run: bool) -> None:
    """
    Purpose: Print the line of one report for `run --retry-blocked`, only when something was reopened.
    Inputs:
        report_id (str): the report id.
        reopened (dict): the result of ugs_retry.reopen_blocked (ids, page numbers and flags, never report text).
        dry_run (bool): True marks the line as a plan that wrote nothing.
    Outputs:
        None. A JSON line on standard output when `reopened` holds at least one id, page or opened step.
    Raises:
        None.
    """
    if any(reopened.values()):
        line = {"step": "retry_blocked", "report_id": report_id, "reopened": reopened}
        if dry_run:
            line["dry_run"] = True
        _emit(line)
        parts = ([f"grade {item}" for item in reopened.get("grade", [])]
                 + ([f"language pages {reopened['language']}"] if reopened.get("language") else [])
                 + ([f"figures {reopened['figures']}"] if reopened.get("figures") else [])
                 + [step for step in ("audit", "review", "assemble") if reopened.get(step)])
        _say(f"{report_id}  reopened: " + ", ".join(parts) + (" (dry run, nothing written)" if dry_run else ""))


def _preflight(work: Path, wanted: List[str], ctx: StepContext, rubric: dict, note: str) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Check, before any model call, that every page of the given reports fits the context window, with the token
        estimate of token_count.py. A page that does not fit is a named refusal: it is never skipped or cut.

    Inputs:
        work (Path): the work folder.
        wanted (List[str]): the report ids about to be processed.
        ctx (StepContext): the step context, for the window, the reserve, the prompts and the levels.
        rubric (dict): the rubric.
        note (str): the calibration note of the loop.

    Outputs:
        result (dict): `limit`, `pages` and `largest` of ugs_preflight.check_reports. Only the plain progress line
        says them: the JSON lines of a run keep their one-line-per-report shape, and the `preflight` command prints
        the JSON line.

    Raises:
        DriverError: a page is over the limit (the message names report, page and numbers), or the check cannot be
        made (the reason is named).
    --------------------------------------------------------------------------
    """
    _say("Checking that every page fits the context window...")
    try:
        count, token_config = ugs_preflight.default_counter()
        result = ugs_preflight.check_reports(work, wanted, ctx, rubric, note, "en", count, token_config)
    except ugs_preflight.PreflightError as error:
        raise DriverError(f"page check impossible: {error}") from None
    if result["oversize"]:
        raise DriverError(ugs_preflight.refusal_message(result["oversize"], result["limit"], ctx.window_tokens))
    largest = result["largest"]
    if largest:
        _say(f"Pages checked: {result['pages']}, the largest is {largest['report_id']} page {largest['page']} "
             f"({largest['tokens']} tokens, limit {result['limit']})")
    return result


def cmd_preflight(args, call, window, count) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run only the page check of a prepared work folder (no grading, no model call): the answer to "will this run be
        refused for a page that is too large?" in seconds.

    Inputs:
        args (Namespace): `work`, `reports`, `only` (optional report id).
        call, window, count: injected (tests), or None.

    Outputs:
        code (int): 0 when every page fits.

    Raises:
        DriverError: a page is over the limit, or the check cannot be made.
    --------------------------------------------------------------------------
    """
    config = _load_config()
    work = _work_dir(Path(args.work))
    ids = _read_json(work / report_prepare.IDS_FILE_NAME, "id map")
    wanted = sorted(ids) if not args.only else [args.only]
    if any(report_id not in ids for report_id in wanted):
        raise DriverError("unknown report id")
    rubric = _read_json(work / "rubric.json", "rubric")
    _model_call, model_window, model_count = _inputs(call, window, count, config, work)
    ctx = _context(config, model_window, model_count, None)
    result = _preflight(work, wanted, ctx, rubric, _calibration_note(work, _current_loop(work), ctx.prompts))
    _emit({"step": "preflight", "status": "ok", "pages": result["pages"], "limit": result["limit"],
           "largest": result["largest"]})
    return EXIT_OK


def cmd_run(args, call, fetch, window, count) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run the five steps of every report in id order, resuming from the ledger.

    Details:
        The loop must be the current one (a first run opens loop 1). The role of each step is chosen here
        (grade and language the grader, figures the vision model, audit the auditor). An unretryable NotRun
        stops the run with one line naming the report, the step and the kind, exit 1; a resume continues
        there because the ledger keeps the step open.

    Inputs:
        args (Namespace): `work`, `reports`, `loop`, `only`, `dry_run`, and `retry_blocked` (optional): reopen, before
            each report, what the last run left blocked for a reason a rerun can lift (ugs_retry), one JSON line
            per report that reopened something, and in a dry run the same line with `dry_run` and no write
        call, fetch, window, count: injected (tests), or None

    Outputs:
        code (int): 0, or 1 when a model step could not run.

    Raises:
        DriverError: a refusal.
    --------------------------------------------------------------------------
    """
    if not getattr(args, "continue_run", False):
        parse_steps(getattr(args, "steps", None))  # F5: refused before any folder or file is touched
    config = _load_config()
    work = _work_dir(Path(args.work))
    if getattr(args, "continue_run", False):
        given = [name for name, value in (("--loop", args.loop), ("--only", args.only), ("--steps", args.steps),
                                          ("--reports", args.reports)) if value is not None]
        if given:
            raise DriverError("--continue cannot be combined with " + ", ".join(given))
        saved = _read_run_state(work)
        args.loop, args.only, args.steps, args.reports = saved["loop"], saved["only"], saved["steps"], saved["reports"]
    elif args.reports is None:
        raise DriverError("run needs --reports (or --continue after a run)")
    if args.loop is None:
        args.loop = 1
    only_steps = parse_steps(getattr(args, "steps", None))  # F5: refused before any folder or file is touched
    reports = Path(args.reports).resolve()
    try:
        report_prepare._check_work_dir(reports, work)
    except report_prepare.PrepareError as error:
        raise DriverError(str(error)) from None
    current = _current_loop(work)
    if args.loop != current:
        raise DriverError(f"loop {args.loop} is not the current loop")
    ids = _read_json(work / report_prepare.IDS_FILE_NAME, "id map")
    wanted = sorted(ids) if not args.only else [args.only]
    if any(report_id not in ids for report_id in wanted):
        raise DriverError("unknown report id")
    retry_blocked = bool(getattr(args, "retry_blocked", False))
    if args.dry_run:
        _emit({"dry_run": True, "step": "run", "loop": current, "reports": len(wanted), "only": args.only,
               "steps": args.steps, "continue": bool(getattr(args, "continue_run", False)),
               "retry_blocked": retry_blocked, "reports_folder": str(args.reports)})
        if retry_blocked:
            for report_id in wanted:
                _emit_retry(report_id, reopen_blocked(work, current, report_id, only_steps, dry_run=True), True)
        return EXIT_OK
    rubric = _read_json(work / "rubric.json", "rubric")
    # Plan 22 task 3: the real run probes the vision role itself before the figures step; injected calls (tests)
    # never reach a model, and a verdict that exists is kept.
    probe_wanted = call is None and (only_steps is None or "figures" in only_steps)
    model_call, model_window, model_count = _inputs(call, window, count, config, work)
    # Plan 35: the models of this loop, named once for the annex (a real run resolves the tags, an injected one has none).
    write_loop_models(work, current, config,
                      OllamaDeps(config["driver.count_timeout_s"]).tag if call is None else None)
    # The actions are recorded only on the real run: an injected call (tests) writes nothing to the machine's log.
    active: Dict[str, Optional[str]] = {"step": None}  # the step running now, set by on_step; None before any
    emitter = _action_emitter(OllamaDeps(config["driver.count_timeout_s"]) if call is None else None,
                              lambda: _step_role(config, active["step"]), _stamp)
    if _PLAIN["on"]:  # auto: each model call is also a progress line (the item, the figure or the page it judges)
        base_emitter = emitter

        def emitter(action, target, report_id=None, detail=None):
            if base_emitter is not None:
                base_emitter(action, target, report_id, detail)
            if action == "call":
                _say(f"{report_id}  {active['step']}  {target}")
    ctx = _context(config, model_window, model_count, emitter, _auditor_count(config) if call is None else None)
    note = _calibration_note(work, current, ctx.prompts)
    # Owner, 2026-12-06: before any model call, every page must fit the window. A page that does not is an error
    # named here, never a page skipped or cut; the vision probe below is the first model call of a run.
    _preflight(work, wanted, ctx, rubric, note)
    if probe_wanted:
        probe_status, probe_reason = run_vision_probe(work)
        record_probe = {"vision_probe": probe_status}
        if probe_status == "failed":  # review round 1, decision 5: reported on the report path, never silent
            _emit({"step": "vision_probe", "status": "failed", "reason": probe_reason})
    else:
        record_probe = {}
    # Read after the probe: on a fresh work folder the verdict of this very run decides whether the figures are judged
    # by the vision model (2026-12-18: read before, every figures line of loop 1 was blocked vision_not_ok).
    services = _services(config, work, rubric)
    state = work / "loop_state.json"
    if not state.is_file():
        batch_stats.write_json_atomic(state, {"loop": current})
    calls = {step: (lambda prompt, schema, images=None, kind=kind: model_call(kind, prompt, schema, images))
             for step, kind in STEP_KIND.items()}
    # Plan 30: the arguments of this run are saved before the first step, so --continue can read them back.
    batch_stats.write_json_atomic(work / RUN_STATE_NAME, {"loop": current, "only": args.only, "steps": args.steps,
                                                          "reports": args.reports, "started": _stamp()})
    record = {"loop": current, "exit_code": EXIT_OK, "reports": list(wanted), "open_steps": 0,
              "blocked_steps": 0, "stopped_at": None, "unreachable_retries": 0,
              "continued_from": getattr(args, "continued_from", None), **record_probe}
    try:
        if only_steps is None or set(only_steps) & set(SECTION_STEPS):
            # Plan 44 Task 0b: the equations are made exact in the page text before the sections are located and graded.
            # a report with no page to settle prints nothing, so the lines of a run keep their exact form
            _show_equations([s for s in _settle_equations(work, reports, wanted, ids, calls["equations"], ctx, reader_call=calls["equation_reader"]) if s["pages"]])
            # Plan 41 (owner, 2026-12-07): before any grading the owner sees the section of every item, and an item with
            # no section is confirmed or assigned first. Nothing is graded while a report waits for that.
            choices, confirm_for = _read_owner_file(work, current, ids)
            summaries = _settle_sections(work, wanted, current, rubric, calls["grade"], ctx,
                                         _parse_assignments(_owner_values(choices, wanted), ids, wanted), confirm_for,
                                         _heading_checker(work, reports, ids, calls["figures"]),
                                         alone=not config["sections.wait_for_owner"], second=calls["audit"])
            _show_sections(work, current, rubric, ids, summaries, only_waiting=True)
            for summary in summaries:
                if summary["status"] == "settled":
                    _emit({"step": "sections", "status": "settled", "report_id": summary["report_id"],
                           "unresolved": summary["unresolved"], "uncovered": summary["uncovered"]})
            waiting = [summary for summary in summaries if summary["status"] == "needs_review"]
            if waiting:
                record["stopped_at"] = {"report": waiting[0]["report_id"], "step": "sections", "kind": "needs_review"}
                example = _owner_example(work, current, ids)
                raise DriverError(
                    "sections-review: " + "; ".join(_waiting_text(s) for s in waiting)
                    + f" need the owner. Read {work / f'loop-{current}' / SECTIONS_MAP_NAME}, then write your choices in "
                      f"{_owner_path(work, current)} (one line each, for example {example}, pages or a heading id of the map, "
                      "and a line `confirm` to accept the items left without a section) and run the same command again. "
                      f"Or by command: {LAUNCHER} sections --work \"{work}\" --assign {example} "
                      f"and {LAUNCHER} sections --work \"{work}\" --confirm")
        for position, report_id in enumerate(wanted, start=1):
            _say(f"{report_id}  report {position} of {len(wanted)}")
            if retry_blocked:
                _emit_retry(report_id, reopen_blocked(work, current, report_id, only_steps), False)

            def on_step(name, report_id=report_id):
                active.update(step=name)
                _say(f"{report_id}  step {name}")
            try:
                while True:  # Plan 30: an unreachable model is retried a bounded number of times, from the ledger
                    try:
                        result = run_report(work, report_id, current, reports / ids[report_id], calls, ctx, services,
                                            note, fetch, on_step=on_step, only_steps=only_steps)
                        break
                    except NotRun as error:
                        if (error.kind == "unreachable"
                                and record["unreachable_retries"] < config["driver.unreachable_retries"]):
                            # Recorded in the completion marker (unreachable_retries), not as a line: the step lines of a
                            # run keep their exact form.
                            record["unreachable_retries"] += 1
                            _say(f"{report_id}  model server unreachable: retry {record['unreachable_retries']} of "
                                 f"{config['driver.unreachable_retries']} in {config['driver.unreachable_pause_s']} s")
                            time.sleep(config["driver.unreachable_pause_s"])
                            continue
                        raise
            except NotRun as error:
                step = _stopped_step(work / "ledger.md", report_id, active["step"])
                detail = {"reason": error.reason} if error.kind == "page_too_large" else {}  # ids and a page number only
                _emit({"report_id": report_id, "step": step, "status": "not_run", "kind": error.kind, **detail})
                _say(f"{report_id}  stopped at {step}: {error.kind}" + (f" ({error.reason})" if detail else ""))
                record.update(exit_code=EXIT_NOT_RUN, stopped_at={"report": report_id, "step": step, "kind": error.kind})
                break
            states = list(result["steps"].values())
            line = {"report_id": report_id, "status": result["status"], "done": states.count("done"),
                    "blocked": states.count("blocked")}
            line.update(_coverage_fields(work, report_id, current))
            if "reason" in result:  # a report refused by its own pages or language: named, the batch goes on
                line["reason"] = result["reason"]
            _emit(line)
            _say(f"{report_id}  {result['status']}: {line['done']} steps done, {line['blocked']} blocked"
                 + (f" ({line['reason']})" if "reason" in line else ""))
            if line["blocked"]:  # owner request 2026-12-06: say why and which file, from the ledger and the table
                for entry in blocked_lines(read_ledger(work / "ledger.md"), report_id, current):
                    _say(format_entry(report_id, entry))
                if result.get("error"):
                    where = f" in {result['error']['where']}" if result["error"]["where"] else ""
                    _say(f"{report_id}    raised {result['error']['type']}{where}")
    except Exception as error:  # the marker records the code main returns; its own failure never masks the error
        record["exit_code"] = EXIT_REFUSAL if isinstance(error, DriverError) else EXIT_NOT_RUN
        try:
            _finish_run(work, record)
        except Exception:  # noqa: BLE001 - the original error is the one the caller must see
            pass
        raise
    _finish_run(work, record)
    _say(f"Run finished: {record['open_steps']} open, {record['blocked_steps']} blocked, exit code {record['exit_code']}")
    return record["exit_code"]


def _owner_example(work: Path, loop: int, ids: Dict[str, str]) -> str:
    """
    Purpose: Name a real choice the owner can copy: the first item with no section of a report that waits (with the model's
        guess when it made one), else the first pages no item holds.
    Inputs:
        work (Path): the work folder. loop (int): the loop number. ids (dict): the report ids.
    Outputs:
        str: for example R01:I05=S12 or R03:I02=7-14; a generic one when no report waits.
    """
    for report_id in sorted(ids):
        try:
            result = json.loads((work / f"loop-{loop}" / report_id / "sections.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not ugs_sections.needs_review(result):
            continue
        left, unused = ugs_sections.unresolved(result), ugs_sections.uncovered_pages(result)
        if left:
            guess = result["items"][left[0]].get("suggestion")
            return f"{report_id}:{left[0]}={guess['title_id'] if guess else 'none'}"
        if unused:
            try:
                item = _read_json(work / "rubric.json", "rubric")["items"][0]["id"]
            except (DriverError, KeyError, IndexError, TypeError):
                item = "I01"
            return f"{report_id}:{item}={page_coverage.page_ranges(unused).split(',')[0].strip()}"
    return "R01:I05=7-12"


def _owner_path(work: Path, loop: int) -> Path:
    """The owner's choices file of a loop."""
    return work / f"loop-{loop}" / OWNER_FILE_NAME


def _clear_standing_confirm(work: Path, loop: int, relocated: set, wanted: set) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Take the `confirm` lines of the owner file off the reports a relocate has just put back for review, so a later plain
        run does not confirm a map the owner never saw (code review round 2, 2026-12-17).

    Details:
        The line is kept as a comment, `# cleared by --relocate: confirm R03`, so nothing is lost and the owner writes it
        again after reading the new map. A bare `confirm` (every report) becomes one explicit `confirm` line for each report
        of the command that was not relocated. The choices of the owner are not touched.

    Inputs:
        work (Path): the work folder. loop (int): the loop number. relocated (set): the report ids relocated.
        wanted (set): the report ids of the command.

    Outputs:
        None. The owner file is rewritten only when a line changed.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    path = _owner_path(work, loop)
    if not path.is_file():
        return
    out, changed = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        words = line.split()
        if words[:1] == ["confirm"] and len(words) <= 2:
            target = words[1] if len(words) == 2 else None
            if target is None or target in relocated:
                out.append(f"# cleared by --relocate: {line.strip()}")
                if target is None:
                    out.extend(f"confirm {report_id}" for report_id in sorted(wanted - relocated))
                changed = True
                continue
        out.append(line)
    if changed:
        path.write_text("\n".join(out) + "\n", encoding="utf-8")


def _owner_template(example: str, loop: int) -> str:
    """The text of a new owner file: how to write a choice, and a commented example to copy."""
    return (f"# Your choices for the sections of the reports, loop {loop}. The program never rewrites this file, except to add\n"
            "# the choices you give with the sections command. One line per choice:\n"
            "#   R03:I05=7-12     item I05 of R03 is graded on pages 7 to 12 (several: 7-12,15)\n"
            "#   R03:I05=S12      ... on the section opened by heading S12 of the list in sections_map.md\n"
            "#   R03:I05=none     ... on no section\n"
            "#   confirm          accept the items left without a section, for every report (confirm R03 for one report)\n"
            "# Then run the same command again. A line starting with # is ignored.\n"
            f"# {example}\n")


def _read_owner_file(work: Path, loop: int, ids: Dict[str, str]) -> Tuple[Dict[Tuple[str, str], str], set]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the owner's choices file of a loop: assignments by pages, heading or none, and confirmations.

    Details:
        One choice per line, `R03:I05=7-12`, `R03:I05=S12,p20`, `R03:I05=none`, `confirm` (every report) or `confirm R03`.
        Blank lines and lines starting with `#` are ignored. A later line for the same item replaces an earlier one. Pages
        are checked against the report here so the error can name the line.

    Inputs:
        work (Path): the work folder. loop (int): the loop number. ids (dict): the report ids.

    Outputs:
        tuple: ({(report id, item id): target text}, the set of confirmed report ids; `*` stands for every report). An absent
        file gives empty results.

    Raises:
        DriverError: a line that is not a choice, an unknown report, or pages outside the report (the line number is named).
    --------------------------------------------------------------------------
    """
    path = _owner_path(work, loop)
    choices: Dict[Tuple[str, str], str] = {}
    confirmed: set = set()
    if not path.is_file():
        return choices, confirmed
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        raise DriverError(f"{OWNER_FILE_NAME} cannot be read") from None
    for number, raw in enumerate(lines, start=1):
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        words = line.split()
        if words[0].lower() == "confirm" and len(words) <= 2:
            if len(words) == 2 and words[1] not in ids:
                raise DriverError(f"{OWNER_FILE_NAME} line {number}: unknown report {words[1]}")
            confirmed.add(words[1] if len(words) == 2 else "*")
            continue
        match = ASSIGN_RE.match(line.replace(" ", ""))
        if not match:
            raise DriverError(f"{OWNER_FILE_NAME} line {number}: a choice looks like R03:I05=7-12, R03:I05=S12 or R03:I05=none, "
                              "or the word confirm")
        report_id, item_id, target = match.groups()
        if report_id not in ids:
            raise DriverError(f"{OWNER_FILE_NAME} line {number}: unknown report {report_id}")
        try:
            total = page_coverage.report_kinds(work, report_id)["pages_total"]
            for token in target.split(","):
                if token != "none" and not re.match(r"^S\d+$", token):
                    ugs_sections._page_list(token, total)
        except (ValueError, page_coverage.CoverageError) as error:
            raise DriverError(f"{OWNER_FILE_NAME} line {number}: {error}") from None
        choices[(report_id, item_id)] = target
    return choices, confirmed


def _record_owner_choices(work: Path, loop: int, ids: Dict[str, str], values: List[str], confirm_for: List[str]) -> None:
    """
    Purpose: Write the choices given on the command line into the owner file, so that file stays the one record: a line for
        the same item is replaced, a confirmation is added once. A file that holds a line the program cannot read is left alone.
    Inputs:
        work, loop, ids: as _read_owner_file. values (list): the `--assign` values. confirm_for (list): report ids, or `*`.
    Outputs:
        None. The file is created when absent.
    """
    path = _owner_path(work, loop)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    for value in values:
        key = value.split("=", 1)[0].replace(" ", "")
        lines = [line for line in lines if not line.replace(" ", "").startswith(key + "=")] + [value]
    for target in confirm_for:
        word = "confirm" if target == "*" else f"confirm {target}"
        if word not in [line.strip() for line in lines]:
            lines.append(word)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _owner_values(choices: Dict[Tuple[str, str], str], wanted: List[str]) -> List[str]:
    """The owner-file choices of the wanted reports as `--assign` values."""
    return [f"{report}:{item}={target}" for (report, item), target in sorted(choices.items()) if report in wanted]


def _parse_assignments(values: Optional[List[str]], ids: Dict[str, str], wanted: List[str]) -> Dict[str, Dict[str, str]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the `--assign` values of `sections`: each is REPORT:ITEM=HEADING, a heading id or `none`.

    Inputs:
        values (list or None): the values of the option, for example ["R01:I05=S12", "R01:I07=none"].
        ids (dict): the report ids of the work folder.
        wanted (list): the report ids of this command (`--only` narrows them).

    Outputs:
        assignments (dict): report id to {item id: heading id or none}.

    Raises:
        DriverError: a value that does not have the form, a report outside the work folder or outside `--only`, or
            two different headings for one item.
    --------------------------------------------------------------------------
    """
    found: Dict[str, Dict[str, str]] = {}
    for value in values or []:
        match = ASSIGN_RE.match(value)
        if not match:
            raise DriverError("an assignment must look like R01:I05=7-12 (pages), R01:I05=S12, R01:I05=S12,S75 (several headings) "
                              "or R01:I05=none")
        report_id, item_id, target = match.groups()
        if report_id not in ids:
            raise DriverError(f"unknown report id {report_id}")
        if report_id not in wanted:
            raise DriverError(f"{report_id} is not in this command (--only)")
        if found.setdefault(report_id, {}).setdefault(item_id, target) != target:
            raise DriverError(f"two different headings for {report_id}:{item_id}")
    return found


def _coverage_fields(work: Path, report_id: str, loop: int) -> dict:
    """
    Purpose: The page counts of the line of a report (plan 43 task 4): content pages, pages an item used, pages none used
        and their ranges. Page numbers only, so the line holds no text of the report.
    Inputs:
        work (Path): the work folder.
        report_id (str): the report.
        loop (int): the loop.
    Outputs:
        dict: content_pages, covered_pages, uncovered_pages, uncovered_ranges; or `coverage_error` naming the item and
        pages of a section that was not sent; empty when the files to read do not exist yet (the report stopped early).
    """
    try:
        document = page_coverage.build_document(work, report_id, loop)
    except page_coverage.PageNotSentError as error:
        return {"coverage_error": str(error)}
    except page_coverage.CoverageError:
        return {}
    return {"content_pages": document["content_pages"], "covered_pages": document["covered_pages"],
            "uncovered_pages": document["uncovered_pages"], "uncovered_ranges": document["uncovered_ranges"]}


FIT_KEYS = ("max_long_edge", "photo_colors", "jpeg_quality")


def _equation_inputs() -> tuple:
    """
    Purpose: Read the settings, the symbol map and the image settings the equation step needs (data, R0 and R6).
    Inputs:
        None.
    Outputs:
        tuple: (settings of ugs_equations.load_settings, the symbol map, the image settings of the figure criteria).
    Raises:
        DriverError: a setting or a data file is missing (named).
    """
    try:
        settings = ugs_equations.load_settings()
        symbols = ugs_equations.load_symbols()
        extraction = load_criteria(CRITERIA_FILE)["extraction"]
        fit = {key: extraction[key]["value"] for key in FIT_KEYS}
    except (ugs_equations.EquationsError, KeyError) as error:
        raise DriverError(f"equation step: {error}") from None
    return settings, symbols, fit


def unload_notice(count: int) -> str:
    """Purpose: The sentence that names the Ollama models the equation OCR unloaded (R8: a swapped resource is named). Inputs: count (int). Outputs: str, empty for none."""
    return f"equation OCR: {count} Ollama model(s) unloaded so the MinerU server has the card; they reload on their next call" if count else ""


def _ocr_service(settings: Dict[str, Any]) -> "formula_ocr.Service":
    """
    Purpose: Build the formula OCR service of a run: MinerU2.5 on the llama-server port of the pdf2md pipeline. Tests replace this
        function. Nothing starts until the first equation is read.
    Inputs:
        settings (dict): the equation settings (ocr_dpi, ocr_pad_pt, ocr_timeout_s, ocr_start_timeout_s).
    Outputs:
        formula_ocr.Service
    Raises:
        DriverError: the pdf2md pipeline settings cannot be read.
    """
    sys.path.insert(0, str(formula_ocr.PDF2MD_SCRIPTS))
    try:
        import pdf2md_settings
        port = int(pdf2md_settings.load_pipeline_config()["port"])
    except Exception as error:  # noqa: BLE001 - named, never a silent default (R3)
        raise DriverError(f"equation OCR: the pdf2md pipeline port cannot be read ({type(error).__name__})") from None
    def free_gpu() -> int:
        config = ugs_config.load(ugs_config.default_path())
        if config["driver.keep_models_loaded"]:
            return 0  # the card holds the models of the run and the MinerU server together
        import ollama_bridge  # the owner of the daemon address (R2); on the path since the bridge deps were built
        import model_server
        unloaded = formula_ocr.unload_ollama(ollama_bridge.OLLAMA_HOST, settings["ocr_timeout_s"])
        try:  # the MinerU server loads on the small card, where a second Ollama may hold the model of local-writer
            unloaded += len(model_server.release(ollama_bridge.OLLAMA_HOST, *(
                config[f"driver.evict_{key}_s"] for key in ("request_timeout", "wait", "poll"))))
        except RuntimeError as error:
            raise formula_ocr.OcrUnavailable(str(error)) from error
        if unload_notice(unloaded):
            _say(unload_notice(unloaded))
        return unloaded
    return formula_ocr.Service(settings, port, free_gpu=free_gpu)


def _settle_equations(work: Path, reports: Path, wanted: List[str], ids: Dict[str, str], call: Callable, ctx: StepContext,
                      only_pages: Optional[List[int]] = None, reader_call: Optional[Callable] = None) -> List[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Make the equations of every wanted report exact in its page text (plan 44 Task 0b) before the sections are located:
        the vision role reads each page that has an equation, and the page files are rewritten (the originals kept once).

    Details:
        A report already settled (equations.json complete) is skipped with no model call, and so is a report whose
        pages have no equation. A report with no metadata is skipped, as the step has no page kinds to read.

    Inputs:
        work (Path): the work folder.
        reports (Path): the reports folder, where the PDFs are.
        wanted (list): the report ids.
        ids (dict): report id to its PDF file name.
        call (Callable): the vision call, call(prompt, schema, images=None) -> dict.
        ctx (StepContext): the step context.
        only_pages (list or None): restrict the step to these pages (a measure on one page).
        reader_call (Callable or None): the call of the equation reader role (a second independent vision reader, owner
            2026-12-12); used when `equations.qwen_reader` is on, and None then reads as no second reader.

    Outputs:
        summaries (list): per report the counts of ugs_equations.counts and `status` (done or not_run).

    Raises:
        NotRun: a vision call could not run (the step stays open, a resume asks again).
        DriverError: a setting or a data file is missing.
    --------------------------------------------------------------------------
    """
    settings, symbols, fit = _equation_inputs()
    summaries = []
    service = None
    try:
        for report_id in wanted:
            saved = ugs_equations.load_document(work / report_id / ugs_equations.EQUATIONS_NAME)
            second_on = bool(settings["qwen_reader"] and reader_call is not None)
            if only_pages is None and saved.get("complete") and not any(ugs_equations.lacks_ocr(r, second_on) for r in saved.get("pages", {}).values()):
                summaries.append(dict(ugs_equations.counts(saved), report_id=report_id, status="done"))
                continue
            service = service or _ocr_service(settings)  # every equation is validated by the specialised model (owner, 2026-12-12)
            try:
                language = page_coverage.report_kinds(work, report_id)["meta"].get("language", DEFAULT_LANGUAGE)
                document = ugs_equations.settle_report(work, report_id, reports / ids[report_id], call, ctx, language, settings,
                                                       symbols, fit, only_pages,
                                                       lambda number, record: _say(f"{report_id}  equations  p{number}: "
                                                                                   f"{len(record.get('equations', []))} equations, {record['status']}"),
                                                       ocr_reader=service.reader_for(reports / ids[report_id], work / report_id),
                                                       after_ocr=service.close,
                                                       second_reader=ugs_equations.second_reader(reader_call, ctx, settings, reports / ids[report_id],
                                                                                                 work / report_id) if second_on else None)
            except page_coverage.CoverageError:
                continue  # no report_meta.json: an old folder, nothing to read
            except formula_ocr.OcrUnavailable as error:
                raise DriverError(f"equation OCR unavailable: {error}") from None
            summaries.append(dict(ugs_equations.counts(document), report_id=report_id,
                                  status="done" if document["complete"] else "not_run"))
    finally:
        if service is not None:
            service.close()
    return summaries


def _show_equations(summaries: List[dict]) -> None:
    """Print one JSON line per report: the counts of the equation step, ids and numbers only."""
    for summary in summaries:
        _emit({"report_id": summary["report_id"], "step": "equations", **{k: v for k, v in summary.items() if k != "report_id"}})


def cmd_equations(args, call, window, count) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run the equation step alone (plan 44 Task 0b): the vision role makes the equations of the reports exact in their
        page text, and `--pages 13` restricts it to some pages, to measure one page before a full run.

    Inputs:
        args (Namespace): `work`, `reports` (default the folder that holds the work folder), `only`, `pages` (a comma list),
            `dry_run`.
        call, window, count: injected (tests), or None.

    Outputs:
        code (int): 0 when every page asked was answered, 1 when a page did not run.

    Raises:
        DriverError: a refusal (not a prepared folder, an unknown report, a bad page list).
        NotRun: a vision call could not run.
    --------------------------------------------------------------------------
    """
    config = _load_config()
    work = _work_dir(Path(args.work))
    reports = Path(args.reports) if args.reports else work.parent
    ids = _read_json(work / report_prepare.IDS_FILE_NAME, "id map")
    wanted = sorted(ids) if not args.only else [args.only]
    if any(report_id not in ids for report_id in wanted):
        raise DriverError("unknown report id")
    try:
        only_pages = [int(part) for part in args.pages.split(",")] if args.pages else None
    except ValueError:
        raise DriverError("--pages must be a comma list of page numbers, for example 13,14") from None
    if args.check:  # a read-back of the page files: no model, nothing written
        digits = ugs_config.load(ugs_config.default_path())["reports.page_digits"]
        worst = EXIT_OK
        for report_id in wanted:
            path = work / report_id / ugs_equations.EQUATIONS_NAME
            if not path.is_file():
                raise DriverError(f"{report_id}: no {ugs_equations.EQUATIONS_NAME}: run the equations step first")
            result = ugs_equations.check_markdown(work, report_id, ugs_equations.load_document(path), digits)
            _emit({"step": "equations_check", "report_id": report_id, **result})
            worst = worst if result["ok"] else EXIT_NOT_RUN
        return worst
    if args.dry_run:
        _emit({"dry_run": True, "step": "equations", "reports": len(wanted), "only": args.only, "pages": only_pages})
        return EXIT_OK
    model_call, model_window, model_count = _inputs(call, window, count, config, work)
    ctx = _context(config, model_window, model_count, None)
    vision_call = lambda prompt, schema, images=None: model_call("vision", prompt, schema, images)  # noqa: E731
    reader_call = lambda prompt, schema, images=None: model_call("equation_reader", prompt, schema, images)  # noqa: E731
    summaries = _settle_equations(work, reports, wanted, ids, vision_call, ctx, only_pages, reader_call)
    _show_equations(summaries)
    return EXIT_OK if all(summary["status"] == "done" for summary in summaries) else EXIT_NOT_RUN


ELEMENT_DEPENDENT_STEPS = ("figures", "review", "assemble")  # the ledger lines that read elements.json (plan 45)


def _reopen_after_elements(work: Path, loop: int, report_id: str) -> List[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Reopen the steps of one report that read its element list, after that list changed: the figures, the review and
        the assembly. The figures state of the loop is kept beside as `figures.before-refresh.json`.

    Inputs:
        work (Path): the work folder.
        loop (int): the current loop.
        report_id (str): the report.

    Outputs:
        List[str]: the labels reopened, in ledger order; those that were not done are left as they are.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    ledger_path = work / "ledger.md"
    text = read_ledger(ledger_path)
    marks = {step["label"]: step["mark"] for step in parse_ledger(text) if step["report_id"] == report_id}
    reopened = [label for label in ELEMENT_DEPENDENT_STEPS if marks.get(label) in ("x", "!")]
    for label in reopened:
        text = set_mark(text, report_id, label, " ")
    write_ledger(ledger_path, text)
    saved = work / f"loop-{loop}" / report_id / "figures.json"
    if saved.exists():
        saved.replace(saved.with_name("figures.before-refresh.json"))
    return reopened


def cmd_elements(args) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find again the elements (figures, tables, logos) of prepared reports after the element finder was corrected,
        without touching their page files, and reopen the steps that read them (plan 45).

    Inputs:
        args (Namespace): `work`, `reports` (default the folder that holds the work folder), `only` (a comma list of
            report ids, default every report), `dry_run`.

    Outputs:
        code (int): 0 done, 2 when a report was refused (its tables would change, or it is unknown); the other reports
        are still done. One JSON line per report: old and new counts by type, written, reopened labels.

    Raises:
        DriverError: not a prepared folder, or an unknown report id.
    --------------------------------------------------------------------------
    """
    work = _work_dir(Path(args.work))
    reports = Path(args.reports) if args.reports else work.parent
    ids = _read_json(work / report_prepare.IDS_FILE_NAME, "id map")
    wanted = sorted(ids) if not args.only else [part.strip() for part in args.only.split(",") if part.strip()]
    unknown = [report_id for report_id in wanted if report_id not in ids]
    if unknown:
        raise DriverError("unknown report id " + ", ".join(unknown))
    loop = _current_loop(work)
    worst = EXIT_OK
    for report_id in wanted:
        try:
            result = report_prepare.refresh_elements(reports, work, report_id, dry_run=args.dry_run)
        except report_prepare.PrepareError as error:
            _emit({"step": "elements", "report_id": report_id, "status": "refused", "reason": str(error)})
            worst = EXIT_REFUSAL
            continue
        changed = result["old"] != result["new"]
        reopened = _reopen_after_elements(work, loop, report_id) if result["written"] and changed else []
        _emit({"step": "elements", **result, "reopened": reopened})
    return worst


def cmd_reopen(args) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Try the current loop again for the named reports after a correction of the method (2026-12-18): the loop folder of
        each report is moved aside, never deleted, and its ledger lines, but `prepare`, return to open.

    Inputs:
        args (Namespace): `work`, `only` (a comma list of report ids, default every report), `dry_run`.

    Outputs:
        code (int): 0. One JSON line per report: `moved` (a loop folder existed), `reopened` (lines that were not open).

    Raises:
        DriverError: not a prepared folder, an unknown report id, or a folder `loop-N.reopened/<report>` that already exists
        (nothing is overwritten, and nothing is changed when any report is refused).
    --------------------------------------------------------------------------
    """
    work = _work_dir(Path(args.work))
    ids = _read_json(work / report_prepare.IDS_FILE_NAME, "id map")
    wanted = sorted(ids) if not args.only else [part.strip() for part in args.only.split(",") if part.strip()]
    unknown = [report_id for report_id in wanted if report_id not in ids]
    if unknown:
        raise DriverError("unknown report id " + ", ".join(unknown))
    loop = _current_loop(work)
    aside = work / f"loop-{loop}.reopened"
    for report_id in wanted:
        if (work / f"loop-{loop}" / report_id).exists() and (aside / report_id).exists():
            raise DriverError(f"{aside.name}/{report_id} already exists: move it away first")
    ledger_path = work / "ledger.md"
    text = read_ledger(ledger_path)
    lines = []
    for report_id in wanted:
        text, reopened = reopen_report(text, report_id, ["prepare"])
        folder = work / f"loop-{loop}" / report_id
        lines.append({"step": "reopen", "report_id": report_id, "loop": loop, "moved": folder.exists(),
                      "reopened": reopened, "dry_run": bool(args.dry_run)})
    if not args.dry_run:
        for line in lines:
            folder = work / f"loop-{loop}" / line["report_id"]
            if folder.exists():
                aside.mkdir(parents=True, exist_ok=True)
                folder.replace(aside / line["report_id"])
        write_ledger(ledger_path, text)
    for line in lines:
        _emit(line)
    return EXIT_OK


def _waiting_text(summary: dict) -> str:
    """One report of the sections-review message: its items with no section and its pages no item holds, as ids and numbers."""
    parts = []
    if summary["unresolved"]:
        parts.append("items " + ", ".join(summary["unresolved"]))
    if summary.get("uncovered"):
        parts.append("pages " + page_coverage.page_ranges(summary["uncovered"]))
    return f"{summary['report_id']} ({'; '.join(parts)})"


def _heading_checker(work: Path, reports: Path, ids: Dict[str, str], vision_call: Callable) -> Callable:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the validation of the headings of a report against its PDF (heading_check, owner 2026-12-17): the layout of
        the text layer first, the vision model only on the doubtful headings and the lines that look like one.

    Inputs:
        work (Path): the work folder, where the images of the pages are written (`<report>/model_images`).
        reports (Path): the folder of the report PDFs.
        ids (dict): report id to PDF file name.
        vision_call (Callable): call(prompt, schema, images=None) -> dict of the vision role.

    Outputs:
        for_report (Callable): for_report(report_id) -> check(headings, pages) -> (headings, report); the report says
        `no_pdf` when the PDF is not in the reports folder (the headings are then kept as they are, and the map says so).

    Raises:
        DriverError: a setting is missing (named).
    --------------------------------------------------------------------------
    """
    try:
        settings = heading_check.read_settings()
        extraction = load_criteria(CRITERIA_FILE)["extraction"]
        fit = {key: extraction[key]["value"] for key in FIT_KEYS}
    except (ValueError, KeyError) as error:
        raise DriverError(f"heading check: {error}") from None

    def for_report(report_id: str) -> Callable:
        pdf = reports / ids[report_id]

        def check(headings: List[dict], pages: List[str]) -> tuple:
            if not pdf.is_file():
                return headings, {"no_pdf": True}
            return heading_check.validate(headings, pages, pdf, vision_call, settings, work / report_id / ugs_equations.MODEL_IMAGES_DIR, fit)
        return check
    return for_report


def _settle_sections(work: Path, wanted: List[str], loop: int, rubric: dict, call: Callable, ctx: StepContext,
                     assignments: Optional[Dict[str, Dict[str, str]]] = None, confirm: Any = False,
                     checker: Optional[Callable] = None, alone: bool = False, second: Optional[Callable] = None) -> List[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Settle the sections of every wanted report (ugs_run.prepare_report_sections): locate, assign, confirm.

    Inputs:
        work (Path): the work folder.
        wanted (list): the report ids.
        loop (int): the current loop.
        rubric (dict): the rubric.
        call (Callable): the model call of the grader role, call(prompt, schema, images=None) -> dict.
        ctx (StepContext): the step context.
        assignments (dict or None): per report, from _parse_assignments.
        confirm (bool | set): True, or a set holding `*`, records the owner's confirmation on every wanted report; a set of
            report ids records it on those reports only.
        checker (Callable | None): _heading_checker's result; None keeps the headings of the page texts unchecked.
        alone (bool): True settles what is left with no question to the owner (sections.wait_for_owner is false).
        second (Callable | None): the model call of the auditor role, asked when the grader is not sure of the pages.

    Outputs:
        summaries (list): one dict per report, as prepare_report_sections returns them.

    Raises:
        DriverError: an assignment is refused (the message names the report and the ids, never text).
        NotRun: a locate call could not run.
    --------------------------------------------------------------------------
    """
    summaries = []
    for report_id in wanted:
        try:
            confirmed = confirm is True or (isinstance(confirm, (set, frozenset)) and bool({"*", report_id} & confirm))
            summaries.append(prepare_report_sections(work, report_id, loop, rubric, call, ctx,
                                                     (assignments or {}).get(report_id), confirmed,
                                                     checker(report_id) if checker else None, alone, second))
        except ValueError as error:
            raise DriverError(f"{report_id}: {error}") from None
    return summaries


def _sections_map_text(work: Path, loop: int, rubric: dict, ids: Dict[str, str]) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The text the owner reads before the grading: for every report that has a `sections.json` in this loop, the item
        to section table, the state of the report and the heading list to pick an id from.

    Inputs:
        work (Path): the work folder.
        loop (int): the loop number.
        rubric (dict): the rubric, for the item titles.
        ids (dict): the report ids.

    Outputs:
        text (str): Markdown. It holds ids, rubric titles, heading titles of the reports and page numbers; it is kept
        in the work folder and printed to the owner's terminal, never returned to the agent that starts the run.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    blocks = []
    for report_id in sorted(ids):
        path = work / f"loop-{loop}" / report_id / "sections.json"
        try:
            result = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        left = ugs_sections.unresolved(result)
        unused = ugs_sections.uncovered_pages(result)
        state = "ok" if not left and not unused else ("needs review" if ugs_sections.needs_review(result) else "confirmed")
        blocks.append(f"## {report_id} ({state})\n\n{ugs_sections.render_map(result, rubric)}\n\n"
                      f"Headings\n\n{ugs_sections.render_headings(result)}\n")
    example = _owner_example(work, loop, ids)
    head = [f"# Sections of each report, loop {loop}", "",
            "Each item is graded on the pages of the section named here, and on none when it has no section.", "",
            f"This file is rewritten at every run: do not edit it. Write your choices in {OWNER_FILE_NAME}, in the same folder, "
            "which is never rewritten: one line each, for example "
            f"`{example}` (the pages of the item, or a heading id of the lists below, or none), and a line `confirm` to accept "
            "the items left without a section. Then run the same command again.",
            "", "Or by command, from the folder of the scripts:",
            f"- `{LAUNCHER} sections --work \"{work}\" --assign {example}`",
            f"- `{LAUNCHER} sections --work \"{work}\" --confirm`", ""]
    return "\n".join(head + blocks)


def _show_sections(work: Path, loop: int, rubric: dict, ids: Dict[str, str], summaries: List[dict],
                   only_waiting: bool) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Write the sections map of the loop, print one JSON line per report (ids only) and, in the plain mode, the
        map itself for the person at the terminal.

    Inputs:
        work (Path): the work folder.
        loop (int): the loop number.
        rubric (dict): the rubric.
        ids (dict): the report ids.
        summaries (list): the result of _settle_sections.
        only_waiting (bool): True prints the lines of the reports that need the owner only.

    Outputs:
        path (str): the map file as a path relative to the work folder, forward slashes.

    Raises:
        OSError: the map file cannot be written.
    --------------------------------------------------------------------------
    """
    text = _sections_map_text(work, loop, rubric, ids)
    relative = f"loop-{loop}/{SECTIONS_MAP_NAME}"
    (work / relative).parent.mkdir(parents=True, exist_ok=True)
    (work / relative).write_text(text, encoding="utf-8", newline="\n")
    if not _owner_path(work, loop).exists():  # the file of the owner's choices, created once and never rewritten
        _owner_path(work, loop).write_text(_owner_template(_owner_example(work, loop, ids), loop), encoding="utf-8", newline="\n")
    for summary in summaries:
        if only_waiting and summary["status"] != "needs_review":
            continue
        line = {"report_id": summary["report_id"], "step": "sections", "status": summary["status"],
                "unresolved": summary["unresolved"]}
        if summary.get("uncovered"):
            line["uncovered_pages"] = page_coverage.page_ranges(summary["uncovered"])  # page numbers only (plan 43)
        checked = (summary.get("sections") or {}).get("heading_check")
        if checked and (checked.get("dropped") or checked.get("added")):  # counts only, a title is report text
            line["headings_dropped"], line["headings_added"] = len(checked["dropped"]), len(checked["added"])
        if summary["status"] == "failed":
            line["reason"] = summary["reason"]
        else:
            line["map"] = relative
        _emit(line)
    for line in text.splitlines():
        if line.strip():
            _say(line)
    return relative


def _parse_no_content(values: Optional[List[str]], ids: Dict[str, str], work: Path) -> List[Tuple[str, List[int]]]:
    """
    Purpose: Read the `--no-content` values of `sections`: each is REPORT:PAGES, for example R01:90-95.
    Inputs:
        values (list | None): the values given.
        ids (dict): the report ids of the work folder.
        work (Path): the work folder, to count the pages of a report.
    Outputs:
        list: (report id, pages) pairs.
    Raises:
        DriverError: a malformed value, an unknown report or a page outside the report.
    """
    found: List[Tuple[str, List[int]]] = []
    for value in values or []:
        report_id, _, text = value.partition(":")
        if report_id not in ids or not text:
            raise DriverError("--no-content must look like R01:90-95 and name a report of the work folder")
        try:
            found.append((report_id, page_scope.parse_pages(text, page_coverage.report_kinds(work, report_id)["pages_total"])))
        except (page_scope.PageScopeError, page_coverage.CoverageError) as error:
            raise DriverError(f"--no-content {report_id}: {error}") from None
    return found


def cmd_annex(args) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Put an annex the owner edited back at the end of the annotated report (owner, 2026-12-12). `assemble` keeps the annex
        as `annex.html` and its position as `annex.json` in the loop folder of the report; the owner edits the HTML in a text
        editor and this command lays it out again in place of the old annex, with no model call and no other step.

    Inputs:
        args (Namespace): `work`, `report` (a report id), `loop` (default the current loop), `html` (a file to use instead of
            the loop folder's annex.html, which then becomes that file's copy), `dry_run`.

    Outputs:
        code (int): 0 when the annex was replaced (or would be, in a dry run).

    Raises:
        DriverError: not a prepared work folder, an unknown report or loop, no annotated.pdf, annex.json or HTML file, an
            HTML file that cannot be read, or a PDF that cannot be rewritten (the original is then untouched).
    --------------------------------------------------------------------------
    """
    work = _work_dir(Path(args.work))
    loop = args.loop if args.loop is not None else _current_loop(work)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.report):
        raise DriverError("unknown report id")
    folder = (work / f"loop-{loop}" / args.report).resolve()
    if work not in folder.parents or not folder.is_dir():  # R24: the report folder of this loop, inside the work folder
        raise DriverError("unknown report or loop: no folder for it in the work folder")
    pdf = folder / "annotated.pdf"
    meta_path = folder / ugs_assemble.ANNEX_META_NAME
    if not pdf.is_file() or not meta_path.is_file():
        raise DriverError("no annotated report with a recorded annex: run the assemble step first")
    meta = _read_json(meta_path, "annex position")
    first_page = meta.get("first_page") if isinstance(meta, dict) else None
    if not isinstance(first_page, int):
        raise DriverError("the annex position file is not usable: run the assemble step again")
    source = Path(args.html) if args.html else folder / ugs_assemble.ANNEX_HTML_NAME
    try:
        html_text = source.read_text(encoding="utf-8")
    except OSError:
        raise DriverError("the annex HTML file cannot be read: edit annex.html in the loop folder or give --html") from None
    if not html_text.strip():
        raise DriverError("the annex HTML file is empty")
    if args.dry_run:
        _emit({"dry_run": True, "step": "annex", "report_id": args.report, "loop": loop, "first_page": first_page})
        return EXIT_OK
    try:
        recorded = meta.get("pages")
        pages = pdf_annex.replace_annex(pdf, first_page, html_text, recorded if isinstance(recorded, int) else None)
    except pdf_annex.AnnexError as error:
        raise DriverError(str(error)) from None
    batch_stats.write_json_atomic(meta_path, {"first_page": first_page, "pages": pages})
    if args.html:  # the file given becomes the annex file, so the next edit starts from what is in the report
        (folder / ugs_assemble.ANNEX_HTML_NAME).write_text(html_text, encoding="utf-8", newline="\n")
    _emit({"step": "annex", "report_id": args.report, "loop": loop, "first_page": first_page, "annex_pages": pages})
    _say(f"{args.report}  annex replaced: {pages} pages from page {first_page}")
    return EXIT_OK


def cmd_sections(args, call, window, count) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Show the owner the section of every item of every report, and record the owner's answers before any grading
        (plan 41, owner 2026-12-07): `--assign` gives an item a heading or none, `--confirm` accepts what is left.

    Details:
        A report with no `sections.json` in the current loop is located first (the grader model, one question per
        item, then a second one for an item left without a section). Nothing is located twice. The status of a report
        is ok (every item has a section), needs_review (some have none and the owner has not confirmed) or confirmed.
        The map is written to loop-N/sections_map.md; the JSON lines hold ids only, so the agent that starts the run
        never reads a heading of a report.

    Inputs:
        args (Namespace): `work`, `only`, `assign` (list or None), `confirm`, `dry_run`.
        call, window, count: injected (tests), or None.

    Outputs:
        code (int): 0 when the sections are settled or waiting for the owner, which the lines say.

    Raises:
        DriverError: a refusal (not a prepared folder, an unknown report, a bad assignment).
        NotRun: a locate call could not run.
    --------------------------------------------------------------------------
    """
    config = _load_config()
    work = _work_dir(Path(args.work))
    current = _current_loop(work)
    ids = _read_json(work / report_prepare.IDS_FILE_NAME, "id map")
    wanted = sorted(ids) if not args.only else [args.only]
    if any(report_id not in ids for report_id in wanted):
        raise DriverError("unknown report id")
    cli_values = list(args.assign or [])
    _parse_assignments(cli_values, ids, wanted)  # refused before anything is written
    choices, confirm_for = _read_owner_file(work, current, ids)
    for value in cli_values:  # a command-line choice replaces the owner-file line of the same item
        report_id, rest = value.split(":", 1)
        choices[(report_id, rest.split("=", 1)[0])] = rest.split("=", 1)[1].replace(" ", "")
    assignments = _parse_assignments(_owner_values(choices, wanted), ids, wanted)
    no_content = _parse_no_content(getattr(args, "no_content", None), ids, work)
    relocate = [report_id for report_id in wanted
                if getattr(args, "relocate", False) and (work / f"loop-{current}" / report_id / "sections.json").is_file()]
    if relocate:
        # A relocate can change what is left without a section: the standing `confirm` of the owner file was given for the
        # map as it was, so it is not applied to a relocated report (code review round 1, 2026-12-17). The owner sees the
        # new map, then confirms again, in the file or with `--confirm` in this very command.
        standing = set(wanted) if "*" in confirm_for else set(confirm_for)
        confirm_for = standing - set(relocate)
        if standing & set(relocate) and not args.dry_run:
            _clear_standing_confirm(work, current, set(relocate), set(wanted))
    if args.confirm:
        confirm_for = set(confirm_for) | ({"*"} if args.only is None else {args.only})
    if args.dry_run:
        _emit({"dry_run": True, "step": "sections", "loop": current, "reports": len(wanted), "only": args.only,
               "assignments": sum(len(found) for found in assignments.values()), "confirm": bool(args.confirm),
               "relocate": len(relocate)})
        for report_id, pages in no_content:
            _emit({"step": "no_content", "report_id": report_id, "pages": len(pages), "dry_run": True,
                   **page_scope.mark_no_content(work, report_id, pages, dry_run=True)})
        return EXIT_OK
    for report_id, pages in no_content:  # ids and numbers only: the pages are the owner's, no text of a report is printed
        _emit({"step": "no_content", "report_id": report_id, "pages": len(pages), **page_scope.mark_no_content(work, report_id, pages)})
    for report_id in relocate:  # owner 2026-12-17: the sections are located again, with the headings checked against the PDF
        saved = work / f"loop-{current}" / report_id / "sections.json"
        shutil.copyfile(saved, saved.with_name("sections.before-relocate.json"))
        saved.unlink()
        _emit({"step": "relocate", "report_id": report_id, "kept": "sections.before-relocate.json"})
    rubric = _read_json(work / "rubric.json", "rubric")
    model_call, model_window, model_count = _inputs(call, window, count, config, work)
    ctx = _context(config, model_window, model_count, None)
    grade_call = lambda prompt, schema, images=None: model_call("grader", prompt, schema, images)  # noqa: E731
    vision_call = lambda prompt, schema, images=None: model_call("vision", prompt, schema, images)  # noqa: E731
    reports = Path(getattr(args, "reports", None) or work.parent)
    summaries = _settle_sections(work, wanted, current, rubric, grade_call, ctx, assignments, confirm_for,
                                 _heading_checker(work, reports, ids, vision_call))
    if cli_values or args.confirm:  # written after the assignments were accepted: the file stays the one record
        _record_owner_choices(work, current, ids, cli_values,
                              (["*"] if args.only is None else [args.only]) if args.confirm else [])
    _show_sections(work, current, rubric, ids, summaries, only_waiting=False)
    return EXIT_OK


def _batch_stats(argv: List[str]) -> tuple:
    """Run batch_stats and return its exit code and what it printed on stdout."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(io.StringIO()):
        code = batch_stats_main(argv)
    return code, buffer.getvalue().strip()


def cmd_batch(args) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Analyse the totals of a loop, store the verdict, and open the next loop when the batch is out of band.

    Details:
        The verdict line of batch_stats is stored as `loop-N/batch.json` and printed. Out of band with a further
        loop allowed: the loop state advances, every ledger line except `prepare` is reopened, a note
        `loop <n> opened` is added, exit 3. A refused third loop (no `--allow-third`) is exit 2.

    Inputs:
        args (Namespace): `work`, `loop`, `allow_third`, `dry_run`

    Outputs:
        code (int): 0 in band, 3 out of band with a new loop open, 2 refused.

    Raises:
        DriverError: a refusal.
    --------------------------------------------------------------------------
    """
    work = _work_dir(Path(args.work))
    if args.loop != _current_loop(work):
        raise DriverError(f"loop {args.loop} is not the current loop")
    assessment_type = _read_json(work / "rubric.json", "rubric")["assessment_type"]
    if args.dry_run:
        _emit({"dry_run": True, "step": "batch", "loop": args.loop})
        return EXIT_OK
    code, line = _batch_stats(["--work", str(work), "--loop", str(args.loop), "--type", assessment_type, "--json"])
    if code == EXIT_REFUSAL or not line:
        raise DriverError("the batch could not be analysed")
    verdict = json.loads(line)
    batch_path = work / f"loop-{args.loop}" / "batch.json"  # plan 30: atomic step write
    batch_tmp = batch_path.with_name(batch_path.name + ".tmp")
    batch_tmp.write_text(line, encoding="utf-8")
    file_replace.replace(batch_tmp, batch_path)
    _emit(verdict)
    if code != EXIT_OUT_OF_BAND:
        return EXIT_OK
    nxt = ["--work", str(work), "--loop", str(args.loop), "--type", assessment_type, "--next-loop"]
    code_next, printed = _batch_stats(nxt + (["--allow-third"] if args.allow_third else []))
    if code_next != EXIT_OK:
        _emit({"status": "refused", "reason": "loop_limit"})
        return EXIT_REFUSAL
    ledger_path = work / "ledger.md"
    ledger = reopen_all(read_ledger(ledger_path), ["prepare"])
    write_ledger(ledger_path, add_note(ledger, f"loop {printed} opened"))
    return EXIT_OUT_OF_BAND


def gpu_busy(run: Callable = subprocess.run, allowed: Optional[List[str]] = None,
             timeout: float = 10) -> Optional[List[str]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Name the programs, other than the model server, that hold memory on the graphics card.

    Details:
        Reads `nvidia-smi --query-compute-apps=pid,process_name`. Only the file name of each program is kept, never
        its folder (a path can name a person). Measured 2026-11-27: a second program on the 6 GB card made the model
        server run out of memory while it loaded.

    Inputs:
        run (Callable): the subprocess runner, injected by the tests (R21).
        allowed (list[str] | None): the program file names of the model server, compared without case.
        timeout (float): the bound of the nvidia-smi call, in seconds (R10).

    Outputs:
        list[str] | None: the other programs (sorted, no duplicate), [] when none, None when nvidia-smi is absent,
            failed or timed out.
    --------------------------------------------------------------------------
    """
    keep = {name.lower() for name in (allowed or [])}
    try:
        done = run(["nvidia-smi", "--query-compute-apps=pid,process_name", "--format=csv,noheader"],
                   capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    names = set()
    for line in (done.stdout or "").splitlines():
        parts = line.split(",", 1)
        if len(parts) != 2 or not parts[1].strip():
            continue
        name = parts[1].strip().replace("\\", "/").rsplit("/", 1)[-1]
        if name.lower() not in keep:
            names.add(name)
    return sorted(names)


def _report_totals(work: Path, loop: int) -> List[Dict[str, Any]]:
    """One summary record per report id of the work folder: total, maximum, percent and completeness of its totals."""
    ids = _read_json(work / report_prepare.IDS_FILE_NAME, "id map")
    records = []
    for report_id in sorted(ids):
        path = work / f"loop-{loop}" / report_id / "totals.json"
        totals = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        records.append({"step": "summary", "report_id": report_id, "total": totals.get("total"),
                        "max": totals.get("max_rated"), "percent": totals.get("percent"),
                        "complete": totals.get("complete", False), "not_run": totals.get("not_run", [])})
    return records


def cmd_auto(args, call, fetch, window, count) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Grade a whole reports folder with one command: prepare when needed, run every report, analyse the batch and
        print one summary line per report (owner, 2026-11-28).

    Details:
        The same command restarts after a crash or a reboot: the run resumes from the ledger and only the item in
        progress is redone. The graphics card is checked first; another program on it is a refusal unless
        --ignore-gpu. A prepared work folder is never prepared again. A batch out of band (exit 3) opens the next loop
        and stops: the next loop is started by running the command again.

    Inputs:
        args (Namespace): `reports`, `rubric`, `type`, `work`, `ignore_gpu`, `dry_run`.
        call, fetch, window, count: injected (tests), or None.

    Outputs:
        code (int): the code of the run when it did not finish (1), else the code of the batch (0 or 3).

    Raises:
        DriverError: a refusal (no reports folder, no rubric, no type for a new folder, a busy card).
    --------------------------------------------------------------------------
    """
    config = _load_config()
    for key in ("auto.rubric_name", "auto.gpu_allowed_processes", "auto.gpu_check_timeout_s"):
        if key not in config:
            raise DriverError(f"missing configuration key: {key}")
    reports = Path(args.reports).resolve()
    if not reports.is_dir():
        raise DriverError("reports folder not found")
    work = Path(args.work).resolve() if args.work else reports / WORK_FOLDER_NAME
    prepared = (work / "rubric.json").is_file() and (work / "ledger.md").is_file()
    if not prepared:
        rubric = Path(args.rubric) if args.rubric else reports / config["auto.rubric_name"]
        if not rubric.is_file():
            raise DriverError(f"no rubric: put {config['auto.rubric_name']} in the reports folder or pass --rubric")
        if not args.type:
            raise DriverError("a new work folder needs --type (" + ", ".join(_assessment_types()) + ")")
    _say(f"Work folder: {work.name} ({'new, to prepare' if not prepared else 'prepared, resuming from its ledger'})")
    if args.ignore_gpu:
        _say("Checking the graphics card: skipped (--ignore-gpu)")
    else:
        _say("Checking the graphics card...")
        busy = gpu_busy(allowed=config["auto.gpu_allowed_processes"], timeout=config["auto.gpu_check_timeout_s"])
        if busy is None:
            _emit({"step": "gpu_check", "status": "skipped", "reason": "nvidia-smi did not answer"})
            _say("Checking the graphics card: nvidia-smi did not answer, going on")
        elif busy:
            raise DriverError("the graphics card is used by another program: " + ", ".join(busy)
                              + " (close it, or pass --ignore-gpu)")
        else:
            _say("Checking the graphics card: free")
    if args.dry_run:
        _emit({"dry_run": True, "step": "auto", "prepare": not prepared, "work_folder": work.name})
        _say("Dry run: nothing was prepared, graded or written")
        return EXIT_OK
    if not prepared:
        _say("Preparing the reports (text, pages, figures, tables); this can take several minutes...")
        code = cmd_prepare(argparse.Namespace(reports=str(reports), rubric=str(rubric), type=args.type,
                                              work=str(work), dry_run=False), call, window, count)
        if code != EXIT_OK:
            return code
        ids = _read_json(work / report_prepare.IDS_FILE_NAME, "id map")
        _say(f"Prepared: {len(ids)} reports")
    loop = _current_loop(_work_dir(work))
    previous = _previous_stop(work)
    (work / RUN_DONE_NAME).unlink(missing_ok=True)
    _say(f"Grading, loop {loop} (each line names the report, the step and the item being judged)")
    code = cmd_run(argparse.Namespace(work=str(work), reports=str(reports), loop=loop, only=None, steps=None,
                                      continue_run=False, dry_run=False, continued_from=previous),
                   call, fetch, window, count)
    if code != EXIT_OK:
        _emit({"step": "auto", "status": "stopped", "exit_code": code,
               "next": "run the same command again to resume where it stopped"})
        _say("Stopped. Nothing is lost: run the same command again to resume where it stopped.")
        return code
    _say("Calibration of the batch...")
    code = cmd_batch(argparse.Namespace(work=str(work), loop=loop, allow_third=False, dry_run=False))
    if code == EXIT_OUT_OF_BAND:
        _say(f"Calibration: out of band, loop {loop + 1} opened; run the same command again to grade it")
    elif code == EXIT_OK:
        _say("Calibration: in band")
    else:
        _say("Calibration: refused (the loop limit is reached)")
    records = _report_totals(work, loop)
    _say(f"Summary, loop {loop}:")
    for record in records:
        _emit(record)
        total = "not complete" if record["total"] is None else f"{record['total']} / {record['max']}"
        percent = "" if record["percent"] is None else f" ({record['percent']} %)"
        missing = f", not graded: {', '.join(record['not_run'])}" if record["not_run"] else ""
        _say(f"  {record['report_id']}  {total}{percent}{missing}")
    return code


def cmd_status(args) -> int:
    """One line: the ledger counts and the first open step, as labels and numbers."""
    work = _work_dir(Path(args.work))
    text = read_ledger(work / "ledger.md")
    counts = ledger_counts(text)
    opened = first_open(text)
    _emit({"done": counts["done"], "open": counts["open"], "blocked": counts["blocked"],
           "first_open_report": opened[0] if opened else None, "first_open_step": opened[1] if opened else None})
    return EXIT_OK


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ugs_driver")
    sub = parser.add_subparsers(dest="command")
    prep = sub.add_parser("prepare")
    prep.add_argument("--reports", required=True)
    prep.add_argument("--rubric", required=True)
    prep.add_argument("--type", required=True)
    prep.add_argument("--work", default=None)
    prep.add_argument("--only", default=None,
                      help="a comma list of report ids to prepare again, for example R02,R07; default every report")
    run = sub.add_parser("run")
    run.add_argument("--work", required=True)
    run.add_argument("--reports", default=None, help="required unless --continue")
    run.add_argument("--loop", type=int, default=None)
    run.add_argument("--resume", action="store_true", help="accepted for clarity: a run always resumes from the ledger")
    run.add_argument("--only", default=None)
    run.add_argument("--steps", default=None, help="comma list of steps to run, for example language,figures")
    run.add_argument("--retry-blocked", dest="retry_blocked", action="store_true",
                     help="before each report, reopen what the last run left blocked for a reason a rerun can lift "
                          "(not_run grade items, figures and language pages), then run; a flagged audit stays flagged")
    run.add_argument("--plain", action="store_true",
                     help="progress lines for a person (the report, the step, each item judged), as auto prints them, "
                          "instead of JSON lines; --json wins")
    run.add_argument("--continue", dest="continue_run", action="store_true",
                     help="restart at the most recent state, with the arguments saved in run_state.json")
    sec = sub.add_parser("sections", help="show the section of every item of every report, assign or confirm it "
                                          "before the grading")
    sec.add_argument("--work", required=True)
    sec.add_argument("--only", default=None)
    sec.add_argument("--assign", nargs="+", default=None, metavar="R01:I05=S12",
                     help="give an item a heading id of the report's list, or none, for example R01:I05=S12 R01:I07=none")
    sec.add_argument("--no-content", nargs="+", default=None, metavar="R01:90-95",
                     help="say that pages hold no content to evaluate (an annex of screenshots): they become excluded pages, for "
                          "example R01:90-95")
    sec.add_argument("--confirm", action="store_true",
                     help="accept the items that have no section as they are: they stay blocked by name")
    sec.add_argument("--relocate", action="store_true",
                     help="locate the sections again from the headings checked against the PDF (the saved file is kept as "
                          "sections.before-relocate.json, the choices of the owner file are applied again)")
    sec.add_argument("--plain", action="store_true", help="print the map for a person instead of only the JSON lines")
    equations = sub.add_parser("equations", help="make the equations of each report exact in its page text with the vision "
                                                 "role; --pages 13 measures one page first")
    equations.add_argument("--work", required=True)
    equations.add_argument("--reports", default=None, help="the reports folder; default the folder that holds the work folder")
    equations.add_argument("--only", default=None)
    equations.add_argument("--pages", default=None, help="a comma list of page numbers, for example 13,14")
    equations.add_argument("--check", action="store_true",
                           help="read the equations back from the page files and say, as numbers, whether each stands there once as settled")
    elements = sub.add_parser("elements", help="find the figures, tables and logos of prepared reports again after the "
                                               "element finder was corrected, without touching their pages, and reopen "
                                               "the figures, review and assemble steps that read them")
    elements.add_argument("--work", required=True)
    elements.add_argument("--reports", default=None, help="the reports folder; default the folder that holds the work folder")
    elements.add_argument("--only", default=None, help="a comma list of report ids, for example R02,R03; default every report")
    elements.add_argument("--dry-run", action="store_true", help="say the counts found and write nothing")
    annex = sub.add_parser("annex", help="put an annex you edited (annex.html of the loop folder) back at the end of the "
                                         "annotated report, with no model call")
    annex.add_argument("--work", required=True)
    annex.add_argument("--report", required=True, help="the report id, for example R01")
    annex.add_argument("--loop", type=int, default=None, help="default: the current loop")
    annex.add_argument("--html", default=None, help="an HTML file to use instead of annex.html of the loop folder")
    reopen = sub.add_parser("reopen", help="try the current loop again for some reports: their loop folders are moved aside")
    reopen.add_argument("--work", required=True)
    reopen.add_argument("--only", default=None, help="a comma list of report ids, for example R01,R02; default every report")
    reopen.add_argument("--dry-run", action="store_true")
    batch = sub.add_parser("batch")
    batch.add_argument("--work", required=True)
    batch.add_argument("--loop", type=int, required=True)
    batch.add_argument("--allow-third", action="store_true")
    status = sub.add_parser("status")
    status.add_argument("--work", required=True)
    pre = sub.add_parser("preflight", help="check that every page fits the context window, with no grading and no model call")
    pre.add_argument("--work", required=True)
    pre.add_argument("--reports", default=None)
    pre.add_argument("--only", default=None)
    auto = sub.add_parser("auto", help="prepare when needed, grade every report, batch and summary; rerun to resume")
    auto.add_argument("--reports", required=True)
    auto.add_argument("--rubric", default=None, help="default: auto.rubric_name in the reports folder")
    auto.add_argument("--type", default=None, help="required for a new work folder")
    auto.add_argument("--work", default=None)
    auto.add_argument("--ignore-gpu", action="store_true", help="go on when another program holds the graphics card")
    for command in (prep, run, sec, equations, annex, batch, status, auto, pre):
        command.add_argument("--dry-run", action="store_true")
        command.add_argument("--json", action="store_true", help="the output is always JSON lines")
    return parser


def _utf8_streams(streams: Optional[List[Any]] = None) -> None:
    """
    Purpose: Put stdout and stderr on utf-8 with replacement, so a heading with a character the console code page
        lacks never stops a run that writes to a redirected file (measured 2026-12-07, R01: UnicodeEncodeError).
    Inputs:
        streams: Optional[List[Any]] - The streams to configure; None means stdout and stderr.
    Outputs:
        None. A stream with no reconfigure method, or one that refuses, is left as it is.
    Raises:
        None.
    """
    for stream in (streams if streams is not None else [sys.stdout, sys.stderr]):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            continue


def main(argv: Optional[List[str]] = None, *, call: Optional[Callable] = None, fetch: Optional[Callable] = None,
         window: Optional[int] = None, count: Optional[Callable] = None) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Entry point: dispatch a subcommand and turn every failure into an exit code and one JSON line.

    Inputs:
        argv (list[str] | None): the command line
        call, fetch, window, count: injected model call, URL fetcher, window and token counter (tests); with
            `call` given, `window` and `count` must be given too, otherwise the real ones are built

    Outputs:
        code (int): 0 done, 1 a model step could not run, 2 refusal, 3 batch out of band.

    Details:
        The previous completion marker of a `run` is removed once the arguments are parsed. An argument-parser refusal
        (SystemExit, code 2) happens before the work folder is known, so it writes no marker and leaves an earlier
        marker in place; that is the one case in which a marker can outlive a refusal.
    --------------------------------------------------------------------------
    """
    _utf8_streams()
    args = _parser().parse_args(argv)
    if not args.command:
        _parser().print_help()
        return EXIT_REFUSAL
    if args.command == "run":
        # Plan 30: the stop of the run being continued is read before its marker is removed.
        args.continued_from = _previous_stop(Path(args.work))
    if args.command == "run" and not args.dry_run:
        # G: a marker present means this run ended. It is removed before any refusal can be raised, so no refused
        # run leaves the outcome of an earlier one behind. Review 5: a marker that cannot be removed is a named
        # refusal, never a traceback.
        try:
            (Path(args.work).resolve() / RUN_DONE_NAME).unlink(missing_ok=True)
        except OSError as error:
            _emit({"status": "refused", "error": f"cannot remove the previous completion marker ({type(error).__name__})"})
            return EXIT_REFUSAL
    # auto without --json speaks to a person: plain progress lines, no JSON (owner, 2026-11-28).
    # run --plain does the same for a person at a terminal (owner, 2026-12-06); without it run keeps its JSON lines, which
    # the launcher agent reads.
    plain = args.command == "auto" or (args.command in ("run", "sections") and getattr(args, "plain", False))
    _PLAIN.update(on=plain and not args.json, last=None)
    try:
        if args.command == "prepare":
            return cmd_prepare(args, call, window, count)
        if args.command == "run":
            return cmd_run(args, call, fetch, window, count)
        if args.command == "sections":
            return cmd_sections(args, call, window, count)
        if args.command == "annex":
            return cmd_annex(args)
        if args.command == "equations":
            return cmd_equations(args, call, window, count)
        if args.command == "elements":
            return cmd_elements(args)
        if args.command == "reopen":
            return cmd_reopen(args)
        if args.command == "preflight":
            return cmd_preflight(args, call, window, count)
        if args.command == "auto":
            return cmd_auto(args, call, fetch, window, count)
        return cmd_batch(args) if args.command == "batch" else cmd_status(args)
    except DriverError as error:
        _emit({"status": "refused", "error": str(error)})
        _say(f"Refused: {error}")
        return EXIT_REFUSAL
    except NotRun as error:
        _emit({"status": "not_run", "kind": error.kind, **({"reason": error.reason} if error.kind == "unadopted" else {})})
        _say(f"Stopped: a model step could not run ({error.kind}); run the same command again to resume")
        return EXIT_NOT_RUN
    except Exception as error:  # noqa: BLE001 - only the type is printed, never a message that could hold a path
        _emit({"status": "failed", "error": type(error).__name__})
        _say(f"Failed: {type(error).__name__}; run the same command again to resume")
        return EXIT_NOT_RUN
    finally:
        _PLAIN.update(on=False, last=None)


if __name__ == "__main__":
    sys.exit(main())
