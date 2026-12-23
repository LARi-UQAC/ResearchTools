# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-10-02

"""
push_wp.py - push the researcher's rendered portfolio sections into
WordPress pages via the REST API.

Stage: the final step of the migration (D1). Reads and writes
content.raw, never content.rendered (D8). The anti-fabrication gate runs
here before any network call, in both dry run and --apply (D6). Every
write is verified by a read-back GET (spec section 9, review focus 5).
"""
import argparse
import datetime
import difflib
import html
import json
import os
import re
import sys

import yaml

import dataset
import html_format
from render import (dataset_entry_settings, derive_roll_year,
    load_render_settings, render_entry, split_entry_items, validate_mapping)
from verify_titles import verify_mapping
from wp_common import (
    atomic_write_text,
    configure_streams,
    client_from_config,
    error_report,
    get_path,
    make_session,
    render_block,
    site_base,
)
from wp_config import CONFIG_NAME, config_value, load_config
from wp_errors import WpRefusal, WpSyncError, WpWriteUnconfirmed, exit_code_for
from wp_paths import contained_path, resolve_data_dir


def block_inner(content, marker):
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the current text between one cvsync marker pair.

    Inputs:
        content (str): the page's current raw content.
        marker (str): the marker name.

    Outputs:
        inner (str or None): the text between the markers when the pair
        occurs exactly once, else None (ambiguous or absent).
    --------------------------------------------------------------------------
    """
    start = "<!-- cvsync:%s -->" % marker
    end = "<!-- /cvsync:%s -->" % marker
    pattern = re.compile(re.escape(start) + r"(.*?)" + re.escape(end), re.DOTALL)
    matches = pattern.findall(content)
    if len(matches) == 1:
        return matches[0]
    return None


def replace_between_markers(content, marker, block):
    """
    --------------------------------------------------------------------------
    Purpose:
        Replace the text between one cvsync marker pair with a new block.

    Inputs:
        content (str): the page's current raw content.
        marker (str): the marker name.
        block (str): the new HTML to place between the markers.

    Outputs:
        new_content (str): content with the marker pair's inner text replaced.

    Raises:
        WpSyncError: the marker pair occurs zero times or more than once,
        naming the marker.
    --------------------------------------------------------------------------
    """
    start = "<!-- cvsync:%s -->" % marker
    end = "<!-- /cvsync:%s -->" % marker
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.DOTALL)
    count = len(pattern.findall(content))
    if count != 1:
        raise WpSyncError(
            "markers %r occur %d time(s) in the page (expected exactly 1). Add\n  %s\n  ...\n  %s\n"
            "at the intended spot, then retry." % (marker, count, start, end)
        )
    replacement = start + "\n" + block + "\n" + end
    return pattern.sub(lambda _match: replacement, content)


def normalize_block(text):
    """
    --------------------------------------------------------------------------
    Purpose:
        Normalise a block of text for a change comparison that ignores
        line-ending style and surrounding whitespace.

    Inputs:
        text (str or None): the text to normalise.

    Outputs:
        normalised (str): "" for None, else \\r\\n -> \\n, then stripped.
    --------------------------------------------------------------------------
    """
    return (text or "").replace("\r\n", "\n").strip()


def section_size(data, entry, data_dir, settings):
    """
    --------------------------------------------------------------------------
    Purpose:
        Count the records of a mapping entry's section, so an empty one can
        be refused before it is pushed over real content. For a split-mode
        entry this counts records AFTER extras/exclusions/status filtering
        (M1, PR #50 review): a raw, non-empty section that filtering empties
        must read as empty, or the guard never catches it and the live page
        is overwritten with a boilerplate "Cumul : 0 subventions" block.
        markers/replace entries have no such pipeline, so they still count
        the raw node.

    Inputs:
        data (dict): the parsed cihr.json document.
        entry (dict): one mapping.yaml entry.
        data_dir (Path): the resolved researcher data folder (read by the
        split-mode filter for config/exclusions.yaml and *_extra.yaml).
        settings (render.RenderSettings): carries excluded_funding_statuses.

    Outputs:
        size (int): the record count, including a distinctions entry's own
        subkey; 1 for a non-empty, non-list node (e.g. a generic dotted
        path from parse_cv.py), 0 for an absent or empty one.

    Raises:
        WpRefusal: for a split-mode entry, transitively from
        split_entry_items -> _validate_extra_items (M3) when the entry's
        *_extra.yaml is malformed. Every caller of this function must
        catch WpRefusal (code-review finding, PR #50 round 3: an
        unguarded call site is exactly how this was missed once already).
    --------------------------------------------------------------------------
    """
    if entry.get("mode") == "split":
        # A dataset-sourced entry's records are NOT in the cv document;
        # split_entry_items reads data["_datasets"] and raises its own
        # named refusal when none is loaded (plan 2, spec D-U3). Checking
        # the cv_path key here first would read a full section as empty.
        if entry.get("source") != "dataset" and entry["cv_path"] not in data:
            return 0
        items, _notes = split_entry_items(entry, data, data_dir, settings)
        return len(items)
    try:
        node = get_path(data, entry["cv_path"])
    except KeyError:
        return 0
    if isinstance(node, list):
        return len(node)
    return 1 if node else 0


def plan_pages(mapping, data, data_dir, settings, roll_year=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Render every mapping entry and group the resulting blocks by page,
        in order of first appearance, so each page gets exactly one GET,
        one PUT and one read-back GET regardless of how many entries
        target it.

    Inputs:
        mapping (dict): the validated mapping.yaml document.
        data (dict): the parsed cihr.json document.
        data_dir (Path): the resolved researcher data folder.
        settings: a render.RenderSettings.
        roll_year (int or None): the year a dataset-sourced entry renders
            with, derived from --today by main() (R35 S1-B); None keeps the
            mapping's ref_year for every entry (migration path unchanged).

    Outputs:
        pages (list[dict]): one {"page_id", "labels", "blocks", "notes"}
        per page, "blocks" a list of {"marker", "label", "html"}.
    --------------------------------------------------------------------------
    """
    pages_by_id = {}
    order = []
    for entry in mapping.get("entries", []):
        page_id = entry["page_id"]
        if page_id not in pages_by_id:
            pages_by_id[page_id] = {"page_id": page_id, "labels": [], "blocks": [], "notes": []}
            order.append(page_id)
        page = pages_by_id[page_id]
        cv_path = entry["cv_path"]
        subkey = entry.get("subkey")
        label = cv_path + (":" + subkey if subkey else "")
        page["labels"].append(label)
        mode = entry.get("mode")

        if mode == "split":
            recent, history, notes = render_entry(entry, data, data_dir,
                                                  dataset_entry_settings(settings, entry, roll_year))
            page["notes"].extend("%s: %s" % (label, note) for note in notes)
            page["blocks"].append({"marker": entry["recent_marker"], "label": label + ":recent", "html": recent})
            # The history marker is always planned, even when history is empty
            # (an exclusion or a changed ref_year can empty it between runs):
            # otherwise a block already populated by an earlier push is never
            # revisited and stays stale on the live page indefinitely.
            if history.strip():
                heading = entry.get("history_heading", "Historique")
                history_html = "<h3>%s</h3>\n%s" % (html.escape(heading), history)
            else:
                history_html = ""
            page["blocks"].append({"marker": entry["history_marker"], "label": label + ":history", "html": history_html})
        elif mode == "markers":
            try:
                node = get_path(data, cv_path)
            except KeyError:
                node = None
            page["blocks"].append({"marker": entry["marker"], "label": label, "html": render_block(node, entry.get("heading", ""))})
        else:  # replace
            try:
                node = get_path(data, cv_path)
            except KeyError:
                node = None
            page["blocks"].append({"marker": None, "label": label, "html": render_block(node, entry.get("heading", ""))})

    return [pages_by_id[page_id] for page_id in order]


def _utc_now():
    """
    --------------------------------------------------------------------------
    Purpose:
        The current time in UTC, as an aware datetime (L4, PR #50 review):
        datetime.datetime.utcnow() is deprecated since 3.12 and returns a
        naive datetime that is easy to mix up with local time by accident.

    Inputs:
        none

    Outputs:
        now (datetime.datetime): timezone-aware, UTC.
    --------------------------------------------------------------------------
    """
    return datetime.datetime.now(datetime.timezone.utc)


def _write_backup(data_dir, page_id, raw_content, now):
    """
    --------------------------------------------------------------------------
    Purpose:
        Snapshot a page's content.raw exactly as it was read, before any
        PUT touches it (M5, PR #50 review: a hand-edit overwritten with no
        warning had no way back).

    Inputs:
        data_dir (Path): the resolved researcher data folder.
        page_id (int): the WordPress page id.
        raw_content (str): the page's content.raw before this push's edits.
        now (callable): takes no arguments, returns an object with
        strftime (tests inject a fixed one; _utc_now by default - R19:
        never read directly inside the logic under test).

    Outputs:
        path (Path): the backup file written, under
        <data_dir>/backups/page-<page_id>-<timestamp>.html.
    --------------------------------------------------------------------------
    """
    backups_dir = contained_path(data_dir, "backups")
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = now().strftime("%Y%m%dT%H%M%SZ")
    path = backups_dir / ("page-%d-%s.html" % (page_id, stamp))
    atomic_write_text(path, raw_content)
    return path


def _process_page(client, page, apply, data_dir=None, now=None, snippet_chars=None,
                   state=None, accept_drift=False):
    """
    --------------------------------------------------------------------------
    Purpose:
        Push one planned page: GET its current content, apply every block,
        and (in --apply) PUT the result and verify it with a read-back GET.
        Before writing, re-checks the page's modified_gmt against the value
        from the initial GET and refuses rather than overwriting if it
        changed - someone edited the page while this push was running (Q6,
        PR #50 review, owner decision 2026-10-16). A pre-image backup is
        taken right before the PUT regardless (M5).

    Inputs:
        client: a WpClient (or a fake with the same get_json/put_json contract).
        page (dict): one plan_pages() entry ("page_id", "labels", "blocks", "notes").
        apply (bool): False means dry run - no PUT, no concurrent-edit
        re-check, no backup; the function stops at "would-change".
        data_dir (Path or None): when given, enables the pre-image backup
        (M5); None skips it (no researcher data folder at hand, e.g. a test).
        now (callable or None): see _write_backup; None uses the real clock.
        snippet_chars (int or None): how much of a failed PUT's response
        body to keep in the error message (config key
        http.error_body_snippet_chars). None loads it here directly, for a
        caller with no config already in hand (e.g. a test); main() always
        passes the value it already loaded in its own try/except WpRefusal
        block, so a missing key is refused before any page is processed
        rather than raised uncaught here (code-review finding, PR #50
        round 3).
        state (dict or None): the drift baseline (dataset.load_state, spec
        D-U6), update mode only; None disables the drift check entirely,
        so the migration path is byte-identical to its pre-plan-3 self.
        When given (apply mode), every marker block whose CURRENT live
        content hashes away from its baseline entry is a hand edit made
        inside the markers since the last push, UNLESS the parsed token
        streams of the live and planned blocks are equal (the D-U8.4
        reformat classification - only whitespace moved, plan 4): a real
        hand edit refuses the page with status "drift" and the diff rows,
        unless accept_drift; a reformat passes the gate and migrates the
        baseline on the verified write.
        accept_drift (bool): --accept-drift --yes - the owner saw the diff
        and chose to overwrite knowingly; the pre-write backup below still
        captures the hand edit.

    Outputs:
        result (dict): {"page_id", "labels", "status", "blocks", "error",
        "notes"} (plus "drifts"/"block_hashes" when relevant). status is
        one of "unchanged", "would-change", "updated", "drift" (a hand
        edit inside a marker since the baseline - refused, no PUT) or
        "failed" - including a page changed concurrently, a replace error,
        a dropped read, or a write that failed its read-back. A block whose
        baseline hash missed but whose PARSED token stream is unchanged is
        the D-U8.4 reformat classification, not drift: its block report
        carries "formatting_only": true, a page that wrote such blocks
        carries "reformats" (markers and labels only - ids, never values,
        F9c), and the read-back hashes migrate the baseline with the
        verified write (plan 4's design call, pinned by
        TestDriftClassification in Test/test_html_format.py).
        "block_hashes" carries the READ-BACK hash of every marker block
        the page verified: the state file remembers what the site proved
        to hold, never what was merely planned. Diff TEXT stays out of
        the result (a hand edit is page content): the caller prints it to
        stderr only, keeping the JSON report's ids-and-hashes discipline
        (F9c).
    --------------------------------------------------------------------------
    """
    page_id = page["page_id"]
    route = "/wp-json/wp/v2/pages/%d" % page_id
    notes = list(page.get("notes", []))

    try:
        body = client.get_json(route, {"context": "edit", "_fields": "content,modified_gmt"})
    except WpSyncError as exc:
        return {"page_id": page_id, "labels": page["labels"], "status": "failed", "blocks": [], "error": str(exc), "notes": notes}

    initial_modified_gmt = (body or {}).get("modified_gmt")
    raw = ((body or {}).get("content") or {}).get("raw")
    if raw is None:
        return {
            "page_id": page_id,
            "labels": page["labels"],
            "status": "failed",
            "blocks": [],
            "error": "the credential lacks edit rights: content.raw is absent (rendered content is never used)",
            "notes": notes,
        }

    working = raw
    block_reports = []
    any_changed = False
    replace_error = None
    for block in page["blocks"]:
        marker = block["marker"]
        new_html = block["html"]
        old_inner = working if marker is None else (block_inner(working, marker) or "")
        changed = normalize_block(old_inner) != normalize_block(new_html)
        any_changed = any_changed or changed
        block_reports.append({"marker": marker, "label": block["label"], "old_chars": len(old_inner), "new_chars": len(new_html), "changed": changed})
        if marker is None:
            working = new_html
        else:
            try:
                working = replace_between_markers(working, marker, new_html)
            except WpSyncError as exc:
                replace_error = str(exc)
                break

    if replace_error is not None:
        return {"page_id": page_id, "labels": page["labels"], "status": "failed", "blocks": block_reports, "error": replace_error, "notes": notes}

    # Drift check (plan 3 task 3, spec D-U6): every marker block whose
    # live content hashes away from the baseline was hand-edited inside
    # the markers since the last push. Checked on the ORIGINAL page
    # content, over EVERY baselined block - not only the changed ones -
    # so an unchanged-but-hand-edited block is caught too. Only apply
    # mode reaches here with a state (a dry run writes nothing and
    # refuses nothing over drift; the migration path passes none).
    drifts = []
    reformats = []
    if state is not None and apply:
        for block in page["blocks"]:
            marker = block["marker"]
            if marker is None or marker not in state:
                continue  # no baseline for this marker: no comparison to make
            live_inner = block_inner(raw, marker) or ""
            current_hash = dataset.block_hash(live_inner)
            if current_hash == state[marker]["hash"]:
                continue
            # PLAN 4 DESIGN CALL (memory.md "Do not", spec D-U8.4), made
            # here explicitly: this gate hashes the NORMALIZED block, so
            # the first push after the formatter shipped is a planned
            # formatted block versus a baseline hashed from the OLD
            # condensed render - a hash miss that is not a hand edit. The
            # gate is classified, never weakened: is_formatting_only
            # compares the PARSED token streams of the live and planned
            # blocks (same text, same links, only whitespace moved). Only
            # whitespace equal -> the D-U8.4 reformat: it passes the gate
            # (the block report carries "formatting_only", the page result
            # gains "reformats"; the page status stays the plain push
            # statuses), and the baseline migrates with
            # the verified write (the block_hashes of the read-back
            # already advance state for a verified page - no special
            # casing of the write path is needed). Any token difference
            # (a word, a tag, an attribute, a link) - or a side that does
            # not parse, or an empty live block - keeps the plan-3
            # refusal, the diff on stderr, zero PUTs. A hand edit that
            # only ADDS whitespace inside a block classifies as a
            # reformat and is canonically rewritten: it carries no
            # content, the rewrite is DOM-equivalent, and the pre-write
            # backup holds the exact bytes (stated in code docs, pinned
            # by TestDriftClassification in test_html_format.py). The
            # normalization guard above keeps plan 3's OTHER drift case
            # honest: live content byte-equal to what the tool writes but
            # the baseline hash stale (a forged or old entry) is NOT a
            # reformat - nothing would move - it stays drift and needs
            # --accept-drift to re-baseline (test_push_wp's
            # accept-drift-on-unchanged-page test pins this unchanged).
            if (normalize_block(live_inner) != normalize_block(block["html"])
                    and html_format.is_formatting_only(live_inner, block["html"])):
                reformats.append({"marker": marker, "label": block["label"],
                                  "baseline_hash": state[marker]["hash"],
                                  "current_hash": current_hash})
                continue
            # live_text/planned_text serve the refusal-time diff on
            # stderr only; main() strips them from the JSON report (the
            # live page may carry hand-written content - it goes to the
            # human staring at the anomaly, never into a file).
            drifts.append({"marker": marker, "label": block["label"],
                           "baseline_hash": state[marker]["hash"],
                           "current_hash": current_hash,
                           "live_text": live_inner,
                           "planned_text": block["html"]})
        by_marker = {blk["marker"]: blk for blk in block_reports}
        for reformat in reformats:
            report = by_marker.get(reformat["marker"])
            if report is not None:
                report["formatting_only"] = True
        if drifts and not accept_drift:
            return {"page_id": page_id, "labels": page["labels"], "status": "drift",
                    "blocks": block_reports, "error": None, "notes": notes, "drifts": drifts}

    if not any_changed:
        result = {"page_id": page_id, "labels": page["labels"], "status": "unchanged", "blocks": block_reports, "error": None, "notes": notes}
        if drifts:
            result["drifts"] = drifts  # accepted drift, nothing to change: re-baseline downstream
        if state is not None and apply and drifts:
            # R35 (plan 3): an ACCEPTED drift on a page with nothing to
            # write still needs the read-back hashes below - the live
            # blocks are verified content the owner agreed to keep, and a
            # baseline that never adopts them makes every later --apply
            # refuse again over an already-accepted state.
            result["block_hashes"] = {
                block["marker"]: dataset.block_hash(block_inner(raw, block["marker"]) or "")
                for block in page["blocks"] if block["marker"] is not None
            }
            return result
        if state is None and apply:
            # no baseline at all (first update-mode contact, apply only -
            # a dry run writes nothing and claims nothing): an unchanged
            # page still establishes it, the live content is what a
            # verified push would have put there.
            result["block_hashes"] = {
                block["marker"]: dataset.block_hash(block_inner(raw, block["marker"]) or "")
                for block in page["blocks"] if block["marker"] is not None
            }
        return result

    if not apply:
        return {"page_id": page_id, "labels": page["labels"], "status": "would-change", "blocks": block_reports, "error": None, "notes": notes}

    if initial_modified_gmt is None:
        notes = notes + ["modified_gmt unavailable - concurrent-edit check skipped"]
    else:
        try:
            recheck_body = client.get_json(route, {"_fields": "modified_gmt"})
        except WpSyncError as exc:
            return {"page_id": page_id, "labels": page["labels"], "status": "failed", "blocks": block_reports, "error": "concurrent-edit re-check failed: %s" % exc, "notes": notes}
        current_modified_gmt = (recheck_body or {}).get("modified_gmt")
        if current_modified_gmt != initial_modified_gmt:
            return {
                "page_id": page_id,
                "labels": page["labels"],
                "status": "failed",
                "blocks": block_reports,
                "error": (
                    "page changed since it was read (modified_gmt %r -> %r); someone edited it "
                    "while this push ran - refusing to overwrite, retry the push"
                    % (initial_modified_gmt, current_modified_gmt)
                ),
                "notes": notes,
            }

    if data_dir is not None:
        backup_path = _write_backup(data_dir, page_id, raw, now or _utc_now)
        notes = notes + ["pre-image backed up to %s" % backup_path]

    status_code = None
    body_text = ""
    try:
        status_code, body_text = client.put_json(route, {"content": working})
    except WpWriteUnconfirmed as exc:
        notes = notes + ["write unconfirmed: %s" % exc]

    if status_code is not None and status_code not in (200, 201):
        if snippet_chars is None:
            snippet_chars = config_value(load_config(), "http.error_body_snippet_chars", CONFIG_NAME)
        return {
            "page_id": page_id,
            "labels": page["labels"],
            "status": "failed",
            "blocks": block_reports,
            "error": "HTTP %s: %s" % (status_code, (body_text or "")[:snippet_chars]),
            "notes": notes,
        }

    try:
        readback_body = client.get_json(route, {"context": "edit", "_fields": "content"})
    except WpSyncError as exc:
        return {"page_id": page_id, "labels": page["labels"], "status": "failed", "blocks": block_reports, "error": "read-back failed: %s" % exc, "notes": notes}

    readback_raw = ((readback_body or {}).get("content") or {}).get("raw")
    verified = readback_raw is not None
    if verified:
        check_content = readback_raw
        for block in page["blocks"]:
            marker = block["marker"]
            actual = check_content if marker is None else (block_inner(check_content, marker) or "")
            if normalize_block(actual) != normalize_block(block["html"]):
                verified = False
                break

    if not verified:
        return {"page_id": page_id, "labels": page["labels"], "status": "failed", "blocks": block_reports, "error": "write not verified by read-back", "notes": notes}

    result = {"page_id": page_id, "labels": page["labels"], "status": "updated", "blocks": block_reports, "error": None, "notes": notes}
    if drifts:
        result["drifts"] = drifts
    if reformats:
        result["reformats"] = [{"marker": r["marker"], "label": r["label"]} for r in reformats]
    result["block_hashes"] = {
        block["marker"]: dataset.block_hash(block_inner(readback_raw, block["marker"]) or "")
        for block in page["blocks"] if block["marker"] is not None
    }
    return result


def run_push(client, pages, apply, data_dir=None, now=None, snippet_chars=None,
             state=None, accept_drift=False):
    """
    --------------------------------------------------------------------------
    Purpose:
        Push every planned page: one GET, at most one PUT, and (when a PUT
        was attempted) one read-back GET, per page.

    Inputs:
        client: a WpClient (or a fake with the same get_json/put_json contract).
        pages (list[dict]): plan_pages' result.
        apply (bool): False means dry run - no PUT is ever sent.
        data_dir (Path or None): when given, content.raw is snapshotted to
        <data_dir>/backups/ before each PUT (M5); None skips the backup
        (a caller with no researcher data folder at hand, e.g. a test).
        now (callable or None): see _write_backup; None uses the real clock.
        snippet_chars (int or None): forwarded to _process_page; see its
        own docstring. main() always supplies it.
        state / accept_drift: forwarded to _process_page (the drift
        baseline, spec D-U6). None/False keep the pre-plan-3 behaviour
        exactly - the migration path never carries a baseline.

    Outputs:
        results (list[dict]): one {"page_id", "labels", "status", "blocks",
        "error", "notes"} per page. status is one of "unchanged",
        "would-change", "updated" or "failed".
    --------------------------------------------------------------------------
    """
    return [
        _process_page(client, page, apply, data_dir=data_dir, now=now,
                      snippet_chars=snippet_chars, state=state, accept_drift=accept_drift)
        for page in pages
    ]


def main(argv=None, environ=None, client_factory=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        CLI entry point: validate, gate, then push the researcher's
        portfolio sections to WordPress.

    Inputs:
        argv (list[str] or None): CLI arguments; None reads sys.argv.
        environ (Mapping[str, str] or None): the process environment;
        None reads os.environ (tests inject a fake).
        client_factory (callable or None): when given, called as
        client_factory(data_dir, environ, site) to build the HTTP client;
        tests use this to inject a fake client with no network at all.

    Outputs:
        exit_code (int): 0 on success, 1 if any page failed (a WpSyncError
        at setup also returns 1), 2 on a refusal by design. Every refusal
        (bad mapping, --apply without --yes, an empty section, a gate
        failure) happens before any client is built.
    --------------------------------------------------------------------------
    """
    configure_streams()
    environ = environ if environ is not None else os.environ
    parser = argparse.ArgumentParser(description="Push the researcher's CV content into WordPress pages.")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--cv", default="cihr.json")
    parser.add_argument("--mapping", default="config/mapping.yaml")
    parser.add_argument("--today", help="injected current date YYYY-MM-DD (R19): the roll "
                       "reference year of dataset-sourced entries - the SAME value given "
                       "to preview.py, so dry-run and apply plan exactly what the preview "
                       "showed (spec D-U4, R35 round-1 finding S1-B). A cv-only mapping "
                       "never reads it.")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--accept-drift", action="store_true",
                        help="update mode: proceed over a block whose live content differs from "
                             "the dataset/state.json baseline (a hand edit inside the markers, "
                             "spec D-U6). Requires --yes; the pre-write backup keeps the hand edit.")
    parser.add_argument("--allow-empty-section", action="store_true")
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
        with open(cv_file, "r", encoding="utf-8") as handle:
            data = json.load(handle)

        # Plan 2 (spec D-U3): an entry declaring source: dataset takes its
        # records from the loaded dataset, exactly as preview does - the
        # same load, the same projection, so preview, dry-run and apply
        # render the same blocks. A cv-only mapping never touches the
        # dataset (migration behaviour byte-identical, and a missing
        # dataset directory stays nobody's business for it).
        dataset_entries = [e for e in mapping["entries"]
                           if e.get("mode") == "split" and e.get("source") == "dataset"]
        # S2-C: validate a malformed --today wherever it appears (preview
        # refuses it too), before deciding whether any entry reads it.
        if args.today is not None:
            derive_roll_year(args.today, "--today")
        roll_year = None
        datasets = None
        consent_ids = []
        if args.accept_drift and not args.yes:
            # stop-and-ask discipline (owner decision 3): accepting drift is
            # a write choice, so it carries the same confirmation as --apply.
            raise WpRefusal("--accept-drift requires --yes")
        if dataset_entries:
            try:
                datasets = dataset.load_dataset(data_dir)
            except WpSyncError as exc:      # a missing dataset dir names itself and says how to fix it
                code = exit_code_for(exc)
                label = "REFUS" if code == 2 else "ERREUR"
                return _fail("%s: %s" % (label, exc), str(exc), code)
            data = dict(data, _datasets=datasets)
            # Consent SIGNAL (plan 3 task 1, owner decision 1): non-blocking,
            # ids only, never a claim that consent is absent - it reports
            # what the dataset RECORDS, and nothing here refuses over it.
            consent_ids = dataset.consent_signal(datasets)
            for rid in consent_ids:
                print("SIGNAL (non bloquant) : le dossier phq %r est publie sans bloc de "
                      "consent complet enregistre ; la publication reste la decision du "
                      "proprietaire - rien n'est refuse ici" % rid, file=sys.stderr)
            # R35 round 2, S2-A: the SAME default derivation preview uses
            # (spec D-U4: --today's year, else the system date's), so push
            # without --today plans exactly what preview without --today
            # showed. Reading the clock once here, at the CLI boundary, is
            # what preview already does (R19); a cv-only mapping never
            # reaches this branch, so migration output is untouched.
            today = args.today if args.today is not None else datetime.date.today().isoformat()
            roll_year = derive_roll_year(today, "--today")
            today_value = today     # the pushed_on stamp of the drift baseline (R19: this one clock read)

        if args.apply and not args.yes:
            raise WpRefusal("--apply requires --yes")

        if not args.allow_empty_section:
            for entry in mapping["entries"]:
                if section_size(data, entry, data_dir, settings) == 0:
                    raise WpRefusal(
                        "entry %r (page %s) has an empty section; pass --allow-empty-section to override"
                        % (entry["cv_path"], entry["page_id"])
                    )

        gate_report = verify_mapping(data, mapping, data_dir, settings)
        if gate_report["unapproved"]:
            for cv_path, title in gate_report["unapproved"]:
                print("TITRE NON APPROUVE [%s] %s" % (cv_path, title), file=sys.stderr)
            raise WpRefusal("%d unapproved title(s); push refused" % len(gate_report["unapproved"]))

        # Pages are planned BEFORE the client exists so the anti-leak scan
        # below keeps D6's position: a refusal here means no HTTP call of
        # any kind happened (plan 2's tests already pinned this ordering
        # for the gate; planning is pure local work).
        pages = plan_pages(mapping, data, data_dir, settings, roll_year=roll_year)

        # Anti-leak scan (plan 3 task 2, spec D-U2 depth 2): every withheld
        # value of the loaded dataset is searched in every block this push
        # would send, in preview/dry-run/apply alike (the same check the
        # preview runs - one seam, dataset.scan). A hit is a refusal (exit
        # 2) naming id:field and location, never the value. Exemptions are
        # REPORTED (R8), never silent. A cv-only push never reaches here:
        # no dataset, no scan, no report keys (migration unchanged).
        scan_result = None
        if datasets is not None:
            minimum = dataset.scan_minimum()
            texts = {}
            for page in pages:
                for block in page["blocks"]:
                    if block["html"]:
                        texts["%s [%s]" % (page["page_id"], block["label"])] = block["html"]
            scan_result = dataset.scan(texts, datasets, minimum)
            if scan_result.leaks:
                detail = "; ".join(leak.describe() for leak in scan_result.leaks)
                for leak in scan_result.leaks:
                    print("FUITE : donnee conferee retenue dans la sortie [%s] - valeur jamais "
                          "affichee" % leak.describe(), file=sys.stderr)
                raise WpRefusal(
                    "anti-leak scan refused the push (%d withheld value(s) found in rendered "
                    "output, values never echoed): %s" % (len(scan_result.leaks), detail))

        config = load_config()
        snippet_chars = config_value(config, "http.error_body_snippet_chars", CONFIG_NAME)

        site = site_base(mapping, environ)
        if client_factory is not None:
            client = client_factory(data_dir, environ, site)
        else:
            client = client_from_config(make_session(data_dir, environ, require_nonce=True), site, config)
        pushed_on = today_value if datasets is not None else None
    except WpRefusal as exc:
        return _fail("REFUS: %s" % exc, str(exc), exit_code_for(exc))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return _fail("ERREUR: %s" % exc, str(exc), 1)

    # Drift baseline (plan 3 task 3, spec D-U6): read at the CLI boundary,
    # update-mode apply only. Absent state.json -> no_baseline: the first
    # update-mode push runs the drift check against nothing, pushes, and
    # establishes the baseline below (its proof is the seeding equivalence,
    # seed_dataset.py). A corrupted baseline is a named failure, never a
    # silent "no drift" (load_state raises).
    state = None
    drift_status = None
    if datasets is not None and args.apply:
        try:
            state = dataset.load_state(data_dir)
        except WpSyncError as exc:
            # R35 (plan 3): this read sits after main()'s try/except
            # closed - a corrupt baseline was an uncaught traceback. It is
            # a failure (exit 1), named, and no page request has happened
            # yet (run_push comes below).
            return _fail("ERREUR: %s" % exc, str(exc), exit_code_for(exc))
        if state is None:
            drift_status = "no_baseline"
            print("BASELINE: aucun dataset/state.json - cette premiere mise a jour etablit la "
                  "reference de drift apres lecture-verifiee (la preuve d'equivalence vient du "
                  "semois: seed_dataset.py)", file=sys.stderr)
        else:
            drift_status = "baselined"

    results = run_push(client, pages, args.apply, data_dir=data_dir,
                       snippet_chars=snippet_chars, state=state,
                       accept_drift=args.accept_drift)

    drifted = any(r["status"] == "drift" for r in results)
    if drifted:
        drift_status = "drift"   # the anomaly the run stopped on (D-U6)
    elif datasets is not None and args.apply and args.accept_drift and any(
            r.get("drifts") for r in results):
        drift_status = "drift_accepted"

    print("Site : %s  (--apply=%s)" % (site, "OUI" if args.apply else "non, simulation"), file=sys.stderr)
    for result in results:
        print("[page %s] %s: %s" % (result["page_id"], ", ".join(result["labels"]), result["status"]), file=sys.stderr)
        for note in result["notes"]:
            print("  note: %s" % note, file=sys.stderr)
        for reformat in result.get("reformats", []):
            # D-U8.4 classification shown, not waved through unseen: the
            # operator reads the gate opened for a reformat (marker only -
            # ids, never values, F9c).
            print("  reformat [%s]: seuls des blancs deplaces (texte analyse identique) - "
                  "reformatte pousse, baseline migree avec la lecture-verifiee"
                  % reformat["marker"], file=sys.stderr)
        for drift in result.get("drifts", []):
            # the diff is shown at refusal time (owner decision 3: an
            # anomaly halts the run and asks). Live page content goes to
            # stderr only - never the JSON report, never withheld dataset
            # values (the page is what the site holds, by definition
            # published).
            print("  DRIFT [%s]: le bloc en ligne differe de la derniere poussee verifiee "
                  "(hash %s -> %s)" % (drift["marker"],
                                       drift["baseline_hash"][:12], drift["current_hash"][:12]),
                  file=sys.stderr)
            for line in difflib.unified_diff(
                    (drift.get("live_text") or "").splitlines(),
                    (drift.get("planned_text") or "").splitlines(),
                    fromfile="bloc en ligne (acte actuel)", tofile="bloc planifie", lineterm=""):
                print("    %s" % line, file=sys.stderr)
        if result["error"]:
            print("  erreur: %s" % result["error"], file=sys.stderr)
    if drifted:
        print("ARRET (anomalie de drift, D-U6): relancer avec --accept-drift --yes pour "
              "ecrire en connaissance de cause, ou recuperer le bloc a la main puis "
              "re-pousser. La sauvegarde pre-ecriture garde toute edition acceptee.",
              file=sys.stderr)

    # The baseline advances ONLY in update mode, ONLY for pages this run
    # verified: a "drift" refusal re-baselines nothing (the next default
    # run refuses again - the test pins it) and a "failed" page (dropped
    # write, lost read-back) keeps its old entries: state remembers what
    # the site proved to hold, never what was merely planned. The
    # migration path (no dataset) never reads or writes state.json - its
    # behaviour on existing fixtures is unchanged, acceptance included.
    if datasets is not None and args.apply:
        new_state = dict(state or {})
        changed = False
        for result in results:
            if result["status"] in ("updated", "unchanged"):
                for marker, digest in (result.get("block_hashes") or {}).items():
                    new_state[marker] = {"hash": digest, "pushed_on": pushed_on}
                    changed = True
        if changed:
            try:
                dataset.save_state(new_state, data_dir)
            except OSError as exc:      # the push happened; the baseline could not follow
                print("ERREUR: baseline %s: %s (le drift ne sera pas detecte au prochain run "
                      "tant que ce fichier n'est pas reparable)" % (
                          dataset.DATASET_DIRNAME + "/state.json", exc), file=sys.stderr)
                return 1

    # Migration report shape stays what it was (acceptance): the plan-3
    # keys appear only for a dataset-sourced push.
    if datasets is None:
        for result in results:
            result.pop("block_hashes", None)

    failed = any(r["status"] == "failed" for r in results)

    if args.json:
        report = {"site": site, "apply": args.apply, "gate": gate_report, "pages": results,
                  "exit_code": 2 if drifted else (1 if failed else 0)}
        if datasets is not None:
            # update-mode keys, absent for migration (its report shape is
            # untouched - the acceptance criterion).
            report["consent_signal"] = consent_ids
            report["scan"] = {
                "leaks": [leak.describe() for leak in (scan_result.leaks if scan_result else [])],
                "exempt": [pv.describe() for pv in (scan_result.exempt if scan_result else [])],
            }
            report["drift"] = {"status": drift_status,
                               "accept_drift": bool(args.accept_drift)}
            report["confidentiality"] = dataset.confidentiality_counts(datasets)
            for result in report["pages"]:
                for drift in result.get("drifts", []):
                    drift.pop("live_text", None)      # stderr is their only
                    drift.pop("planned_text", None)   # destination (F9c)
        else:
            for result in report["pages"]:
                result.pop("drifts", None)            # a cv page never has them
        print(json.dumps(report, ensure_ascii=False))

    return 2 if drifted else (1 if failed else 0)


if __name__ == "__main__":
    sys.exit(main())
