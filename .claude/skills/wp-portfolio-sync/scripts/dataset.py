# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-20

"""
dataset.py - the local record dataset and the fail-closed confidentiality
boundary of wp-portfolio-sync's recurring update mode (spec D-U1, D-U2).

Stage: plan 1, corrected by the R35 review of 2026-12-20 (findings F1-F9).
Owns the dataset file format (<data-dir>/dataset/<type>.yaml), the per-type
schema table (dataset_schema.json, data not code, R5/R6), the public
projection built by whitelist, and the anti-leak scan that runs before any
network call. Nothing here touches WordPress and nothing here refuses over
student consent (owner decision 1, 2026-12-20): the tool never blocks,
withdraws or asserts anything about consent.
"""
from __future__ import annotations

import hashlib
import html as _html
import json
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
_UNESCAPE_MAX_PASSES = 3  # bound of the fixed-point loop above (R0 exception:
# a loop-freedom guard, not a threshold; the data threshold is in config)
# keys of a WITHHELD record whose payload still enters the scan needles
# (their content is not published by definition); only these three are
# never needles: the id appears legitimately in leak reports, publish and
# private are control booleans/maps. consent and retired DO enter (F5).
_NEVER_NEEDLE_KEYS = ("id", "publish", "private")


@dataclass(frozen=True)
class PrivateValue:
    """One withheld string: its record id, dotted field name and value.
    The value is for the scanner's memory only - no message, log or repr of
    any scan result carries it. Use describe() for anything report-bound."""

    record_id: str
    field: str
    value: str

    def describe(self) -> str:
        """Report-safe identity of this withheld value: 'id:field', never
        the value. THE safe way to reference a PrivateValue in a report."""
        return "%s:%s" % (self.record_id, self.field)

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

    def describe(self) -> str:
        """Human/report form of this leak: 'id:field in location', never a
        value."""
        return "%s:%s in %s" % (self.record_id, self.field, self.location)


@dataclass(frozen=True)
class ScanResult:
    """leaks: refusals (non-empty means refuse the push). exempt: withheld
    strings shorter than the configured minimum, reported so the exemption
    is never silent (R8). A caller that must REPORT exemptions (the update
    mode's JSON, spec D-U2 depth 2) uses scan(), not require_no_leaks()."""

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
            dataset_schema.json beside this module (cached).
    Outputs:
        schema (dict): the parsed table with keys control_keys, id_pattern,
            types.
    Raises:
        wp_errors.WpRefusal: the file is missing or unreadable (named), is
            not valid JSON, or lacks a required section.
    --------------------------------------------------------------------------
    """
    global _SCHEMA_CACHE
    target = Path(path) if path is not None else Path(__file__).resolve().parent / SCHEMA_NAME
    if path is None and _SCHEMA_CACHE is not None:
        return _SCHEMA_CACHE
    try:
        raw = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise wp_errors.WpRefusal("dataset schema not readable: %s (%s)" % (target, type(exc).__name__)) from exc
    try:
        schema = json.loads(raw)
    except ValueError as exc:
        raise wp_errors.WpRefusal("dataset schema is not valid JSON: %s (%s)" % (target, exc)) from exc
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
            dataset). load_dataset's root= parameter takes ONLY a path this
            function produced; a CLI never wires raw input to root=.
    Raises:
        wp_errors.WpRefusal: the override resolves outside data_dir.
    --------------------------------------------------------------------------
    """
    if override is None:
        return Path(data_dir).resolve() / DATASET_DIRNAME
    return wp_paths.contained_path(data_dir, override)


def _fields_of(entry_type, schema):
    spec = schema["types"][entry_type]
    return set(spec["required"]) | set(spec["optional"])


def _check_private_markers(record, schema):
    """Shared marker contract for BOTH layers (projection and scan, F2):
    every private marker is true or a mapping (a 1, a string or anything
    else is a refusal naming the field and the marker's TYPE, never its
    content), and every marked key exists on the record. Returns nothing."""
    private = record.get("private")
    if private is None:
        return
    if not isinstance(private, dict):
        raise wp_errors.WpRefusal(
            "record %r: 'private' must be a mapping, got %s"
            % (record.get("id"), type(private).__name__)
        )
    for key, marker in private.items():
        if marker is not True and not isinstance(marker, dict):
            raise wp_errors.WpRefusal(
                "record %r: private.%s must be true or a mapping, got %s"
                % (record.get("id"), key, type(marker).__name__)
            )
        if key not in record:
            raise wp_errors.WpRefusal(
                "record %r marks private key %r the record does not carry"
                % (record.get("id"), key)
            )


