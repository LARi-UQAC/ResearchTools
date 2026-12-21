# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-21

"""
update_entry.py - the recurring-update CLI for one record of one type
(spec D-U3, plan 2). add, update, retire, publish and unpublish write only
dataset/<type>.yaml inside the researcher's data dir; validation is
schema-driven (dataset_schema.json), and publishing stays with
preview.py / push_wp.py. In update mode there is NO per-step approval (owner
decision 3, 2026-12-20): the caller chains write, preview, dry-run and push.
Nothing here opens a network connection or reads a clock (R19): a retire
date is given with --date.

Every refusal names the FIELD and never echoes a withheld value, the rule
plan 1 set for load and scan (spec D-U2 depth 4). Exit codes keep the skill
contract: 0 success, 2 refusal by design, 1 failure (R12).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

import dataset
import wp_errors
import wp_paths
# error_report (the skill's machine-readable failure shape, L7) is a dict
# builder, no I/O; configure_streams is NOT used here: main() reconfigures
# the REAL stdio itself - wrapping it around the StringIO of a redirected
# --json run would reconfigure the capture buffer, not the console.
from wp_common import atomic_write_text, error_report


# Date grammars as DATA-shaped constants, not thresholds (R0). The field
# dates keep the renderer's loose grammar (cihr.json carries "2024/5" and
# "2025/5"), with the month bounded so "2024-13" is refused; the CONTROL
# dates are strict zero-padded ISO, because an unquoted control date is the
# YAML 1.1 boolean-key hazard R35 round 2 named (N3).
# fullmatch, not match: a bare match would let "2027-12" stop at the "1" of
# the month (the alternation backtracks only when full consumption is asked).
_MONTH_RE = re.compile(r"\d{4}[/-](0?[1-9]|1[0-2])")
_DAY_RE = re.compile(r"\d{4}[/-](0?[1-9]|1[0-2])[/-](0?[1-9]|[12]\d|3[01])")
_CONTROL_DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")


def _date_ok(value: Any, shape: str) -> bool:
    """True when value satisfies a schema date shape: month, month-or-blank,
    day, day-or-blank. Blank is "" or None. Non-strings are never valid."""
    if shape.endswith("-or-blank") and (value is None or value == ""):
        return True
    if not isinstance(value, str):
        return False
    base = shape.replace("-or-blank", "")
    if base == "month":
        return bool(_MONTH_RE.fullmatch(value))
    if base == "day":
        return bool(_DAY_RE.fullmatch(value))
    return False


def _discriminator(name: str, spec: dict, record: dict) -> "str | None":
    """The status/subkey field's value, or None when the field is absent or
    not a known discriminator (a status refusal is raised by the caller)."""
    field = spec.get("status_field")
    if not field:
        return None
    return record.get(field)


def validate_record(record: dict, entry_type: str, schema: "dict | None" = None) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        Validate one record against its type's schema table: id slug, the
        required fields, allowed statuses (and the per-status required
        fields only when the status is itself known), the date shapes, the
        nested item keys, the control structures and unknown keys. Empty
        list means valid. This is the CLI's gate BEFORE any dataset write;
        load_dataset keeps enforcing the same shape at read, so a hand edit
        that slipped in is still caught on the next load (defence in depth).
    Inputs:
        record (dict): the candidate record.
        entry_type (str): one of the five shipped types; an unknown type is
            a refusal raised, not a returned problem.
        schema (dict or None): from load_schema; loaded when omitted.
    Outputs:
        problems (list[str]): one per issue, each naming the FIELD (a path
            like "sources[0].guichet" or "retired.on"), never a value.
    Raises:
        wp_errors.WpRefusal: entry_type is not a known type (a configuration
            error, not a data-validation result).
    --------------------------------------------------------------------------
    """
    schema = schema or dataset.load_schema()
    if entry_type not in schema["types"]:
        raise wp_errors.WpRefusal(
            "unknown entry type %r (known: %s)"
            % (entry_type, ", ".join(sorted(schema["types"])))
        )
    problems: list = []
    if not isinstance(record, dict):
        return ["record must be a mapping, got %s" % type(record).__name__]

    spec = schema["types"][entry_type]
    control = set(schema["control_keys"])
    known = set(spec["required"]) | set(spec["optional"])

    rid = record.get("id")
    if isinstance(rid, str) and not re.match(schema["id_pattern"], rid):
        problems.append("id: not a valid slug")

    for field in spec["required"]:
        if field not in record:
            problems.append("%s: required field missing" % field)

    for key in record:
        if key not in known and key not in control:
            problems.append("%s: unknown key" % key)

    field = spec.get("status_field")
    allowed = spec.get("allowed_statuses")
    disc = _discriminator(entry_type, spec, record)
    status_known = False
    if field:
        if disc is None:
            problems.append("%s: required status field missing" % field)
        elif not isinstance(disc, str):
            problems.append("%s: status must be a string" % field)
        elif allowed is not None and disc not in allowed:
            problems.append("%s: status not allowed" % field)
        else:
            status_known = True

    per_type = spec.get("required_by_type") or spec.get("required_by_subkey")
    if per_type and status_known and disc in per_type:
        for req in per_type[disc]:
            if req not in record:
                problems.append("%s: required for this status but missing" % req)

    for df, shape in (spec.get("date_fields") or {}).items():
        if df in record and not _date_ok(record[df], shape):
            problems.append("%s: date shape invalid" % df)

    for nk, table in (spec.get("nested") or {}).items():
        if nk not in record:
            continue
        keep = set(table["required"]) | set(table["optional"])
        value = record[nk]
        if isinstance(value, list):
            for index, item in enumerate(value):
                if not isinstance(item, dict):
                    problems.append("%s[%d]: not a mapping" % (nk, index))
                    continue
                for sub in item:
                    if sub not in keep:
                        problems.append("%s[%d].%s: unknown key" % (nk, index, sub))
        elif isinstance(value, dict):
            for sub in value:
                if sub not in keep:
                    problems.append("%s.%s: unknown key" % (nk, sub))

    problems.extend(_control_problems(record, schema))
    return problems


