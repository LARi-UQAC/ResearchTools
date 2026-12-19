# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
license_header_core - the pure half of the licence header tool (Issue #137).

Bytes in, bytes out: no git, no clock, no console. It loads the data file
scripts/docs/license-header.json, builds the four-line header in the comment syntax of a file
kind, finds where a header goes, inserts or refreshes it on the bytes of a file, and classifies a
file as ok, missing, table, excluded, third_party, foreign, unsupported or not_utf8. The git
layer (license_header_git.py) owns every call of git and the command line (license_header.py)
composes both. Standard library only.

Pipeline stage: the offline suite, the CI workflow, the pre-commit stage and the Claude Code
write guard all decide through classify(), so one definition of "has a header" serves the four
gates (R40). Every number and table comes from the data file (R0, R6), and a missing key raises
ConfigError naming the key and the file (R3, R8).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

VERDICTS = ("ok", "missing", "table", "excluded", "third_party", "foreign", "unsupported", "not_utf8")
REQUIRED_KEYS = (
    "holder", "kinds", "by_extension", "by_name", "glob_table", "excluded", "third_party",
    "authors", "git_timeout_s", "history_timeout_s", "test_timeout_s", "header_scan_lines",
)
ID_TAG = "SPDX-License-Identifier:"
COPYRIGHT_TAG = "SPDX-FileCopyrightText:"
CONTRIBUTOR_TAG = "SPDX-FileContributor:"
CREATED_TAG = "Created:"
BOM = "\ufeff"
_COOKIE = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+")
_HASH_LEAD = re.compile(r"(?i)^(#requires\b|#\s*(syntax|escape)\s*=)")
_DOCTYPE = re.compile(r"(?i)^\s*<!doctype")


class ConfigError(ValueError):
    """A data file or an entry of it that cannot be used, with the key and the file named."""


class NotUtf8Error(ValueError):
    """A file whose bytes are not valid UTF-8, which the tool never changes."""


@dataclass(frozen=True)
class Config:
    """The settings of the tool, every field read from license-header.json."""

    holder: str
    kinds: dict
    by_extension: dict
    by_name: dict
    glob_table: list
    excluded: list
    third_party: list
    authors: dict
    git_timeout_s: int
    history_timeout_s: int
    test_timeout_s: int
    header_scan_lines: int


@dataclass(frozen=True)
class Header:
    """A header found in a text: its values and its character range (open and close included)."""

    licence_id: str
    holder_line: str
    author: str
    created: str
    start: int
    end: int


def load_config(path: Path) -> Config:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the data file into a configuration.

    Inputs:
        path (Path): the JSON data file, every key an object with `value` and `provenance`.

    Outputs:
        Config: the unwrapped values.

    Raises:
        ConfigError: the file is unreadable or not a JSON object, a key is missing, or a value
            is not an object with a `value` and a non-empty `provenance` (R4).
    --------------------------------------------------------------------------
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"cannot read the data file {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"the data file {path} is not a JSON object")
    values = {}
    for key in REQUIRED_KEYS:
        entry = raw.get(key)
        if not isinstance(entry, dict) or "value" not in entry:
            raise ConfigError(f"missing key '{key}' (an object with a value) in {path}")
        if not str(entry.get("provenance", "")).strip():
            raise ConfigError(f"key '{key}' has no provenance in {path} (R4)")
        values[key] = entry["value"]
    return Config(
        holder=str(values["holder"]),
        kinds=dict(values["kinds"]),
        by_extension=dict(values["by_extension"]),
        by_name=dict(values["by_name"]),
        glob_table=list(values["glob_table"]),
        excluded=list(values["excluded"]),
        third_party=list(values["third_party"]),
        authors=dict(values["authors"]),
        git_timeout_s=int(values["git_timeout_s"]),
        history_timeout_s=int(values["history_timeout_s"]),
        test_timeout_s=int(values["test_timeout_s"]),
        header_scan_lines=int(values["header_scan_lines"]),
    )


def build_header(config: Config, kind: str, licence_id: str, year: int, author: str, created: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Write the four-line header in the comment syntax of a file kind.

    Inputs:
        config (Config): the settings (holder, comment syntax per kind).
        kind (str): a key of config.kinds.
        licence_id (str): the identifier read from LICENSE.
        year (int): year of creation of the file.
        author (str): display name of the author.
        created (str): creation date, YYYY-MM-DD.

    Outputs:
        str: the comment block, lines joined by LF, no blank line after the last one.

    Raises:
        ConfigError: the kind is not in the data file.
    --------------------------------------------------------------------------
    """
    spec = config.kinds.get(kind)
    if spec is None:
        raise ConfigError(f"unknown comment kind '{kind}' (not in the kinds table of the data file)")
    lines = [
        f"{ID_TAG} {licence_id}",
        f"{COPYRIGHT_TAG} {year} {config.holder}",
        f"{CONTRIBUTOR_TAG} {author}",
        f"{CREATED_TAG} {created}",
    ]
    prefix = spec.get("prefix", "")
    body = [prefix + line for line in lines]
    if "open" in spec:
        body = [spec["open"]] + body + [spec["close"]]
    return "\n".join(body)


def _lines_of(text: str) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        Split a text into lines that keep their character offsets.

    Inputs:
        text (str): any text, LF or CRLF.

    Outputs:
        list[tuple[int, int, int, str]]: (start, end_of_content, end_with_newline, content).
    --------------------------------------------------------------------------
    """
    result = []
    pos = 0
    length = len(text)
    while pos < length:
        nl = text.find("\n", pos)
        if nl == -1:
            result.append((pos, length, length, text[pos:length]))
            break
        content_end = nl - 1 if nl > pos and text[nl - 1] == "\r" else nl
        result.append((pos, content_end, nl + 1, text[pos:content_end]))
        pos = nl + 1
    return result


def _comment_body(line: str, spec: dict) -> Optional[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Return the text of a line without its comment prefix.

    Inputs:
        line (str): one line without its newline.
        spec (dict): the comment syntax of the kind (optional `prefix`).

    Outputs:
        Optional[str]: the stripped text, or None when a prefixed kind's line has no prefix.
    --------------------------------------------------------------------------
    """
    prefix = spec.get("prefix", "").rstrip()
    if prefix:
        if not line.startswith(prefix):
            return None
        return line[len(prefix):].strip()
    return line.strip()


def parse_header(text: str, kind: str, config: Config) -> Optional[Header]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find the header in the first lines of a text.

    Inputs:
        text (str): the file text without a byte order mark.
        kind (str): comment kind of the file.
        config (Config): settings (comment syntax, header_scan_lines).

    Outputs:
        Optional[Header]: the header with its values and range, None when no line
        SPDX-License-Identifier: sits inside a comment of that kind in the scan window. The window is
        header_scan_lines lines counted from the line where a header would be inserted.
        A missing following line leaves its value empty.

    Raises:
        ConfigError: the kind is not in the data file.
    --------------------------------------------------------------------------
    """
    spec = config.kinds.get(kind)
    if spec is None:
        raise ConfigError(f"unknown comment kind '{kind}' (not in the kinds table of the data file)")
    lines = _lines_of(text)
    opener = spec.get("open")
    closer = spec.get("close")
    # The scan window starts where a header would be inserted, not at the top: after a shebang, a
    # long run of #Requires lines or a YAML front matter of any length the header still sits inside it.
    place = insert_position(text, kind)
    anchor = next((i for i, line in enumerate(lines) if line[0] >= place), len(lines))
    for index, (start, content_end, _, content) in enumerate(lines[: anchor + config.header_scan_lines]):
        body = _comment_body(content, spec)
        if body is None or not body.startswith(ID_TAG):
            continue
        block_start = start
        if opener is not None:
            if index == 0 or lines[index - 1][3].strip() != opener:
                continue
            block_start = lines[index - 1][0]
        licence_id = body[len(ID_TAG):].strip()
        found = {COPYRIGHT_TAG: "", CONTRIBUTOR_TAG: "", CREATED_TAG: ""}
        end = content_end
        cursor = index + 1
        for tag in (COPYRIGHT_TAG, CONTRIBUTOR_TAG, CREATED_TAG):
            if cursor >= len(lines):
                break
            nxt = _comment_body(lines[cursor][3], spec)
            if nxt is None or not nxt.startswith(tag):
                break
            found[tag] = nxt[len(tag):].strip()
            end = lines[cursor][1]
            cursor += 1
        if closer is not None and cursor < len(lines) and lines[cursor][3].strip() == closer.strip():
            end = lines[cursor][1]
        return Header(licence_id, found[COPYRIGHT_TAG], found[CONTRIBUTOR_TAG], found[CREATED_TAG], block_start, end)
    return None


def kind_for(rel_path: str, config: Config) -> Optional[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Choose the comment kind of a file.

    Inputs:
        rel_path (str): repository-relative path.
        config (Config): settings (by_name, by_extension).

    Outputs:
        Optional[str]: the kind from the base name, else from the lower-cased extension, else None.
    --------------------------------------------------------------------------
    """
    name = rel_path.replace("\\", "/").rsplit("/", 1)[-1]
    if name in config.by_name:
        return config.by_name[name]
    dot = name.rfind(".")
    if dot > 0:
        return config.by_extension.get(name[dot:].lower())
    return None


def insert_position(text: str, kind: str) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find the character offset where the header block goes.

    Inputs:
        text (str): the file text without a byte order mark.
        kind (str): comment kind of the file.

    Outputs:
        int: the offset after a shebang, a Python encoding cookie (first two lines only),
        PowerShell #Requires lines, Dockerfile parser directives, the closing --- line of
        YAML front matter (html kind), a doctype line, or the title line of a Markdown file with no
        front matter (html kind, first line `# `). 0 when nothing leads.
    --------------------------------------------------------------------------
    """
    lines = _lines_of(text)
    if not lines:
        return 0
    if kind == "html":
        if lines[0][3].strip() == "---":
            for closing in lines[1:]:
                if closing[3].strip() == "---":
                    return closing[2]
            return 0
        if _DOCTYPE.match(lines[0][3]):
            return lines[0][2]
        if lines[0][3].startswith("# "):
            # A file with no front matter whose first line is a title: Claude Code reads that line as the
            # description of a command (Issue 143), so the header goes below the title.
            return lines[0][2]
        return 0
    position = 0
    index = 0
    if lines[0][3].startswith("#!"):
        position = lines[0][2]
        index = 1
    if kind == "hash":
        if index < len(lines) and index <= 1 and _COOKIE.match(lines[index][3]):
            position = lines[index][2]
            index += 1
        while index < len(lines) and _HASH_LEAD.match(lines[index][3]):
            position = lines[index][2]
            index += 1
    return position


def _decode(data: bytes) -> tuple:
    """
    --------------------------------------------------------------------------
    Purpose:
        Decode UTF-8 bytes, keeping the byte order mark and the newline style apart.

    Inputs:
        data (bytes): the file bytes.

    Outputs:
        tuple[str, bool, str]: the text without a BOM, whether a BOM was present, the newline
        of the file (CRLF when its first line ends with CRLF, else LF).

    Raises:
        NotUtf8Error: the bytes are not valid UTF-8.
    --------------------------------------------------------------------------
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise NotUtf8Error(f"not valid UTF-8: {exc}") from exc
    has_bom = text.startswith(BOM)
    if has_bom:
        text = text[1:]
    first = text.find("\n")
    newline = "\r\n" if first > 0 and text[first - 1] == "\r" else "\n"
    return text, has_bom, newline


def _encode(text: str, has_bom: bool) -> bytes:
    """
    --------------------------------------------------------------------------
    Purpose:
        Encode a text back to bytes, restoring the byte order mark.

    Inputs:
        text (str): the text without a BOM.
        has_bom (bool): whether the original carried one.

    Outputs:
        bytes: UTF-8 bytes.
    --------------------------------------------------------------------------
    """
    return ((BOM if has_bom else "") + text).encode("utf-8")


def insert_header(data: bytes, kind: str, header: str, config: Config) -> bytes:
    """
    --------------------------------------------------------------------------
    Purpose:
        Put the header block into a file, once.

    Inputs:
        data (bytes): the file bytes.
        kind (str): comment kind.
        header (str): the block from build_header (LF lines).
        config (Config): settings.

    Outputs:
        bytes: the file with the block at insert_position and one blank line after it unless
        one follows already. Newline style and a byte order mark are kept, the body is never
        touched, and bytes that already carry a header come back unchanged.

    Raises:
        NotUtf8Error: the bytes are not valid UTF-8.
    --------------------------------------------------------------------------
    """
    text, has_bom, newline = _decode(data)
    if parse_header(text, kind, config) is not None:
        return data
    position = insert_position(text, kind)
    before, after = text[:position], text[position:]
    block = header.replace("\n", newline)
    lead = newline if before and not before.endswith("\n") else ""
    blank = newline if after and not after.startswith(("\n", "\r\n")) else ""
    return _encode(before + lead + block + newline + blank + after, has_bom)


def refresh_header(data: bytes, kind: str, header: str, config: Config) -> bytes:
    """
    --------------------------------------------------------------------------
    Purpose:
        Replace an existing header with a new block, in place.

    Inputs:
        data (bytes): the file bytes.
        kind (str): comment kind.
        header (str): the new block from build_header (LF lines).
        config (Config): settings.

    Outputs:
        bytes: the file with the old header range replaced, position, newline style, byte order
        mark and the rest of the file kept. Bytes with no header come back unchanged.

    Raises:
        NotUtf8Error: the bytes are not valid UTF-8.
    --------------------------------------------------------------------------
    """
    text, has_bom, newline = _decode(data)
    found = parse_header(text, kind, config)
    if found is None:
        return data
    block = header.replace("\n", newline)
    return _encode(text[: found.start] + block + text[found.end:], has_bom)


def _glob_regex(glob: str) -> "re.Pattern[str]":
    """
    --------------------------------------------------------------------------
    Purpose:
        Translate a repository glob into a regular expression.

    Inputs:
        glob (str): a pattern with `**` (any folders), `*` (inside one folder) and `?`.

    Outputs:
        re.Pattern: case-insensitive, anchored on the whole forward-slash path.
    --------------------------------------------------------------------------
    """
    out = []
    i = 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("^" + "".join(out) + "$", re.IGNORECASE)


def glob_match(rel_path: str, glob: str) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        Whether a repository-relative path matches a glob.

    Inputs:
        rel_path (str): the path, forward or back slashes.
        glob (str): the pattern.

    Outputs:
        bool: True on a match of the whole path.
    --------------------------------------------------------------------------
    """
    return _glob_regex(glob).match(rel_path.replace("\\", "/")) is not None


def classify(rel_path: str, data: Optional[bytes], config: Config, licence_id: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Decide what a file is, for the check, the guards and the apply.

    Inputs:
        rel_path (str): repository-relative path.
        data (Optional[bytes]): the file bytes, None when nothing is on disk.
        config (Config): settings.
        licence_id (str): the identifier of the repository LICENSE.

    Outputs:
        str: one of VERDICTS. Order: excluded, third_party, table, unsupported, not_utf8, ok,
        foreign, missing. A file with no bytes is judged `excluded` (nothing to judge). A
        third-party file whose header names another identifier than its entry is `foreign`.
    --------------------------------------------------------------------------
    """
    if any(glob_match(rel_path, g) for g in config.excluded):
        return "excluded"
    kind = kind_for(rel_path, config)
    for entry in config.third_party:
        if glob_match(rel_path, entry["glob"]):
            if data is not None and kind is not None:
                try:
                    text, _, _ = _decode(data)
                except NotUtf8Error:
                    return "third_party"
                found = parse_header(text, kind, config)
                if found is not None and found.licence_id != entry["identifier"]:
                    return "foreign"
            return "third_party"
    if any(glob_match(rel_path, g) for g in config.glob_table):
        return "table"
    if kind is None:
        return "unsupported"
    if data is None:
        return "excluded"
    try:
        text, _, _ = _decode(data)
    except NotUtf8Error:
        return "not_utf8"
    found = parse_header(text, kind, config)
    if found is None:
        return "missing"
    return "ok" if found.licence_id == licence_id else "foreign"