def _check_nested_keys(record, entry_type, schema):
    """Load-time validation (F1, the nested analogue of the unknown
    top-level key rule): every item of a nested-list field, and every dict-
    valued nested field, carries only keys its nested table knows. A nested
    key the schema does not know is refused by name - it must neither
    silently drop nor silently become public."""
    nested = schema["types"][entry_type].get("nested") or {}
    for key, table in nested.items():
        if key not in record:
            continue
        keep = set(table["required"]) | set(table["optional"])
        value = record[key]
        if isinstance(value, list):
            for index, item in enumerate(value):
                # N1 (R35 round 2): the ITEM's shape is validated too - a
                # non-mapping item loads clean then crashes the projection
                # and the renderer with a bare AttributeError naming
                # nothing. Keys only in the message (record id, field,
                # index): a scalar item's own text must not echo.
                if not isinstance(item, dict):
                    raise wp_errors.WpRefusal(
                        "record %r: %s[%d] is not a mapping (got %s)"
                        % (record.get("id"), key, index, type(item).__name__)
                    )
                for sub in item:
                    if sub not in keep:
                        raise wp_errors.WpRefusal(
                            "record %r: %s[%d] has unknown key %r (schema %s)"
                            % (record.get("id"), key, index, sub, entry_type)
                        )
        elif isinstance(value, dict):
            for sub in value:
                if sub not in keep:
                    raise wp_errors.WpRefusal(
                        "record %r: %s has unknown key %r (schema %s)"
                        % (record.get("id"), key, sub, entry_type)
                    )
        else:
            # A scalar under a nested key is a refusal here too (N1): it
            # would pass the whitelist untouched and die deeper. Deeper
            # nesting of dict sub-values is NOT validated recursively
            # (N4): no shipped table nests that deep, and the projection's
            # whitelist trims unknown keys one level below regardless.
            raise wp_errors.WpRefusal(
                "record %r: %s must be a list of mappings or a mapping, got %s"
                % (record.get("id"), key, type(value).__name__)
            )


def _publishes(record, entry_type, schema):
    """The single bool-strict publish reading shared by both layers (F7):
    an explicit non-bool publish is a refusal, and the type default applies
    only when the key is absent (R3: the schema decides, never a literal)."""
    default = schema["types"][entry_type].get("default_publish")
    if default is None:
        raise wp_errors.WpRefusal("schema type %r declares no default_publish" % entry_type)
    value = record.get("publish", default)
    if not isinstance(value, bool):
        raise wp_errors.WpRefusal(
            "'publish' on record %r must be true or false, got %s"
            % (record.get("id"), type(value).__name__)
        )
    return value


def load_dataset(data_dir, schema=None, root=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Load every dataset type file, checking each record's top-level keys
        and nested item keys against the schema (unknown keys are refusals,
        never a silent drop or a silent public field, spec D-U1, F1).
    Inputs:
        data_dir (Path): the resolved researcher data folder.
        schema (dict or None): from load_schema; loaded when omitted.
        root (Path or None): ONLY a dataset_root() result (contained, R24);
            for tests and callers with a custom layout.
    Outputs:
        datasets (dict[str, list[dict]]): type name -> records (only files
            that exist; a type may legitimately be empty).
    Raises:
        wp_errors.WpSyncError: the dataset directory does not exist (a named
            error, not an empty dataset), or a file cannot be read or is
            malformed YAML (the message names the file and position but
            echoes NO file content, F4).
        wp_errors.WpRefusal: an unknown type file, a document that is not a
            list, a record that is not a mapping, an invalid or duplicate
            id (across ALL types), an unknown top-level or nested key, or a
            malformed private marker (keys named, values never).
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
        entry_type = file.stem
        if entry_type not in schema["types"]:
            raise wp_errors.WpRefusal(
                "unknown type file in the dataset: %s (known: %s)"
                % (file.name, ", ".join(sorted(schema["types"])))
            )
        fields = _fields_of(entry_type, schema)
        try:
            text = file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise wp_errors.WpSyncError(
                "cannot read dataset file %s (%s)" % (file.name, type(exc).__name__)
            ) from exc
        try:
            documents = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            mark = getattr(exc, "problem_mark", None)
            where = " (line %d, column %d)" % (mark.line + 1, mark.column + 1) if mark else ""
            raise wp_errors.WpSyncError("malformed YAML in %s%s" % (file.name, where)) from exc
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
                        % (file.name, record_id, key, entry_type)
                    )
            _check_nested_keys(record, entry_type, schema)
            _check_private_markers(record, schema)
            _publishes(record, entry_type, schema)
            records.append(record)
        loaded[entry_type] = records
    return loaded


