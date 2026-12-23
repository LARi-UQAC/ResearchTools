# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-10-02

"""
preview.py - offline report of what push_wp.py would change. No network
call is ever made here.

Stage: the agent's Step 3, run before any --apply. Shows every entry's
target page, sizes, notes and the gate verdict, plus a stale-ref_year
warning.
"""
import argparse
import dataset
import datetime
import html_format
import json
import os
import sys

import yaml

from push_wp import section_size
from render import (dataset_age_rolls, dataset_entry_settings,
                    derive_roll_year, load_render_settings, render_entry,
                    validate_mapping)
from verify_titles import verify_mapping
from wp_common import configure_streams, error_report, get_path, render_block, site_base
from wp_config import CONFIG_NAME, config_value, load_config
from wp_errors import WpRefusal, WpSyncError, exit_code_for
from wp_paths import contained_path, resolve_data_dir


def stale_ref_year_note(ref_year, today_year):
    """
    --------------------------------------------------------------------------
    Purpose:
        Warn when mapping.yaml's ref_year has fallen behind the current
        year, so the 6-year window does not drift silently (spec review
        focus 4).

    Inputs:
        ref_year (int): mapping.yaml's ref_year.
        today_year (int): the current year, injected by the caller (R19).

    Outputs:
        note (str or None): a message when ref_year < today_year, else None.
    --------------------------------------------------------------------------
    """
    if ref_year < today_year:
        return "ref_year (%d) is older than the current year (%d); update it in mapping.yaml" % (ref_year, today_year)
    return None


