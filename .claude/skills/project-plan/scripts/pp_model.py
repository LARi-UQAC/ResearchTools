# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
pp_model - load and validate a project-plan data file (JSON).

Stage 1 of the project-plan pipeline: data file -> validated dictionary.
Every number the later stages use comes from this file (R0), and every
missing or inconsistent value is a named ProjectPlanError (R3).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REQUIRED_TOP = (
    "meta", "calendar", "risk_model", "cost", "assessment", "lots", "tasks",
    "risks", "milestones", "links", "buffers", "scope", "render",
)
RENDER_KEYS = (
    "gantt_x_unit_cm", "gantt_y_unit_chart_cm", "gantt_y_unit_title_cm",
    "gantt_right_pad_weeks", "gantt_label_gap_weeks", "matrix_cell_width_cm", "matrix_cell_height_cm",
)
MILESTONE_ROW = "jalons"  # milestone row key: a dedicated bottom row of the Gantt
HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE.parent / "config" / "project-plan.json"
_IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")  # LaTeX colour and node name of a lot id or key
_LABEL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+]*$")  # macro body of a grade: a plus is allowed

_config_cache: dict | None = None  # {"scale": int}, read once at first use (Issue #139)


class ProjectPlanError(ValueError):
    """Raised when a data file is missing a key or holds an inconsistent value."""


def load_config(path: str | Path | None = None) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read config/project-plan.json and return its plain values, each key
        carrying a value and a provenance (R3, R4). Cached when it is the
        skill's own file.

    Inputs:
        path (str | Path | None): another config file, mainly for tests.

    Outputs:
        values (dict): {"scale": int}.

    Raises:
        ProjectPlanError: unreadable file, invalid JSON, or a missing or
            malformed key, each named with the file.
    --------------------------------------------------------------------------
    """
    global _config_cache
    target = Path(path) if path else CONFIG_PATH
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ProjectPlanError(f"{target.name}: cannot read ({type(exc).__name__})") from None
    except ValueError:
        raise ProjectPlanError(f"{target.name}: not valid JSON") from None
    if not isinstance(raw, dict):
        raise ProjectPlanError(f"{target.name}: the top level must be an object")
    entry = raw.get("scale")
    if not isinstance(entry, dict) or "value" not in entry:
        raise ProjectPlanError(f"{target.name}: key 'scale' is missing or has no 'value'")
    if not str(entry.get("provenance") or "").strip():
        raise ProjectPlanError(f"{target.name}: key 'scale' has no provenance (R4)")
    value = entry["value"]
    if isinstance(value, bool) or not isinstance(value, int) or value < 2:
        raise ProjectPlanError(f"{target.name}: key 'scale' must be an integer of 2 or more")
    values = {"scale": value}
    if path is None:
        _config_cache = values
    return values


def scale() -> int:
    """The configured likelihood/impact scale, loaded at first use (R0)."""
    global _config_cache
    if _config_cache is None:
        load_config()
    return _config_cache["scale"]


def _ident(value: Any, where: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Refuse an id or key that cannot serve as a LaTeX colour or node name.

    Details:
        Lot ids and level keys become ppLot<id> / ppRisk<key>, task and
        milestone ids become pgfgantt node names, so a ':' or an accent in one
        would break the generated .tex at compile time. A grade label is a
        macro body, where a '+' (B+) is legal and wanted.

    Inputs:
        value (Any): the id, key or label.
        where (str): location used in the error message.

    Outputs:
        value (str): the same string.

    Raises:
        ProjectPlanError: the value is not a letter then letters, digits
            (a grade label may also carry '+').
    --------------------------------------------------------------------------
    """
    pattern = _LABEL_RE if ".label" in where else _IDENT_RE
    if not isinstance(value, str) or not pattern.match(value):
        raise ProjectPlanError(f"{where} must be a letter then letters, digits"
                               f"{'' if pattern is _IDENT_RE else ' or +'}, got {value!r}")
    return value


def _need(obj: Any, key: str, where: str) -> Any:
    """
    --------------------------------------------------------------------------
    Purpose:
        Return obj[key] or refuse with a message naming the key and its place.

    Inputs:
        obj (Any): the mapping expected to hold the key.
        key (str): the key name.
        where (str): human-readable location used in the error message.

    Outputs:
        value (Any): obj[key].

    Raises:
        ProjectPlanError: obj is not a mapping or the key is absent.
    --------------------------------------------------------------------------
    """
    if not isinstance(obj, dict) or key not in obj:
        raise ProjectPlanError(f"missing key '{key}' in {where}")
    return obj[key]


