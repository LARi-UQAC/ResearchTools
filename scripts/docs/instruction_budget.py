# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-07

"""
instruction_budget - measure the instruction files Claude Code loads at session start and report
what breaks the budget (Issue #129).

Read-only. It lists the loaded set for a scope (`repo`: files inside the clone, `live`: also the
global ~/.claude/CLAUDE.md and every CLAUDE.md and unscoped rule file of the folders above the
clone), measures it in characters, and reports: the total over its ceiling, a file over its own
ceiling, an unreadable file, a paragraph repeated in two loaded files, and a rule id R<first> to
R<last> defined zero times or more than once. A rules file whose frontmatter carries `paths:` is not
loaded at start, so it is left out of the total but still scanned for rule definitions.

Settings (ceilings, globs, patterns, each with provenance) live in
scripts/docs/instruction-budget.json (R0, R4). Standard library only. Modes: --check (exit 1 on a
finding) and --report (always exit 0). Exit codes (R12): 0 clean, 1 findings, 2 refusal (a missing or
broken configuration). --json prints a machine-readable report (R17).

Called by .claude/hooks/instruction-budget-guard.py and, through its offline suite
(`RealRepository` in test_instruction_budget.py), by scripts/test/run-offline-tests.ps1.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parent / "instruction-budget.json"
DEFAULT_ROOT = Path(__file__).resolve().parents[2]
SCOPES = ("repo", "live")
REQUIRED_KEYS = (
    "repo_files",
    "ancestor_walk",
    "global_file",
    "global_rules",
    "total_ceiling_chars",
    "file_ceilings_chars",
    "duplicate_min_chars",
    "rule_ids",
    "definition_pattern",
    "definition_scan_files",
)
FENCE = re.compile(r"^\s*(```|~~~)")
LABEL_CHARS = 60


class ConfigError(ValueError):
    """A configuration file or scope that cannot be used, with the key and the file named."""


def load_config(path: Path) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the settings file and return its plain values.

    Inputs:
        path (Path): the JSON settings file.

    Outputs:
        dict: key -> value, for every key of REQUIRED_KEYS.

    Raises:
        ConfigError: the file is unreadable or not JSON, a key is missing, an entry lacks its
            `value` or its non-empty `provenance`, or the definition pattern has no group.
    --------------------------------------------------------------------------
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"cannot read the settings file {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"the settings file {path} is not a JSON object")
    config = {}
    for key in REQUIRED_KEYS:
        entry = data.get(key)
        if not isinstance(entry, dict) or "value" not in entry:
            raise ConfigError(f"missing key '{key}' (an entry with a value) in {path}")
        if not str(entry.get("provenance", "")).strip():
            raise ConfigError(f"key '{key}' has no provenance in {path}")
        config[key] = entry["value"]
    try:
        pattern = re.compile(config["definition_pattern"])
    except re.error as exc:
        raise ConfigError(f"key 'definition_pattern' of {path} is not a regex: {exc}") from exc
    if pattern.groups < 1:
        raise ConfigError(f"key 'definition_pattern' of {path} needs a group holding the number")
    return config


def _expand(text: str, home: Path) -> Path:
    """
    --------------------------------------------------------------------------
    Purpose:
        Expand a leading ~ against the injected home folder.

    Inputs:
        text (str): a path, possibly starting with ~.

    Outputs:
        Path: the expanded path.
    --------------------------------------------------------------------------
    """
    if text == "~" or text.startswith(("~/", "~\\")):
        return home / text[2:]
    return Path(text)


def _has_paths_frontmatter(text: str) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        True when the text opens with a frontmatter block that carries a `paths:` key.

    Inputs:
        text (str): the file content.

    Outputs:
        bool: whether the rule is scoped to paths (loaded only when matching files are read).
    --------------------------------------------------------------------------
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return False
    for line in lines[1:]:
        if line.strip() == "---":
            return False
        if line.startswith("paths:"):
            return True
    return False


def _globs(base: Path, patterns: list) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        Existing files below a base folder that match relative glob patterns.

    Inputs:
        base (Path): the folder.
        patterns (list): relative glob patterns, forward slashes.

    Outputs:
        list: sorted unique file paths.
    --------------------------------------------------------------------------
    """
    found = set()
    for pattern in patterns:
        for path in base.glob(pattern):
            if path.is_file():
                found.add(path)
    return sorted(found)


