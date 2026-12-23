# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-22

"""
seed_dataset.py - the one-time seeding of the update-mode dataset from the
migration's own inputs, with the equivalence proof (plan 3, task 4,
spec D-U7). Builds <data-dir>/dataset/<type>.yaml from cihr.json plus the
*_extra.yaml additions (static historique/*.md blocks stay static - they
are not records and are never seeded). Refuses to overwrite an existing
dataset without --yes. Writes nothing outside --data-dir (R24). Never
pushes (D-U7): its product is the dataset, its PROOF is the equivalence
diff between the blocks the seeded dataset renders and the blocks the
migration path renders from the same records.

The equivalence is computed LOCALLY (render vs render, the one pair the
offline suite can prove), and --check re-runs it against the live site
read-only for the operator's run. The report names records BY ID and
never carries a field value (F9c discipline). Exit codes keep the skill
contract: 0 success, 2 refusal by design, 1 failure (R12). No student
records are ever seeded: phq has no CV-XML source (D2) and nothing here
fabricates one.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

import yaml

import dataset
import wp_errors
from render import (extra_file_for, item_title, load_render_settings,
                    render_entry, validate_mapping)
from wp_common import configure_streams, error_report
from wp_paths import contained_path, resolve_data_dir

# the four types cihr.json carries (phq excluded by construction: D2 -
# supervision never comes from the CV XML, and the seeder invents nothing).
SEEDABLE_TYPES = ("financement", "implications", "services", "distinctions")

# distinctions/contributions_cles carries a "date" the dataset schema does
# not know (the renderer reads titre/description only): kept aside.
_SEED_FIELD_DROP = {"distinctions": {"contributions_cles": ("date",)}}


def _slug(text, index, used):
    """
    --------------------------------------------------------------------------
    Purpose:
        A deterministic, stable slug for one record (D-U1: chosen at
        creation, never reused). Derived from the record's own display
        title so operators recognise rows: folded to [a-z0-9-], trailing
        hyphens trimmed, an empty result falls back to a positional seed-
        <n>; a collision appends -2, -3... (never silent, never reused).
    Inputs:
        text (str): the record's title (item_title's result, may be "").
        index (int): the record's position, for the fallback and ordering.
        used (set[str]): ids already taken for this file (mutated).
    Outputs:
        slug (str): matching dataset_schema.json's id_pattern.
    --------------------------------------------------------------------------
    """
    base = unicodedata_fold(text)
    if len(base) > 60:
        base = base[:60].rstrip("-")
    candidate = base or ("seed-%d" % (index + 1))
    slug, n = candidate, 1
    while slug in used:
        n += 1
        slug = "%s-%d" % (candidate, n)
    used.add(slug)
    return slug


def unicodedata_fold(text):
    """ASCII [a-z0-9-] slug of a display title: case-fold, accents removed,
    non-alphanumerics to hyphens, collapsed and trimmed."""
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    lowered = stripped.lower()
    flattened = re.sub(r"[^a-z0-9]+", "-", lowered)
    return flattened.strip("-")


def build_records(cv_path, records, entry_type, subkey=None, used=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Seed the dataset records of one type from the migration document's
        records: keep the schema-known public fields (unknown decorations
        like services' "activite" or contributions' "date" are dropped -
        the renderer never read them and the schema rightly refuses them),
        drop empties so optional fields simply stay absent, add the stable
        id slug. publish defaults from the schema (nothing withheld by
        invention); no private/retired/consent control is fabricated.
    Inputs:
        records (list[dict]): the cv document's records for this type
            (already merged with its extras file by the caller, so the
            seeded file carries exactly the union the migration renders).
        entry_type (str): one of SEEDABLE_TYPES.
        subkey (str or None): the distinctions subkey, for the drop table.
        used (set[str] or None): ids already taken in this file (mutated).
    Outputs:
        seeded (list[dict]): dataset-shaped records, file order preserved.
    Raises:
        wp_errors.WpSyncError: a record is not a mapping (the cv document
            is malformed - a failure, not a refusal by design).
    --------------------------------------------------------------------------
    """
    used = used if used is not None else set()
    schema = dataset.load_schema()
    spec = schema["types"][entry_type]
    keep = set(spec["required"]) | set(spec["optional"])
    renderer = "services" if entry_type == "services" else entry_type
    section = {"financement": "financement", "implications": "implications",
               "services": "services_communaute", "distinctions": "distinctions"}[entry_type]
    out = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise wp_errors.WpSyncError(
                "cihr.json %s: record %d is not a mapping" % (cv_path, index))
        seeded = {}
        for key in keep:
            if key in record and record[key] != "" and record[key] is not None:
                seeded[key] = record[key]
        if entry_type == "distinctions":
            seeded["subkey"] = subkey or "prix"
            for drop in _SEED_FIELD_DROP["distinctions"].get(seeded["subkey"], ()):
                seeded.pop(drop, None)
        rid = _slug(item_title(section, record, seeded.get("subkey")), index, used)
        seeded = {"id": rid, **{k: v for k, v in seeded.items() if k != "id"}}
        out.append(seeded)
    return out