def _positive(value: Any, where: str) -> float:
    """
    --------------------------------------------------------------------------
    Purpose:
        Check that a value is a strictly positive number (bool refused).

    Inputs:
        value (Any): the value to check.
        where (str): location used in the error message.

    Outputs:
        value (float): the same value.

    Raises:
        ProjectPlanError: the value is not a positive int or float.
    --------------------------------------------------------------------------
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ProjectPlanError(f"{where} must be a positive number, got {value!r}")
    return value


def _rating(value: Any, where: str) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Check that a likelihood, impact or category rating is an int from 1 to scale().

    Inputs:
        value (Any): the rating.
        where (str): location used in the error message.

    Outputs:
        value (int): the same rating.

    Raises:
        ProjectPlanError: the rating is not an int between 1 and the configured scale.
    --------------------------------------------------------------------------
    """
    s = scale()
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= s:
        raise ProjectPlanError(f"{where} must be an integer from 1 to {s}, got {value!r}")
    return value


def _validate_calendar(cal: dict) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Validate the calendar block and return the number of weeks.

    Inputs:
        cal (dict): the "calendar" block.

    Outputs:
        weeks (int): number of weekly slots of the schedule.

    Raises:
        ProjectPlanError: a key is missing, a session leaves the calendar, or
            two sessions overlap.
    --------------------------------------------------------------------------
    """
    weeks = int(_positive(_need(cal, "weeks", "calendar"), "calendar.weeks"))
    _need(cal, "start_monday", "calendar")
    for key in ("month_names", "month_full_names"):
        if len(_need(cal, key, "calendar")) != 12:
            raise ProjectPlanError(f"calendar.{key} must hold 12 names")
    previous_end = 0
    for i, session in enumerate(_need(cal, "sessions", "calendar")):
        where = f"calendar.sessions[{i}]"
        _need(session, "name", where)
        start = _need(session, "start_week", where)
        end = _need(session, "end_week", where)
        if not (previous_end < start <= end <= weeks):
            raise ProjectPlanError(f"{where} weeks {start}..{end} overlap or leave 1..{weeks}")
        previous_end = end
    return weeks


def _validate_risk_model(rm: dict) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Validate labels, level bands (contiguous over 1..scale() squared) and grades.

    Inputs:
        rm (dict): the "risk_model" block.

    Outputs:
        None.

    Raises:
        ProjectPlanError: labels are not five, bands leave a gap or overlap,
            a contingency share leaves [0, 1], or a grade key is missing.
    --------------------------------------------------------------------------
    """
    s = scale()
    for key in ("likelihood_labels", "impact_labels"):
        if len(_need(rm, key, "risk_model")) != s:
            raise ProjectPlanError(f"risk_model.{key} must hold {s} labels")
    expected = 1
    for i, level in enumerate(_need(rm, "levels", "risk_model")):
        where = f"risk_model.levels[{i}]"
        for key in ("key", "label", "min", "max", "contingency", "rgb"):
            _need(level, key, where)
        _ident(level["key"], f"{where}.key")
        _rgb(level["rgb"], where)
        if level["min"] != expected or level["max"] < level["min"]:
            raise ProjectPlanError(f"{where} must start at score {expected}")
        if not 0 <= level["contingency"] <= 1:
            raise ProjectPlanError(f"{where}.contingency must be a share between 0 and 1")
        expected = level["max"] + 1
    if expected != s * s + 1:
        raise ProjectPlanError(f"risk_model.levels must cover scores 1..{s * s}")
    for i, grade in enumerate(_need(rm, "grades", "risk_model")):
        _need(grade, "label", f"risk_model.grades[{i}]")
        _need(grade, "min_pct", f"risk_model.grades[{i}]")
        _ident(grade["label"], f"risk_model.grades[{i}].label")