def _loaded_at_start(path: Path) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        True unless the file is a rule scoped by a `paths:` frontmatter key. An unreadable file
        counts as loaded, so that it is reported rather than silently skipped.

    Inputs:
        path (Path): a candidate file.

    Outputs:
        bool: whether the file is loaded at session start.
    --------------------------------------------------------------------------
    """
    try:
        return not _has_paths_frontmatter(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True


def loaded_files(root: Path, home: Path, config: dict, scope: str, stop_at: Path | None = None) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        List the instruction files loaded at session start for a scope.

    Details:
        The ancestor walk goes from the folder above the clone up to the filesystem root, or up to
        `stop_at` included. An ancestor that holds a `.git` entry is another checkout of the
        repository (the main clone above a worktree) and is skipped, since the clone itself
        already stands for it.

    Inputs:
        root (Path): the clone folder.
        home (Path): the home folder, for ~ expansion.
        config (dict): the plain configuration from load_config.
        scope (str): `repo` or `live`.
        stop_at (Path | None): last ancestor to visit, for tests; None walks to the root.

    Outputs:
        list: existing, unscoped instruction files, without duplicates.

    Raises:
        ConfigError: the scope is not one of SCOPES.
    --------------------------------------------------------------------------
    """
    if scope not in SCOPES:
        raise ConfigError(f"unknown scope '{scope}', expected one of {', '.join(SCOPES)}")
    found = list(_globs(root, config["repo_files"]))
    if scope == "live":
        if config["ancestor_walk"]:
            stop = stop_at.resolve() if stop_at else None
            folder = root.resolve().parent
            while True:
                if not (folder / ".git").exists():
                    found += _globs(folder, ["CLAUDE.md", ".claude/CLAUDE.md", ".claude/rules/*.md"])
                if stop is not None and folder == stop:
                    break
                if folder.parent == folder:
                    break
                folder = folder.parent
        global_path = _expand(config["global_file"], home)
        if global_path.is_file():
            found.append(global_path)
        found += _globs(home, config["global_rules"])
    unique, seen = [], set()
    for path in found:
        key = path.resolve()
        if key not in seen and _loaded_at_start(path):
            seen.add(key)
            unique.append(path)
    return unique


def label_of(path: Path, root: Path, home: Path) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        A short, account-free name for a file in a report.

    Inputs:
        path (Path): the file.
        root (Path): the clone folder.
        home (Path): the home folder.

    Outputs:
        str: the path relative to the clone, else ~/... under the home, else the absolute path.
    --------------------------------------------------------------------------
    """
    resolved = path.resolve()
    for base, prefix in ((root.resolve(), ""), (home.resolve(), "~/")):
        try:
            return prefix + resolved.relative_to(base).as_posix()
        except ValueError:
            continue
    return resolved.as_posix()


def measure(files: list, root: Path, home: Path | None = None) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Count the characters of each file.

    Inputs:
        files (list): file paths.
        root (Path): the clone folder, for labels.
        home (Path | None): the home folder, for labels; None uses the root.

    Outputs:
        dict: `files` (label -> chars), `total` (sum), `unreadable` (list of {file, reason}).
    --------------------------------------------------------------------------
    """
    home = home or root
    sizes, unreadable = {}, []
    for path in files:
        label = label_of(path, root, home)
        try:
            sizes[label] = len(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            unreadable.append({"file": label, "reason": str(exc)[:LABEL_CHARS * 2]})
    return {"files": sizes, "total": sum(sizes.values()), "unreadable": unreadable}


def find_duplicates(files: list, min_chars: int, label=lambda path: path.as_posix()) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find paragraphs of at least min_chars characters present in two or more files.

    Details:
        Paragraphs are split on blank lines and compared after collapsing whitespace. A paragraph
        repeated inside one file is not reported.

    Inputs:
        files (list): file paths.
        min_chars (int): shortest paragraph considered.
        label (callable): path -> name used in the report.

    Outputs:
        list: dicts {paragraph (first characters), chars, files (sorted labels)}, in file order.
    --------------------------------------------------------------------------
    """
    holders: dict = {}
    order: list = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        for block in re.split(r"\n\s*\n", text):
            norm = re.sub(r"\s+", " ", block).strip()
            if len(norm) < min_chars:
                continue
            if norm not in holders:
                holders[norm] = set()
                order.append(norm)
            holders[norm].add(label(path))
    return [
        {"paragraph": norm[:LABEL_CHARS], "chars": len(norm), "files": sorted(holders[norm])}
        for norm in order
        if len(holders[norm]) > 1
    ]


def rule_definitions(files: list, config: dict, label=lambda path: path.as_posix()) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find where each rule id is defined.

    Details:
        A definition is a line matching `definition_pattern` (group 1 is the number). Lines inside
        a fenced block are ignored.

    Inputs:
        files (list): file paths to scan.
        config (dict): the plain configuration.
        label (callable): path -> name used in places.

    Outputs:
        dict: "R<n>" -> list of "label:line" places, for every id from `first` to `last`.
    --------------------------------------------------------------------------
    """
    first, last = config["rule_ids"]["first"], config["rule_ids"]["last"]
    pattern = re.compile(config["definition_pattern"])
    places = {f"R{n}": [] for n in range(first, last + 1)}
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, ValueError):
            continue
        fenced = False
        for number, line in enumerate(lines, 1):
            if FENCE.match(line):
                fenced = not fenced
                continue
            match = None if fenced else pattern.match(line)
            if match and f"R{int(match.group(1))}" in places:
                places[f"R{int(match.group(1))}"].append(f"{label(path)}:{number}")
    return places