def _prune_private(value, marker, field, record_id):
    """Drop the keys marked private (True = the whole key, a nested mapping
    = selective). A marker naming a key absent from this item is drift,
    refused not ignored; a list applies the marker to every item."""
    if isinstance(value, list):
        return [_prune_private(item, marker, field, record_id) for item in value]
    if isinstance(value, dict):
        if not isinstance(marker, dict):
            raise wp_errors.WpRefusal(
                "record %r: private marker at %s is %s but the value is a mapping"
                % (record_id, field, type(marker).__name__)
            )
        kept = {}
        for key, sub in value.items():
            if key not in marker:
                kept[key] = sub
            elif marker[key] is True:
                continue
            else:
                kept[key] = _prune_private(sub, marker[key], "%s.%s" % (field, key), record_id)
        missing = set(marker) - set(value)
        if missing:
            raise wp_errors.WpRefusal(
                "record %r: private.%s marks key(s) %s absent from the item"
                % (record_id, field, ", ".join(sorted(missing)))
            )
        return kept
    raise wp_errors.WpRefusal(
        "record %r: private marker at %s is a mapping but the value is %s"
        % (record_id, field, type(value).__name__)
    )


def public_projection(record, entry_type, schema=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the public view of one record: only whitelisted fields, with
        private-marked keys structurally removed, then the nested whitelist
        applied to whatever survives (spec D-U2 depth 1: private data is
        absent from what renderers receive, not filtered late; F1/F2 make
        this layer fail CLOSED, alone).
    Inputs:
        record (dict): one dataset record.
        entry_type (str): a schema type name.
        schema (dict or None): from load_schema; loaded when omitted.
    Outputs:
        (dict | None): the projected record (no control keys); None when the
        record is withheld (publish false, explicit or by the type default).
        Consent NEVER gates (owner decision 1).
    Raises:
        wp_errors.WpRefusal: unknown entry_type, a non-bool publish, a
            malformed or drifting private marker (F2, shared contract with
            the scan layer), or a non-mapping nested value under a selective
            marker. Messages name keys and types, never values.
    --------------------------------------------------------------------------
    """
    schema = schema or load_schema()
    if entry_type not in schema["types"]:
        raise wp_errors.WpRefusal(
            "unknown dataset type %r (known: %s)" % (entry_type, ", ".join(sorted(schema["types"])))
        )
    if not _publishes(record, entry_type, schema):
        return None
    _check_private_markers(record, schema)
    fields = _fields_of(entry_type, schema)
    nested = schema["types"][entry_type].get("nested") or {}
    private = record.get("private") or {}
    record_id = str(record.get("id"))
    projected = {}
    for key in fields:
        if key not in record:
            continue
        marker = private.get(key)
        value = record[key]
        if marker is True:
            continue
        if isinstance(marker, dict):
            value = _prune_private(value, marker, key, record_id)
        if key in nested:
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
        Enumerate every withheld string in a loaded dataset: every field of
        a withheld record INCLUDING its consent and retired payloads (F5 -
        only id/publish/private are not needles), and every private-marked
        field's value of a published record, with the dotted path mirroring
        the record's shape (sources[0].organisme). Non-string scalars are
        coerced (F8): an unquoted amount is still a withheld value.
    Inputs:
        datasets (dict[str, list[dict]]): from load_dataset.
        schema (dict or None): from load_schema; loaded when omitted.
    Outputs:
        (list[PrivateValue]): one per withheld non-blank string.
    Raises:
        wp_errors.WpRefusal: a non-bool publish (shared F7 contract), or a
            malformed/drifting private marker (shared F2 contract).
    --------------------------------------------------------------------------
    """
    schema = schema or load_schema()
    out: list = []

    def collect(value, path, record_id):
        """Append every non-blank string at or below value, paths mirroring
        the shape; scalars coerce to str (F8), bools and None contribute
        nothing."""
        if isinstance(value, dict):
            for key, sub in value.items():
                collect(sub, "%s.%s" % (path, key) if path else key, record_id)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                collect(item, "%s[%d]" % (path, index), record_id)
        elif isinstance(value, bool) or value is None:
            return
        else:
            text = value if isinstance(value, str) else str(value)
            if text.strip():
                out.append(PrivateValue(record_id=record_id, field=path, value=text))

    for entry_type, records in datasets.items():
        for record in records:
            record_id = str(record.get("id"))
            if not _publishes(record, entry_type, schema):
                collect(
                    {key: value for key, value in record.items() if key not in _NEVER_NEEDLE_KEYS},
                    "",
                    record_id,
                )
                continue
            _check_private_markers(record, schema)
            private = record.get("private") or {}
            for key, marker in private.items():
                if marker is True:
                    collect(record[key], key, record_id)
                else:
                    # The scan walks the MARKER against the original record
                    # (the exact inverse coverage of _prune_private's kept
                    # view, F1's shared root).
                    _collect_marked(record[key], marker, key, record_id, collect)
    return out


def _collect_marked(value, marker, path, record_id, sink):
    """Follow a selective private mapping through value's shape and send
    every marked leaf to sink(value, path, record_id) - the exact inverse
    coverage of _prune_private's kept view, so what the projection removes
    is precisely what the scan hunts (F1's shared root)."""
    if isinstance(value, list):
        for index, item in enumerate(value):
            _collect_marked(item, marker, "%s[%d]" % (path, index), record_id, sink)
        return
    if isinstance(value, dict):
        for key, mark in marker.items():
            if key not in value:
                raise wp_errors.WpRefusal(
                    "record %r: private.%s marks key %r absent from the item"
                    % (record_id, path, key)
                )
            sub_path = "%s.%s" % (path, key)
            if mark is True:
                sink(value[key], sub_path, record_id)
            else:
                _collect_marked(value[key], mark, sub_path, record_id, sink)
        return
    raise wp_errors.WpRefusal(
        "record %r: private marker at %s is a mapping but the value is %s"
        % (record_id, path, type(value).__name__)
    )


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
        minimum (int): withheld strings whose normalised form is shorter are
            exempt from the SEARCH (they stay structurally withheld by the
            projection), reported as exempt, never silently skipped (R8).
    Raises:
        wp_errors.WpRefusal: the key is absent, has no provenance, or its
            value is not a positive int.
    --------------------------------------------------------------------------
    """
    config = wp_config.load_config(config_path)
    value = wp_config.config_value(config, "leak_scan.min_string_length", "wp-sync-config.json")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise wp_errors.WpRefusal("config key 'leak_scan.min_string_length' must be a positive int")
    return value


def _fold(text):
    """case-fold, strip accents, drop everything but letters and digits -
    the shape a value is searched in (spec D-U2 depth 2)."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return "".join(ch for ch in stripped.lower() if ch.isalnum())


def _normalize(text, unescape=False):
    """Fold at depth 0, or (unescape) at the FULL entity-resolution depth
    (F3, N2): a bounded fixed point, so &amp; or &#x27; inside a leaked
    value never defeat the match whoever escaped it."""
    if unescape:
        # Resolve entities to a FIXED POINT, bounded (N2, R10): a doubly
        # escaped value (&amp;#x27;) survives one pass and defeats the
        # match. Widening detection only - false positives stay the safe
        # direction; the bound keeps a crafted "&amp;amp;" chain finite.
        for _pass in range(_UNESCAPE_MAX_PASSES):
            resolved = _html.unescape(text)
            if resolved == text:
                break
            text = resolved
    return _fold(text)


def _fold_ladder(text):
    """Every entity-resolution depth of a text, as folds (round-4 review,
    findings F1/F2): depth 0 is the raw fold, each further pass resolves one
    more escape level, to the bounded fixed point (R10, so the ladder is
    finite and a crafted "&amp;amp;" chain stops). Matching any depth of a
    withheld value against any depth of a page is what makes the needle and
    the haystack MEET at the renderer's actual escape depth, whichever
    depth each side carries - a raw-fold-only needle can never meet a
    fully-resolved haystack (the fold lost its '&' to the alphabet), and an
    over-resolved needle matches residues that are not the value."""
    ladder = [_fold(text)]
    for _pass in range(_UNESCAPE_MAX_PASSES):
        resolved = _html.unescape(text)
        if resolved == text:
            break
        text = resolved
        ladder.append(_fold(text))
    return ladder



def _type_of(datasets, record_id):
    """The dataset type holding one record id (ids are unique across
    types, D-U1). None when absent (cannot happen for scan's own items)."""
    for entry_type, records in datasets.items():
        for record in records:
            if str(record.get("id")) == record_id:
                return entry_type
    return None


def _public_colliding_folds(datasets, schema):
    """Triples (type, field path with indices stripped, fold) of every
    value the PUBLIC projection legitimately carries. scan() exempts a
    withheld value from the SEARCH when a published record of the same
    type carries the same value at the same field path: its appearance in
    the text is then structurally indistinguishable from its legitimate
    presence (enum words like "comite", repeated dates), and a text
    search proves nothing about it there - confidentiality rests on the
    projection (depth 1, the structural guarantee) while the scan keeps
    its teeth for everything DISTINCTIVE: amounts, file numbers, names,
    free text. Exempt means REPORTED exempt, never silent (R8)."""
    folds = set()
    for entry_type, records in datasets.items():
        for record in records:
            projected = public_projection(record, entry_type, schema)
            if projected is None:
                continue
            stack = [(value, key) for key, value in projected.items()]
            while stack:
                value, path = stack.pop()
                if isinstance(value, dict):
                    stack.extend((sub, "%s.%s" % (path, key)) for key, sub in value.items())
                elif isinstance(value, list):
                    stack.extend((item, "%s[%d]" % (path, index))
                                 for index, item in enumerate(value))
                elif isinstance(value, bool) or value is None:
                    continue
                else:
                    text = value if isinstance(value, str) else str(value)
                    if text.strip():
                        folds.add((entry_type, re.sub(r"\[\d+\]", "", path), _fold(text)))
    return folds


def scan(texts, datasets, minimum, schema=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Search every withheld value in the given texts by DEPTH-SYMMETRIC
        matching (R35 round 3 R3-1a, round 4 F1/F2): a withheld value and a
        text are each reduced to every entity-resolution depth (a bounded
        fixed point, F3/N2/R10), and a value matches a text when ANY depth
        of the value is a fold of ANY depth of the text. This is what makes
        the two MEET at the renderer's real escape depth, whichever side
        carries the entity markup. A fold shorter than minimum never enters
        the search (a deep fold can shrink to a residue like "" or "lab");
        a value whose folds are ALL below minimum is exempt, reported not
        silent (R8); so is a value a published record of the same type
        carries at the same field path - indistinguishable by text, the
        projection is its guarantee (see _public_colliding_folds).
    Inputs:
        texts (dict[str, str]): name -> text (rendered HTML, preview text,
            JSON report; the name appears in a Leak as location).
        datasets (dict[str, list[dict]]): from load_dataset.
        minimum (int): from scan_minimum.
        schema (dict or None): from load_schema.
    Outputs:
        (ScanResult): leaks (may be empty) and exempt (PrivateValue list;
        reference them with .describe(), never .value).
    Raises:
        wp_errors.WpRefusal: from private_values' shared contracts (a
            malformed dataset fails closed before any comparison).
    --------------------------------------------------------------------------
    """
    needles = {}  # fold -> list of withheld values sharing it (F2)
    collisions = _public_colliding_folds(datasets, schema)
    result = ScanResult(leaks=[], exempt=[])
    for item in private_values(datasets, schema):
        # A withheld value is searched at EVERY entity-resolution depth of
        # its own text (R35 round 3, R3-1a, and the round-4 re-review,
        # findings F1/F2): each ladder fold holds the value as it displays
        # after that many escape levels resolved, so needle and haystack
        # meet at the renderer's real depth whether the withheld text
        # carries entity markup or not. Only folds clearing the minimum
        # enter the SEARCH (a deeper fold can shrink to a residue like ""
        # or "lab" that is not the value anymore); a value whose folds ALL
        # stay below the minimum is exempt - reported, never silent (R8).
        searchable = [f for f in _fold_ladder(item.value) if len(f) >= minimum]
        if not searchable:
            result.exempt.append(item)
            continue
        if collisions:
            record_type = _type_of(datasets, item.record_id)
            bare_field = re.sub(r"\[\d+\]", "", item.field)
            if all((record_type, bare_field, fold) in collisions for fold in searchable):
                result.exempt.append(item)
                continue
        for fold in searchable:
            owners = needles.setdefault(fold, [])
            if item not in owners:
                owners.append(item)
    haystacks = {name: _fold_ladder(body) for name, body in texts.items()}
    reported = set()  # one Leak per (record, field, location): two folds,
    # or two records sharing a fold, hitting one location never duplicate a
    # row nor collapse distinct values (they differ by field path).
    for fold, items in needles.items():
        for name, lads in haystacks.items():
            if any(fold in lad for lad in lads):
                for item in items:
                    key = (item.record_id, item.field, name)
                    if key not in reported:
                        reported.add(key)
                        result.leaks.append(Leak(record_id=item.record_id, field=item.field, location=name))
    return result


def scan_for_leaks(texts, datasets, minimum, schema=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Convenience over scan() for callers that only need the refusals. A
        caller that REPORTS to a human or JSON uses scan() and its exempt
        list, so the R8 reporting obligation is met at every call site.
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
        D-U2 depth 4). The exempt list lives in scan(); a push caller that
        must REPORT exemptions calls scan() and refuses on its leaks itself
        (used by plans 2-3).
    Inputs:
        texts (dict[str, str]): name -> text.
        datasets (dict[str, list[dict]]): from load_dataset.
        minimum (int): from scan_minimum.
        schema (dict or None): from load_schema.
    Outputs:
        none when clean.
    Raises:
        wp_errors.WpRefusal: one refusal naming every leak as
            id:field in location; no withheld value appears in the message.
    --------------------------------------------------------------------------
    """
    found = scan_for_leaks(texts, datasets, minimum, schema)
    if found:
        detail = "; ".join(leak.describe() for leak in found)
        raise wp_errors.WpRefusal(
            "withheld data appeared in output (refusing, values never echoed): %s" % detail
        )


# ---------------------------------------------------------------- plan 3
# The consent SIGNAL (D-U5/owner decision 1: never blocking), the block
# hash and the push baseline state file (D-U6). Nothing here refuses over
# consent and nothing here talks to WordPress.

STATE_FILENAME = "state.json"

_CONSENT_DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")


def _private_field_count(markers) -> int:
    """Count the leaves of one private marker mapping: a bare True is
    one field, a nested mapping counts its marked leaves (the same shape
    _collect_marked walks for the scan - one field per withheld path)."""
    if markers is True:
        return 1
    if isinstance(markers, dict):
        return sum(_private_field_count(sub) for sub in markers.values())
    return 0


def confidentiality_counts(datasets, schema=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Count the dataset's confidentiality controls for the after-the-fact
        report (plan 5, owner decision 3: "withheld-record and private-field
        COUNTS"). Numbers only: a count discloses no field name, no id and
        no value, so it is safe where D-U2 bars anything else (the shared-
        value scan exemption can never inflate or deflate these numbers -
        they are read from the records, not from a text search).
    Inputs:
        datasets (dict[str, list[dict]]): from load_dataset.
        schema (dict or None): from load_schema; loaded when omitted.
    Outputs:
        {"records": int, "fields": int}: records = publish:false records
        across every type (structurally withheld, D-U2); fields = private
        marker leaves of PUBLISHED records (a withheld record's private
        markers add nothing - the whole record is already counted).
    Raises:
        wp_errors.WpRefusal: from the shared publish/marker contracts
        (load_dataset has already checked these).
    --------------------------------------------------------------------------
    """
    schema = schema or load_schema()
    records = fields = 0
    for entry_type, table in datasets.items():
        for record in table:
            if not _publishes(record, entry_type, schema):
                records += 1
                continue
            _check_private_markers(record, schema)
            for marker in (record.get("private") or {}).values():
                fields += _private_field_count(marker)
    return {"records": records, "fields": fields}

def consent_signal(datasets, schema=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        List the PUBLISHED phq records whose consent block is not complete
        AS RECORDED (given true + an ISO date + a non-empty source, spec
        D-U5). This is a SIGNAL, never a gate (owner decision 1,
        2026-12-20): a listed id never refuses a push, never withdraws a
        record, never delays it, and no message derived from this list may
        assert that consent is ABSENT - the tool cannot know. A complete
        block clears the signal; an incomplete one is stored verbatim and
        judged as recorded, never rewritten or invented here.
    Inputs:
        datasets (dict[str, list[dict]]): from load_dataset.
        schema (dict or None): from load_schema; loaded when omitted.
    Outputs:
        ids (list[str]): phq record ids, file order. Only publish:true
        records appear - a withheld record reaches no page, so the signal
        has nothing to watch (publish itself is the owner's gate).
    Raises:
        wp_errors.WpRefusal: from the shared publish/marker contracts
        (load_dataset has already checked these; a hand-built dict is
        refused the same way every other layer refuses it).
    --------------------------------------------------------------------------
    """
    schema = schema or load_schema()
    ids = []
    for record in datasets.get("phq", []):
        if not _publishes(record, "phq", schema):
            continue
        consent = record.get("consent")
        if (isinstance(consent, dict)
                and consent.get("given") is True
                and isinstance(consent.get("date"), str)
                and _CONSENT_DAY_RE.match(consent["date"])
                and isinstance(consent.get("source"), str)
                and consent["source"].strip()):
            continue
        ids.append(str(record.get("id")))
    return ids


def block_hash(html_text):
    """
    --------------------------------------------------------------------------
    Purpose:
        Hash one rendered/withdrawn marker block for the drift baseline
        (spec D-U6). Normalised exactly like push_wp.normalize_block
        (CRLF -> LF, stripped) so a line-ending difference is never
        reported as a hand edit; the hash is the identity of the block,
        the block's content stays on the page.
    Inputs:
        html_text (str or None): the block's inner HTML.
    Outputs:
        digest (str): sha256 hexdigest (64 chars).
    --------------------------------------------------------------------------
    """
    normalised = (html_text or "").replace("\r\n", "\n").strip()
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


def _state_file(data_dir):
    """The baseline file path, beside the type files (the loader globs
    *.yaml only, so state.json stays invisible to it, verified 2026-12-22)."""
    return dataset_root(data_dir) / STATE_FILENAME


def load_state(data_dir):
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the drift baseline (spec D-U6): marker -> {"hash",
        "pushed_on"}. Absence is NOT an error: the first update-mode push
        reports no_baseline, whose proof is the seeding equivalence.
    Inputs:
        data_dir (Path): the resolved researcher data folder.
    Outputs:
        state (dict or None): the parsed file, or None when it does not
        exist yet.
    Raises:
        wp_errors.WpSyncError: the file exists but is unreadable, not a
        JSON object, or carries a malformed entry - named, since a broken
        baseline must never be read as "no drift" (fail closed on the
        check, but loudly: a caller cannot compare against nothing).
    --------------------------------------------------------------------------
    """
    path = _state_file(data_dir)
    if not path.is_file():
        return None
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise wp_errors.WpSyncError(
            "drift baseline %s is not readable JSON: %s (%s)"
            % (path, type(exc).__name__, "repair or delete it (a fresh --apply rebuilds it)")
        ) from exc
    if not isinstance(state, dict):
        raise wp_errors.WpSyncError("drift baseline %s is not a JSON object" % path)
    for marker, entry in state.items():
        if (not isinstance(marker, str) or not isinstance(entry, dict)
                or not isinstance(entry.get("hash"), str) or len(entry["hash"]) != 64
                or not isinstance(entry.get("pushed_on"), str)):
            raise wp_errors.WpSyncError(
                "drift baseline %s carries a malformed entry (key %r)" % (path, marker)
            )
    return state


def save_state(state, data_dir):
    """
    --------------------------------------------------------------------------
    Purpose:
        Write the drift baseline atomically (the same .tmp + os.replace
        discipline as every other state file in this skill). Callers write
        ONLY after a verified push or a verified unchanged read-back -
        never on a dry run, never on a failed read-back (plan 3 task 3
        pins this). Values are hashes and dates: block content, record
        fields and withheld values never enter this file.
    Inputs:
        state (dict): marker -> {"hash", "pushed_on"}, from the push.
        data_dir (Path): the resolved researcher data folder.
    Outputs:
        path (Path): the file written (its parent is created).
    Raises:
        OSError: the file cannot be written (a failure, exit 1 by the
        caller's contract).
    --------------------------------------------------------------------------
    """
    import wp_common
    path = _state_file(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    wp_common.atomic_write_text(path, json.dumps(state, indent=1, sort_keys=True) + "\n")
    return path
