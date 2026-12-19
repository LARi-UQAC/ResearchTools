# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-07

"""
instruction-budget-guard.py - PostToolUse hook that runs the instruction budget check after an edit
of a loaded instruction file and speaks only when the check fails (Issue #129).

Claude Code loads the instruction files at every session start, and the set had grown to 725.9k
bytes against a 150k limit with nothing to say so when an edit pushed it further. This hook finds
the repository the edited file belongs to (the nearest folder above it that holds the budget
script), asks scripts/docs/instruction_budget.py whether the edited file is one it counts, and if so
runs `--check --scope repo`. A failing check exits 2 with the first findings on stderr so the
session sees the figures at the moment it makes them worse.

WHAT IT GUARDS: any Edit, Write or MultiEdit of a file in the loaded set of the TRUSTED repository
(the clone that ~/.claude/rules is a junction into, and checkouts nested below it such as its
worktrees). A file outside that set, a rule scoped by `paths:` and every other repository are not its
business. The hook imports and runs scripts/docs/instruction_budget.py, and only the one of the
TRUSTED clone: a downloaded project that happens to ship a script of that name must not get code
executed by an edit (security review of 2026-12-07), and neither must a worktree nested under the
trusted clone, whose branch may have modified the script (code review of 2026-12-11). A nested
checkout contributes data only, its own settings file and the files it holds.

EXIT CODES (R12): 0 the edit is fine OR the hook cannot do its job; 2 the check failed. Every
failure path returns 0 and prints nothing (R11, the 2026-08-27 incident): a missing or disabled
settings file, a missing budget script, a malformed payload, a timeout, an unexpected exception.
Settings (script path, timeout, number of lines shown) are read from instruction-budget-guard.json
beside this file, each with provenance (R0, R4).

NOT VERIFIED (R15): that Claude Code fires PostToolUse on this machine for the matcher declared in
settings.template.json, and that exit 2 from PostToolUse reaches the session. The pip-audit hook
declared on the same event relies on the same behaviour.
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

CONFIG_NAME = "instruction-budget-guard.json"
FINDING_PREFIX = "FINDING"


def read_config(hook_dir):
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the hook's settings from the JSON beside it.

    Inputs:
        hook_dir (str): folder holding the hook and its settings.

    Outputs:
        config (dict | None): {"budget_script": str, "timeout_s": number, "max_lines": int}, or
        None when the hook is disabled or the file is missing, unreadable or incomplete (R11).
    --------------------------------------------------------------------------
    """
    try:
        with open(os.path.join(hook_dir, CONFIG_NAME), encoding="utf-8-sig") as handle:
            raw = json.load(handle)
        if raw["enabled"]["value"] is not True:
            return None
        config = {
            "trusted_anchor": str(raw["trusted_anchor"]["value"]),
            "trusted_anchor_levels_up": int(raw["trusted_anchor_levels_up"]["value"]),
            "trusted_anchor_tail": [str(name) for name in raw["trusted_anchor_tail"]["value"]],
            "budget_script": str(raw["budget_script"]["value"]),
            "timeout_s": raw["timeout_s"]["value"],
            "max_lines": int(raw["max_lines"]["value"]),
        }
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if isinstance(config["timeout_s"], bool) or not isinstance(config["timeout_s"], (int, float)):
        return None
    if config["trusted_anchor_levels_up"] < 1 or not config["trusted_anchor_tail"]:
        return None
    return config


def trusted_root(config):
    """
    --------------------------------------------------------------------------
    Purpose:
        Resolve the one repository whose budget script the hook may import and run.

    Details:
        The anchor is a path whose resolved target sits a fixed number of folders below the trusted
        clone (on the owner's machine ~/.claude/rules, a junction into the main clone). A script
        found in any other repository is untrusted code and must never be executed on an edit
        (security review of 2026-12-07). The anchor is trusted only when it has the expected shape:
        when ~/.claude/rules is a real folder (install-junctions.ps1 then makes per-file links) the
        resolved anchor is the folder itself, two levels up is the home directory, and every project
        below it would count as trusted (security review of 2026-12-10). So the resolved anchor must
        end in the configured folder names, the root it gives must be neither the home directory
        nor one of its ancestors, and it must hold the budget script.

    Inputs:
        config (dict): settings from read_config.

    Outputs:
        root (Path | None): the trusted clone folder, or None when the anchor does not exist or has
        not the expected shape.
    --------------------------------------------------------------------------
    """
    anchor = Path(os.path.expanduser(config["trusted_anchor"]))
    if not anchor.exists():
        return None
    resolved = anchor.resolve()
    tail = [name.lower() for name in config["trusted_anchor_tail"]]
    if [part.lower() for part in resolved.parts[-len(tail):]] != tail:
        return None
    try:
        root = resolved.parents[config["trusted_anchor_levels_up"] - 1]
    except IndexError:
        return None
    home = Path.home().resolve()
    if root == home or root in home.parents:
        return None
    if not (root / config["budget_script"]).is_file():
        return None
    return root


