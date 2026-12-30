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
    Called by ollama_bridge._post_generate before each request. `release` is called before a load
    on the installed Ollama by the grading (Residency, formula OCR) and by aider-plan.ps1.

Settings:
    .claude/local-model-servers.json, machine-local like local-model-config.json.
    models.<tag>: url, program, arguments, environment, start_timeout_s, log.
    No file, or no entry for the tag: the installed Ollama answers, as before.

Exit codes (command line): 0 the server answers, 1 it does not, 2 bad settings. With --release:
    0 the card has room, 1 a model did not leave in time, 2 bad settings.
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
OLLAMA_PORT = 11434  # port of the installed Ollama, chosen by its maker (specified: its documentation)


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


def _call(url: str, timeout: float, body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Purpose: one request in JSON. Inputs: url (str), timeout (float), body (dict | None, None for a
    GET). Outputs: dict, the reply. Raises: OSError, ValueError."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as reply:  # nosec - server_for allows this computer only
        return json.loads(reply.read().decode("utf-8") or "{}")


def release(host: str, timeout_s: float, wait_s: float, poll_s: float, path: Path | None = None) -> list[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Make room on the small card: unload the models that the declared servers hold, before the
        installed Ollama loads another one there.

    Inputs:
        host (str): the address that is about to load a model.
        timeout_s (float): limit of each request, in seconds.
        wait_s (float): time a model has to leave the list of loaded models, in seconds.
        poll_s (float): pause between two readings of that list, in seconds.
        path (Path | None): settings file; None reads DEFAULT_SERVERS_PATH.

    Outputs:
        result (list[str]): the models unloaded. Empty without a settings file, when no declared
        server runs (none is started for this), and when `host` is not the installed Ollama: the
        models of the large card do not need this room.

    Raises:
        BridgeError: bad settings, a server that refuses, or a model still loaded after wait_s.
    --------------------------------------------------------------------------
    """
    file = DEFAULT_SERVERS_PATH if path is None else Path(path)
    parts = urllib.parse.urlsplit(host)
    if not file.exists() or parts.hostname not in LOOPBACK or parts.port != OLLAMA_PORT:
        return []
    try:
        tags = list(json.loads(file.read_text(encoding="utf-8-sig"))["models"])
    except (json.JSONDecodeError, KeyError, TypeError, OSError) as exc:
        raise BridgeError(f"[SERVER] {file} is not usable: {exc!r}") from exc
    gone: list[str] = []
    for url in dict.fromkeys(server_for(tag, file)["url"].rstrip("/") for tag in tags):
        if not answers(url, timeout_s):
            continue
        try:
            held = [m["name"] for m in _call(url + "/api/ps", timeout_s).get("models") or []]
            for name in held:
                _call(url + "/api/generate", timeout_s, {"model": name, "keep_alive": 0})
            end = time.monotonic() + wait_s
            while held and _call(url + "/api/ps", timeout_s).get("models"):
                if time.monotonic() >= end:
                    raise BridgeError(f"[SERVER] {', '.join(held)} at {url} is still on the card {wait_s:g} s after "
                                      "the request to leave it")
                time.sleep(poll_s)
        except (OSError, ValueError, KeyError) as exc:
            raise BridgeError(f"[SERVER] {url} did not unload its model: {exc!r}") from exc
        gone += held
    return gone


def main(argv: list[str] | None = None) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Command line: start the server of a model, only say whether it runs, or make room on the card.

    Inputs:
        argv (list[str] | None): arguments; None reads sys.argv.

    Outputs:
        result (int): 0 the server answers, 1 it does not, 2 bad settings (see the module for --release).
    --------------------------------------------------------------------------
    """
    parser = argparse.ArgumentParser(description="Server of one local model.")
    parser.add_argument("model", nargs="?")
    parser.add_argument("--start", action="store_true", help="start the server when it does not answer")
    parser.add_argument("--release", action="store_true", help="unload what the declared servers hold")
    parser.add_argument("--for", dest="host", help="with --release: the address that is about to load a model")
    for name, text in (("--timeout", "limit of a request"), ("--wait", "time to leave"), ("--poll", "pause")):
        parser.add_argument(name, type=float, help=f"with --release: {text}, in seconds")
    args = parser.parse_args(argv)
    if args.release:
        if None in (args.host, args.timeout, args.wait, args.poll):
            parser.error("--release needs --for, --timeout, --wait and --poll")
        try:
            gone = release(args.host, args.timeout, args.wait, args.poll)
        except BridgeError as exc:
            print(exc, file=sys.stderr)
            return 1
        print(f"unloaded: {', '.join(gone)}" if gone else "nothing to unload")
        return 0
    if args.model is None:
        parser.error("name a model, or use --release")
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
