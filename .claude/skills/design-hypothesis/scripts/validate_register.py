# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-19

"""Validator For The Hypothesis Register And Its Binding To The Hand-Off.

Pipeline stage: runs after mode classify or derive of the design-hypothesis
skill and before Steps 11 and 12 of scopus-researcher. Two commands:

* ``check <register.json>`` verifies the register against the mechanical rules
  of ``references/hypothesis-protocol.md`` (the frozen schema, section 4).
* ``check-handoff <register.json> <uncovered_futurework.json>`` verifies the
  binding of each record to the contributions-map hand-off (rules HC1 to HC8,
  ``contributions-map/references/handoff-contract.md``). The optional
  ``--contributions <contributions.json>`` checks a covering quote verbatim.

Exit codes (R12): 0 clean, 2 a contract violation listed as JSON on stdout,
1 an unreadable, unsafe or misconfigured input (nothing written). A JSON report
is always printed on stdout (R17) and a one-line human summary on stderr.
``--report PATH`` also writes the JSON atomically, refusing to replace a file
without ``--force`` (R16), and ``--dry-run`` says what would be written.

Input safety (R24): explicit local paths only, URL-like and symlinked paths are
refused, the size cap comes from ``register_config.json`` (R0), duplicate JSON
keys and NaN or Infinity are refused. Standard library only, no network.
"""

import argparse
import json
import math
import os
import re
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

CONFIG_FILE = "register_config.json"
EXIT_CLEAN = 0
EXIT_UNREADABLE = 1
EXIT_VIOLATION = 2
URL_LIKE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]+://")
WHITESPACE = re.compile(r"\s+")


class InputRefused(Exception):
    """An input that is unreadable, unsafe or malformed (exit code 1)."""


def load_config(config_path: str | None = None) -> dict[str, Any]:
    """
    ----------------------------------------------------------------------
    Purpose:
        Read the validator's decision values from register_config.json.

    Inputs:
        config_path (str | None): path of the file, default the one beside this
            script.

    Outputs:
        config (dict): key to value, the unit and provenance are dropped.

    Raises:
        ValueError: a key is missing from the file, naming the key and the file
            (R3). FileNotFoundError and JSON errors propagate as ValueError.
    ----------------------------------------------------------------------
    """
    path = Path(config_path) if config_path else Path(__file__).resolve().parent / CONFIG_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError("cannot read configuration file %s: %s" % (path, error)) from error
    needed = [
        "max_input_bytes", "register_schema_versions", "handoff_schema_versions", "kinds",
        "origins", "formation_stages", "lifecycles", "tested_lifecycles",
        "forbidden_lifecycle_words", "evidence_statuses", "outcomes", "profiles", "languages",
        "effect_size_provenances", "check_statuses", "forbidden_record_fields",
        "required_record_fields", "provenance_anchor_fields", "scientific_anchor_fields",
        "flag_prefix", "handoff_copied_fields", "handoff_sections", "handoff_bindable_section",
        "partial_status", "open_statuses", "fw_row_separator", "outcome_untested",
        "outcome_infirmation", "outcome_indeterminate", "kind_scientific", "kind_statistical",
        "kind_simplification", "kind_working", "statistics_complete_lifecycles",
        "quote_min_share", "sentence_text_keys",
    ]
    config = {}
    for key in needed:
        if key not in raw or not isinstance(raw[key], dict) or "value" not in raw[key]:
            raise ValueError("missing configuration key '%s' in %s" % (key, path))
        config[key] = raw[key]["value"]
    return config


def _refuse_unsafe_path(path: str) -> Path:
    """
    ----------------------------------------------------------------------
    Purpose:
        Refuse a URL-like path and a path that is itself a symbolic link or a
        junction, then return the absolute path (R24). A link among the parent
        directories is accepted: the path is chosen by the caller, a link there
        (a macOS /tmp, a redirected profile folder) is not an escape, and
        refusing it would reject ordinary locations.

    Inputs:
        path (str): the path given on the command line.

    Outputs:
        resolved (Path): the absolute path.

    Raises:
        InputRefused: the path is URL-like or is itself a link.
    ----------------------------------------------------------------------
    """
    if URL_LIKE.match(path):
        raise InputRefused("a URL is not a local path: %s" % path)
    absolute = Path(os.path.abspath(path))
    if _is_link(absolute):
        raise InputRefused("a link is refused as an input or a report path: %s" % path)
    return absolute