def _control_problems(record: dict, schema: dict) -> list:
    """Shape of the two date-bearing control blocks and the strict bool of
    publish/retired/consent flags. Names paths only (spec D-U1)."""
    problems: list = []
    control_dates = schema.get("control_dates", {})

    if "publish" in record and not isinstance(record["publish"], bool):
        problems.append("publish: must be a bool")

    if "retired" in record:
        ret = record["retired"]
        if not isinstance(ret, dict):
            problems.append("retired: must be a mapping")
        else:
            for k in ret:
                if k != "on":
                    problems.append("retired.%s: unknown key" % k)
            on = ret.get("on")
            if on is not None and not (isinstance(on, str) and _CONTROL_DAY_RE.match(on)):
                problems.append("retired.on: date must be YYYY-MM-DD")

    if "consent" in record:
        con = record["consent"]
        if not isinstance(con, dict):
            problems.append("consent: must be a mapping")
        else:
            allowed = {"given", "date", "source"}
            for k in con:
                if k not in allowed:
                    problems.append("consent.%s: unknown key" % k)
            if "given" in con and not isinstance(con["given"], bool):
                problems.append("consent.given: must be a bool")
            shape = control_dates.get("consent.date")
            if shape and con.get("date") is not None and not _date_ok(con["date"], shape):
                problems.append("consent.date: date shape invalid")
    return problems


def _type_file(data_dir: Path, entry_type: str) -> Path:
    return dataset.dataset_root(data_dir) / ("%s.yaml" % entry_type)


def _read_records(path: Path) -> list:
    if not path.is_file():
        return []
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, OSError, UnicodeDecodeError) as exc:
        raise wp_errors.WpRefusal(
            "dataset file not readable: %s (%s)" % (path.name, type(exc).__name__))
    return doc if isinstance(doc, list) else []


def _all_ids(data_dir: Path, skip_type: "str | None") -> set:
    """ids across every type file (D-U1: a slug is never reused)."""
    root = dataset.dataset_root(data_dir)
    ids: set = set()
    for f in root.glob("*.yaml"):
        if f.stem == skip_type:
            continue
        for rec in _read_records(f):
            if isinstance(rec, dict) and isinstance(rec.get("id"), str):
                ids.add(rec["id"])
    return ids


def _dump_records(records: list) -> str:
    return yaml.safe_dump(records, allow_unicode=True, sort_keys=False, width=1000)


def _resolve_record_path(data_dir: Path, raw: str) -> Path:
    return wp_paths.contained_path(data_dir, raw)


def _load_record_file(path: Path) -> dict:
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, OSError, UnicodeDecodeError) as exc:
        raise wp_errors.WpRefusal(
            "record file not readable: %s (%s)" % (path.name, type(exc).__name__))
    if not isinstance(doc, dict):
        raise wp_errors.WpRefusal("record file must hold one mapping: %s" % path.name)
    return doc


