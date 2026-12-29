# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude
# Created: 2026-12-28

"""
--------------------------------------------------------------------------
Purpose:
    Say which local server answers for one model, and start it when it is not
    running. A model tuned with its own engine (for example ornith:9b-gpu with
    its draft layer) is served by its own Ollama program beside the installed
    one. The server speaks the Ollama API, so ollama_bridge.py keeps the same
    requests, the same tag and the same window.

Pipeline stage:
    Called by ollama_bridge._post_generate before each request.

Settings:
    .claude/local-model-servers.json, machine-local like local-model-config.json.
    models.<tag>: url, program, arguments, environment, start_timeout_s, log.
    No file, or no entry for the tag: the installed Ollama answers, as before.

Exit codes (command line): 0 the server answers, 1 it does not, 2 bad settings.
--------------------------------------------------------------------------
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from bridge_text import BridgeError

DEFAULT_SERVERS_PATH = Path(__file__).resolve().parents[3] / "local-model-servers.json"
REQUIRED_KEYS = ("url", "program", "arguments", "environment", "start_timeout_s", "log")
LOOPBACK = ("127.0.0.1", "localhost", "::1")


def server_for(model: str, path: Path | None = None) -> dict[str, Any] | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the server declared for one model.

    Inputs:
        model (str): the resolved Ollama tag.
        path (Path | None): settings file; None reads DEFAULT_SERVERS_PATH.

    Outputs:
        result (dict | None): the entry of the tag, None when the file or the
        entry is absent (the installed Ollama then answers).

    Raises:
        BridgeError: the file is not valid JSON, a key is missing, or the
        address is not on this computer (prompts must not leave it).
    --------------------------------------------------------------------------
    """
    file = DEFAULT_SERVERS_PATH if path is None else Path(path)
    if not file.exists():
        return None
    try:
        entry = json.loads(file.read_text(encoding="utf-8-sig"))["models"].get(model)
    except (json.JSONDecodeError, KeyError, AttributeError, OSError) as exc:
        raise BridgeError(f"[SERVER] {file} is not usable: {exc!r}") from exc
    if entry is None:
        return None
    missing = [key for key in REQUIRED_KEYS if key not in entry]
    if missing:
        raise BridgeError(f"[SERVER] {file}: models.{model} lacks {', '.join(missing)}")
    parts = urllib.parse.urlsplit(entry["url"])
    if parts.scheme != "http" or parts.hostname not in LOOPBACK:
        raise BridgeError(f"[SERVER] {file}: models.{model}.url must be a local http address, "
                          f"got {entry['url']}")
    return entry


def answers(url: str, timeout: float = 2.0) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        Say whether an Ollama server answers at this address.

    Inputs:
        url (str): address of the server.
        timeout (float): seconds to wait.

    Outputs:
        result (bool): True when /api/version gives a version.
    --------------------------------------------------------------------------
    """
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/version", timeout=timeout) as reply:
            return bool(json.loads(reply.read().decode("utf-8")).get("version"))
    except (urllib.error.URLError, OSError, ValueError, AttributeError):
        return False


def start(entry: dict[str, Any]) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Start the server without a window and wait until it answers. The model
        itself is loaded by the server at the first request.

    Inputs:
        entry (dict): the settings returned by server_for.

    Outputs:
        None. The program keeps running after this process ends.

    Raises:
        BridgeError: the program is absent, or it does not answer in time. No
        other server takes its place: the installed Ollama holds the same tag
        with other weights, so a silent change would hide the failure.
    --------------------------------------------------------------------------
    """
    program = os.path.expandvars(entry["program"])
    if not os.path.isfile(program):
        raise BridgeError(f"[SERVER] program not found: {program}")
    log = Path(os.path.expandvars(entry["log"]))
    log.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, **{k: os.path.expandvars(str(v)) for k, v in entry["environment"].items()})
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
    with open(log, "ab") as out:
        subprocess.Popen([program, *entry["arguments"]], stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                         env=env, creationflags=flags, close_fds=True, start_new_session=os.name != "nt")
    end = time.monotonic() + float(entry["start_timeout_s"])
    while time.monotonic() < end:
        if answers(entry["url"]):
            return
        time.sleep(0.25)
    raise BridgeError(f"[SERVER] {program} did not answer at {entry['url']} within "
                      f"{entry['start_timeout_s']} s. Log: {log}")


def base_url(model: str, default: str, path: Path | None = None) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Give the address that answers for a model, and start its server when
        needed.

    Inputs:
        model (str): the resolved Ollama tag.
        default (str): address of the installed Ollama.
        path (Path | None): settings file; None reads DEFAULT_SERVERS_PATH.

    Outputs:
        result (str): the address, without a final slash.

    Raises:
        BridgeError: see server_for and start.
    --------------------------------------------------------------------------
    """
    entry = server_for(model, path)
    if entry is None:
        return default
    if not answers(entry["url"]):
        start(entry)
    return entry["url"].rstrip("/")


def main(argv: list[str] | None = None) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Command line: start the server of a model, or only say whether it runs.

    Inputs:
        argv (list[str] | None): arguments; None reads sys.argv.

    Outputs:
        result (int): 0 the server answers, 1 it does not, 2 bad settings.
    --------------------------------------------------------------------------
    """
    parser = argparse.ArgumentParser(description="Server of one local model.")
    parser.add_argument("model")
    parser.add_argument("--start", action="store_true", help="start the server when it does not answer")
    args = parser.parse_args(argv)
    try:
        entry = server_for(args.model)
    except BridgeError as exc:
        print(exc, file=sys.stderr)
        return 2
    if entry is None:
        print(f"{args.model}: installed Ollama")
        return 0
    try:
        if args.start and not answers(entry["url"]):
            start(entry)
    except BridgeError as exc:
        print(exc, file=sys.stderr)
        return 1
    up = answers(entry["url"])
    print(f"{args.model}: {entry['url']} {'answers' if up else 'does not answer'}")
    return 0 if up else 1


if __name__ == "__main__":
    raise SystemExit(main())