def _is_link(part: Path) -> bool:
    """
    ----------------------------------------------------------------------
    Purpose:
        Tell a symbolic link or a Windows junction from a plain directory.
        os.path.isjunction exists only from Python 3.12, so a junction is
        recognised by its mount-point reparse tag. Other reparse points, such
        as cloud-sync placeholders, are not refused.

    Inputs:
        part (Path): the path to test.

    Outputs:
        is_link (bool): True for a symlink or a junction.
    ----------------------------------------------------------------------
    """
    if os.path.islink(part):
        return True
    try:
        info = os.lstat(part)
    except OSError:
        return False
    tag = getattr(info, "st_reparse_tag", 0)
    return bool(tag) and tag == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1)


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """
    ----------------------------------------------------------------------
    Purpose:
        json object hook that refuses a repeated key.

    Inputs:
        pairs (list): the key and value pairs of one JSON object.

    Outputs:
        mapping (dict): the object.

    Raises:
        ValueError: a key occurs twice.
    ----------------------------------------------------------------------
    """
    mapping: dict[str, Any] = {}
    for key, value in pairs:
        if key in mapping:
            raise ValueError("duplicate key '%s'" % key)
        mapping[key] = value
    return mapping


def _refuse_constant(name: str) -> Any:
    """
    ----------------------------------------------------------------------
    Purpose:
        json hook that refuses NaN, Infinity and -Infinity.

    Inputs:
        name (str): the constant the parser met.

    Outputs:
        None: it always raises.

    Raises:
        ValueError: always.
    ----------------------------------------------------------------------
    """
    raise ValueError("the constant %s is not allowed" % name)


def load_json_safe(path: str, max_bytes: int) -> Any:
    """
    ----------------------------------------------------------------------
    Purpose:
        Read one JSON file under the safety model: local regular file, no link,
        size cap, no duplicate key, no NaN or Infinity.

    Inputs:
        path (str): the file path.
        max_bytes (int): the size cap from the configuration.

    Outputs:
        data (Any): the parsed JSON.

    Raises:
        InputRefused: the file is missing, not a regular file, linked, too
            large, not UTF-8, not valid JSON, or breaks a rule above.
    ----------------------------------------------------------------------
    """
    absolute = _refuse_unsafe_path(path)
    if not absolute.is_file():
        raise InputRefused("not a regular file: %s" % path)
    size = absolute.stat().st_size
    if size > max_bytes:
        raise InputRefused("file of %d bytes exceeds the %d byte cap: %s" % (size, max_bytes, path))
    try:
        text = absolute.read_text(encoding="utf-8")
        return json.loads(text, object_pairs_hook=_no_duplicate_keys, parse_constant=_refuse_constant)
    except (OSError, ValueError, RecursionError) as error:
        raise InputRefused("cannot parse %s: %s" % (path, error)) from error


def _violation(code: str, rule: str, record: str | None, detail: str) -> dict[str, Any]:
    """
    ----------------------------------------------------------------------
    Purpose:
        Build one violation entry.

    Inputs:
        code (str): stable violation code.
        rule (str): the rule id it enforces, such as HG3.
        record (str | None): the record id, or None for the register itself.
        detail (str): one sentence a person can act on.

    Outputs:
        violation (dict): the entry listed in the report.
    ----------------------------------------------------------------------
    """
    return {"code": code, "rule": rule, "record": record, "detail": detail}


def _blank(value: Any) -> bool:
    """One-line wrapper: True for None, an empty string or an empty list."""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return not value
    return False


def _normalize(text: Any) -> str:
    """One-line wrapper: case-folded text with whitespace collapsed."""
    return WHITESPACE.sub(" ", str(text)).strip().casefold()