def main(argv=None, today_year=None, environ=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        CLI entry point: print what push_wp.py would change, with no
        network call.

    Inputs:
        argv (list[str] or None): CLI arguments; None reads sys.argv.
        today_year (int or None): injected current year for the stale-note
        check; None takes --today's year when given, else reads the system
        date once (R19).
        environ (Mapping[str, str] or None): the process environment;
        None reads os.environ.

    Outputs:
        exit_code (int): 0 when the gate is clean, 1 when it is not, 2 on a
        refusal by design.
    --------------------------------------------------------------------------
    """
    configure_streams()
    environ = environ if environ is not None else os.environ

    parser = argparse.ArgumentParser(description="Preview what push_wp.py would change. No network call.")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--cv", default="cihr.json")
    parser.add_argument("--today", help="injected current date YYYY-MM-DD (R19); derives "
                       "the reference year of the dataset roll listing")
    parser.add_argument("--mapping", default="config/mapping.yaml")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    def _fail(line, message, code):
        print(line, file=sys.stderr)
        if args.json:
            print(json.dumps(error_report(message, code), ensure_ascii=False))
        return code

    try:
        data_dir = resolve_data_dir(args.data_dir)
        mapping_file = contained_path(data_dir, args.mapping)
        cv_file = contained_path(data_dir, args.cv)
        if not mapping_file.is_file():
            raise WpRefusal("mapping file not found: %s" % mapping_file)
        if not cv_file.is_file():
            raise WpRefusal("CV JSON file not found: %s" % cv_file)
        with open(mapping_file, "r", encoding="utf-8") as handle:
            mapping = yaml.safe_load(handle)
        if not isinstance(mapping, dict):
            raise WpRefusal("mapping.yaml does not parse to a mapping: %s" % mapping_file)
        settings = load_render_settings(mapping, str(mapping_file))
        validate_mapping(mapping)
        today = args.today
        if today is not None:
            derive_roll_year(today, "--today")   # refuses a malformed date by name (R8)
        if today is None:
            today = datetime.date.today().isoformat()
        # One effective year, derived deterministically (R19): an injected
        # today_year (tests) wins, else --today's year, else the system
        # date's year - which is what today already carries.
        if today_year is None:
            today_year = int(today[:4])
        # dataset-sourced entries derive THEIR reference year from --today
        # (spec D-U4); mapping.yaml's ref_year keeps governing cv-sourced
        # entries so migration-mode output is byte-identical (acceptance).
        dataset_entries = [e for e in mapping.get("entries", [])
                           if e.get("mode") == "split" and e.get("source") == "dataset"]
        datasets = None
        roll_year = None
        if dataset_entries:
            try:
                datasets = dataset.load_dataset(data_dir)
            except WpSyncError as exc:      # a missing dir names itself; exit by type (1 failure, 2 refusal)
                code = exit_code_for(exc)
                label = "REFUS" if code == 2 else "ERREUR"
                return _fail("%s: %s" % (label, exc), str(exc), code)
            roll_year = int(today[:4])
        with open(cv_file, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        site = site_base(mapping, environ)
        config = load_config()
        snippet_chars = config_value(config, "preview.snippet_chars", CONFIG_NAME)
    except WpRefusal as exc:
        return _fail("REFUS: %s" % exc, str(exc), exit_code_for(exc))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return _fail("ERREUR: %s" % exc, str(exc), 1)

    print("Site : %s" % site, file=sys.stderr)
    entries_report = []
    # Every per-entry line waits behind the anti-leak scan: the snippets
    # this loop prints contain rendered HTML, and a withheld value in
    # them must never reach the terminal before the refusal does (D-U2's
    # anti-goal: no value in a preview, a log or a report). The scan
    # clears, then the buffered lines print in order.
    pending_lines = []
    # One accumulation for the whole run (R35 plan 3): a per-entry dict
    # left only the LAST entry's blocks in the scan, so a leak planted in
    # an earlier entry passed preview while push refused - the S2-A
    # preview/push divergence class. Keys are push_wp's own location
    # format ("page_id [label:kind]") so both report a leak identically.
    scanned = {}
    # D-U8.4 classification (plan 4): "page_id [label:kind]" -> True when
    # the block the run rendered is the FORMATTED twin of the condensed
    # baseline re-rendered from the same data with html_format.RAW - the
    # parsed DOM text and every link identical, only whitespace moved.
    # Hanging on scanned's keys keeps the one accumulation rule (S1-D/E):
    # same set, same key format, both entrypoints. Reported only for a
    # dataset-sourced run (the migration report shape stays byte-frozen).
    formatting_only = {}
    for entry in mapping.get("entries", []):
        mode = entry.get("mode")
        renderer = entry.get("renderer")
        notes = []
        rolled = []
        recent_chars = history_chars = 0
        entry_source = entry.get("source", "cv")
        entry_settings = settings
        entry_data = data
        if entry_source == "dataset":
            entry_data = dict(data, _datasets=datasets)
            entry_settings = dataset_entry_settings(settings, entry, roll_year)
            rolled = dataset_age_rolls(datasets, settings, entry, roll_year)
        pending_lines.append(
            "[%s] -> page %s (mode=%s%s)"
            % (entry.get("cv_path"), entry.get("page_id"), mode, ", renderer=" + renderer if renderer else ""))
        if mode == "split":
            section_failed = False
            try:
                if section_size(entry_data, entry, data_dir, entry_settings) == 0:
                    notes.append(
                        "entry %r (page %s) has an empty section after exclusions/status "
                        "filtering; push_wp.py would refuse unless --allow-empty-section"
                        % (entry.get("cv_path"), entry.get("page_id"))
                    )
            except (WpRefusal, yaml.YAMLError, OSError) as exc:
                notes.append("render failed: %s" % exc)
                pending_lines.append("    ERREUR : %s" % exc)
                section_failed = True
            # section_size() and render_entry() both read the same
            # *_extra.yaml through split_entry_items, so a WpRefusal/
            # yaml.YAMLError from the first would raise the identical one
            # again here - skip the second attempt rather than duplicate
            # the diagnostic (/code-review re-review finding, PR #50 round 3).
            if not section_failed:
                try:
                    recent, history, notes_rendered = render_entry(entry, entry_data, data_dir, entry_settings)
                    notes = notes + notes_rendered
                    recent_chars, history_chars = len(recent), len(history)
                    label = "%s%s" % (entry.get("cv_path"),
                                      ":" + entry["subkey"] if entry.get("subkey") else "")
                    # The texts the anti-leak scan reads (plan 3 task 2):
                    # exactly what this loop prints as snippets, for EVERY
                    # split entry - cv-sourced blocks ride the same page to
                    # the same push, and push (R35 round 1) scans every
                    # planned block, so the scan's text set must be the
                    # same set here (preview/push divergence, S2-A class).
                    # Labels match push_wp.plan_pages' block labels, so one
                    # withheld value in one block is one identical leak row
                    # in both reports (F9c: id:field + location, no value).
                    if recent:
                        scanned["%s [%s:recent]" % (entry.get("page_id"), label)] = recent
                    if history:
                        scanned["%s [%s:history]" % (entry.get("page_id"), label)] = history
                    # The formatting_only verdict needs the condensed
                    # twin: the SAME render through the identity profile
                    # (deterministic, no second data read), then the token
                    # comparison. A twin that cannot render (it just did,
                    # one line above) is impossible; the guard keeps a
                    # hypothetical divergence out of the report rather
                    # than crashing the preview.
                    try:
                        base_recent, base_history, _notes_raw = render_entry(
                            entry, entry_data, data_dir, entry_settings,
                            format_profile=html_format.RAW)
                    except (WpSyncError, WpRefusal, yaml.YAMLError, OSError):
                        base_recent = base_history = None
                    if recent and base_recent is not None:
                        formatting_only["%s [%s:recent]" % (entry.get("page_id"), label)] = \
                            html_format.is_formatting_only(base_recent, recent)
                    if history and base_history is not None:
                        formatting_only["%s [%s:history]" % (entry.get("page_id"), label)] = \
                            html_format.is_formatting_only(base_history, history)
                    for label, block in (("RECENT", recent), ("HISTORIQUE", history)):
                        snippet = block[:snippet_chars].replace("\n", " ")
                        pending_lines.append(
                            "    %s (%d car.) : %s%s"
                            % (label, len(block), snippet, "…" if len(block) > snippet_chars else ""))
                except (WpSyncError, WpRefusal, yaml.YAMLError, OSError) as exc:
                    notes = notes + ["render failed: %s" % exc]
                    pending_lines.append("    ERREUR : %s" % exc)
        else:
            # markers/replace render the same HTML push will send
            # (wp_common.render_block): include it in the scan texts so the
            # two entrypoints' text SETS agree, not just their split blocks.
            try:
                node = get_path(data, entry.get("cv_path") or "")
            except KeyError:
                node = None
            block_html = render_block(node, entry.get("heading", ""))
            if block_html:
                label = "%s%s" % (entry.get("cv_path"),
                                  ":" + entry["subkey"] if entry.get("subkey") else "")
                scanned["%s [%s]" % (entry.get("page_id"), label)] = block_html
        for note in notes:
            pending_lines.append("    note : %s" % note)
        entries_report.append(
            {
                "cv_path": entry.get("cv_path"),
                "page_id": entry.get("page_id"),
                "mode": mode,
                "renderer": renderer,
                "source": entry_source,
                "recent_chars": recent_chars,
                "history_chars": history_chars,
                "rolled": rolled,
                "notes": notes,
            }
        )

    # Anti-leak scan (plan 3 task 2, spec D-U2 depth 2): a withheld value
    # appearing in anything the preview SHOWS is a refusal here, in the
    # dry run, and in --apply alike - one scan, one seam (the dataset.scan
    # every caller shares), D6's before-any-network position. It runs after
    # the per-entry render and BEFORE the gate so its precise id:field
    # message, not the gate's render-failure rewrap, is what the operator
    # reads (both refuse; only the message differs). Exemptions are
    # reported, never silent (R8). A cv-only preview has no dataset and
    # runs no scan: migration behaviour byte-identical.
    scan_summary = None
    consent_ids = []
    if datasets is not None:
        consent_ids = dataset.consent_signal(datasets)
        minimum = dataset.scan_minimum()
        scan_result = dataset.scan(scanned, datasets, minimum)
        scan_summary = {
            "leaks": [leak.describe() for leak in scan_result.leaks],
            "exempt": [pv.describe() for pv in scan_result.exempt],
        }
        if scan_result.leaks:
            for leak in scan_result.leaks:
                print("FUITE : donnee conferee retenue dans la sortie [%s] - valeur jamais "
                      "affichee" % leak.describe(), file=sys.stderr)
            return _fail(
                "REFUS: anti-leak scan refused the preview (%d withheld value(s) found in "
                "rendered output, values never echoed): %s"
                % (len(scan_result.leaks), "; ".join(l.describe() for l in scan_result.leaks)),
                "withheld data appeared in preview output", 2)

    # Cleared (or no dataset at all): the buffered per-entry lines print
    # now, in order - after the scan, never before.
    for line in pending_lines:
        print(line, file=sys.stderr)
    if consent_ids:
        # decision 1: a signal, never a gate - nothing refuses, withdraws
        # or asserts consent is absent; it rides the report too.
        for rid in consent_ids:
            print("SIGNAL (non bloquant) : le dossier phq %r est publie sans bloc de "
                  "consent complet enregistre ; la publication reste la decision du "
                  "proprietaire - rien n'est refuse ici" % rid, file=sys.stderr)

    stale_note = stale_ref_year_note(settings.ref_year, today_year)
    notes_out = []
    if stale_note:
        print(stale_note, file=sys.stderr)
        notes_out.append(stale_note)

    try:
        # The gate renders the same entries the push will, so it sees the
        # same sources: dataset entries need the loaded projections (plan 2,
        # spec D-U3); a cv-only mapping keeps byte-identical behaviour.
        gate_data = dict(data, _datasets=datasets) if datasets is not None else data
        gate_report = verify_mapping(gate_data, mapping, data_dir, settings)
    except WpRefusal as exc:
        return _fail("REFUS: %s" % exc, str(exc), exit_code_for(exc))
    except (yaml.YAMLError, OSError) as exc:
        return _fail("ERREUR: %s" % exc, str(exc), 1)
    for cv_path, title in gate_report["unapproved"]:
        print("TITRE NON APPROUVE [%s] %s" % (cv_path, title), file=sys.stderr)

    if args.json:
        report = {"site": site, "entries": entries_report, "gate": gate_report,
                  "notes": notes_out}
        if datasets is not None:      # plan-3 keys, migration report shape untouched
            report["scan"] = scan_summary
            report["consent_signal"] = consent_ids
            report["formatting_only"] = formatting_only
            report["confidentiality"] = dataset.confidentiality_counts(datasets)
        print(json.dumps(report, ensure_ascii=False))

    return 1 if gate_report["unapproved"] else 0


if __name__ == "__main__":
    sys.exit(main())
