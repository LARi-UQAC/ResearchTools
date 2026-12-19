# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
license_header - check, apply and refresh the licence header of every file (Issue #137, R40).

Modes (exactly one): --check judges the file universe and exits 2 on a missing, foreign,
unsupported or non-UTF-8 file, --apply adds the four-line header (SPDX identifier read from
LICENSE, holder, author, creation date), --refresh rewrites the identifier and holder lines of an
existing header, and --manifest writes the provenance manifest. --dry-run reports what --apply or
--refresh would do and writes nothing. A whole-universe --apply or --refresh needs --yes unless it
is a dry run. The author of a tracked file is its first git author mapped through the `authors`
table, the author of an untracked file is the profile named by the attestation record, and the
tool refuses when there is no record (R8). main() is the only place that reads the clock.

Exit codes (R12): 0 fine, 2 a violation or a refusal, 1 a failure (bad data file, git failure).
The JSON report (--json-out) is deterministic (R17). Settings live in
scripts/docs/license-header.json. Standard library only.

Pipeline stage: called by the offline suite, the pre-commit stage, the Claude Code write guard
and the pull-request workflow, which passes --config and --licence-file from the base branch.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from typing import Optional

import license_header_core as core
import license_header_git as git_layer
import license_header_manifest as manifest_module

VIOLATIONS = ("missing", "foreign", "unsupported", "not_utf8")


def _inside(repo_root: Path, rel: str) -> Optional[Path]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Resolve a repository-relative path and keep it inside the repository (R24).

    Inputs:
        repo_root (Path): repository folder. rel (str): relative path.

    Outputs:
        Optional[Path]: the resolved file path, None when it resolves outside the repository (a
        tracked symlink to a file elsewhere, a `..` path) or is not a regular file.
    --------------------------------------------------------------------------
    """
    root = Path(repo_root).resolve()
    target = (root / rel).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return None
    return target if target.is_file() else None


def _read(repo_root: Path, rel: str) -> Optional[bytes]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read a file of the repository, None when there is nothing safe to read.

    Inputs:
        repo_root (Path): repository folder. rel (str): relative path.

    Outputs:
        Optional[bytes]: the bytes, None for a missing file, a folder (a submodule path is listed by
        git as a path) or a path that resolves outside the repository, so such a path is never
        judged and never written.
    --------------------------------------------------------------------------
    """
    target = _inside(repo_root, rel)
    return target.read_bytes() if target is not None else None


def _write(repo_root: Path, rel: str, data: bytes) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Write a file of the repository, never one that resolves outside it (R24).

    Inputs:
        repo_root (Path), rel (str), data (bytes).

    Outputs:
        None.

    Raises:
        ValueError: the path resolves outside the repository.
    --------------------------------------------------------------------------
    """
    target = _inside(repo_root, rel)
    if target is None:
        raise ValueError(f"refusing to write outside the repository: {rel}")
    target.write_bytes(data)


def run_check(repo_root: Path, config: core.Config, licence_id: str, rels: list, timeout_s: int,
              staged: bool = False) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Judge every file of a list.

    Inputs:
        repo_root (Path), config (Config), licence_id (str), rels (list[str]): relative paths,
        timeout_s (int): git timeout, used only to read a staged blob. staged (bool): judge the
        bytes of the index (what the commit records) instead of the working tree.

    Outputs:
        dict: mode, counts (verdict to number), files (sorted by path, each {path, verdict}) and
        exit (2 when a file is missing, foreign, unsupported or not UTF-8, else 0).
    --------------------------------------------------------------------------
    """
    files = []
    counts: dict = {}
    for rel in sorted(set(rels)):
        data = git_layer.read_staged(repo_root, rel, timeout_s) if staged else _read(repo_root, rel)
        verdict = core.classify(rel, data, config, licence_id)
        files.append({"path": rel, "verdict": verdict})
        counts[verdict] = counts.get(verdict, 0) + 1
    exit_code = 2 if any(f["verdict"] in VIOLATIONS for f in files) else 0
    return {"mode": "check", "counts": counts, "files": files, "exit": exit_code}


def _mapped_author(config: core.Config, email: str) -> Optional[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Map a git e-mail address to a display name through the `authors` table.

    Inputs:
        config (Config): settings. email (str): the address, compared case-insensitively.

    Outputs:
        Optional[str]: the display name, None when the address has no entry.
    --------------------------------------------------------------------------
    """
    wanted = email.strip().lower()
    for address, name in config.authors.items():
        if address.strip().lower() == wanted:
            return str(name)
    return None


def _author_and_date(repo_root: Path, rel: str, config: core.Config, today: str, record: Optional[dict],
                     timeout_s: int, index: Optional[dict] = None) -> tuple:
    """
    --------------------------------------------------------------------------
    Purpose:
        Decide the author and the creation date of a file that needs a header.

    Inputs:
        repo_root (Path), rel (str), config (Config), today (str): date given to an untracked
        file, record (Optional[dict]): the attestation record, timeout_s (int).

    Outputs:
        tuple[str, str, str]: (action, author, created). The action is empty when the author is
        known, `unmapped_author` for a tracked file whose first author has no entry, `refused`
        for an untracked file with no record or no usable profile. The history comes from `index`
        (git_layer.history_index) when it holds the path, else from one git call per question.
    --------------------------------------------------------------------------
    """
    known = (index or {}).get(rel)
    if known is not None:
        created, first = known.created, known.first_author
    else:
        created = git_layer.creation_date(repo_root, rel, timeout_s)
        first = git_layer.first_author(repo_root, rel, timeout_s) if created else None
    if created:
        name = _mapped_author(config, first[1]) if first else None
        if not name:
            return ("unmapped_author", "", created)
        return ("", name, created)
    if not record or not record.get("profile"):
        return ("refused", "", today)
    try:
        return ("", git_layer.profile_author_name(repo_root, str(record["profile"])), today)
    except ValueError:
        return ("refused", "", today)


def run_apply(repo_root: Path, config: core.Config, licence_id: str, rels: list, today: str,
              record: Optional[dict], dry_run: bool, timeout_s: int) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Add the header to every file of a list that lacks one.

    Inputs:
        repo_root (Path), config (Config), licence_id (str), rels (list[str]), today (str):
        creation date of an untracked file, record (Optional[dict]): the attestation record,
        dry_run (bool): report only, timeout_s (int): git timeout.

    Outputs:
        dict: mode, dry_run, counts, files (each {path, action}) and exit. Actions: added,
        unchanged (already ok), skipped (a verdict that a header cannot fix), unmapped_author,
        refused. The exit is 2 when any file ends refused or unmapped_author.

    Raises:
        GitError: git failed.
    --------------------------------------------------------------------------
    """
    files = []
    counts: dict = {}
    index = git_layer.history_index(repo_root, config.history_timeout_s)
    for rel in sorted(set(rels)):
        data = _read(repo_root, rel)
        verdict = core.classify(rel, data, config, licence_id)
        if verdict == "ok":
            action = "unchanged"
        elif verdict != "missing":
            action = "skipped"
        else:
            action, author, created = _author_and_date(repo_root, rel, config, today, record, timeout_s, index)
            if not action:
                kind = core.kind_for(rel, config)
                header = core.build_header(config, kind, licence_id, int(created[:4]), author, created)
                new = core.insert_header(data, kind, header, config)
                if not dry_run and new != data:
                    _write(repo_root, rel, new)
                action = "added"
        files.append({"path": rel, "action": action})
        counts[action] = counts.get(action, 0) + 1
    bad = counts.get("refused", 0) + counts.get("unmapped_author", 0)
    return {"mode": "apply", "dry_run": dry_run, "counts": counts, "files": files, "exit": 2 if bad else 0}


def run_refresh(repo_root: Path, config: core.Config, licence_id: str, rels: list, today: str,
                record: Optional[dict], dry_run: bool, timeout_s: int) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Rewrite the identifier and holder lines of the headers this tool wrote.

    Inputs:
        Same as run_apply (today and record are accepted for the same signature and unused).

    Outputs:
        dict: mode, dry_run, counts, files (each {path, action}) and exit 0. Actions: refreshed,
        unchanged, skipped. A header without the four lines of this tool (author and creation
        date present) is foreign and left alone. The author, the creation date and the year of
        the copyright line are kept.
    --------------------------------------------------------------------------
    """
    files = []
    counts: dict = {}
    for rel in sorted(set(rels)):
        data = _read(repo_root, rel)
        kind = core.kind_for(rel, config)
        action = "skipped"
        if data is not None and kind is not None and core.classify(rel, data, config, licence_id) not in (
                "excluded", "third_party", "table", "unsupported", "not_utf8"):
            text, _, _ = core._decode(data)
            found = core.parse_header(text, kind, config)
            if found is not None and found.author and found.created:
                year_match = re.match(r"\d{4}", found.holder_line)
                year = int(year_match.group(0)) if year_match else int(found.created[:4])
                header = core.build_header(config, kind, licence_id, year, found.author, found.created)
                new = core.refresh_header(data, kind, header, config)
                if new != data:
                    if not dry_run:
                        _write(repo_root, rel, new)
                    action = "refreshed"
                else:
                    action = "unchanged"
        files.append({"path": rel, "action": action})
        counts[action] = counts.get(action, 0) + 1
    return {"mode": "refresh", "dry_run": dry_run, "counts": counts, "files": files, "exit": 0}


def _relative(repo_root: Path, value: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Turn a --path value into a repository-relative path, refusing one that leaves it (R24).

    Inputs:
        repo_root (Path): repository folder. value (str): path given on the command line.

    Outputs:
        str: forward-slash relative path, resolved first and compared after.

    Raises:
        ValueError: the resolved path is outside the repository.
    --------------------------------------------------------------------------
    """
    root = Path(repo_root).resolve()
    resolved = (root / value).resolve()
    try:
        return resolved.relative_to(root).as_posix()
    except ValueError as exc:
        raise ValueError(f"path outside the repository: {value}") from exc


def _write_json(path: str, report: dict) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Write a report as deterministic JSON (R17).

    Inputs:
        path (str): destination file. report (dict): the report.

    Outputs:
        None. The file ends with a newline.
    --------------------------------------------------------------------------
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def _parser() -> argparse.ArgumentParser:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the argument parser.

    Inputs:
        None.

    Outputs:
        argparse.ArgumentParser: with the mode and selection flags.
    --------------------------------------------------------------------------
    """
    p = argparse.ArgumentParser(prog="license_header", description="Check, apply or refresh licence headers.")
    p.add_argument("--repo-root", default=".", help="repository folder (default: the current folder)")
    p.add_argument("--config", help="data file (default: scripts/docs/license-header.json of the repository)")
    p.add_argument("--licence-file", help="LICENSE file (default: LICENSE of the repository)")
    p.add_argument("--check", action="store_true", help="judge the files and exit 2 on a violation")
    p.add_argument("--apply", action="store_true", help="add the header to files that lack one")
    p.add_argument("--refresh", action="store_true", help="rewrite the identifier and holder lines")
    p.add_argument("--manifest", action="store_true", help="write the provenance manifest to --out")
    p.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    p.add_argument("--yes", action="store_true", help="allow --apply or --refresh over the whole universe")
    p.add_argument("--staged", action="store_true", help="only files added or modified in the index")
    p.add_argument("--path", action="append", default=[], help="judge only this file (repeatable)")
    p.add_argument("--today", help="creation date given to an untracked file (default: today)")
    p.add_argument("--json-out", help="write the JSON report here")
    p.add_argument("--out", help="destination of --manifest")
    return p


def main(argv: Optional[list] = None) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Command line entry point.

    Inputs:
        argv (Optional[list[str]]): arguments, the process arguments when None.

    Outputs:
        int: 0 fine, 2 a violation or a refusal, 1 a failure. Messages go to standard error and
        violations to standard output, one `verdict<TAB>path` line each, then one counts line.
    --------------------------------------------------------------------------
    """
    args = _parser().parse_args(argv)
    modes = [m for m in ("check", "apply", "refresh", "manifest") if getattr(args, m)]
    if len(modes) != 1:
        print("license_header: choose exactly one of --check, --apply, --refresh, --manifest", file=sys.stderr)
        return 2
    mode = modes[0]
    repo_root = Path(args.repo_root).resolve()
    config_path = Path(args.config) if args.config else repo_root / "scripts" / "docs" / "license-header.json"
    licence_path = Path(args.licence_file) if args.licence_file else repo_root / "LICENSE"
    if mode == "manifest" and not args.out:
        print("license_header: --manifest needs --out <file>", file=sys.stderr)
        return 2
    try:
        config = core.load_config(config_path)
        licence_id = git_layer.read_licence_id(licence_path)
        timeout_s = config.git_timeout_s
        whole = not args.path
        if args.path:
            try:
                rels = [_relative(repo_root, p) for p in args.path]
            except ValueError as exc:
                print(f"license_header: {exc}", file=sys.stderr)
                return 2
        else:
            rels = git_layer.list_universe(repo_root, timeout_s, staged_only=args.staged)
        if mode in ("apply", "refresh") and whole and not args.yes and not args.dry_run:
            print(f"license_header: --{mode} over the whole universe needs --yes (or --dry-run first)", file=sys.stderr)
            return 2
        if mode == "check":
            report = run_check(repo_root, config, licence_id, rels, timeout_s, staged=args.staged)
            for entry in report["files"]:
                if entry["verdict"] in VIOLATIONS:
                    print(f"{entry['verdict']}\t{entry['path']}")
            print("counts: " + ", ".join(f"{k}={v}" for k, v in sorted(report["counts"].items())))
        elif mode == "manifest":
            report = manifest_module.build_manifest(repo_root, rels, config, licence_id, timeout_s)
            _write_json(args.out, report)
            return 0
        else:
            today = args.today or datetime.date.today().isoformat()
            record = git_layer.read_record(repo_root, timeout_s) if mode == "apply" else None
            runner = run_apply if mode == "apply" else run_refresh
            report = runner(repo_root, config, licence_id, rels, today, record, args.dry_run, timeout_s)
            for entry in report["files"]:
                if entry["action"] not in ("unchanged", "skipped"):
                    print(f"{entry['action']}\t{entry['path']}")
            print("counts: " + ", ".join(f"{k}={v}" for k, v in sorted(report["counts"].items())))
        if args.json_out:
            _write_json(args.json_out, report)
        return int(report["exit"])
    except (core.ConfigError, git_layer.GitError, ValueError, OSError) as exc:
        print(f"license_header: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
