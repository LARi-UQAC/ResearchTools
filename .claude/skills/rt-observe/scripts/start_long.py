# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""
start_long - start the comparison of the engines or the speech bench from the dashboard and return
at once (Issue #154). The two programs exist and are not changed: Compare-Engines.ps1 and
stt_bench.py. The optimizer and the coding bench detach themselves and do not need this.

A second copy of this program (`--follow`) waits for the end and writes state/<name>.json in the
data folder, in the form that collect_models.run_state reads.

Usage:
    python start_long.py comparison --model NAME
    python start_long.py speech            needs config/speech-reference.txt in the data folder
    python start_long.py comparison --stop
Exit codes (R12): 0 started or stopped, 2 refused, 1 failed.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import collect_models
import model_choice
import rt_state

REFERENCE = "config/speech-reference.txt"
STATES = {"comparison": "comparison.json", "speech": "speech.json"}


def command(name, model, root, data, repo_root):
    """
    --------------------------------------------------------------------------
    Purpose:
        The fixed command of one program.

    Inputs:
        name (str): comparison or speech
        model (str | None): model of the comparison, already checked against the list
        root (Path): folder of the measuring scripts
        data (Path): data folder
        repo_root (Path): the repository root

    Outputs:
        argv (list[str])

    Raises:
        ValueError: the program cannot start, with the reason.
    --------------------------------------------------------------------------
    """
    if name == "comparison":
        shell = shutil.which("pwsh") or shutil.which("powershell")
        if not shell:
            raise ValueError("PowerShell is not on PATH")
        # The campaign has a fixed name: the program continues it after a stop.
        return [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                str(root / "Compare-Engines.ps1"), "-Model", model,
                "-Campaign", "%s-dashboard" % model]
    if not (data / REFERENCE).is_file():
        raise ValueError("write %s first: one line 'audio-file | exact words' per recording"
                         % (data / REFERENCE))
    return [sys.executable,
            str(Path(repo_root) / ".claude/skills/opt-local-stt-vram/scripts/stt_bench.py"),
            "--reference", str(data / REFERENCE), "--out", str(data / "results" / "speech")]


def note(path, **content):
    """Purpose: write the progress file in one step. Inputs: path (Path), content: its fields.
    Outputs: None."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(path.name + ".new")
    new.write_text(json.dumps(content, indent=2), encoding="utf-8")
    os.replace(new, path)


def follow(argv, path, log, model, clock=datetime.now, run=subprocess.run):
    """
    --------------------------------------------------------------------------
    Purpose:
        Run the program to its end and write how it ended.

    Inputs:
        argv (list[str]): see command
        path (Path): the progress file
        log (Path): the text of the program
        model (str | None)
        clock, run (callable): injected for the tests

    Outputs:
        code (int): the exit code of the program.
    --------------------------------------------------------------------------
    """
    def stamp():
        """Purpose: the time, in whole seconds. Inputs: None. Outputs: str."""
        return clock().isoformat(timespec="seconds")
    started = stamp()
    base = {"pid": os.getpid(), "model": model, "started": started}
    note(path, state="running", updated=started, **base)
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w", encoding="utf-8", errors="replace") as out:
        # No time limit: a campaign takes hours, and the page has a button that stops it.
        code = run(argv, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
    state = {0: "done", 2: "refused"}.get(code, "failed")
    with open(log, encoding="utf-8", errors="replace") as text:
        said = [line.strip() for line in text if line.strip()]
    note(path, state=state, updated=stamp(), reason=None if code == 0 else " ".join(said[-3:])[-400:],
         **base)
    return code


def speech_environ(config, repo_root, card=None):
    """Purpose: the bench of the speech models measures the card that the voice panel uses. Inputs:
    config (dict), repo_root (Path), card (dict | None): injected for the tests. Outputs: dict of
    variables, or None when CUDA chooses. Raises: ValueError, the chosen card is absent."""
    if card is None:
        settings = model_choice.with_speech(config, repo_root)
        card = collect_models.speech_card(settings, collect_models.cards_of(config))
    return dict(os.environ, CUDA_VISIBLE_DEVICES=card["uuid"]) if card else None


def start(name, model, config, repo_root, spawn=subprocess.Popen, sleep=time.sleep,
          states=None, card=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Start one program and return when it has really begun.

    Inputs:
        name (str), model (str | None)
        config (dict): parsed observe-config.json
        repo_root (Path)
        spawn, sleep (callable): injected for the tests
        states (callable | None): name of a progress file -> run_state, injected for the tests
        card (dict | None): see speech_environ

    Outputs:
        path (Path): the progress file.

    Raises:
        ValueError: refused, with the reason.
        RuntimeError: it did not begin in time.
    --------------------------------------------------------------------------
    """
    root, data = collect_models.folders(config, repo_root)
    states = states or (lambda file: collect_models.run_state(data / "state" / file))
    for file in collect_models.RUN_FILES.values():
        run = states(file)
        if run and run["state"] in collect_models.BUSY:
            raise ValueError("one measurement at a time: %s runs" % (run.get("model") or file))
    if name == "comparison" and model not in collect_models.model_names(config, repo_root):
        raise ValueError("%r is not a model of the measuring scripts" % model)
    command(name, model, root, data, repo_root)
    path = data / "state" / STATES[name]
    before = path.stat().st_mtime_ns if path.exists() else 0
    child = [sys.executable, os.path.abspath(__file__), name, "--follow", "--repo-root",
             str(repo_root)] + (["--model", model] if model else [])
    flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
             | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    # Nothing is inherited: a caller that reads our output must not wait for the end of the program.
    spawn(child, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
          creationflags=flags, close_fds=True,
          env=speech_environ(config, repo_root, card) if name == "speech" else None)
    limit = rt_state.config_value(config, "timeouts_seconds", "long_start")
    for _ in range(int(limit / 0.2)):
        if path.exists() and path.stat().st_mtime_ns > before:
            return path
        sleep(0.2)
    raise RuntimeError("no progress after %d s" % limit)


def stop(name, config, repo_root, run=subprocess.run, state=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Stop one program with the programs it started, and nothing else.

    Inputs:
        name (str), config (dict), repo_root (Path)
        run (callable): injected for the tests
        state (dict | None): run_state of the program, injected for the tests

    Outputs:
        stopped (bool): False when nothing ran.

    Raises:
        RuntimeError: it still runs.
    --------------------------------------------------------------------------
    """
    path = collect_models.folders(config, repo_root)[1] / "state" / STATES[name]
    state = state or collect_models.run_state(path)
    if not state or state["state"] not in collect_models.BUSY:
        return False
    content = json.loads(path.read_text(encoding="utf-8-sig"))
    limit = rt_state.config_value(config, "timeouts_seconds", "long_start")
    argv = (["taskkill", "/PID", str(content["pid"]), "/T", "/F"] if os.name == "nt"
            else ["kill", str(content["pid"])])
    done = run(argv, capture_output=True, text=True, timeout=limit, check=False)
    if done.returncode != 0:
        raise RuntimeError("still running: %s" % (done.stderr or "").strip())
    content.update(state="stopped", updated=datetime.now().isoformat(timespec="seconds"))
    note(path, **content)
    return True


def main(argv=None):
    """Purpose: the command line. Inputs: argv (list[str] | None). Outputs: exit code (int)."""
    p = argparse.ArgumentParser(description="Start a long measurement and return at once.")
    p.add_argument("name", choices=sorted(STATES))
    p.add_argument("--model")
    p.add_argument("--stop", action="store_true")
    p.add_argument("--follow", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--repo-root", default=str(rt_state.REPO_ROOT))
    a = p.parse_args(argv)
    repo_root = Path(a.repo_root)
    try:
        config = rt_state.load_config()
        if a.stop:
            print("stopped" if stop(a.name, config, repo_root) else "nothing to stop")
        elif a.follow:
            root, data = collect_models.folders(config, repo_root)
            return follow(command(a.name, a.model, root, data, repo_root),
                          data / "state" / STATES[a.name],
                          data / "results" / ("%s.txt" % a.name), a.model)
        else:
            print("started, progress: %s" % start(a.name, a.model, config, repo_root))
    except (ValueError, rt_state.ConfigError) as exc:
        print("REFUSED: %s" % exc, file=sys.stderr)
        return 2
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print("FAILED: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
