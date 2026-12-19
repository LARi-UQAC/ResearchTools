# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-07

"""
script_inventory_check - the check behind rule R23: every test and verifier of the repository is
listed in the script inventory, and every repository path the inventory names still exists
(Issue #129).

Read-only. A test or verifier is "listed" when its file name appears in the inventory text as a
whole word (so `test_cv_build.py` does not stand for `test_cv_build_api.py`). A path is "stale" when
it starts with one of the configured roots, ends in a file extension, holds no placeholder
character, is not listed in `ignore_paths` (machine-local or deliberately absent files) and does not
exist; it is reported once, with the first line that names it. Counts of
tests are not checked, they are no longer written by hand.

Settings (inventory path, test globs, skipped folders by exact name, by name prefix and by path, path roots;
each with provenance) live in
scripts/docs/script-inventory-check.json (R0, R4). Standard library only. Exit codes (R12):
0 clean, 1 findings, 2 refusal (a missing inventory or a broken configuration). --json prints a
machine-readable report (R17).

Called by scripts/test/run-all-checks.ps1 through its offline suite.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path, PurePosixPath

DEFAULT_CONFIG = Path(__file__).resolve().parent / "script-inventory-check.json"
DEFAULT_ROOT = Path(__file__).resolve().parents[2]
REQUIRED_KEYS = (
    "inventory", "test_globs", "skip_dirs", "skip_dir_prefixes", "skip_paths", "listed_path_roots", "ignore_paths",
)
# Keys whose entries decide which folders are NOT walked: a bare string would act as one entry per
# character ("." skips .claude) and an empty entry matches every folder, so either one would turn the
# check into a silent pass.
SKIP_LIST_KEYS = ("skip_dirs", "skip_dir_prefixes", "skip_paths")
DELIMITERS = re.compile(r"[\s`'\"(),;]+")
PLACEHOLDER = re.compile(r"[*<>{}$|]|\.\.\.")
FILE_EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,5}$")


class ConfigError(ValueError):
    """A configuration or inventory file that cannot be used, with the key or path named."""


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
            `value` or its non-empty `provenance`, a key of SKIP_LIST_KEYS is not a list of
            non-empty strings, or a `skip_paths` entry is not a plain relative posix path.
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
    for key in SKIP_LIST_KEYS:
        entries = config[key]
        if not isinstance(entries, list) or not all(isinstance(e, str) and e for e in entries):
            raise ConfigError(f"key '{key}' must be a list of non-empty strings in {path}")
    # Matched verbatim against the walked path, so a form that would only match after
    # normalization ("./x", "x//y", "x\\y", "x/", "/") is refused rather than silently skipping nothing.
    for entry in config["skip_paths"]:
        if "\\" in entry or any(part in ("", ".", "..") for part in entry.split("/")):
            raise ConfigError(f"key 'skip_paths' entry '{entry}' is not a plain relative posix path in {path}")
    return config


def expected_files(root: Path, config: dict) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        List the tests and verifiers the inventory must name.

    Inputs:
        root (Path): the clone folder.
        config (dict): the plain configuration.

    Outputs:
        list: sorted relative posix paths of the files matching `test_globs`, outside the folders
        named in `skip_dirs`, every folder whose name starts with an entry of `skip_dir_prefixes`,
        and every folder whose path from `root` is an entry of `skip_paths`. A skipped folder is
        not entered.
    --------------------------------------------------------------------------
    """
    skip = set(config["skip_dirs"])
    prefixes = tuple(config["skip_dir_prefixes"])
    skip_paths = set(config["skip_paths"])
    found = []
    for folder, dirs, files in os.walk(root):
        base = Path(folder).relative_to(root).as_posix()
        dirs[:] = sorted(
            d for d in dirs
            if d not in skip and not d.startswith(prefixes)
            and (d if base == "." else f"{base}/{d}") not in skip_paths
        )
        for name in files:
            rel = PurePosixPath(Path(folder, name).relative_to(root).as_posix())
            if any(rel.match(pattern) for pattern in config["test_globs"]):
                found.append(rel.as_posix())
    return sorted(found)


def _is_listed(name: str, text: str) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        True when a file name appears in the text as a whole word.

    Inputs:
        name (str): a file name.
        text (str): the inventory text.

    Outputs:
        bool: whether the name is present, not as part of a longer name.
    --------------------------------------------------------------------------
    """
    return re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-])", text) is not None


def _candidate(token: str, roots: list) -> str | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Turn a token of the inventory into a repository path to verify, or None.

    Inputs:
        token (str): a whitespace-delimited piece of the inventory.
        roots (list): the configured first segments.

    Outputs:
        str | None: a relative posix path, or None for a placeholder, a directory or another token.
    --------------------------------------------------------------------------
    """
    clean = token.rstrip(".,:)").replace("\\", "/")
    while clean.startswith("./"):
        clean = clean[2:]
    if PLACEHOLDER.search(clean) or not FILE_EXTENSION.search(clean):
        return None
    if clean.split("/", 1)[0] not in roots or "/" not in clean:
        return None
    return clean


def check(root: Path, config: dict) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Compare the repository with the inventory.

    Inputs:
        root (Path): the clone folder.
        config (dict): the plain configuration.

    Outputs:
        dict: ok, missing (expected files not named), stale (dicts {path, line} of named paths that
        do not exist).

    Raises:
        ConfigError: the inventory file does not exist or cannot be read.
    --------------------------------------------------------------------------
    """
    inventory = root / config["inventory"]
    try:
        text = inventory.read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        raise ConfigError(f"cannot read the inventory {config['inventory']}: {exc}") from exc
    missing = [rel for rel in expected_files(root, config) if not _is_listed(PurePosixPath(rel).name, text)]
    stale, seen = [], set()
    for number, line in enumerate(text.splitlines(), 1):
        for token in DELIMITERS.split(line):
            path = _candidate(token, config["listed_path_roots"])
            if path and path not in seen and path not in config["ignore_paths"] and not (root / path).exists():
                seen.add(path)
                stale.append({"path": path, "line": number})
    return {"ok": not missing and not stale, "missing": missing, "stale": stale}


def main(argv: list | None = None) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Command-line entry point.

    Inputs:
        argv (list | None): arguments, default sys.argv[1:].

    Outputs:
        int: 0 clean, 1 findings, 2 refusal.
    --------------------------------------------------------------------------
    """
    parser = argparse.ArgumentParser(description="Check that the script inventory is complete and true.")
    parser.add_argument("--check", action="store_true", required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        result = check(args.root, load_config(args.config))
    except ConfigError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        for rel in result["missing"]:
            print(f"MISSING from the inventory: {rel}")
        for item in result["stale"]:
            print(f"STALE path (line {item['line']}): {item['path']}")
        if result["ok"]:
            print("inventory complete and true")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