def _rgb(value: Any, where: str) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Refuse an rgb value that cannot stand inside a \definecolor argument.

    Details:
        render_colors interpolates the triplet raw into
        \definecolor{ppLot<id>}{RGB}{r,g,b}, so each component must be an
        integer 0..255. A string would inject tokens into the generated .tex;
        a bool is not a colour channel (R21).

    Inputs:
        value (Any): the triplet from the data file.
        where (str): location used in the error message.

    Raises:
        ProjectPlanError: the value is not three integers 0..255.
    --------------------------------------------------------------------------
    """
    if not isinstance(value, list) or len(value) != 3:
        raise ProjectPlanError(f"{where}.rgb must be three integers [r, g, b]")
    for c in value:
        if isinstance(c, bool) or not isinstance(c, int) or not 0 <= c <= 255:
            raise ProjectPlanError(f"{where}.rgb components must be integers 0..255, got {c!r}")

def _multiple(value: float, increment: float, where: str) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Refuse an hour value that is not a whole number of billing increments.

    Details:
        Hours entered by hand (base hours, mitigation, client tasks, future
        versions) must already be billable quantities, so every sum the
        scripts compute stays a multiple of the increment.

    Inputs:
        value (float): hours entered in the data file.
        increment (float): cost.billing_increment_hours.
        where (str): the key path, for the message.

    Outputs:
        None.

    Raises:
        ProjectPlanError: value / increment is not a whole number.
    --------------------------------------------------------------------------
    """
    units = value / increment
    if abs(units - round(units)) > 1e-9:
        raise ProjectPlanError(f"{where} = {value} h is not a multiple of the billing increment "
                               f"({increment} h, cost.billing_increment_hours)")


def _validate_cost(cost: dict) -> float:
    """
    --------------------------------------------------------------------------
    Purpose:
        Validate the two pricing methods (bank of hours and blended rate) and
        the billing increment.

    Inputs:
        cost (dict): the "cost" block.

    Outputs:
        increment (float): cost.billing_increment_hours, the smallest billed
            quantity (a started increment is billed whole).

    Raises:
        ProjectPlanError: a key is missing, a value is not positive, or the
            bank size is not a multiple of the increment.
    --------------------------------------------------------------------------
    """
    _need(cost, "currency", "cost")
    increment = _need(cost, "billing_increment_hours", "cost")
    _positive(increment, "cost.billing_increment_hours")
    bank = _need(cost, "bank", "cost")
    for key in ("hours", "price", "max_per_session"):
        _positive(_need(bank, key, "cost.bank"), f"cost.bank.{key}")
    _multiple(bank["hours"], increment, "cost.bank.hours")
    blended = _need(cost, "blended", "cost")
    for key in ("rate", "people", "hours_per_week_each"):
        _positive(_need(blended, key, "cost.blended"), f"cost.blended.{key}")
    return increment


