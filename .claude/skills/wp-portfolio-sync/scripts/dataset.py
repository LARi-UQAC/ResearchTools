# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-20

"""
dataset.py - the local record dataset and the fail-closed confidentiality
boundary of wp-portfolio-sync's recurring update mode (spec D-U1, D-U2).

Stage: plan 1. Owns the dataset file format (<data-dir>/dataset/<type>.yaml),
the per-type schema table (dataset_schema.json, data not code, R5/R6), the
public projection built by whitelist, and the anti-leak scan that runs
before any network call. Nothing here touches WordPress and nothing here
refuses over student consent (owner decision 1, 2026-12-20): the tool never
blocks, withdraws or asserts anything about consent.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

import wp_config
import wp_errors
import wp_paths

SCHEMA_NAME = "dataset_schema.json"
DATASET_DIRNAME = "dataset"
@dataclass(frozen=True)
class PrivateValue:
    """One withheld string: its record id, dotted field name and value.
    The value is for the scanner's memory only - no message, log or repr of
    any scan result carries it."""

    record_id: str
    field: str
    value: str

    def __repr__(self) -> str:  # never echo the withheld value
        return "PrivateValue(record_id=%r, field=%r, value=<withheld>)" % (
            self.record_id,
            self.field,
        )


@dataclass(frozen=True)
class Leak:
    """A withheld value found in a text that must not hold it. Carries the
    record id, the field name and which text matched - never the value."""

    record_id: str
    field: str
    location: str


@dataclass(frozen=True)
class ScanResult:
    """leaks: refusals (non-empty means refuse the push). exempt: withheld
    strings shorter than the configured minimum, reported so the exemption
    is never silent (R8)."""

    leaks: list
    exempt: list


_SCHEMA_CACHE: dict | None = None


def load_schema(path=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the per-type schema table, the single whitelist source for every
        renderer type (R5/R6).
    Inputs:
        path (Path or None): explicit schema file, used by tests; defaults to
            dataset_schema.json beside this module.
    Outputs:
        schema (dict): the parsed table with keys control_keys, id_pattern,
            types.
    Raises:
        wp_errors.WpRefusal: the file is missing or invalid JSON (via
            wp_config.load_config's naming), or a required section is absent.
    --------------------------------------------------------------------------
    """
    global _SCHEMA_CACHE
    target = Path(path) if path is not None else Path(__file__).resolve().parent / SCHEMA_NAME
    if path is None and _SCHEMA_CACHE is not None:
        return _SCHEMA_CACHE
    raw = target.read_text(encoding="utf-8")
    try:
        import json as _json

        schema = _json.loads(raw)
    except ValueError as exc:
        raise wp_errors.WpRefusal("%s is not valid JSON: %s" % (target, exc)) from exc
    for section in ("control_keys", "id_pattern", "types"):
        if section not in schema:
            raise wp_errors.WpRefusal("schema %s lacks the section %r" % (target.name, section))
    if path is None:
        _SCHEMA_CACHE = schema
    return schema