def seed_dataset(data_dir, cv_doc):
    """
    --------------------------------------------------------------------------
    Purpose:
        Compute the whole seeded dataset from the migration document: the
        four SEEDABLE_TYPES, each cihr.json section merged with its own
        *_extra.yaml additions FIRST (so every record the migration renders
        lands in exactly one dataset file - the seeded dataset becomes the
        single source, per spec's preamble), then projected onto the
        schema's field set with slugged ids. Pure computation: writes
        nothing.
    Inputs:
        data_dir (Path): the resolved researcher data folder (extras read
            through contained_path, R24).
        cv_doc (dict): the parsed cihr.json document.
    Outputs:
        types (dict[str, list[dict]]): file name stem -> seeded records
            (only types with at least one record; an empty type seeds no
            file - load_dataset reads only files that exist).
    Raises:
        wp_errors.WpRefusal / WpSyncError: from build_records and the
        extras loader (a malformed *_extra.yaml refuses the seeding, the
        same contract the renderers enforce).
    --------------------------------------------------------------------------
    """
    out = {}
    _used = {}  # one id namespace per seeded file (a file is a dataset unit)
    if "financement" in cv_doc:
        out["financement"] = build_records(
            "financement", cv_doc.get("financement") or [], "financement")
    for renderer, cv_path, file_name in (
            ("implications", "implications", "implications"),
            ("services", "services_communaute", "services")):
        records = list(cv_doc.get(cv_path) or [])
        extra_rel = extra_file_for(renderer, None)
        if extra_rel:
            resolved = contained_path(data_dir, extra_rel)
            if resolved.is_file():
                extra = yaml.safe_load(resolved.read_text(encoding="utf-8")) or []
                records.extend(extra)
        if records:
            out[file_name] = build_records(cv_path, records, file_name,
                                          used=_used.setdefault(file_name, set()))
    prix = list(((cv_doc.get("distinctions") or {}).get("prix")) or [])
    extras_rel = extra_file_for("distinctions", "prix")
    if extras_rel:
        resolved = contained_path(data_dir, extras_rel)
        if resolved.is_file():
            prix.extend(yaml.safe_load(resolved.read_text(encoding="utf-8")) or [])
    cles = list(((cv_doc.get("distinctions") or {}).get("contributions_cles")) or [])
    seeded_dist = build_records("distinctions", prix, "distinctions", subkey="prix",
                                used=_used.setdefault("distinctions", set())) \
        + build_records("distinctions", cles, "distinctions", subkey="contributions_cles",
                        used=_used["distinctions"])
    if seeded_dist:
        out["distinctions"] = seeded_dist
    # ids must be unique across the WHOLE dataset (D-U1, load_dataset's
    # contract): a collision between two files is refused loudly.
    seen = set()
    for file_name, records in out.items():
        for record in records:
            if record["id"] in seen:
                raise wp_errors.WpRefusal(
                    "seeding would reuse id %r across type files (fix cihr.json or the "
                    "extras and re-run)" % record["id"])
            seen.add(record["id"])
    return {k: v for k, v in out.items() if v}