def validate(data: dict) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Check every block of a project-plan data file and every cross-reference.

    Details:
        Cross-references checked: task -> lot, task -> risk, risk -> host task,
        milestone -> row (task or "buffer:<lot>"), link -> tasks, lot ->
        buffer_after task. Task windows must sit inside the calendar.

    Inputs:
        data (dict): the parsed JSON document.

    Outputs:
        data (dict): the same document, unchanged.

    Raises:
        ProjectPlanError: the first missing key or inconsistent value found.
    --------------------------------------------------------------------------
    """
    for key in REQUIRED_TOP:
        _need(data, key, "data file")
    weeks = _validate_calendar(data["calendar"])
    _validate_risk_model(data["risk_model"])
    increment = _validate_cost(data["cost"])
    _positive(_need(data["buffers"], "weekly_capacity_hours", "buffers"),
              "buffers.weekly_capacity_hours")
    for key in RENDER_KEYS:
        _positive(_need(data["render"], key, "render"), f"render.{key}")

    lot_ids = [_ident(_need(lot, "id", "lots"), "lots id") for lot in data["lots"]]
    if len(set(lot_ids)) != len(lot_ids):
        raise ProjectPlanError("lot ids must be unique")
    risk_ids = [_ident(_need(r, "id", "risks"), "risks id") for r in data["risks"]]
    if len(set(risk_ids)) != len(risk_ids):
        raise ProjectPlanError("risk ids must be unique")
    task_ids = [_ident(_need(t, "id", "tasks"), "tasks id") for t in data["tasks"]]
    if len(set(task_ids)) != len(task_ids):
        raise ProjectPlanError("task ids must be unique")

    for task in data["tasks"]:
        where = f"task {task['id']}"
        for key in ("lot", "name", "hours", "start", "end", "deliverable", "risks"):
            _need(task, key, where)
        if task["lot"] not in lot_ids:
            raise ProjectPlanError(f"{where} refers to unknown lot {task['lot']}")
        _positive(task["hours"], f"{where}.hours")
        _multiple(task["hours"], increment, f"{where}.hours")
        if not isinstance(task.get("local_code", False), bool):
            raise ProjectPlanError(f"{where}.local_code must be true or false")
        if not 1 <= task["start"] <= task["end"] <= weeks:
            raise ProjectPlanError(f"{where} window {task['start']}..{task['end']} leaves 1..{weeks}")
        for rid in task["risks"]:
            if rid not in risk_ids:
                raise ProjectPlanError(f"{where} refers to unknown risk {rid}")

    for risk in data["risks"]:
        where = f"risk {risk['id']}"
        for key in ("name", "cause", "before", "after", "host", "mitigation_hours", "mitigation"):
            _need(risk, key, where)
        for phase in ("before", "after"):
            _rating(_need(risk[phase], "L", f"{where}.{phase}"), f"{where}.{phase}.L")
            _rating(_need(risk[phase], "I", f"{where}.{phase}"), f"{where}.{phase}.I")
        if risk["host"] not in task_ids:
            raise ProjectPlanError(f"{where} host refers to unknown task {risk['host']}")
        if isinstance(risk["mitigation_hours"], bool) or risk["mitigation_hours"] < 0:
            raise ProjectPlanError(f"{where}.mitigation_hours must be zero or positive")
        _multiple(risk["mitigation_hours"], increment, f"{where}.mitigation_hours")

    for lot in data["lots"]:
        after = lot.get("buffer_after")
        if after is not None and after not in task_ids:
            raise ProjectPlanError(f"lot {lot['id']} buffer_after refers to unknown task {after}")
        _need(lot, "name", f"lot {lot['id']}")
        _need(lot, "rgb", f"lot {lot['id']}")
        _rgb(lot["rgb"], f"lot {lot['id']}")

    for ms in data["milestones"]:
        _need(ms, "id", "milestones")
        _ident(ms["id"], "milestones id")
        where = f"milestone {ms['id']}"
        for key in ("name", "week", "row"):
            _need(ms, key, where)
        if not 1 <= ms["week"] <= weeks:
            raise ProjectPlanError(f"{where} week {ms['week']} leaves 1..{weeks}")
        row = ms["row"]
        if row == MILESTONE_ROW:
            continue
        if row.startswith("buffer:"):
            if row.split(":", 1)[1] not in lot_ids:
                raise ProjectPlanError(f"{where} row {row} names an unknown lot")
        elif row not in task_ids:
            raise ProjectPlanError(f"{where} row {row} names an unknown task")

    for pair in data["links"]:
        if len(pair) != 2 or pair[0] not in task_ids or pair[1] not in task_ids:
            raise ProjectPlanError(f"link {pair!r} must name two known tasks")

    for i, cat in enumerate(_need(data["assessment"], "categories", "assessment")):
        where = f"assessment.categories[{i}]"
        _need(cat, "name", where)
        _positive(_need(cat, "max", where), f"{where}.max")
        if not cat.get("from_risks"):
            _rating(_need(cat, "before", where), f"{where}.before")
            _rating(_need(cat, "after", where), f"{where}.after")

    for i, block in enumerate(data["scope"]):
        for key in ("domain", "included", "excluded"):
            _need(block, key, f"scope[{i}]")

    # Optional blocks: absent means none, present means fully checked.
    client_ids = []
    for i, ct in enumerate(data.get("client_tasks", [])):
        where = f"client_tasks[{i}]"
        for key in ("id", "name", "replaces", "hours_removed", "note"):
            _need(ct, key, where)
        _ident(ct["id"], "client_tasks id")
        client_ids.append(ct["id"])
        if ct["replaces"] not in task_ids:
            raise ProjectPlanError(f"{where} replaces unknown task {ct['replaces']}")
        if isinstance(ct["hours_removed"], bool) or not isinstance(ct["hours_removed"], (int, float)) \
                or ct["hours_removed"] < 0:
            raise ProjectPlanError(f"{where}.hours_removed must be zero or positive")
        _multiple(ct["hours_removed"], increment, f"{where}.hours_removed")
    if len(set(client_ids)) != len(client_ids):
        raise ProjectPlanError("client task ids must be unique")
    for i, imp in enumerate(data.get("improvements", [])):
        for key in ("name", "reason"):
            _need(imp, key, f"improvements[{i}]")
        if "hours" in imp and (isinstance(imp["hours"], bool) or not isinstance(imp["hours"], (int, float))
                               or imp["hours"] < 0):
            raise ProjectPlanError(f"improvements[{i}].hours must be zero or positive")
        if "hours" in imp:
            _multiple(imp["hours"], increment, f"improvements[{i}].hours")
    return data


def load(path: str | Path) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read a UTF-8 JSON data file and validate it.

    Inputs:
        path (str | Path): location of the data file.

    Outputs:
        data (dict): the validated document.

    Raises:
        ProjectPlanError: the file is absent, is not valid JSON, or fails
            validate().
    --------------------------------------------------------------------------
    """
    p = Path(path)
    if not p.is_file():
        raise ProjectPlanError(f"data file not found: {p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProjectPlanError(f"invalid JSON in {p}: {exc}") from exc
    return validate(data)
