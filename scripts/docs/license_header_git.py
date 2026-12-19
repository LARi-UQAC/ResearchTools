# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
license_header_git - the git layer of the licence header tool (Issue #137).

It owns every call of git (the file universe, the creation and last revision dates, the authors)
and the lookup of the machine-local attestation record, so license_header_core.py stays pure.
Every subprocess call has a timeout taken from the data file by the caller (R10). Standard
library only.

Pipeline stage: between the data file and the command line. The record
(.claude/local-attestation.json) sits in the MAIN clone and is found from a second checkout
through `git rev-parse --git-common-dir`, as scripts/lib/rt-venv.ps1 does (R37).
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

RECORD_NAME = ".claude/local-attestation.json"
ID_TAG = "SPDX-License-Identifier:"
PROFILE_NAME = re.compile(r"^[A-Za-z0-9_-]+$")
AUTHOR_KEYS = ("name", "email", "institution", "department", "orcid", "researchgate")


class GitError(RuntimeError):
    """A git call that failed or ran past its timeout, with the command named."""


def _git(repo_root: Path, args: list, timeout_s: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run one git command in a repository and return its standard output.

    Inputs:
        repo_root (Path): working folder. args (list[str]): git arguments after the global ones.
        timeout_s (int): longest wait, in seconds (R10).

    Outputs:
        str: standard output decoded as UTF-8.

    Raises:
        GitError: git is absent, the command exits non-zero or exceeds the timeout. The message
            names the command.
    --------------------------------------------------------------------------
    """
    command = ["git", "--literal-pathspecs", "-c", "core.quotepath=false", *args]
    label = "git " + " ".join(args)
    try:
        proc = subprocess.run(command, cwd=str(repo_root), capture_output=True, timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"'{label}' exceeded {timeout_s} s in {repo_root}") from exc
    except OSError as exc:
        raise GitError(f"cannot run '{label}' in {repo_root}: {exc}") from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        raise GitError(f"'{label}' failed in {repo_root}: {detail}")
    return proc.stdout.decode("utf-8", "replace")


def read_staged(repo_root: Path, rel: str, timeout_s: int) -> Optional[bytes]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The bytes of a file as they sit in the index, which is what a commit records.

    Inputs:
        repo_root (Path), rel (str): repository-relative path, timeout_s (int).

    Outputs:
        Optional[bytes]: the staged blob, None when the path has no entry in the index.
    --------------------------------------------------------------------------
    """
    try:
        proc = subprocess.run(["git", "--literal-pathspecs", "show", f":{rel}"], cwd=str(repo_root),
                              capture_output=True, timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"'git show :{rel}' exceeded {timeout_s} s in {repo_root}") from exc
    except OSError as exc:
        raise GitError(f"cannot run 'git show :{rel}' in {repo_root}: {exc}") from exc
    return proc.stdout if proc.returncode == 0 else None


def list_universe(repo_root: Path, timeout_s: int, staged_only: bool = False) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        List the files the tool judges.

    Inputs:
        repo_root (Path): repository folder. timeout_s (int): git timeout.
        staged_only (bool): only the files added or modified in the index.

    Outputs:
        list[str]: sorted repository-relative paths, forward slashes. Tracked plus untracked and
        not ignored files, or the staged ones.

    Raises:
        GitError: git failed.
    --------------------------------------------------------------------------
    """
    if staged_only:
        out = _git(repo_root, ["diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"], timeout_s)
    else:
        out = _git(repo_root, ["ls-files", "--cached", "--others", "--exclude-standard", "-z"], timeout_s)
    return sorted({p for p in out.split("\0") if p})


def _log_lines(repo_root: Path, rel: str, extra: list, fmt: str, timeout_s: int) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run `git log` for one path and return the non-empty output lines.

    Inputs:
        repo_root (Path), rel (str): the path, extra (list[str]): options before the format,
        fmt (str): the --format value, timeout_s (int).

    Outputs:
        list[str]: lines, newest commit first.

    Raises:
        GitError: git failed.
    --------------------------------------------------------------------------
    """
    try:
        out = _git(repo_root, ["log", *extra, f"--format={fmt}", "--", rel], timeout_s)
    except GitError as exc:
        # A repository with no commit yet has no history: every file is untracked, not an error.
        if "does not have any commits yet" in str(exc):
            return []
        raise
    return [line for line in out.split("\n") if line.strip()]


def creation_date(repo_root: Path, rel: str, timeout_s: int) -> Optional[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Date of the oldest commit that added a file, following renames.

    Inputs:
        repo_root (Path), rel (str): repository-relative path, timeout_s (int).

    Outputs:
        Optional[str]: YYYY-MM-DD in the author's time zone, None when the file is untracked.

    Raises:
        GitError: git failed.
    --------------------------------------------------------------------------
    """
    lines = _log_lines(repo_root, rel, ["--follow", "--diff-filter=A"], "%as", timeout_s)
    return lines[-1].strip() if lines else None


def first_author(repo_root: Path, rel: str, timeout_s: int) -> Optional[tuple]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Author of the commit that added a file.

    Inputs:
        repo_root (Path), rel (str): repository-relative path, timeout_s (int).

    Outputs:
        Optional[tuple[str, str]]: (name, e-mail), None when the file is untracked.

    Raises:
        GitError: git failed.
    --------------------------------------------------------------------------
    """
    lines = _log_lines(repo_root, rel, ["--follow", "--diff-filter=A"], "%an%x1f%ae", timeout_s)
    if not lines:
        return None
    name, _, email = lines[-1].partition("\x1f")
    return (name.strip(), email.strip())


def last_revision_date(repo_root: Path, rel: str, timeout_s: int) -> Optional[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Date of the newest commit that touched a file.

    Inputs:
        repo_root (Path), rel (str): repository-relative path, timeout_s (int).

    Outputs:
        Optional[str]: YYYY-MM-DD, None when the file is untracked.

    Raises:
        GitError: git failed.
    --------------------------------------------------------------------------
    """
    lines = _log_lines(repo_root, rel, ["-1"], "%as", timeout_s)
    return lines[0].strip() if lines else None


def contributors(repo_root: Path, rel: str, timeout_s: int) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        The distinct authors of the commits that touched a file.

    Inputs:
        repo_root (Path), rel (str): repository-relative path, timeout_s (int).

    Outputs:
        list[tuple[str, str]]: distinct (name, e-mail) pairs sorted by name then e-mail.

    Raises:
        GitError: git failed.
    --------------------------------------------------------------------------
    """
    pairs = set()
    for line in _log_lines(repo_root, rel, ["--follow"], "%an%x1f%ae", timeout_s):
        name, _, email = line.partition("\x1f")
        pairs.add((name.strip(), email.strip()))
    return sorted(pairs)


@dataclass(frozen=True)
class FileHistory:
    """What the history says about one file that exists: dates, first author and contributors."""

    created: str
    first_author: tuple
    last_revised: str
    contributors: list


def history_index(repo_root: Path, timeout_s: int) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Answer creation date, first author, last revision and contributors for EVERY file in one
        pass over the history, instead of three git calls per file (a `git log --follow` takes
        about 1.7 s per file on this repository, so a sweep over 1100 files would take an hour).

    Inputs:
        repo_root (Path): repository folder. timeout_s (int): longest wait for the single pass.

    Outputs:
        dict[str, FileHistory]: path to its history, for the files that exist in the last commit.
        Commits are read oldest first (`--topo-order --reverse`, renames detected with -M): an
        added file starts an entry, a rename moves the entry to the new name (so creation and
        contributors follow the file), a deletion drops it. A path git quotes (a tab, a newline
        or a quote in its name) is left out: ask the per-file functions for it. Empty for a
        repository with no commit.

    Raises:
        GitError: git failed or ran past the timeout.
    --------------------------------------------------------------------------
    """
    try:
        out = _git(repo_root, ["log", "--topo-order", "--reverse", "--name-status", "-M",
                               "--format=%x1e%as%x1f%an%x1f%ae"], timeout_s)
    except GitError as exc:
        if "does not have any commits yet" in str(exc):
            return {}
        raise
    entries: dict = {}
    date = name = email = ""
    for line in out.split("\n"):
        if line.startswith("\x1e"):
            date, _, rest = line[1:].partition("\x1f")
            name, _, email = rest.partition("\x1f")
            continue
        if not line.strip():
            continue
        parts = line.rstrip("\r").split("\t")
        status = parts[0][:1]
        if any(p.startswith('"') for p in parts[1:]):
            continue
        author = (name.strip(), email.strip())
        if status == "A" and len(parts) >= 2:
            entries[parts[1]] = {"created": date, "first": author, "last": date, "people": {author}}
        elif status in ("M", "T") and len(parts) >= 2 and parts[1] in entries:
            entries[parts[1]]["last"] = date
            entries[parts[1]]["people"].add(author)
        elif status == "D" and len(parts) >= 2:
            entries.pop(parts[1], None)
        elif status == "R" and len(parts) >= 3:
            entry = entries.pop(parts[1], None) or {"created": date, "first": author, "last": date, "people": set()}
            entry["last"] = date
            entry["people"].add(author)
            entries[parts[2]] = entry
    return {path: FileHistory(e["created"], e["first"], e["last"], sorted(e["people"])) for path, e in entries.items()}


def main_clone_root(repo_root: Path, timeout_s: int) -> Path:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find the main checkout from any checkout of the same repository.

    Inputs:
        repo_root (Path): a folder of the repository or of a linked checkout. timeout_s (int).

    Outputs:
        Path: the parent folder of the common git folder, absolute.

    Raises:
        GitError: git failed.
    --------------------------------------------------------------------------
    """
    common = _git(repo_root, ["rev-parse", "--git-common-dir"], timeout_s).strip()
    path = Path(common)
    if not path.is_absolute():
        path = Path(repo_root) / path
    return path.resolve().parent


def read_record(repo_root: Path, timeout_s: int) -> Optional[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the attestation record of the main checkout.

    Inputs:
        repo_root (Path): any checkout of the repository. timeout_s (int).

    Outputs:
        Optional[dict]: the record, None when the file is absent.

    Raises:
        ValueError: the file is not valid JSON or not an object. The message names the path.
        GitError: git failed.
    --------------------------------------------------------------------------
    """
    path = main_clone_root(repo_root, timeout_s) / RECORD_NAME
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"the attestation record is not valid JSON: {path}") from exc
    if not isinstance(record, dict):
        raise ValueError(f"the attestation record is not a JSON object: {path}")
    return record


def read_licence_id(licence_file: Path) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the SPDX identifier of the repository licence.

    Inputs:
        licence_file (Path): the LICENSE file.

    Outputs:
        str: the identifier on the first SPDX-License-Identifier: line.

    Raises:
        ValueError: the file is unreadable or has no such line. The message names the file.
    --------------------------------------------------------------------------
    """
    try:
        text = Path(licence_file).read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"cannot read the licence file {licence_file}: {exc}") from exc
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(ID_TAG) and stripped[len(ID_TAG):].strip():
            return stripped[len(ID_TAG):].split()[0]
    raise ValueError(f"no {ID_TAG} line in the licence file {licence_file}")


def _scalar(text: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the scalar after `key:` on a profile line.

    Inputs:
        text (str): the text after the colon.

    Outputs:
        str: quotes removed and their escapes decoded (backslash escapes in a double-quoted value,
        a doubled quote in a single-quoted one), the trailing comment of an unquoted value dropped.
    --------------------------------------------------------------------------
    """
    value = text.strip()
    if value[:1] == '"':
        # The PowerShell writer escapes a backslash and a double quote with a backslash.
        out, i = [], 1
        while i < len(value):
            char = value[i]
            if char == "\\" and i + 1 < len(value):
                out.append(value[i + 1])
                i += 2
                continue
            if char == '"':
                break
            out.append(char)
            i += 1
        return "".join(out)
    if value[:1] == "'":
        out, i = [], 1
        while i < len(value):
            if value[i] == "'":
                if value[i + 1:i + 2] == "'":
                    out.append("'")
                    i += 2
                    continue
                break
            out.append(value[i])
            i += 1
        return "".join(out)
    return re.sub(r"\s+#.*$", "", value).strip()


def profile_author_fields(profile_path: Path) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the `author:` block of a profile file, by line parsing (no YAML module).

    Inputs:
        profile_path (Path): the profile file.

    Outputs:
        dict[str, str]: the keys name, email, institution, department, orcid, researchgate, an
        empty string for a key that is absent. Keys of nested blocks are ignored.

    Raises:
        ValueError: the file cannot be read.
    --------------------------------------------------------------------------
    """
    try:
        lines = Path(profile_path).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError(f"cannot read the profile {profile_path}: {exc}") from exc
    fields = {key: "" for key in AUTHOR_KEYS}
    inside = False
    child_indent = None
    for line in lines:
        if not inside:
            inside = re.match(r"^author:\s*(#.*)?$", line) is not None
            continue
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            break
        if child_indent is None:
            child_indent = indent
        if indent != child_indent:
            continue
        match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*):(.*)$", line)
        if match and match.group(1) in fields:
            fields[match.group(1)] = _scalar(match.group(2))
    return fields


def profile_author_name(repo_root: Path, profile: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        The name of the author of a profile.

    Inputs:
        repo_root (Path): repository folder that holds profiles/. profile (str): profile name.

    Outputs:
        str: the `name:` value inside the `author:` block of profiles/<profile>.yaml.

    Raises:
        ValueError: the profile name has a character outside letters, digits, hyphen and
            underscore (R24), the file is absent, or the block has no name. The message names
            the file.
    --------------------------------------------------------------------------
    """
    if not PROFILE_NAME.match(profile or ""):
        raise ValueError(f"profile name '{profile}' is not a plain profile name")
    path = Path(repo_root) / "profiles" / f"{profile}.yaml"
    if not path.is_file():
        raise ValueError(f"profile file not found: {path}")
    name = profile_author_fields(path)["name"]
    if not name:
        raise ValueError(f"no author name in the profile file {path}")
    return name