def build_report(root: Path, home: Path, config: dict, scope: str, stop_at: Path | None = None) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run every check for a scope and gather the findings.

    Inputs:
        root (Path): the clone folder.
        home (Path): the home folder.
        config (dict): the plain configuration.
        scope (str): `repo` or `live`.
        stop_at (Path | None): last ancestor to visit (tests).

    Outputs:
        dict: ok, scope, total_chars, files (label -> chars), absent (labels of files expected but
        missing), findings (list of dicts, each with a `kind`).

    Raises:
        ConfigError: the scope is unknown.
    --------------------------------------------------------------------------
    """
    files = loaded_files(root, home, config, scope, stop_at)
    labeler = lambda path: label_of(path, root, home)  # noqa: E731
    measured = measure(files, root, home)
    findings = [{"kind": "unreadable", **item} for item in measured["unreadable"]]
    if measured["total"] > config["total_ceiling_chars"]:
        findings.append(
            {"kind": "total-over", "total": measured["total"], "ceiling": config["total_ceiling_chars"]}
        )
    for name, ceiling in sorted(config["file_ceilings_chars"].items()):
        if measured["files"].get(name, 0) > ceiling:
            findings.append({"kind": "file-over", "file": name, "chars": measured["files"][name], "ceiling": ceiling})
    for item in find_duplicates(files, config["duplicate_min_chars"], labeler):
        findings.append({"kind": "duplicate", **item})
    scan = _globs(root, config["definition_scan_files"])
    for rule, places in rule_definitions(scan, config, labeler).items():
        if not places:
            findings.append({"kind": "rule-undefined", "rule": rule})
        elif len(places) > 1:
            findings.append({"kind": "rule-multiple", "rule": rule, "places": places})
    absent = []
    if scope == "live" and not _expand(config["global_file"], home).is_file():
        absent.append(config["global_file"])
    return {
        "ok": not findings,
        "scope": scope,
        "total_chars": measured["total"],
        "files": measured["files"],
        "absent": absent,
        "findings": findings,
    }


def _describe(finding: dict) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        One human line for a finding.

    Inputs:
        finding (dict): a finding of build_report.

    Outputs:
        str: the line.
    --------------------------------------------------------------------------
    """
    kind = finding["kind"]
    if kind == "total-over":
        return f"total {finding['total']} chars over the ceiling {finding['ceiling']}"
    if kind == "file-over":
        return f"{finding['file']}: {finding['chars']} chars over its ceiling {finding['ceiling']}"
    if kind == "duplicate":
        return f"paragraph of {finding['chars']} chars in {', '.join(finding['files'])}: {finding['paragraph']}"
    if kind == "rule-multiple":
        return f"{finding['rule']} defined {len(finding['places'])} times: {', '.join(finding['places'])}"
    if kind == "rule-undefined":
        return f"{finding['rule']} is defined nowhere"
    return f"{finding['file']}: unreadable ({finding['reason']})"


def main(argv: list | None = None) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Command-line entry point.

    Inputs:
        argv (list | None): arguments, default sys.argv[1:].

    Outputs:
        int: 0 clean (or --report), 1 findings under --check, 2 refusal.
    --------------------------------------------------------------------------
    """
    parser = argparse.ArgumentParser(description="Measure the instruction files Claude Code loads.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="exit 1 when there is a finding")
    mode.add_argument("--report", action="store_true", help="print the figures, never fail on findings")
    parser.add_argument("--scope", choices=SCOPES, default="repo")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--stop-at", type=Path, default=None, help="last ancestor folder visited (tests)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        config = load_config(args.config)
        report = build_report(args.root, args.home, config, args.scope, args.stop_at)
    except ConfigError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"scope {report['scope']}: {report['total_chars']} chars in {len(report['files'])} files")
        for name, size in sorted(report["files"].items(), key=lambda item: -item[1]):
            print(f"  {size:>8}  {name}")
        for name in report["absent"]:
            print(f"  absent: {name}")
        for finding in report["findings"]:
            print(f"FINDING {finding['kind']}: {_describe(finding)}")
    return 1 if (args.check and report["findings"]) else 0


if __name__ == "__main__":
    sys.exit(main())