def _is_number(value: Any) -> bool:
    """One-line wrapper: True for a finite int or float that is not a bool."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an integer too large for a float is not a usable number
        return False


def _check_enum(value: Any, allowed: list, field: str, rule: str, record: str | None,
                out: list) -> None:
    """
    ----------------------------------------------------------------------
    Purpose:
        Append a BAD_ENUM violation when a value is outside its enum.

    Inputs:
        value (Any): the value found.
        allowed (list): the allowed values from the configuration.
        field (str): the field name, for the message.
        rule (str): the rule id.
        record (str | None): the record id.
        out (list): the violation list to extend.

    Outputs:
        None: side effect on out.
    ----------------------------------------------------------------------
    """
    if value not in allowed:
        out.append(_violation("BAD_ENUM", rule, record,
                              "%s is '%s', allowed: %s" % (field, value, ", ".join(map(str, allowed)))))


def _anchored(provenance: Any, fields: list[str]) -> bool:
    """One-line wrapper: True when a provenance dict has a non-blank field among fields."""
    return isinstance(provenance, dict) and any(not _blank(provenance.get(f)) for f in fields)


def _has_provenance(record: dict, by_id: dict, config: dict, seen: set | None = None) -> bool:
    """
    ----------------------------------------------------------------------
    Purpose:
        Decide whether a record is bound to an origin: a scientific record
        carries its own anchor (HS1), any other kind may inherit through
        derives_from (HG3).

    Inputs:
        record (dict): the record.
        by_id (dict): id to record.
        config (dict): the configuration.
        seen (set | None): ids visited, stops a derives_from cycle.

    Outputs:
        bound (bool): True when an anchor is found.
    ----------------------------------------------------------------------
    """
    if record.get("kind") == config["kind_scientific"]:
        return _anchored(record.get("provenance"), config["scientific_anchor_fields"])
    if _anchored(record.get("provenance"), config["provenance_anchor_fields"]):
        return True
    seen = seen or set()
    parent = by_id.get(record.get("derives_from"))
    if parent is None or parent["id"] in seen:
        return False
    return _has_provenance(parent, by_id, config, seen | {record.get("id")})


def _check_scientific(record: dict, records: list, config: dict, out: list) -> None:
    """
    ----------------------------------------------------------------------
    Purpose:
        Apply the scientific-kind rules HS2 to HS4, HS7 to HS11.

    Inputs:
        record (dict): a record of kind scientific.
        records (list): every record, to find the statistical children.
        config (dict): the configuration.
        out (list): the violation list to extend.

    Outputs:
        None: side effect on out.
    ----------------------------------------------------------------------
    """
    rid = record["id"]
    predictions = record.get("predictions")
    if not isinstance(predictions, list) or not predictions:
        out.append(_violation("PREDICTION_INCOMPLETE", "HS2", rid, "a scientific record needs a prediction object"))
        predictions = []
    for index, prediction in enumerate(predictions):
        if not isinstance(prediction, dict):
            out.append(_violation("PREDICTION_INCOMPLETE", "HS2", rid, "prediction %d is not an object" % index))
            continue
        missing = [k for k in ("expected_if_focal", "expected_if_rival", "falsifier")
                   if _blank(prediction.get(k))]
        if not isinstance(prediction.get("prospective"), bool):
            missing.append("prospective (boolean)")
        if missing:
            out.append(_violation("PREDICTION_INCOMPLETE", "HS2", rid,
                                  "prediction %d lacks: %s" % (index, ", ".join(missing))))
        elif _normalize(prediction["expected_if_focal"]) == _normalize(prediction["expected_if_rival"]):
            out.append(_violation("NONDISCRIMINATING_PREDICTION", "HS4", rid,
                                  "prediction %d expects the same pattern from focal and rival" % index))
    statement = _normalize(record.get("statement", ""))
    if any(_normalize(r) == statement for r in record.get("rivals") or []):
        out.append(_violation("FOCAL_IS_RIVAL", "HS4", rid, "the focal statement is listed as its own rival"))
    if _blank(record.get("null_information")):
        out.append(_violation("NULL_INFORMATION_MISSING", "HS11", rid,
                              "say why a null result would still change a decision"))
    children = [r for r in records if r.get("kind") == config["kind_statistical"]
                and isinstance(rid, str) and r.get("derives_from") == rid]
    if not children:
        out.append(_violation("NO_STATISTICAL_CHILD", "HS7", rid, "no statistical hypothesis derives from this record"))
    outcome = record.get("outcome")
    tested = record.get("lifecycle") in config["tested_lifecycles"] or outcome != config["outcome_untested"]
    if tested and _blank(record.get("perimeter")):
        out.append(_violation("PERIMETER_MISSING", "HS9", rid, "a tested hypothesis states the perimeter of its outcome"))
    if outcome == config["outcome_indeterminate"] and _blank(record.get("outcome_cause")):
        out.append(_violation("OUTCOME_CAUSE_MISSING", "HS8", rid, "an indeterminate outcome names its cause"))
    if outcome == config["outcome_infirmation"]:
        powered = any(isinstance(c.get("statistics"), dict) and not _blank(c["statistics"].get("power_or_mde"))
                      for c in children)
        check = record.get("manipulation_check")
        floor_met = isinstance(check, dict) and check.get("passed") is True
        if not (powered and floor_met):
            out.append(_violation("INFIRMATION_UNGATED", "HS8", rid,
                                  "infirmation needs a power or MDE on a statistical child and a passed manipulation check"))


def _check_statistical(record: dict, config: dict, out: list) -> None:
    """
    ----------------------------------------------------------------------
    Purpose:
        Apply the statistical-kind rules HT2, HT5 and HT7.

    Inputs:
        record (dict): a record of kind statistical.
        config (dict): the configuration.
        out (list): the violation list to extend.

    Outputs:
        None: side effect on out.
    ----------------------------------------------------------------------
    """
    rid = record["id"]
    stats = record.get("statistics")
    if not isinstance(stats, dict):
        out.append(_violation("STATISTICS_INCOMPLETE", "HT2", rid, "a statistical record carries a statistics object"))
        return
    missing = [k for k in ("h0", "h1", "test_name") if _blank(stats.get(k))]
    complete = (record.get("lifecycle") in config["statistics_complete_lifecycles"]
                or record.get("outcome") != config["outcome_untested"])
    if complete:
        if _blank(stats.get("power_or_mde")):
            missing.append("power_or_mde")
        alpha = stats.get("alpha")
        if not _is_number(alpha) or not 0 < alpha < 1:
            missing.append("alpha (stated, between 0 and 1)")
        if not _is_number(stats.get("effect_size")):
            missing.append("effect_size (a number)")
        if _blank(stats.get("effect_size_provenance")):
            missing.append("effect_size_provenance")
    if record.get("lifecycle") in config["tested_lifecycles"] or record.get("outcome") != config["outcome_untested"]:
        if _blank(stats.get("unit")):
            missing.append("unit (the independent experimental unit)")
    if not _blank(stats.get("effect_size_provenance")):
        _check_enum(stats["effect_size_provenance"], config["effect_size_provenances"],
                    "effect_size_provenance", "HT7", rid, out)
    if missing:
        out.append(_violation("STATISTICS_INCOMPLETE", "HT2", rid, "missing: " + ", ".join(missing)))


def _check_simplification(record: dict, config: dict, out: list) -> None:
    """
    ----------------------------------------------------------------------
    Purpose:
        Apply rule HM1: a numeric tolerance bound to a named domain value.

    Inputs:
        record (dict): a record of kind simplification.
        config (dict): the configuration.
        out (list): the violation list to extend.

    Outputs:
        None: side effect on out.
    ----------------------------------------------------------------------
    """
    rid = record["id"]
    tolerance = record.get("tolerance")
    if not isinstance(tolerance, dict):
        out.append(_violation("TOLERANCE_INVALID", "HM1", rid, "a simplification record carries a tolerance object"))
        return
    problems = []
    if not _is_number(tolerance.get("bound")) or tolerance["bound"] <= 0:
        problems.append("bound (a positive number, never 'negligible')")
    for key in ("unit", "domain_value", "check"):
        if _blank(tolerance.get(key)):
            problems.append(key)
    if tolerance.get("check_status") not in config["check_statuses"]:
        problems.append("check_status (%s)" % ", ".join(config["check_statuses"]))
    if problems:
        out.append(_violation("TOLERANCE_INVALID", "HM1", rid, "tolerance lacks: " + ", ".join(problems)))


def _check_working(record: dict, out: list) -> None:
    """
    ----------------------------------------------------------------------
    Purpose:
        Apply rules HW1 and HW4 to a working record.

    Inputs:
        record (dict): a record of kind working.
        out (list): the violation list to extend.

    Outputs:
        None: side effect on out.
    ----------------------------------------------------------------------
    """
    provenance = record.get("provenance")
    missing = []
    if not isinstance(provenance, dict) or _blank(provenance.get("plan_goal")):
        missing.append("provenance.plan_goal")
    for key in ("test", "owner", "revisit_trigger"):
        if _blank(record.get(key)):
            missing.append(key)
    if missing:
        out.append(_violation("WORKING_INCOMPLETE", "HW1", record["id"], "missing: " + ", ".join(missing)))


def _check_record(record: Any, by_id: dict, records: list, config: dict, out: list) -> None:
    """
    ----------------------------------------------------------------------
    Purpose:
        Run the per-record rules and turn a field of the wrong type into a
        MALFORMED_RECORD violation, so a register written by a model never
        crashes the validator with a traceback (R12, R17).

    Inputs:
        record (Any): one entry of the hypotheses list.
        by_id (dict): id to record.
        records (list): every record.
        config (dict): the configuration.
        out (list): the violation list to extend.

    Outputs:
        None: side effect on out.
    ----------------------------------------------------------------------
    """
    try:
        _check_record_fields(record, by_id, records, config, out)
    except (TypeError, AttributeError, KeyError) as error:
        rid = record.get("id") if isinstance(record, dict) else None
        out.append(_violation("MALFORMED_RECORD", "HG1", rid if isinstance(rid, str) else None,
                              "a field has the wrong type (%s: %s)" % (type(error).__name__, error)))


def _check_record_fields(record: Any, by_id: dict, records: list, config: dict, out: list) -> None:
    """
    ----------------------------------------------------------------------
    Purpose:
        Apply every per-record rule: required fields, enums, forbidden fields,
        flags, parent kind, provenance and the kind-specific checks.

    Inputs:
        record (Any): one entry of the hypotheses list.
        by_id (dict): id to record.
        records (list): every record.
        config (dict): the configuration.
        out (list): the violation list to extend.

    Outputs:
        None: side effect on out.
    ----------------------------------------------------------------------
    """
    if not isinstance(record, dict):
        out.append(_violation("MISSING_FIELD", "HG1", None, "a hypotheses entry is not an object"))
        return
    rid = record.get("id")
    missing = [f for f in config["required_record_fields"] if f not in record]
    if missing:
        out.append(_violation("MISSING_FIELD", "HG1", rid, "missing fields: " + ", ".join(missing)))
        return
    for field in config["forbidden_record_fields"]:
        if field in record:
            out.append(_violation("FORBIDDEN_FIELD", "HG4", rid, "field '%s' would score or rank a hypothesis" % field))
    _check_enum(record["kind"], config["kinds"], "kind", "HG1", rid, out)
    _check_enum(record["origin"], config["origins"], "origin", "HG9", rid, out)
    _check_enum(record["formation_stage"], config["formation_stages"], "formation_stage", "HG9", rid, out)
    _check_enum(record["evidence_status"], config["evidence_statuses"], "evidence_status", "HG11", rid, out)
    _check_enum(record["outcome"], config["outcomes"], "outcome", "HR2", rid, out)
    if record["lifecycle"] in config["forbidden_lifecycle_words"]:
        out.append(_violation("FORBIDDEN_LIFECYCLE", "HG2", rid,
                              "lifecycle '%s' is a verdict, a hypothesis is a proposal" % record["lifecycle"]))
    else:
        _check_enum(record["lifecycle"], config["lifecycles"], "lifecycle", "HG2", rid, out)
    for flag in record["flags"] if isinstance(record["flags"], list) else [None]:
        if not isinstance(flag, str) or not flag.startswith(config["flag_prefix"]):
            out.append(_violation("BAD_FLAG", "HG1", rid, "flags are strings starting with '%s'" % config["flag_prefix"]))
    parent_id = record.get("derives_from")
    parent = by_id.get(parent_id)
    if parent_id is not None and parent is None:
        out.append(_violation("UNKNOWN_PARENT", "HT1", rid, "derives_from '%s' is not a record id" % parent_id))
    kind = record["kind"]
    if kind in (config["kind_statistical"], config["kind_simplification"]) and (
            parent is None or parent.get("kind") != config["kind_scientific"]):
        rule = "HT1" if kind == config["kind_statistical"] else "HM3"
        out.append(_violation("BAD_PARENT_KIND", rule, rid, "a %s record derives from a scientific record" % kind))
    if not _has_provenance(record, by_id, config):
        out.append(_violation("ORPHAN", "HG3", rid, "no provenance: a future work, a gap, a Pareto cell or a plan goal"))
    if kind == config["kind_scientific"]:
        _check_scientific(record, records, config, out)
    elif kind == config["kind_statistical"]:
        _check_statistical(record, config, out)
    elif kind == config["kind_simplification"]:
        _check_simplification(record, config, out)
    elif kind == config["kind_working"]:
        _check_working(record, out)


def check_register(register: Any, config: dict[str, Any]) -> list[dict[str, Any]]:
    """
    ----------------------------------------------------------------------
    Purpose:
        Verify a register against the mechanical rules of the protocol.

    Inputs:
        register (Any): the parsed register JSON.
        config (dict): the configuration from load_config.

    Outputs:
        violations (list[dict]): code, rule, record, detail. Empty when clean.
        An unknown register schema stops at one violation.
    ----------------------------------------------------------------------
    """
    if not isinstance(register, dict) or register.get("schema_version") not in config["register_schema_versions"]:
        return [_violation("UNKNOWN_REGISTER_SCHEMA", "HC7", None,
                           "schema_version must be one of %s" % config["register_schema_versions"])]
    out: list[dict[str, Any]] = []
    _check_enum(register.get("profile"), config["profiles"], "profile", "HM6", None, out)
    _check_enum(register.get("language"), config["languages"], "language", "HG8", None, out)
    records = register.get("hypotheses")
    if not isinstance(records, list):
        return out + [_violation("MISSING_FIELD", "HG1", None, "hypotheses must be a list")]
    by_id: dict[str, dict] = {}
    for record in records:
        rid = record.get("id") if isinstance(record, dict) else None
        if isinstance(record, dict) and (not isinstance(rid, str) or not rid.strip()):
            out.append(_violation("MALFORMED_RECORD", "HG1", None, "an id must be a non-empty string"))
        elif rid in by_id:
            out.append(_violation("DUPLICATE_ID", "HG1", rid, "id used twice"))
        elif rid is not None:
            by_id[rid] = record
    dict_records = [r for r in records if isinstance(r, dict)]
    for record in records:
        _check_record(record, by_id, dict_records, config, out)
    return out


def _paper_sentences(contributions: Any, citekey: str, text_keys: list[str]) -> list[str]:
    """
    ----------------------------------------------------------------------
    Purpose:
        Collect the normalized contribution sentences of one paper from a
        contributions.json, as written by extract-contributions (a list) or as
        read by contributions-map (an object with a papers list).

    Inputs:
        contributions (Any): the parsed contributions.json.
        citekey (str): the paper to look for.
        text_keys (list[str]): keys under which a sentence text may be stored
            (the extractor writes 'sentence', the map fixtures 'text').

    Outputs:
        sentences (list[str]): normalized sentence texts, empty when absent.

    Raises:
        InputRefused: the structure is neither a list nor an object with papers.
    ----------------------------------------------------------------------
    """
    papers = contributions.get("papers") if isinstance(contributions, dict) else contributions
    if not isinstance(papers, list):
        raise InputRefused("contributions.json must be a list or an object with a papers list")
    found = []
    for paper in papers:
        if isinstance(paper, dict) and paper.get("citekey") == citekey:
            sentences = paper.get("sentences")
            for sentence in sentences if isinstance(sentences, list) else []:
                if isinstance(sentence, dict):
                    found += [_normalize(sentence[k]) for k in text_keys if isinstance(sentence.get(k), str)]
    return found


def _section_rows(handoff: dict, section: str, out: list) -> list:
    """
    ----------------------------------------------------------------------
    Purpose:
        Return the rows of one hand-off list, or an empty list with a
        MALFORMED_HANDOFF violation when the section is present but not a list.

    Inputs:
        handoff (dict): the parsed hand-off file.
        section (str): the list name, such as ranked.
        out (list): the violation list to extend.

    Outputs:
        rows (list): the rows, possibly empty.
    ----------------------------------------------------------------------
    """
    rows = handoff.get(section)
    if rows is None:
        return []
    if not isinstance(rows, list):
        out.append(_violation("MALFORMED_HANDOFF", "HC7", None, "'%s' of the hand-off is not a list" % section))
        return []
    return rows


def _index_handoff(handoff: dict, config: dict, out: list) -> tuple[dict, dict] | None:
    """
    ----------------------------------------------------------------------
    Purpose:
        Verify the hand-off header and counts (HC7) and index its rows.

    Inputs:
        handoff (dict): the parsed hand-off file.
        config (dict): the configuration.
        out (list): the violation list to extend.

    Outputs:
        indexes (tuple | None): (ranked rows by fw_id, rows of the other
        sections by fw_id), or None when the schema is unknown.
    ----------------------------------------------------------------------
    """
    if not isinstance(handoff, dict) or handoff.get("schema_version") not in config["handoff_schema_versions"]:
        out.append(_violation("UNKNOWN_HANDOFF_SCHEMA", "HC7", None,
                              "hand-off schema_version must be one of %s" % config["handoff_schema_versions"]))
        return None
    counts = handoff.get("counts") if isinstance(handoff.get("counts"), dict) else {}
    try:
        reconciled = counts["remaining"] == counts["uncovered"] + counts["partially_covered"]
    except (KeyError, TypeError):
        reconciled = False
    ranked = _section_rows(handoff, config["handoff_bindable_section"], out)
    if not reconciled:
        out.append(_violation("COUNTS_MISMATCH", "HC7", None, "remaining must equal uncovered + partially_covered"))
    if counts.get("ranked_groups") != len(ranked):
        out.append(_violation("COUNTS_MISMATCH", "HC7", None, "ranked_groups differs from the ranked rows"))
    ranked_by_id = {}
    for row in ranked:
        if isinstance(row, dict) and isinstance(row.get("fw_id"), str):
            if row["fw_id"] in ranked_by_id:
                out.append(_violation("MALFORMED_HANDOFF", "HC7", None, "fw_id '%s' is repeated in the ranked list" % row["fw_id"]))
            ranked_by_id[row["fw_id"]] = row
    others = {}
    for section in config["handoff_sections"]:
        if section != config["handoff_bindable_section"]:
            for row in _section_rows(handoff, section, out):
                if isinstance(row, dict) and isinstance(row.get("fw_id"), str):
                    others[row["fw_id"]] = section
    return ranked_by_id, others


def _check_binding(record: dict, handoff: dict, ranked: dict, others: dict, config: dict,
                   handoff_name: str | None, contributions: Any, out: list) -> str | None:
    """
    ----------------------------------------------------------------------
    Purpose:
        Verify one record's provenance against its hand-off row: existence
        (HC1), support (HC5), faithful copy (HC2, HC4), residual and quote (HC3).

    Inputs:
        record (dict): one register record.
        handoff (dict): the parsed hand-off file.
        ranked (dict): ranked rows by fw_id.
        others (dict): fw_id to the name of its non-bindable section.
        config (dict): the configuration.
        handoff_name (str | None): file name of the hand-off, compared to
            provenance.handoff when both are known.
        contributions (Any): parsed contributions.json or None.
        out (list): the violation list to extend.

    Outputs:
        bound_row (str | None): the future_work_row of a valid binding, used
        by the duplicate check, else None.
    ----------------------------------------------------------------------
    """
    rid = record.get("id")
    prov = record.get("provenance") if isinstance(record.get("provenance"), dict) else {}
    reference = prov.get("future_work_row")
    if _blank(reference):
        if record.get("kind") == config["kind_scientific"] and not _anchored(prov, config["scientific_anchor_fields"]):
            out.append(_violation("MISSING_FW_BINDING", "HC1", rid,
                                  "a scientific record binds a fw_id of the hand-off, or at least a gap or a Pareto cell"))
        return None
    basename, _, fw_id = str(reference).rpartition(config["fw_row_separator"])
    if basename != handoff.get("basename"):
        out.append(_violation("BASENAME_MISMATCH", "HC1", rid,
                              "future_work_row basename '%s' differs from the hand-off '%s'" % (basename, handoff.get("basename"))))
        return None
    if fw_id in others:
        out.append(_violation("UNSUPPORTED_ROW", "HC5", rid, "%s sits in '%s' and supports no hypothesis" % (fw_id, others[fw_id])))
        return None
    row = ranked.get(fw_id)
    if row is not None and row.get("status") not in config["open_statuses"]:
        out.append(_violation("UNSUPPORTED_ROW", "HC5", rid, "%s has status '%s', only open rows support a hypothesis" % (fw_id, row.get("status"))))
        return None
    if row is None:
        out.append(_violation("UNKNOWN_FW_ID", "HC1", rid, "%s is not a ranked row of the hand-off" % fw_id))
        return None
    for field in config["handoff_copied_fields"]:
        if (prov.get(field) or "") != (row.get(field) or ""):
            out.append(_violation("COPY_MISMATCH", "HC2" if field == "front_layer" else "HC4", rid,
                                  "provenance.%s is '%s', the hand-off row says '%s'" % (field, prov.get(field), row.get(field))))
    if prov.get("schema_version") != handoff.get("schema_version"):
        out.append(_violation("COPY_MISMATCH", "HC4", rid, "provenance.schema_version differs from the hand-off"))
    if handoff_name and not _blank(prov.get("handoff")) and Path(str(prov["handoff"])).name != handoff_name:
        out.append(_violation("HANDOFF_NAME_MISMATCH", "HC1", rid, "provenance.handoff names another file than %s" % handoff_name))
    if row.get("status") == config["partial_status"]:
        if _blank(record.get("residual")) or _blank(prov.get("covering_quote")):
            out.append(_violation("RESIDUAL_MISSING", "HC3", rid, "a partially covered row needs the residual and the covering quote"))
        elif contributions is not None:
            sentences = _paper_sentences(contributions, row.get("covering_citekey", ""), config["sentence_text_keys"])
            quote = _normalize(prov["covering_quote"])
            share = config["quote_min_share"]
            if not any(quote in s and len(quote) >= share * len(s) for s in sentences):
                out.append(_violation("QUOTE_NOT_FOUND", "HC3", rid, "the covering quote is not a sentence of %s" % row.get("covering_citekey")))
    return str(reference)


def check_handoff(register: Any, handoff: Any, config: dict[str, Any], handoff_name: str | None = None,
                  contributions: Any = None) -> list[dict[str, Any]]:
    """
    ----------------------------------------------------------------------
    Purpose:
        Verify the binding of a register to the contributions-map hand-off,
        rules HC1 to HC8.

    Inputs:
        register (Any): the parsed register JSON.
        handoff (Any): the parsed uncovered_futurework.json.
        config (dict): the configuration from load_config.
        handoff_name (str | None): file name of the hand-off, for the name check.
        contributions (Any): parsed contributions.json, to check quotes, or None.

    Outputs:
        violations (list[dict]): code, rule, record, detail. An unknown
        hand-off schema stops at one violation (HC7).

    Raises:
        InputRefused: contributions has an unusable structure.
    ----------------------------------------------------------------------
    """
    out: list[dict[str, Any]] = []
    indexes = _index_handoff(handoff, config, out)
    if indexes is None:
        return out
    ranked, others = indexes
    seen: dict[str, str] = {}
    records = register.get("hypotheses") if isinstance(register, dict) else []
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict):
            continue
        try:
            bound = _check_binding(record, handoff, ranked, others, config, handoff_name, contributions, out)
        except (TypeError, AttributeError, KeyError) as error:
            rid = record.get("id")
            out.append(_violation("MALFORMED_RECORD", "HC1", rid if isinstance(rid, str) else None,
                                  "a field has the wrong type (%s: %s)" % (type(error).__name__, error)))
            continue
        if bound is not None and record.get("kind") == config["kind_scientific"]:
            if bound in seen:
                out.append(_violation("DUPLICATE_BINDING", "HC8", record.get("id"),
                                      "row %s is already bound by %s, list rival accounts in rivals" % (bound, seen[bound])))
            seen.setdefault(bound, str(record.get("id")))
    return out


def _write_report(report: dict, path: str, force: bool, dry_run: bool) -> None:
    """
    ----------------------------------------------------------------------
    Purpose:
        Write the JSON report atomically, never over an existing file without
        --force, and write nothing in a dry run.

    Inputs:
        report (dict): the report.
        path (str): destination.
        force (bool): allow replacing an existing file.
        dry_run (bool): only say what would be written.

    Outputs:
        None: side effect on disk.

    Raises:
        InputRefused: the destination is unsafe or exists without force.
    ----------------------------------------------------------------------
    """
    destination = _refuse_unsafe_path(path)
    if destination.exists() and not force:
        raise InputRefused("%s exists, pass --force to replace it" % path)
    if dry_run:
        print("dry-run: would write %s" % destination, file=sys.stderr)
        return
    descriptor, temp_name = tempfile.mkstemp(dir=str(destination.parent), suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, ensure_ascii=False)
        os.replace(temp_name, destination)
    except OSError:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
        raise


def _build_parser() -> argparse.ArgumentParser:
    """
    ----------------------------------------------------------------------
    Purpose:
        Build the command-line parser.

    Inputs:
        None.

    Outputs:
        parser (ArgumentParser): the two subcommands and their options.
    ----------------------------------------------------------------------
    """
    parser = argparse.ArgumentParser(description="Validate a hypothesis register (design-hypothesis skill).")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="verify the register against the protocol rules")
    check.add_argument("register")
    handoff = commands.add_parser("check-handoff", help="verify the register against the hand-off file")
    handoff.add_argument("register")
    handoff.add_argument("handoff")
    handoff.add_argument("--contributions", help="contributions.json, to verify covering quotes verbatim")
    for sub in (check, handoff):
        sub.add_argument("--report", help="also write the JSON report to this path")
        sub.add_argument("--force", action="store_true", help="replace an existing report")
        sub.add_argument("--dry-run", action="store_true", help="write nothing, say what would be written")
    return parser


def main(argv: list[str] | None = None) -> int:
    """
    ----------------------------------------------------------------------
    Purpose:
        Command-line entry point: run one command, print the JSON report on
        stdout and a one-line summary on stderr.

    Inputs:
        argv (list[str] | None): arguments, default sys.argv.

    Outputs:
        exit_code (int): 0 clean, 2 violations, 1 unreadable or unsafe input.
    ----------------------------------------------------------------------
    """
    args = _build_parser().parse_args(argv)
    try:
        config = load_config()
        limit = config["max_input_bytes"]
        inputs = [args.register] + ([args.handoff] if args.command == "check-handoff" else [])
        inputs += [args.contributions] if getattr(args, "contributions", None) else []
        report_real = os.path.normcase(os.path.realpath(args.report)) if args.report else None
        if report_real and any(report_real == os.path.normcase(os.path.realpath(p)) for p in inputs):
            raise InputRefused("refusing --report %s: it is an input file, --force does not allow it" % args.report)
        if args.report and Path(args.report).exists() and not args.force and not args.dry_run:
            raise InputRefused("%s exists, pass --force to replace it" % args.report)
        register = load_json_safe(args.register, limit)
        if args.command == "check":
            violations = check_register(register, config)
        else:
            handoff = load_json_safe(args.handoff, limit)
            contributions = load_json_safe(args.contributions, limit) if args.contributions else None
            violations = check_handoff(register, handoff, config, Path(args.handoff).name, contributions)
        report = {"command": args.command, "ok": not violations, "violations": violations,
                  "counts": {"violations": len(violations)}}
        if args.report:
            _write_report(report, args.report, args.force, args.dry_run)
    except (InputRefused, ValueError, OSError) as error:
        print("validate_register: %s" % error, file=sys.stderr)
        return EXIT_UNREADABLE
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print("validate_register %s: %d violation(s)" % (args.command, len(violations)), file=sys.stderr)
    return EXIT_VIOLATION if violations else EXIT_CLEAN


if __name__ == "__main__":
    sys.exit(main())