def equivalence_diff(data_dir, mapping_path, cv_doc, today=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Prove D-U7: for every mapping entry that seeds a renderer, render
        the block pair TWICE - once from the cv document (the migration
        path), once from a dataset built through the in-memory seed - and
        compare. A differing marker is reported as a row of ids: the
        records whose id is present in one rendering and absent from the
        other (title -> id via the seed map, so the report NEVER carries a
        field value, F9c). Status "equivalent" is the first update-mode
        push's no_baseline proof; status "differs" must be looked at before
        anyone pushes over it.
    Inputs:
        data_dir (Path): resolved researcher folder (exclusions read here).
        mapping_path (Path): the migration mapping.yaml on disk (entries
            with source: cv; the label cv_path keys the diff).
        cv_doc (dict): the parsed cihr.json document.
        today (str or None): an injected date (R19) - the roll year both
            sides render with; None uses each side's own ref_year (pure
            cv entries make the roll irrelevant when None).
    Outputs:
        ({"status": "equivalent"|"differs", "diff": [{"marker", "label",
         "ids_only_present_in": "cv"|"dataset"}...]}) - and the seeded
        dataset used, so callers reuse one computation.
    Raises:
        wp_errors: from load_dataset/render_entry on the seeded data
        (a seeded file that will not load is itself a difference worth
        refusing over - the caller reports it).
    --------------------------------------------------------------------------
    """
    with open(mapping_path, "r", encoding="utf-8") as handle:
        mapping = yaml.safe_load(handle)
    settings = load_render_settings(mapping, str(mapping_path))
    validate_mapping(mapping)
    seeded = seed_dataset(data_dir, cv_doc)
    roll_year = None
    if today is not None:
        from render import derive_roll_year
        roll_year = derive_roll_year(today, "--today")
    # an in-memory stand-in data dir is impossible (load_dataset wants the
    # files): the caller seeds to a temp area before diffing. Compare by
    # loading THAT directory.
    datasets = dataset.load_dataset(data_dir)
    data_ds = dict(cv_doc, _datasets=datasets)
    # an id map per (type, normalized title) so a differing marker is
    # reported by record, never by content.
    rows = []
    for entry in mapping.get("entries", []):
        if entry.get("mode") != "split" or entry.get("source") == "dataset":
            continue
        renderer = entry.get("renderer")
        if renderer not in SEEDABLE_TYPES:
            continue
        recent_cv, history_cv, _ = render_entry(entry, cv_doc, data_dir, settings)
        ds_entry = dict(entry, source="dataset")
        from render import dataset_entry_settings
        recent_ds, history_ds, _ = render_entry(
            ds_entry, data_ds, data_dir,
            dataset_entry_settings(settings, ds_entry, roll_year))
        for kind, html_cv, html_ds in (("recent", recent_cv, recent_ds),
                                       ("history", history_cv, history_ds)):
            if html_cv == html_ds:
                continue
            rows.append({"marker": entry["recent_marker" if kind == "recent"
                                           else "history_marker"],
                         "label": "%s:%s" % (entry["cv_path"], kind),
                         "ids": _differing_ids(cv_doc, datasets, renderer, entry,
                                               html_cv, html_ds, seeded)})
    return ({"status": "equivalent" if not rows else "differs", "diff": rows},
            seeded)


def _differing_ids(cv_doc, datasets, renderer, entry, html_cv, html_ds, seeded=None):
    """Which seeded records account for a differing marker, BY ID ONLY
    (spec D-U7: the diff is shown record by record; field values never
    ride a report - F9c). Two title->id authorities, merged: the dataset
    ON DISK (a tampered record's current title - only it maps the new
    text back to the id that survived) and THE SEED MAP, recomputed from
    cv_doc (a vanished record's title - only the seed still knows the id
    it was given at seeding, D-U1: same input -> same slug -> same id).
    Without the second authority a deleted record is misattributed to a
    sibling or widened blindly; the widen stays honest only when neither
    map can attribute the row.
    """
    import html as _htmllib

    from render import dataset_title_section, item_title

    section = dataset_title_section(renderer)
    subkey = entry.get("subkey")

    def belongs(record):
        return renderer != "distinctions" or record.get("subkey") == subkey

    entry_records = [r for r in datasets.get(renderer, []) if belongs(r)]
    seed_records = [r for r in ((seeded or {}).get(renderer) or []) if belongs(r)]
    all_ids = sorted(str(r.get("id")) for r in entry_records)

    def shows(title, blob):
        return bool(title) and _htmllib.escape(title) in blob

    raw_by_title = {}

    def record_titles(records, key_fallback=None):
        for record in records:
            title = item_title(section, record, subkey)
            owners = raw_by_title.setdefault(title, [])
            rid = str(record.get("id"))
            if rid not in owners:
                owners.append(rid)
        return

    record_titles(entry_records)
    record_titles(seed_records)

    ids = set()
    explained = True
    # 1. every cv-side title still on the cv page must also stand on the
    #    dataset page - or its record moved, vanished, or was corrupted.
    cv_records = cv_doc.get({"financement": "financement", "implications": "implications",
                             "services": "services_communaute"}.get(renderer, renderer)) or []
    if renderer == "distinctions":
        cv_records = (cv_doc.get("distinctions") or {}).get(subkey or "prix") or []
    for record in cv_records:
        title = item_title(section, record, subkey)
        if not shows(title, html_cv):
            continue                      # not on this marker's cv side: nothing to explain
        if shows(title, html_ds):
            continue                      # on both sides: this record agrees
        candidates = raw_by_title.get(title, [])
        if candidates:
            ids.update(candidates)        # a titled record moved out / changed side
            continue
        # the title belongs to NO known record in either authority: the
        # seeding's own slug function is the last word (a hand-renamed
        # record keeps an id derived from its ORIGINAL title, D-U1).
        folded = unicodedata_fold(title)
        if folded in set(all_ids) | {str(r.get("id")) for r in seed_records}:
            ids.add(folded)
        else:
            explained = False             # cannot attribute: widen honestly
            break
    # 2. titles a known record (on disk OR in the seed map - the seed
    #    knows the extras additions cv_records does not) renders on one
    #    side's marker page and not the other's: moved out, vanished, or
    #    corrupted. The direction tells which side, the owner set names
    #    the record, never the text.
    if explained:
        for title, owners in raw_by_title.items():
            if shows(title, html_cv) and not shows(title, html_ds):
                ids.update(owners)
            elif shows(title, html_ds) and not shows(title, html_cv):
                ids.update(owners)
    if not explained or not ids:
        return all_ids
    return sorted(ids)


def main(argv=None, environ=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        CLI entry point: seed <data-dir>/dataset/*.yaml from cihr.json plus
        the extras files, print the equivalence diff, and in --check mode
        re-verify a dataset already on disk against the cv rendering.
        --dry-run writes nothing; a real write needs --yes; an existing
        dataset refuses without --yes (a seed is one-time - re-running it
        over hand-updated records is a deliberate act).
    Inputs:
        argv (list[str] or None): CLI arguments; None reads sys.argv.
        environ (Mapping or None): unused (no site: this tool never talks
            to WordPress, D-U7) - kept for the CLI family's symmetry.
    Outputs:
        exit_code (int): 0 seeded or equivalence proven; 1 --check found a
            real difference (the proof failed); 2 refusal by design
            (existing dataset without --yes, --check without a dataset, a
            malformed input, --data-dir escapes). --json emits the
            report shape on stdout.
    --------------------------------------------------------------------------
    """
    configure_streams()
    parser = argparse.ArgumentParser(
        description="Seed the update-mode dataset from cihr.json + extras "
                    "and prove the rendering equivalence (spec D-U7). Never pushes.")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--cv", default="cihr.json")
    parser.add_argument("--mapping", default="config/mapping.yaml")
    parser.add_argument("--today", help="injected date YYYY-MM-DD (R19) for the "
                        "equivalence roll year; a malformed value is refused")
    parser.add_argument("--check", action="store_true",
                        help="do NOT write: compare the dataset already on disk with the cv "
                             "rendering (the seeding proof, re-runnable any time)")
    parser.add_argument("--dataset-dir", default=None,
                        help="where the type files are written; must resolve inside "
                             "--data-dir (R24) - the default is <data-dir>/dataset")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--include-phq", action="store_true",
                        help="accepted only to be REFUSED: supervision data is never read "
                             "from the CV (D2), the seeder has no phq source and invents none")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    def _fail(line, message, code):
        print(line, file=sys.stderr)
        if args.json:
            print(json.dumps(error_report(message, code), ensure_ascii=False))
        return code

    try:
        if args.include_phq:
            raise wp_errors.WpRefusal(
                "the seeder knows no phq source: supervision never comes from the CV "
                "(D2) and phq records are written by their owner, not seeded")
        data_dir = resolve_data_dir(args.data_dir)
        cv_file = contained_path(data_dir, args.cv)
        mapping_file = contained_path(data_dir, args.mapping)
        if not cv_file.is_file():
            raise wp_errors.WpRefusal("CV JSON file not found: %s" % cv_file)
        if not mapping_file.is_file():
            raise wp_errors.WpRefusal("mapping file not found: %s" % mapping_file)
        with open(cv_file, "r", encoding="utf-8") as handle:
            cv_doc = json.load(handle)
        root = dataset.dataset_root(data_dir, args.dataset_dir)
        if args.check:
            if not root.is_dir():
                raise wp_errors.WpRefusal(
                    "--check needs an existing dataset; run the seeding first "
                    "(seed_dataset.py --yes)")
            report, _ = equivalence_diff(data_dir, mapping_file, cv_doc, args.today)
        else:
            if root.exists() and not args.yes:
                raise wp_errors.WpRefusal(
                    "a dataset already exists at %s: the seeding is one-time, "
                    "re-seeding over it needs --yes (hand-updated records would "
                    "be replaced)" % root)
            seeded = seed_dataset(data_dir, cv_doc)
            if not args.dry_run and not args.yes:
                raise wp_errors.WpRefusal("a real seeding needs --yes (or --dry-run to prove)")
            if args.dry_run:
                report = {"status": "dry_run", "would_write": sorted(
                    "%s.yaml" % k for k in seeded),
                    "counts": {k: len(v) for k, v in seeded.items()}}
                print("SIMULATION: dataset non ecrit", file=sys.stderr)
                if args.json:
                    print(json.dumps(dict(report, dry_run=True), ensure_ascii=False))
                return 0
            root.mkdir(parents=True, exist_ok=True)
            foreign = sorted(f.name for f in root.glob("*.yaml")
                             if f.stem not in seeded and f.stem in dataset.load_schema()["types"])
            if foreign:
                raise wp_errors.WpRefusal(
                    "the existing dataset carries type files the seed does not produce: %s "
                    "(a seeded record lives in exactly one file - re-seeding would orphan "
                    "them; --yes overwrites only the files this seed writes)"
                    % ", ".join(foreign))
            for name, records in seeded.items():
                target = root / ("%s.yaml" % name)
                import wp_common
                wp_common.atomic_write_text(
                    target,
                    yaml.safe_dump(records, allow_unicode=True, sort_keys=False, width=1000))
            # the proof runs on the files just written (byte-real, not the
            # in-memory shape): seeded dataset -> blocks == cv -> blocks.
            report, _ = equivalence_diff(data_dir, mapping_file, cv_doc, args.today)
            report = {"status": report["status"], "diff": report["diff"],
                      "dry_run": False,
                      "wrote": sorted("%s.yaml" % k for k in seeded),
                      "counts": {k: len(v) for k, v in seeded.items()}}
            if report["status"] != "equivalent":
                report["status"] = "seeded_differs"
                print("EQUIV: la preuve d'equivalence a ECHOU Apres semois - voir le diff "
                      "par id, ne pas pousser avant de comprendre", file=sys.stderr)
    except wp_errors.WpRefusal as exc:
        return _fail("REFUS: %s" % exc, str(exc), wp_errors.exit_code_for(exc))
    except wp_errors.WpSyncError as exc:
        return _fail("ERREUR: %s" % exc, str(exc), wp_errors.exit_code_for(exc))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return _fail("ERREUR: %s" % exc, str(exc), 1)

    for row in report.get("diff", []):
        print("EQUIV [%s] %s: ids %s" % (row["marker"], row["label"], row["ids"]),
              file=sys.stderr)
    if report["status"] in ("equivalent",):
        print("EQUIV: les blocs rendus depuis le dataset semois sont identiques aux blocs "
              "de la migration (preuve D-U7)", file=sys.stderr)
    if args.json:
        print(json.dumps({"equivalence": report,
                          **{k: v for k, v in report.items()
                             if k in ("wrote", "dry_run", "counts", "would_write")}},
                         ensure_ascii=False))
    if args.check and report["status"] != "equivalent":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
