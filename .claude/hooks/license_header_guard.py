# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
license_header_guard.py - PreToolUse gate on `Write` for the licence header (Issue #137, R40).

A write that CREATES a file inside a ResearchTools clone or worktree is refused (exit 2) when its
content has no valid licence header, and the message shows the exact header to use: the identifier
read from LICENSE, the holder of the data file, the author of the profile named by the attestation
record, today's date. The decision is the one of the offline suite, the pre-commit stage and CI,
because it calls the same classify() of scripts/docs/license_header_core.py.

TRUST (review finding, R35 round 1, 2026-12-19). This hook is registered at user level, so it
runs for every `Write` in every project. It must never execute code that sits in the repository it
judges, since that repository can be a third-party clone. The tool modules are therefore loaded ONLY
from the clone named by the user-scope variable RESEARCHTOOLS_ROOT, and a repository is judged only
when it shares its git common folder with that clone (the clone itself, or one of its worktrees).
With the variable unset, or pointing at a folder with no tool, the hook allows in silence (R11).
Repository DATA (the data file, LICENSE, the record, the profile) is still read from the repository.

It judges only: tool `Write`, a target that does not exist yet, whose path (resolved first, R24)
lies in a repository of that clone, a path git does not ignore, with a record present, and a
verdict of `missing` or `foreign`, or a header placed before a YAML front matter. Everything else
is allowed.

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
        Path | None: the nearest ancestor that holds a `.git` entry (folder or file), else None.
    --------------------------------------------------------------------------
    """
    for parent in path.parents:
        if (parent / ".git").exists():
            return parent
    return None


def common_git_dir(folder, timeout):
    """
    --------------------------------------------------------------------------
    Purpose:
        The common git folder of a checkout, the same for a clone and all its worktrees.

    Inputs:
        folder (Path): a folder inside the checkout. timeout (int): seconds.

    Outputs:
        str | None: its resolved, case-folded path, None when git cannot answer.
    --------------------------------------------------------------------------
    """
    try:
        proc = subprocess.run(["git", "-C", str(folder), "rev-parse", "--git-common-dir"],
                              capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    raw = Path(proc.stdout.decode("utf-8", "replace").strip())
    if not raw.is_absolute():
        raw = Path(folder) / raw
    return os.path.normcase(os.path.realpath(raw))


def trusted_tool(trusted_root):
    """
    --------------------------------------------------------------------------
    Purpose:
        Validate the folder that holds the tool the hook may execute.

    Inputs:
        trusted_root (str | None): the value of RESEARCHTOOLS_ROOT.

    Outputs:
        Path | None: the clone folder when it holds the three tool files, else None.
    --------------------------------------------------------------------------
    """
    if not trusted_root:
        return None
    root = Path(trusted_root)
    docs = root.joinpath(*TOOL_REL)
    return root if all((docs / name).is_file() for name in TOOL_FILES) else None


def load_tool(repo, name):
    """
    --------------------------------------------------------------------------
    Purpose:
        Load one module of the tool from the TRUSTED clone, never from the repository judged.

    Inputs:
        repo (Path): the trusted clone (RESEARCHTOOLS_ROOT). name (str): module file stem.

    Outputs:
        module: loaded from repo/scripts/docs/<name>.py under a private name, so two clones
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


def refusal_message(rel, header, reason=""):
    """
    --------------------------------------------------------------------------
    Purpose:
        Write the refusal text.

    Inputs:
        rel (str): the file refused. header (str): the exact header to use.
        reason (str): an extra sentence naming a misplaced header, empty otherwise.

    Outputs:
        str: three parts split by a line of dashes, the middle one being the header.
    --------------------------------------------------------------------------
    """
    head = (f"[LICENSE HEADER GUARD] Write refused: {rel} is a new file with no valid licence header (R40).\n"
            + (reason + "\n" if reason else "")
            + "Put exactly this header at the top of the content, except after a shebang, an encoding line, a #Requires\n"
            "line or a doctype when the file starts with one, AFTER the closing --- of a YAML front matter\n"
            "(a header before the front matter breaks it) and AFTER the first title line `# ...` of a Markdown\n"
            "file with no front matter (a command takes that line as its description), then write the file again:")
    tail = ("The identifier comes from LICENSE, the author from the profile named in\n"
            ".claude/local-attestation.json. Check the whole tree with\n"
            "  python scripts/docs/license_header.py --check\n"
            "Rule: .claude/rules/code-style.md, R40. Settings: .claude/hooks/" + CONFIG_NAME)
    return f"{head}\n{FENCE}\n{header}\n{FENCE}\n{tail}\n"


def header_before_front_matter(core, config, kind, content):
    """
    --------------------------------------------------------------------------
    Purpose:
        Whether a Markdown content carries its header ABOVE a YAML front matter, which breaks the
        front matter of a skill, an agent or a command.

    Inputs:
        core (module): the tool core. config (Config). kind (str). content (str).

    Outputs:
        bool: True when the header starts the file and a `---` line follows it.
    --------------------------------------------------------------------------
    """
    if kind != "html":
        return False
    text = content[1:] if content.startswith("\ufeff") else content
    found = core.parse_header(text, kind, config)
    if found is None or found.start != 0:
        return False
    return text[found.end:].lstrip().startswith("---")


def decide(event, today, hook_dir=None, trusted_root=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Decide whether a tool call is allowed.

    Inputs:
        event (dict): the PreToolUse event (tool_name, tool_input.file_path, tool_input.content,
        cwd). today (str): YYYY-MM-DD, read by main (the only clock). hook_dir (str): folder of
        the settings, the folder of this file when None. trusted_root (str | None): the clone the
        tool is loaded from (RESEARCHTOOLS_ROOT), read from the environment by main.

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
        trusted = trusted_tool(trusted_root)
        if trusted is None:
            return ALLOW
        repo = find_repository(path)
        if repo is None:
            return ALLOW
        repo = Path(os.path.realpath(repo))
        wanted = common_git_dir(trusted, settings["timeout"])
        if wanted is None or common_git_dir(repo, settings["timeout"]) != wanted:
            return ALLOW
        rel = path.relative_to(repo).as_posix()
        if is_ignored(repo, rel, settings["timeout"]) is not False:
            return ALLOW
        core = load_tool(trusted, "license_header_core")
        git_layer = load_tool(trusted, "license_header_git")
        config = core.load_config(repo.joinpath(*DATA_REL))
        licence_id = git_layer.read_licence_id(repo / "LICENSE")
        record = git_layer.read_record(repo, settings["timeout"])
        if not record:
            return ALLOW
        kind = core.kind_for(rel, config)
        verdict = core.classify(rel, content.encode("utf-8"), config, licence_id)
        misplaced = verdict == "ok" and header_before_front_matter(core, config, kind, content)
        if verdict not in ("missing", "foreign") and not misplaced:
            return ALLOW
        author = git_layer.profile_author_name(repo, str(record.get("profile", "")))
        header = core.build_header(config, kind, licence_id, int(today[:4]), author, today)
        reason = "The header you wrote sits before the front matter of the file." if misplaced else ""
        return 2, refusal_message(rel, header, reason)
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
        code, message = decide(event, datetime.date.today().isoformat(), hook_dir=HOOK_DIR,
                               trusted_root=os.environ.get("RESEARCHTOOLS_ROOT"))
    except Exception:  # noqa: BLE001
        return 0
    if code == 2:
        sys.stderr.write(message)
    return code


if __name__ == "__main__":
    sys.exit(main())
