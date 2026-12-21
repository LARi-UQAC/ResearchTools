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
        silent (R8).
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