def find_root(file_path, budget_script):
    """
    --------------------------------------------------------------------------
    Purpose:
        Find the repository an edited file belongs to.

    Inputs:
        file_path (Path): the resolved edited file.
        budget_script (str): the budget script's path relative to a repository root.

    Outputs:
        root (Path | None): the nearest ancestor holding the budget script, or None.
    --------------------------------------------------------------------------
    """
    for folder in file_path.parents:
        if (folder / budget_script).is_file():
            return folder
    return None


def load_module(path):
    """
    --------------------------------------------------------------------------
    Purpose:
        Import the budget script by path, to ask it which files it counts.

    Inputs:
        path (Path): the budget script.

    Outputs:
        module (module | None): the module, or None when it cannot be loaded (R11).
    --------------------------------------------------------------------------
    """
    try:
        spec = importlib.util.spec_from_file_location("instruction_budget_for_guard", str(path))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:  # noqa: BLE001 - a broken script must silence the hook, not refuse an edit
        return None


def run_command(cmd, timeout):
    """
    --------------------------------------------------------------------------
    Purpose:
        Run the budget check as a child process.

    Inputs:
        cmd (list[str]): the command line.
        timeout (number): seconds before the child is killed (R10).

    Outputs:
        result (tuple): (exit code, stdout text).

    Raises:
        subprocess.TimeoutExpired: the child ran past the timeout.
    --------------------------------------------------------------------------
    """
    done = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout
    )
    return done.returncode, done.stdout


def judge(payload, config, runner=run_command):
    """
    --------------------------------------------------------------------------
    Purpose:
        Decide whether an edit pushed the instruction set over its budget.

    Inputs:
        payload (object): the parsed PostToolUse JSON.
        config (dict): settings from read_config.
        runner (callable): (cmd, timeout) -> (exit code, stdout); injectable for tests.

    Outputs:
        message (str | None): the text to print on stderr when the check failed, else None.
    --------------------------------------------------------------------------
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("tool_input"), dict):
        return None
    raw = payload["tool_input"].get("file_path")
    if not isinstance(raw, str) or not raw:
        return None
    edited = Path(raw).resolve()
    trusted = trusted_root(config)
    if trusted is None or trusted not in edited.parents:
        return None
    root = find_root(edited, config["budget_script"])
    if root is None or (root != trusted and trusted not in root.parents):
        return None
    # Trust is decided by provenance, not by location: a checkout nested under the trusted clone (a
    # worktree holding a branch under review) may carry a modified script, so only the TRUSTED clone's
    # own script is ever imported or run. The nested checkout contributes its data only: its own
    # settings file (parsed as JSON) and the files it holds (review finding of 2026-12-11).
    script = trusted / config["budget_script"]
    module = load_module(script)
    if module is None:
        return None
    settings_path = root / Path(config["budget_script"]).parent / module.DEFAULT_CONFIG.name
    if not settings_path.is_file():
        settings_path = module.DEFAULT_CONFIG
    try:
        settings = module.load_config(settings_path)
        loaded = {p.resolve() for p in module.loaded_files(root, Path.home(), settings, "repo")}
    except Exception:  # noqa: BLE001
        return None
    if edited not in loaded:
        return None
    try:
        code, text = runner(
            [sys.executable, str(script), "--check", "--scope", "repo", "--root", str(root),
             "--config", str(settings_path)],
            config["timeout_s"],
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if code != 1:
        return None
    lines = [line for line in text.splitlines() if line.startswith(FINDING_PREFIX)]
    shown = lines[: config["max_lines"]]
    head = f"instruction budget check failed after editing {edited.name} (scripts/docs/instruction_budget.py):"
    return "\n".join([head, *shown, f"({len(lines)} finding(s) in all)"])


def main():
    """
    --------------------------------------------------------------------------
    Purpose:
        Hook entry point: read the payload, judge it, print and exit.

    Inputs:
        None (the payload is read from standard input).

    Outputs:
        int: 2 when the check failed, else 0 (R12).
    --------------------------------------------------------------------------
    """
    try:
        config = read_config(os.path.dirname(os.path.abspath(__file__)))
        if config is None:
            return 0
        message = judge(json.loads(sys.stdin.read()), config)
    except Exception:  # noqa: BLE001 - R11: the hook must never refuse because it failed itself
        return 0
    if message is None:
        return 0
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    print(message, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
