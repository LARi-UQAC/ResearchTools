# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
license_header_guard.py - PreToolUse gate on `Write` for the licence header (Issue #137, R40).

A write that CREATES a file inside a ResearchTools clone or worktree is refused (exit 2) when its
content has no valid licence header, and the message shows the exact header to put at the top: the
identifier read from LICENSE, the holder of the data file, the author of the profile named by the
attestation record, today's date. The decision is the one of the offline suite, the pre-commit
stage and CI, because it calls the same classify() of scripts/docs/license_header_core.py, loaded
from the repository the write lands in, never from the folder of this hook.

It judges only: tool `Write`, a target that does not exist yet, whose path (resolved first, R24)
lies in a repository (the nearest ancestor holding a `.git` entry, folder or file, so a second
checkout counts) that carries scripts/docs/license_header.py, a path git does not ignore, with a
record present, and a verdict of `missing` or `foreign`. Everything else is allowed.

EXIT CODES (R12): 0 allow, 2 refusal with the message on standard error. Any missing dependency
(settings, tool, record, profile, git), unreadable input or exception allows in silence (R11): a
hook whose dependency is absent never refuses a tool (the 2026-08-27 incident). Settings:
license_header_guard.json beside this file. Standard library only.
"""

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

HOOK_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_NAME = "license_header_guard.json"
TOOL_REL = ("scripts", "docs")
TOOL_FILES = ("license_header.py", "license_header_core.py", "license_header_git.py")
DATA_REL = ("scripts", "docs", "license-header.json")
FENCE = "-----"
ALLOW = (0, "")


def load_settings(hook_dir):
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the gate's settings from the JSON beside the hook.

    Inputs:
        hook_dir (str): folder that holds the hook and its settings.

    Outputs:
        dict | None: {"timeout": int} when the gate is enabled, None when it is disabled or
        the file is missing, unreadable or malformed (R11).
    --------------------------------------------------------------------------
    """
    try:
        with open(os.path.join(hook_dir, CONFIG_NAME), encoding="utf-8-sig") as handle:
            raw = json.load(handle)
        if raw["enabled"]["value"] is not True:
            return None
        timeout = raw["subprocess_timeout_s"]["value"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout < 1:
        return None
    return {"timeout": timeout}


def find_repository(path):
    """
    --------------------------------------------------------------------------
    Purpose:
        Find the repository a not-yet-existing file would land in.

    Inputs:
        path (Path): the resolved target path.

    Outputs:
        Path | None: the nearest ancestor that holds a `.git` entry (folder or file) when it also
        holds the licence header tool, else None.
    --------------------------------------------------------------------------
    """
    for parent in path.parents:
        if (parent / ".git").exists():
            tool = parent.joinpath(*TOOL_REL)
            return parent if all((tool / name).is_file() for name in TOOL_FILES) else None
    return None


def load_tool(repo, name):
    """
    --------------------------------------------------------------------------
    Purpose:
        Load one module of the tool from the repository the write lands in.

    Inputs:
        repo (Path): the repository. name (str): module file stem.

    Outputs:
        module: loaded from repo/scripts/docs/<name>.py under a private name, so two repositories
        in one process never share a module.

    Raises:
        Exception: any import failure, which the caller turns into an allow.
    --------------------------------------------------------------------------
    """
    file = repo.joinpath(*TOOL_REL, name + ".py")
    private = f"_license_header_{hashlib.sha1(str(file).encode('utf-8')).hexdigest()[:10]}_{name}"
    if private in sys.modules:
        return sys.modules[private]
    spec = importlib.util.spec_from_file_location(private, file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[private] = module
    spec.loader.exec_module(module)
    return module


def is_ignored(repo, rel, timeout):
    """
    --------------------------------------------------------------------------
    Purpose:
        Whether git ignores a path.

    Inputs:
        repo (Path), rel (str): repository-relative path, timeout (int): seconds.

    Outputs:
        bool | None: True when ignored, False when not, None when git cannot answer.
    --------------------------------------------------------------------------
    """
    try:
        proc = subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", "--", rel],
                              capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode == 0:
        return True
    return False if proc.returncode == 1 else None


def refusal_message(rel, header):
    """
    --------------------------------------------------------------------------
    Purpose:
        Write the refusal text.

    Inputs:
        rel (str): the file refused. header (str): the exact header to use.

    Outputs:
        str: three parts split by a line of dashes, the middle one being the header.
    --------------------------------------------------------------------------
    """
    head = (f"[LICENSE HEADER GUARD] Write refused: {rel} is a new file with no valid licence header (R40).\n"
            "Start the content with exactly this header (after a shebang, an encoding line or a #Requires\n"
            "line when the file starts with one), then write the file again:")
    tail = ("The identifier comes from LICENSE, the author from the profile named in\n"
            ".claude/local-attestation.json. Check the whole tree with\n"
            "  python scripts/docs/license_header.py --check\n"
            "Rule: .claude/rules/code-style.md, R40. Settings: .claude/hooks/" + CONFIG_NAME)
    return f"{head}\n{FENCE}\n{header}\n{FENCE}\n{tail}\n"


def decide(event, today, hook_dir=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Decide whether a tool call is allowed.

    Inputs:
        event (dict): the PreToolUse event (tool_name, tool_input.file_path, tool_input.content,
        cwd). today (str): YYYY-MM-DD, read by main (the only clock). hook_dir (str): folder of
        the settings, the folder of this file when None.

    Outputs:
        tuple[int, str]: (0, "") to allow, (2, message) to refuse. Any failure allows.
    --------------------------------------------------------------------------
    """
    try:
        if not isinstance(event, dict) or event.get("tool_name") != "Write":
            return ALLOW
        settings = load_settings(hook_dir or HOOK_DIR)
        if settings is None:
            return ALLOW
        tool_input = event.get("tool_input") or {}
        file_path, content = tool_input.get("file_path"), tool_input.get("content")
        if not isinstance(file_path, str) or not file_path or not isinstance(content, str):
            return ALLOW
        raw = Path(file_path)
        if not raw.is_absolute():
            raw = Path(event.get("cwd") or os.getcwd()) / raw
        path = Path(os.path.realpath(raw))
        if path.exists():
            return ALLOW
        repo = find_repository(path)
        if repo is None:
            return ALLOW
        repo = Path(os.path.realpath(repo))
        rel = path.relative_to(repo).as_posix()
        if is_ignored(repo, rel, settings["timeout"]) is not False:
            return ALLOW
        core = load_tool(repo, "license_header_core")
        git_layer = load_tool(repo, "license_header_git")
        config = core.load_config(repo.joinpath(*DATA_REL))
        licence_id = git_layer.read_licence_id(repo / "LICENSE")
        record = git_layer.read_record(repo, settings["timeout"])
        if not record:
            return ALLOW
        if core.classify(rel, content.encode("utf-8"), config, licence_id) not in ("missing", "foreign"):
            return ALLOW
        kind = core.kind_for(rel, config)
        author = git_layer.profile_author_name(repo, str(record.get("profile", "")))
        header = core.build_header(config, kind, licence_id, int(today[:4]), author, today)
        return 2, refusal_message(rel, header)
    except Exception:  # noqa: BLE001 - a hook never blocks on its own failure (R11)
        return ALLOW


def main():
    """
    --------------------------------------------------------------------------
    Purpose:
        Hook entry point: read the event on standard input and answer.

    Inputs:
        None (standard input carries the JSON event).

    Outputs:
        int: 0 allow, 2 refusal (the message is written to standard error). The only clock read
        of the hook happens here.
    --------------------------------------------------------------------------
    """
    try:
        import datetime
        event = json.loads(sys.stdin.read())
        code, message = decide(event, datetime.date.today().isoformat(), hook_dir=HOOK_DIR)
    except Exception:  # noqa: BLE001
        return 0
    if code == 2:
        sys.stderr.write(message)
    return code


if __name__ == "__main__":
    sys.exit(main())