def apply_operation(op: str, entry_type: str, data_dir: Path, *, record: "dict | None" = None,
                    target_id: "str | None" = None, date: "str | None" = None) -> tuple:
    """
    --------------------------------------------------------------------------
    Purpose:
        Compute the new record list and the changed id for one operation,
        WITHOUT writing. Shared by --dry-run and the real write so what the
        report shows is exactly what would land. Validates the result (the
        whole file, so a merge cannot produce an invalid record).
    Inputs:
        op (str): add | update | retire | publish | unpublish.
        entry_type (str): the dataset type.
        data_dir (Path): resolved data dir.
        record (dict or None): the incoming record (add/update).
        target_id (str or None): the record to change (retire/publish/unpublish).
        date (str or None): a full YYYY-MM-DD for retire.
    Outputs:
        (records, changed_id, note): the new list to write, the id touched,
        and a human note for the report.
    Raises:
        wp_errors.WpRefusal: validation, a duplicate id, an unknown id, or a
            bad retire date - each names a field or id, never a value.
    --------------------------------------------------------------------------
    """
    path = _type_file(data_dir, entry_type)
    records = _read_records(path)
    by_id = {r.get("id"): r for r in records if isinstance(r, dict)}

    if op == "add":
        if not isinstance(record, dict):
            raise wp_errors.WpRefusal("add needs a record")
        _validate_or_raise(record, entry_type)
        rid = record.get("id")
        if rid in by_id or rid in _all_ids(data_dir, entry_type):
            raise wp_errors.WpRefusal("id already in use: %s" % rid)
        return records + [record], rid, "added"

    if op == "update":
        if not isinstance(record, dict):
            raise wp_errors.WpRefusal("update needs a record")
        rid = record.get("id")
        if rid not in by_id:
            raise wp_errors.WpRefusal("no %s record with id: %s" % (entry_type, rid))
        merged = dict(by_id[rid])
        merged.update(record)
        merged["id"] = rid  # an update never moves an id
        _validate_or_raise(merged, entry_type)
        new = [merged if r.get("id") == rid else r for r in records]
        return new, rid, "updated"

    if op not in ("retire", "publish", "unpublish"):
        raise wp_errors.WpRefusal("unknown operation: %s" % op)
    if target_id is None:
        raise wp_errors.WpRefusal("--id is required for %s" % op)
    if target_id not in by_id:
        raise wp_errors.WpRefusal("no %s record with id: %s" % (entry_type, target_id))
    changed = dict(by_id[target_id])
    if op == "retire":
        if not (isinstance(date, str) and _CONTROL_DAY_RE.match(date)):
            raise wp_errors.WpRefusal("retire needs --date YYYY-MM-DD")
        changed["publish"] = False
        changed["retired"] = {"on": date}
    elif op == "publish":
        changed["publish"] = True
    else:
        changed["publish"] = False
    _validate_or_raise(changed, entry_type)
    new = [changed if r.get("id") == target_id else r for r in records]
    note = {"retire": "retired", "publish": "published", "unpublish": "unpublished"}[op]
    return new, target_id, note


def _validate_or_raise(record: dict, entry_type: str) -> None:
    problems = validate_record(record, entry_type)
    if problems:
        raise wp_errors.WpRefusal("; ".join(problems))


def _report(args, op, entry_type, changed_id, count, note) -> None:
    if args.json:
        print(json.dumps({"operation": op, "type": entry_type, "id": changed_id,
                          "result": note, "records": count}, ensure_ascii=False))
    else:
        print("%s %s: %s (%s records now in %s.yaml)"
              % (note, entry_type, changed_id, count, entry_type))


def main(argv=None) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Command-line entry point for the five dataset operations. A real
        write needs --yes; --dry-run computes and reports the result,
        writing nothing (R16). Refusals print REFUS and exit 2, other errors
        ERREUR and exit 1 (R12), with --json emitting the skill's {error,
        exit_code} shape (L7).
    Inputs:
        argv (list[str] or None): CLI arguments; None reads sys.argv.
    Outputs:
        exit_code (int): 0 written or dry-run reported, 2 refusal, 1 failure.
    --------------------------------------------------------------------------
    """
    for _stream in (sys.stdout, sys.stderr):   # the real stdio, once
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError, LookupError):
                pass
    parser = argparse.ArgumentParser(
        description="Add/update/retire/(un)publish one dataset record. No network.")
    parser.add_argument("operation", choices=["add", "update", "retire", "publish", "unpublish"])
    parser.add_argument("--type", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--record")
    parser.add_argument("--id", dest="target_id")
    parser.add_argument("--date")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    def _fail(message: str, code: int) -> int:
        print("REFUS: %s" % message if code == 2 else "ERREUR: %s" % message, file=sys.stderr)
        if args.json:
            print(json.dumps(error_report(message, code), ensure_ascii=False))
        return code

    try:
        op = args.operation
        if (op in ("add", "update")) and not args.record:
            raise wp_errors.WpRefusal("--record is required for %s" % op)
        data_dir = wp_paths.resolve_data_dir(args.data_dir)
        schema = dataset.load_schema()
        if args.type not in schema["types"]:
            raise wp_errors.WpRefusal(
                "unknown entry type %r (known: %s)"
                % (args.type, ", ".join(sorted(schema["types"]))))
        record = None
        if args.record:
            record = _load_record_file(_resolve_record_path(data_dir, args.record))
        if not args.dry_run and not args.yes:
            raise wp_errors.WpRefusal("a real write needs --yes (or --dry-run to preview)")
        records, changed_id, note = apply_operation(
            op, args.type, data_dir, record=record, target_id=args.target_id, date=args.date)
        if args.dry_run:
            _report(args, op, args.type, changed_id, len(records), note + " (dry-run, nothing written)")
            return 0
        target = _type_file(data_dir, args.type)
        # add may create the type's first record, and the first add of the
        # dataset its directory (seeding writes it too; D-U1 layout)
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(target, _dump_records(records))
        _report(args, op, args.type, changed_id, len(records), note)
        return 0
    except wp_errors.WpRefusal as exc:
        return _fail(str(exc), wp_errors.exit_code_for(exc))
    except Exception as exc:  # a genuine failure, not a refusal by design (R12)
        return _fail("%s: %s" % (type(exc).__name__, exc), 1)


if __name__ == "__main__":
    sys.exit(main())