def dataset_root(data_dir, override=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Resolve the dataset directory inside the researcher data folder.
    Inputs:
        data_dir (Path): the resolved --data-dir.
        override (str or None): an explicit dataset path; it must resolve
            inside data_dir (R24).
    Outputs:
        root (Path): the dataset directory path (may not exist yet; a
            consumer reports that as a named error, never as an empty
            dataset).
    Raises:
        wp_errors.WpRefusal: the override resolves outside data_dir.
    --------------------------------------------------------------------------
    """
    if override is None:
        return Path(data_dir).resolve() / DATASET_DIRNAME
    return wp_paths.contained_path(data_dir, override)


def load_dataset(data_dir, schema=None, root=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Load every dataset type file, checking each record's top-level keys
        against the schema (an unknown key is a refusal, never a silent drop
        or a silent public field, spec D-U1).
    Inputs:
        data_dir (Path): the resolved researcher data folder.
        schema (dict or None): from load_schema; loaded when omitted.
        root (Path or None): dataset directory override (contained), for
            tests and callers with a custom layout.
    Outputs:
        datasets (dict[str, list[dict]]): type name -> records (only files
            that exist; a type may legitimately be empty).
    Raises:
        wp_errors.WpSyncError: the dataset directory does not exist (a named
            error, not an empty dataset).
        wp_errors.WpRefusal: an unknown type file, a document that is not a
            list, a record that is not a mapping, an invalid or duplicate
            id, or an unknown top-level key (the key is named, its value
            never is).
    --------------------------------------------------------------------------
    """
    schema = schema or load_schema()
    root = Path(root) if root is not None else dataset_root(data_dir)
    if not root.is_dir():
        raise wp_errors.WpSyncError(
            "no dataset directory at %s: run the seeding first (seed_dataset.py)" % root
        )
    id_rx = re.compile(schema["id_pattern"])
    control = set(schema["control_keys"])
    loaded: dict[str, list] = {}
    seen_ids: set[str] = set()
    for file in sorted(root.glob("*.yaml")):
        type_name = file.stem
        if type_name not in schema["types"]:
            raise wp_errors.WpRefusal(
                "unknown type file in the dataset: %s (known: %s)"
                % (file.name, ", ".join(sorted(schema["types"])))
            )
        fields = set(schema["types"][type_name]["required"]) | set(
            schema["types"][type_name]["optional"]
        )
        try:
            documents = yaml.safe_load(file.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise wp_errors.WpSyncError("malformed YAML in %s: %s" % (file.name, exc)) from exc
        if documents is None:
            documents = []
        if not isinstance(documents, list):
            raise wp_errors.WpRefusal("%s: top level must be a list of records" % file.name)
        records = []
        for index, record in enumerate(documents):
            if not isinstance(record, dict):
                raise wp_errors.WpRefusal("%s: record %d is not a mapping" % (file.name, index))
            record_id = record.get("id")
            if not isinstance(record_id, str) or not id_rx.fullmatch(record_id):
                raise wp_errors.WpRefusal(
                    "%s: record %d has an invalid id (must match %s)"
                    % (file.name, index, schema["id_pattern"])
                )
            if record_id in seen_ids:
                raise wp_errors.WpRefusal("%s: duplicate id %r" % (file.name, record_id))
            seen_ids.add(record_id)
            for key in record:
                if key not in fields and key not in control:
                    raise wp_errors.WpRefusal(
                        "%s: record %r has unknown key %r (schema %s)"
                        % (file.name, record_id, key, type_name)
                    )
            records.append(record)
        loaded[type_name] = records
    return loaded


def _public_default(record, entry_type, schema):
    """Publish default when the record carries no explicit publish key (R3:
    the schema decides, never a code literal)."""
    declared = schema["types"][entry_type].get("default_publish")
    if declared is None:
        raise wp_errors.WpRefusal(
            "schema type %r declares no default_publish" % entry_type
        )
    value = record.get("publish", declared)
    if not isinstance(value, bool):
        raise wp_errors.WpRefusal("'publish' on record %r must be true or false" % record.get("id"))
    return value


def _prune_private(value, private):
    """Drop the keys marked private (True = the whole key, a nested mapping
    = selective), mirroring the private structure; values stay, the keys go."""
    if isinstance(value, list):
        if isinstance(private, dict):
            return [_prune_private(item, private) for item in value]
        return value
    if isinstance(value, dict):
        kept = {}
        for key, sub in value.items():
            if key not in private:
                kept[key] = sub
            elif private[key] is not True and isinstance(private[key], dict):
                kept[key] = _prune_private(sub, private[key])
        return kept
    return value


def public_projection(record, entry_type, schema=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the public view of one record: only whitelisted fields, with
        private-marked keys structurally removed (spec D-U2 depth 1: private
        data is absent from what renderers receive, not filtered late).
    Inputs:
        record (dict): one dataset record.
        entry_type (str): a schema type name.
        schema (dict or None): from load_schema; loaded when omitted.
    Outputs:
        (dict | None): the projected record (no control keys); None when the
        record is withheld (publish false, per record or per schema default).
        Consent NEVER gates (owner decision 1).
    Raises:
        wp_errors.WpRefusal: unknown entry_type (naming it), or a publish
            value that is not a boolean.
    --------------------------------------------------------------------------
    """
    schema = schema or load_schema()
    if entry_type not in schema["types"]:
        raise wp_errors.WpRefusal("unknown dataset type %r (known: %s)" % (entry_type, ", ".join(sorted(schema["types"]))))
    if not _public_default(record, entry_type, schema):
        return None
    fields = set(schema["types"][entry_type]["required"]) | set(
        schema["types"][entry_type]["optional"]
    )
    nested = schema["types"][entry_type].get("nested") or {}
    private = record.get("private") or {}
    projected = {}
    for key in fields:
        if key not in record:
            continue
        if private.get(key) is True:
            continue
        value = record[key]
        marker = private.get(key)
        if isinstance(marker, dict):
            value = _prune_private(value, marker)
        elif key in nested:
            keep = set(nested[key]["required"]) | set(nested[key]["optional"])
            if isinstance(value, list):
                value = [{k: v for k, v in item.items() if k in keep} for item in value]
            elif isinstance(value, dict):
                value = {k: v for k, v in value.items() if k in keep}
        projected[key] = value
    return projected


def private_values(datasets, schema=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Enumerate every withheld string in a loaded dataset: every field of a
        withheld record (publish false, explicit or by the type default), and
        every private-marked field's value of a published record, with the
        dotted path mirroring the record's shape (sources[0].organisme).
    Inputs:
        datasets (dict[str, list[dict]]): from load_dataset.
        schema (dict or None): from load_schema; loaded when omitted.
    Outputs:
        (list[PrivateValue]): one per withheld non-blank string.
    Raises:
        wp_errors.WpRefusal: a selective private marker names a key absent
            from the record's structure at that path (data drift is stated,
            never silently unanswered, R8).
    --------------------------------------------------------------------------
    """
    schema = schema or load_schema()
    control = schema["control_keys"]
    out: list = []

    def collect(value, path, record_id):
        """Append every string at or below value, paths mirroring the shape."""
        if isinstance(value, dict):
            for key, sub in value.items():
                collect(sub, "%s.%s" % (path, key) if path else key, record_id)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                collect(item, "%s[%d]" % (path, index), record_id)
        elif isinstance(value, str) and value.strip():
            out.append(PrivateValue(record_id=record_id, field=path, value=value))

    def collect_marked(value, marker, path, record_id):
        """Follow a selective private mapping through value's shape, collecting
        every leaf the marker marks true. Returns how many marks matched."""
        matched = 0
        if isinstance(value, list):
            for index, item in enumerate(value):
                matched += collect_marked(
                    item, marker, "%s[%d]" % (path, index), record_id
                )
            return matched
        if isinstance(value, dict):
            for key, mark in marker.items():
                if key not in value:
                    raise wp_errors.WpRefusal(
                        "record %r marks private key %r absent at %s"
                        % (record_id, key, path or "(top)")
                    )
                sub_path = "%s.%s" % (path, key) if path else key
                if mark is True:
                    collect(value[key], sub_path, record_id)
                    matched += 1
                elif isinstance(mark, dict):
                    matched += collect_marked(value[key], mark, sub_path, record_id)
            return matched
        # A leaf value marked by a parent that said true was handled above;
        # reaching here means a mapping marker met a scalar: drift.
        raise wp_errors.WpRefusal(
            "record %r: private marker at %s is a mapping but the value is %s"
            % (record_id, path, type(value).__name__)
        )

    for entry_type, records in datasets.items():
        publishes_by_default = schema["types"][entry_type]["default_publish"]
        for record in records:
            record_id = str(record.get("id"))
            if not record.get("publish", publishes_by_default):
                collect(
                    {key: value for key, value in record.items() if key not in control},
                    "",
                    record_id,
                )
                continue
            private = record.get("private") or {}
            for key, mark in private.items():
                if key not in record:
                    raise wp_errors.WpRefusal(
                        "record %r marks private key %r the record does not carry"
                        % (record_id, key)
                    )
                if mark is True:
                    collect(record[key], key, record_id)
                elif isinstance(mark, dict):
                    collect_marked(record[key], mark, key, record_id)
                else:
                    raise wp_errors.WpRefusal(
                        "record %r: private.%s must be true or a mapping, got %r"
                        % (record_id, key, mark)
                    )
    return out


def scan_minimum(config_path=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the anti-leak scan's minimum matched-string length from
        wp-sync-config.json (leak_scan.min_string_length; R0/R3).
    Inputs:
        config_path (Path or None): explicit config, for tests; defaults to
            wp-sync-config.json beside this module.
    Outputs:
        minimum (int): values with a normalised length below it are exempt
            from the scan (they stay withheld structurally by the
            projection), reported as exempt, never silently skipped (R8).
    Raises:
        wp_errors.WpRefusal: the key is absent, has no provenance, or its
            value is not a positive int.
    --------------------------------------------------------------------------
    """
    config = wp_config.load_config(config_path)
    value = wp_config.config_value(config, "leak_scan.min_string_length", "wp-sync-config.json")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise wp_errors.WpRefusal(
            "config key 'leak_scan.min_string_length' must be a positive int"
        )
    return value


def _normalize(text):
    """case-fold, strip accents, drop everything but letters and digits -
    the shape a leaked value is searched in (spec D-U2 depth 2)."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return "".join(ch for ch in stripped.lower() if ch.isalnum())


def scan(texts, datasets, minimum, schema=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Search every withheld value in the given texts, normalised both
        ways. Values shorter than minimum are exempt from the search but
        reported (the exemption is stated, never silent).
    Inputs:
        texts (dict[str, str]): name -> text (rendered HTML, preview text,
            JSON report; the name appears in a Leak as location).
        datasets (dict[str, list[dict]]): from load_dataset.
        minimum (int): from scan_minimum.
        schema (dict or None): from load_schema.
    Outputs:
        (ScanResult): leaks (may be empty) and exempt (PrivateValue list).
    Raises:
        nothing by design; refusals arrive as a non-empty leaks list.
    --------------------------------------------------------------------------
    """
    needles = {}
    result = ScanResult(leaks=[], exempt=[])
    for item in private_values(datasets, schema):
        normalized = _normalize(item.value)
        if len(normalized) < minimum:
            result.exempt.append(item)
        else:
            needles.setdefault(normalized, item)
    normalized_texts = {name: _normalize(body) for name, body in texts.items()}
    for normalized, item in needles.items():
        for name, hay in normalized_texts.items():
            if normalized in hay:
                result.leaks.append(Leak(record_id=item.record_id, field=item.field, location=name))
    return result


def scan_for_leaks(texts, datasets, minimum, schema=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Convenience over scan() for callers that only need the refusals.
    Inputs:
        texts (dict[str, str]): name -> text.
        datasets (dict[str, list[dict]]): from load_dataset.
        minimum (int): from scan_minimum.
        schema (dict or None): from load_schema.
    Outputs:
        (list[Leak]): the leaks; empty means clean.
    --------------------------------------------------------------------------
    """
    return scan(texts, datasets, minimum, schema).leaks


def require_no_leaks(texts, datasets, minimum, schema=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        The gate: refuse (exit 2) when any withheld value appears in any
        text, naming record id, field and text - never the value (spec
        D-U2 depth 4).
    Inputs:
        texts (dict[str, str]): name -> text.
        datasets (dict[str, list[dict]]): from load_dataset.
        minimum (int): from scan_minimum.
        schema (dict or None): from load_schema.
    Outputs:
        none when clean.
    Raises:
        wp_errors.WpRefusal: one refusal naming every leak as
            id:field@location; no withheld value appears in the message.
    --------------------------------------------------------------------------
    """
    found = scan_for_leaks(texts, datasets, minimum, schema)
    if found:
        detail = "; ".join("%s:%s in %s" % (lk.record_id, lk.field, lk.location) for lk in found)
        raise wp_errors.WpRefusal(
            "withheld data appeared in output (refusing, values never echoed): %s" % detail
        )
