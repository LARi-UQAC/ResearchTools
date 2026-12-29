# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude (Anthropic)
# Created: 2026-12-27

"""
collect_models - the `models` snapshot section and the actions of the tab `Models & Resolver`
(Issue #154): which local models can be measured, the coding bench ranking, and what runs now.

The measuring scripts are programs (`Optimize-Gateway.ps1`, `Bench-Model.ps1`): no language model
takes a decision, and this module only reads the files they write. Their folder is named by
`paths.engine_scripts`.

The table of the tab (`board`, layout of the owner, 2026-12-27) has the best coder first, the second
best as auditor, then the challengers. While a new model is tested, the best other model audits it.
The coding bench is refused for a model that is not optimized: its engine is not known.

The whitelist stays closed. `actions()` builds one fixed argv per model, engine and level from the
settings files of the scripts, on the server. The page sends an identifier, and an identifier that
is not in the list is refused by rt_actions, so no value of a request ever reaches a command line.
A name of a settings file that is not a plain name is refused too, because it goes into an argv.

A clone without the scripts folder has no action and an `unavailable` section WITH ITS REASON (R8, R11).
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import collect_meters
from collect_local import _cfg

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
GROUP = "models"  # the tab that shows these actions; the Actions panel leaves them out
BUSY = ("running", "auditing")
RUN_FILES = {"optimizer": "tuning.json", "bench": "bench.json"}
POWERSHELL = ["{powershell}", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
# The one action the page names itself; the page contract test reads it here.
STOP_ACTION = "measure.stop"
OPTIMIZED_ENGINE = "strata"  # the engine of a report written before the engines were compared
_BENCH = {}  # bench modules already loaded, by path
_CARDS = []  # the cards of this machine, read once: a card does not appear while the page runs


def engine_root(config, repo_root):
    """
    --------------------------------------------------------------------------
    Purpose:
        The folder of the measuring scripts.

    Inputs:
        config (dict): parsed observe-config.json
        repo_root (Path): the repository root, base of a relative setting

    Outputs:
        folder (Path): the folder, which may not exist.
    --------------------------------------------------------------------------
    """
    return (Path(repo_root) / _cfg(config, "paths", "engine_scripts")).resolve()


def _read(path):
    """
    --------------------------------------------------------------------------
    Purpose:
        One JSON file, with the mark PowerShell puts first tolerated.

    Inputs:
        path (Path): the file

    Outputs:
        content (Any | None): the content, None when the file is absent or half written.
    --------------------------------------------------------------------------
    """
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _lines(path):
    """
    --------------------------------------------------------------------------
    Purpose:
        The records of a JSON lines file.

    Inputs:
        path (Path): the file

    Outputs:
        records (list[dict]): in file order, without the lines that do not parse (the last one can
        be half written while the bench runs).
    --------------------------------------------------------------------------
    """
    records = []
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return records
    for line in text.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def _bench(root):
    """
    --------------------------------------------------------------------------
    Purpose:
        Load the bench program of the scripts folder, so the ranking and the list of models have one
        definition only.

    Inputs:
        root (Path): the scripts folder

    Outputs:
        module (module): bench.py

    Raises:
        OSError, ImportError, SyntaxError: the program cannot be loaded.
    --------------------------------------------------------------------------
    """
    path = root / "gateway" / "bench.py"
    if str(path) not in _BENCH:
        spec = importlib.util.spec_from_file_location("bench_for_models", path)
        module = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(path.parent))
        try:
            spec.loader.exec_module(module)
        finally:
            sys.path.remove(str(path.parent))
        _BENCH[str(path)] = module
    return _BENCH[str(path)]


def _born(pid):
    """
    --------------------------------------------------------------------------
    Purpose:
        When a process started, in local time.

    Details:
        Windows gives a process number again after its end. Only the start time tells whether the
        process of a progress file is still the one that wrote it.

    Inputs:
        pid (int): the process number

    Outputs:
        started (datetime | None): None when there is no such process. On another system than
        Windows the start is not known, so the oldest date stands for a living process.
    --------------------------------------------------------------------------
    """
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return None
        except PermissionError:
            pass
        return datetime.min
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        code = wintypes.DWORD()
        times = [wintypes.FILETIME() for _ in range(4)]
        if (not kernel.GetExitCodeProcess(wintypes.HANDLE(handle), ctypes.byref(code))
                or code.value != 259  # STILL_ACTIVE
                or not kernel.GetProcessTimes(wintypes.HANDLE(handle),
                                              *(ctypes.byref(t) for t in times))):
            return None
        ticks = (times[0].dwHighDateTime << 32) + times[0].dwLowDateTime
        return datetime.fromtimestamp(ticks / 1e7 - 11644473600)
    finally:
        kernel.CloseHandle(handle)


def run_state(path, born=_born):
    """
    --------------------------------------------------------------------------
    Purpose:
        What a measuring program says it does, corrected when that program no longer runs.

    Inputs:
        path (Path): its progress file
        born (callable): process number -> start time or None, injected for the tests

    Outputs:
        run (dict | None): state, model and what the program added, None without a file. A state
        `running` whose program ended becomes `interrupted`.
    --------------------------------------------------------------------------
    """
    run = _read(path)
    if not isinstance(run, dict) or "state" not in run:
        return None
    if run["state"] in BUSY:
        started = born(run["pid"]) if isinstance(run.get("pid"), int) else None
        try:
            written = datetime.fromisoformat(run["updated"])
        except (KeyError, TypeError, ValueError):
            written = datetime.min
        # Two seconds: the progress file keeps whole seconds.
        if started is None or started > written + timedelta(seconds=2):
            run["state"] = "interrupted"
    keep = ("state", "model", "engine", "level", "campaign", "started", "updated", "now",
            "measures", "auditor", "score", "checks", "reason")
    return {key: run[key] for key in keep if key in run}


def _choices(root):
    """
    --------------------------------------------------------------------------
    Purpose:
        What the owner can choose: models, engines of each model, levels, sets, card.

    Inputs:
        root (Path): the scripts folder

    Outputs:
        choices (dict): models [{name, engines}], levels [{id, role, checks}], sets [{id, role}],
        gpu (str), limits {temperature_c, shared_mib}, plus the parsed bench settings under `bench`

    Raises:
        ValueError: a name that goes into a command line is not a plain name.
        OSError, KeyError: a settings file is missing or incomplete.
    --------------------------------------------------------------------------
    """
    bench = _bench(root)
    settings = {}
    for key in ("bench-coding", "gateway", "machine"):
        settings[key] = _read(root / "config" / ("%s.json" % key))
        if settings[key] is None:
            raise OSError("config/%s.json is missing or does not parse" % key)
    known = bench.known_models(settings["bench-coding"])
    order = list(settings["bench-coding"]["engines"])
    choices = {
        "models": [{"name": name, "engines": [e for e in order if e in found[2]]}
                   for name, found in known.items()],
        "levels": [{"id": key, "role": level["role"], "checks": level["checks"]}
                   for key, level in settings["bench-coding"]["levels"].items()],
        "sets": [{"id": key, "role": entry["description"]}
                 for key, entry in settings["gateway"]["sets"].items()],
        "gpu": settings["machine"]["gpuName"],
        "limits": {"temperature_c": settings["machine"]["maxTemperatureC"],
                   "shared_mib": settings["machine"]["maxSharedMemoryMiB"]}}
    names = [m["name"] for m in choices["models"]] + order + [
        x["id"] for x in choices["levels"] + choices["sets"]]
    for name in names:
        if not NAME.match(name):
            raise ValueError("%r in the settings of the scripts is not a plain name" % name)
    return dict(choices, bench=settings["bench-coding"])


def _meters(config):
    """Purpose: the settings of the measures. Inputs: config (dict). Outputs: dict, one number per key."""
    return {key: _cfg(config, "meters", key) for key in (
        "window_s", "instant_s", "tail_bytes", "silent_s", "short_tokens", "long_tokens")}


def _read_cards(timeout_s):
    """
    --------------------------------------------------------------------------
    Purpose:
        The NVIDIA cards of this machine.

    Inputs:
        timeout_s (int): limit of the call

    Outputs:
        cards (list[dict]): name and vram_mib, in the order of nvidia-smi; empty without the tool.
    --------------------------------------------------------------------------
    """
    if not _CARDS:
        try:
            done = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=timeout_s, check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return []
        for line in done.stdout.splitlines():
            name, _, size = line.rpartition(",")
            if name and size.strip().isdigit():
                _CARDS.append({"name": name.strip(), "vram_mib": int(size)})
    return [dict(card) for card in _CARDS]


def card_choices(cards, target, need_mib, default=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        The list of cards of one model, with the reason of each refusal. A model that does not fit
        is refused; it is never moved to another card (Issue #154).

    Inputs:
        cards (list[dict]): name and vram_mib of the cards of the machine
        target (str): name of the card the measuring scripts are set for
        need_mib (float | None): memory the model needs, None when not known
        default (str | None): name of the card given by the owner to the role, None for the target

    Outputs:
        choices (list[dict]): name, refused (str or None), chosen (bool, the card by default).
    --------------------------------------------------------------------------
    """
    out = []
    for card in cards:
        why = None
        if need_mib is not None and need_mib > card["vram_mib"]:
            why = "does not fit: this model needs %.1f GiB, the card has %.1f GiB" % (
                need_mib / 1024, card["vram_mib"] / 1024)
        elif target not in card["name"]:
            why = "the measuring scripts have no settings for this card yet"
        out.append({"name": card["name"], "refused": why,
                    "chosen": (default or target) in card["name"]})
    return out


def optimized(root, known, sizes):
    """
    --------------------------------------------------------------------------
    Purpose:
        The last finished optimization of each model.

    Inputs:
        root (Path): the scripts folder
        known (iterable[str]): names of the models; the report of a set of models is left out
        sizes (dict): settings of the measures, see _meters

    Outputs:
        found (dict): model -> {engine, finished, values (collect_meters.summarize)}.
    --------------------------------------------------------------------------
    """
    found = {}
    for path in sorted((root / "results" / "tuning").glob("*/report.json")):
        report = _read(path)
        if not isinstance(report, dict) or report.get("model") not in known:
            continue
        # `fastest` is the final measure of the best engine; an older report has only `best`.
        kept = report.get("fastest") or report.get("best") or {}
        label, engine = kept.get("label", ""), kept.get("engine", OPTIMIZED_ENGINE)
        finished = str(report.get("finished") or "")
        if not finished or not NAME.match(label) or not NAME.match(engine):
            continue
        if finished > found.get(report["model"], {"finished": ""})["finished"]:
            found[report["model"]] = {
                "engine": engine, "finished": finished,
                "values": collect_meters.summary(path.parent / (label + "-requests.csv"),
                                                 sizes["short_tokens"], sizes["long_tokens"])}
    return found


def installed(root, settings):
    """
    --------------------------------------------------------------------------
    Purpose:
        The models that Ollama keeps on the disk and that the measuring scripts do not know yet.

    Inputs:
        root (Path): the scripts folder
        settings (dict): the bench settings; an engine option that names a tag links it to a model

    Outputs:
        models (dict): tag -> size of its files in MiB (float), sorted by tag. The files are read,
        Ollama is not called.
    --------------------------------------------------------------------------
    """
    machine = _read(root / "config" / "machine.json") or {}
    if not machine.get("ollamaFolder"):
        return {}
    base = Path(os.path.expandvars(machine["ollamaFolder"])) / "manifests"
    linked = {str(option) for engines in settings.get("models", {}).values()
              for options in engines.values() for option in options}
    found = {}
    for path in base.glob("*/*/*/*"):
        host, owner, name, tag = path.relative_to(base).parts
        full = "%s:%s" % (name if owner == "library" else "/".join((host, owner, name)), tag)
        if path.is_file() and full not in linked:
            layers = (_read(path) or {}).get("layers") or []
            found[full] = sum(layer.get("size", 0) for layer in layers) / 1048576 or None
    return dict(sorted(found.items()))


def progress(root, note, settings, now):
    """
    --------------------------------------------------------------------------
    Purpose:
        How far a measurement is.

    Inputs:
        root (Path): the scripts folder
        note (dict): content of its progress file, `folder` included
        settings (dict): the bench settings
        now (datetime): injected (R19)

    Outputs:
        progress (dict): folder (Path | None), text, share (0 to 1, None when not known),
        elapsed_s, remaining_s (None when not known). A folder outside the results is refused (R24).
    --------------------------------------------------------------------------
    """
    out = {"folder": None, "text": note.get("state", ""), "share": None,
           "elapsed_s": None, "remaining_s": None}
    try:
        out["elapsed_s"] = max(0, round((now - datetime.fromisoformat(note["started"]))
                                        .total_seconds()))
    except (KeyError, TypeError, ValueError):
        pass
    if note.get("folder"):
        folder = Path(note["folder"]).resolve()
        if (root / "results").resolve() in folder.parents:
            out["folder"] = folder
    if "measures" in note:
        out["text"] = "measure %d" % (note["measures"] + 1)
    level = settings["levels"].get(note.get("level"), {})
    if out["folder"] is None or not level:
        return out
    options = level.get("options", [])
    task = options[options.index("--task") + 1] if "--task" in options[:-1] else None
    if task:
        plans = len((_read(root / "bench" / task / "task.json") or {}).get("plans", []))
        seen = [int(m.group(1)) for m in (re.match(r"plan(\d+)", p.name) for p in
                out["folder"].glob("%s-run-*/.logs/plan*.log" % note["level"])) if m]
        done, whole = (max(seen) if seen else 1) - 1, plans
        out["text"] = "plan %d of %d" % (done + 1, plans)
    else:
        whole = level.get("rowsPerSeed", 0) * len(level.get("seeds", []))
        done = len(collect_meters.requests(
            out["folder"] / ("%s-requests.csv" % note["level"])))
        out["text"] = "task %d of %d" % (min(done + 1, whole), whole)
    if whole:
        out["share"] = min(1.0, done / whole)
        if out["share"] and out["elapsed_s"] is not None:
            out["remaining_s"] = round(out["elapsed_s"] * (1 / out["share"] - 1))
    return out


def assigned(path):
    """
    --------------------------------------------------------------------------
    Purpose:
        Which model the resolver gives to each role.

    Inputs:
        path (Path): local-model-state.json, written by model_resolver.py

    Outputs:
        roles (dict): role -> tag; empty when the file is absent.
    --------------------------------------------------------------------------
    """
    state = _read(path)
    held = state.get("current_by_role") if isinstance(state, dict) else None
    return {role: entry["tag"] for role, entry in (held if isinstance(held, dict) else {}).items()
            if isinstance(entry, dict) and isinstance(entry.get("tag"), str)}


def board(root, choices, settings, ranked, runs, now, config, cards=(), roles=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        The table of the tab: one line per model, and what runs now with its live values.

    Inputs:
        root (Path): the scripts folder
        choices (dict): see _choices
        settings (dict): the bench settings
        ranked (list[dict]): ranking of the level that gives the roles, best first
        runs (dict): optimizer and bench, see run_state
        now (datetime): injected (R19)
        config (dict): parsed observe-config.json
        cards (iterable[dict]): the cards of the machine, see _read_cards
        roles (dict | None): role -> tag of the resolver, see assigned

    Outputs:
        board (dict): `level`, `tasks` [{id, label, scored, rows}], where rows is [{role, title, model, known, engine, cards, optimize, bench, audits,
        testing, action {optimize, bench}, refused {optimize, bench}}], `running` {program, model,
        text, share, elapsed_s, remaining_s, live} or None, and `scales` of the meters.
    --------------------------------------------------------------------------
    """
    sizes, level = _meters(config), _cfg(config, "meters", "role_level")
    names = [m["name"] for m in choices["models"]]
    tuned = optimized(root, names, sizes)
    best = {}
    for record in ranked:  # one line per model, its best engine: the ranking is already in order
        best.setdefault(record["model"], record)
    program = next((k for k, run in runs.items() if run and run["state"] in BUSY), None)
    running = None
    if program:
        note = _read(root / "state" / RUN_FILES[program]) or {}
        part = progress(root, note, settings, now)
        folder = part.pop("folder")
        running = dict(part, program=program, model=runs[program].get("model"),
                       state=runs[program]["state"], auditor=runs[program].get("auditor"),
                       live=collect_meters.live(folder, now, sizes) if folder else None)
    order = [name for name in best if name in names]
    order += [n for n in names if n not in order and n in tuned]
    order += [n for n in names if n not in order]
    judge = None
    if running and program == "bench":
        judge = running["auditor"] or next((n for n in best if n != running["model"]), None)

    others = installed(root, settings)

    def line(name, role, title, task, card):
        """Purpose: one line. Inputs: name, role, title (str), task (dict), card (str): its card
        by default. Outputs: dict. A name the scripts do not know has no value and no action."""
        if name not in names:
            why = ("no model has this role" if name is None else
                   "the measuring scripts have no settings for this model yet")
            return {"role": role, "title": title, "model": name, "known": False, "engine": None,
                    "cards": card_choices(cards, choices["gpu"], others.get(name), card),
                    "optimize": None, "bench": None, "audits": False, "testing": False,
                    "action": {"optimize": None, "bench": None},
                    "refused": {"optimize": why, "bench": why}}
        fit, record = tuned.get(name), best.get(name)
        values = None
        if record:
            folder = root / "results" / "bench" / str(record["id"])
            values = dict(collect_meters.summary(
                folder / ("%s-requests.csv" % level), sizes["short_tokens"],
                sizes["long_tokens"]) or {}, score=record["score"], checks=record["checks"])
        need = ((fit and fit["values"]) or {}).get("vram_mib")
        out = {"role": role, "title": title, "model": name, "known": True, "engine": fit and fit["engine"],
               "cards": card_choices(cards, choices["gpu"], need, card),
               "optimize": fit and fit["values"], "bench": values if task["scored"] else None,
               "audits": task["scored"] and name == judge,
               "testing": bool(running) and running["model"] == name,
               "action": {"optimize": "optimize.%s" % name, "bench": None}, "refused": {}}
        if not task["scored"]:
            out["refused"]["bench"] = ("no quality test exists for this task yet: a good coder is "
                                      "not proven to be good at it")
        elif fit:
            out["action"]["bench"] = "bench.%s.%s.%s" % (level, name, fit["engine"])
        else:
            out["refused"]["bench"] = "optimize this model first: its best engine is not known"
        return out

    tasks, by_tag = [], {}
    for name, engines in settings.get("models", {}).items():
        by_tag.update({str(option): name for options in engines.values() for option in options})
    for key, task in _cfg(config, "meters", "tasks").items():
        if task["scored"]:  # the bench gives the roles: best first
            holders = [name for name in order if name in best]
        else:  # the owner gives the roles, the resolver keeps them
            tags = [(roles or {}).get(role) for role in task["roles"]]
            holders = [by_tag.get(tag, tag if tag in others else (tag or "").rpartition(":")[0]
                                  or None) if tag else None for tag in tags]
        lines = []
        for i, (role, spec) in enumerate(task["roles"].items()):
            if i < len(holders) or not task["scored"]:
                lines.append(line(holders[i], role, spec["title"], task, spec.get("card")))
        held = {entry["model"] for entry in lines}
        lines += [line(name, "challenger", "Challenger", task, None)
                  for name in [*order, *others] if name not in held]
        tasks.append({"id": key, "label": task["label"], "scored": task["scored"], "rows": lines})
    machine = _read(root / "config" / "machine.json") or {}
    scales = {key: _cfg(config, "meters", key) for key in ("speed", "power", "temperature")}
    scales["memory"] = [0, machine.get("vramMiB")]
    return {"level": level, "tasks": tasks, "running": running, "scales": scales,
            "marks": {"power": machine.get("powerLimitW"),
                      "temperature": choices["limits"]["temperature_c"]}}


def actions(config, repo_root):
    """
    --------------------------------------------------------------------------
    Purpose:
        The fixed commands of the tab, one entry per possible choice, in the form of actions.json.

    Inputs:
        config (dict): parsed observe-config.json
        repo_root (Path): the repository root

    Outputs:
        entries (list[dict]): empty when the scripts are absent or cannot be read, which the
        `models` section then explains.
    --------------------------------------------------------------------------
    """
    root = engine_root(config, repo_root)
    try:
        choices = _choices(root)
        level = _cfg(config, "meters", "role_level")
        fit = optimized(root, [m["name"] for m in choices["models"]], _meters(config))
    except Exception:  # noqa: BLE001 - the section reports the reason, the other actions stay
        return []
    start_s = _cfg(config, "timeouts_seconds", "engine_start")
    detach_s = _cfg(config, "timeouts_seconds", "engine_detach")

    def entry(key, label, what, script, args, confirm, verify, timeout_s):
        """Purpose: one whitelist entry with the fields every action shares."""
        return {"id": key, "label": label, "what": "%s: %s" % (" ".join([script, *args]), what),
                "argv": POWERSHELL + [str(root / script)] + list(args), "group": GROUP,
                "destructive": True, "confirm": confirm, "verify": verify,
                "invalidate": ["models"], "timeout_seconds": timeout_s}

    gpu, entries = choices["gpu"], []
    for model in (m["name"] for m in choices["models"]):
        entries.append(entry(
            "optimize.%s" % model, "Optimize %s" % model,
            "measures the settings of this model one by one, then keeps the best ones only when "
            "the final test of speed, quality, reading and memory passes. The coding bench "
            "follows. No language model decides.",
            "Optimize-Gateway.ps1", ["-Model", model, "-Apply", "-Bench", "-Detach"],
            "This uses the %s for one hour or more and may change the settings of %s. Run it?"
            % (gpu, model), "measurement_started", detach_s))
    for model in choices["models"]:
        for engine in model["engines"]:
            for item in choices["levels"]:
                if item["id"] == level and model["name"] not in fit:
                    continue  # rule of the owner: no coding bench before the optimization
                entries.append(entry(
                    "bench.%s.%s.%s" % (item["id"], model["name"], engine),
                    "Coding bench, %s: %s on %s" % (item["id"], model["name"], engine),
                    "%s. Hidden tests give the score, no language model does." % item["role"],
                    "Bench-Model.ps1", ["-Model", model["name"], "-Engine", engine,
                                        "-Level", item["id"], "-Detach"],
                    "This uses the %s until the end of the bench. Run it?" % gpu,
                    "measurement_started", detach_s))
    entries.append(entry(
        STOP_ACTION, "Stop the measurement", "stops the optimizer or the bench with its engine, "
        "and nothing else. What is measured is kept.", "Stop-Measurement.ps1", [],
        "The measurement in progress is lost. Stop it?", "measurement_stopped", detach_s))
    for item in choices["sets"]:
        entries.append(entry(
            "engine.start.%s" % item["id"], "Start the models: %s" % item["id"], item["role"],
            "Start-Gateway.ps1", ["-Set", item["id"]],
            "This loads the models on the %s and keeps them there. Run it?" % gpu,
            "engine_running", start_s))
    entries.append(entry(
        "engine.stop", "Stop the models", "stops what Start-Gateway.ps1 started, and nothing else.",
        "Stop-Gateway.ps1", [], "A request in progress fails. Stop the models?",
        "engine_stopped", detach_s))
    return entries


def _served(root, born):
    """
    --------------------------------------------------------------------------
    Purpose:
        The models kept in memory by Start-Gateway.ps1.

    Inputs:
        root (Path): the scripts folder
        born (callable): process number -> start time or None

    Outputs:
        names (list[str]): the programs of the state file that still live, without the front.
    --------------------------------------------------------------------------
    """
    parts = _read(root / "state" / "gateway.json") or []
    return [p["name"] for p in (parts if isinstance(parts, list) else [parts])
            if p.get("name") != "front" and born(p.get("pid", 0)) is not None]


def collect(config, repo_root, now, born=_born, cards=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the `models` section.

    Inputs:
        config (dict): parsed observe-config.json
        repo_root (Path): the repository root
        now (datetime): injected (R19)
        born (callable): process number -> start time or None, injected for the tests
        cards (list[dict] | None): cards of the machine, None reads them; injected for the tests

    Outputs:
        section (dict): `status`, then `choices`, `runs` (optimizer and bench, now or last),
        `busy`, `served`, `board` (the table and the live values), `rankings` by level (place,
        score, spread, time, speed, power, audit with its auditor) and `history`; or `status: unavailable` with the reason.
    --------------------------------------------------------------------------
    """
    root = engine_root(config, repo_root)
    if not (root / "Bench-Model.ps1").is_file():
        return {"status": "unavailable", "collected_at": now.isoformat(),
                "reason": "the measuring scripts are not in the folder named by "
                          "paths.engine_scripts in observe-config.json"}
    choices = _choices(root)
    settings, bench = choices.pop("bench"), _bench(root)
    records = _lines(root / settings["history"])
    audits = {}
    for audit in _lines(root / settings["audits"]):
        audits[audit.get("run")] = audit
    shown = ("place", "id", "date", "level", "model", "engine", "gpu", "score", "scores", "spread",
             "checks", "seconds_per_repetition", "seconds_per_correct_program", "writing_tok_s",
             "power_mean_w", "power_max_w", "temp_max_c", "vram_max_mib", "ram_max_mib",
             "shared_max_mib")

    def row(record):
        """Purpose: one line of the page, with the audit of its run when there is one."""
        out = {key: record[key] for key in shown if key in record}
        audit = audits.get(record.get("id"))
        if audit:
            out.update(audit=audit.get("score"), auditor=audit.get("auditor"))
        return out

    runs = {name: run_state(root / "state" / file, born) for name, file in RUN_FILES.items()}
    cap = _cfg(config, "caps", "models_history")
    ranked = {level["id"]: bench.ranking(records, level["id"]) for level in choices["levels"]}
    return {"board": board(root, choices, settings,
                           ranked.get(_cfg(config, "meters", "role_level"), []), runs, now, config,
                           _read_cards(_cfg(config, "timeouts_seconds", "card_list"))
                           if cards is None else cards,
                           assigned(Path(repo_root) / _cfg(config, "paths", "model_state"))),
            "status": "ok", "collected_at": now.isoformat(), "choices": choices, "runs": runs,
            "busy": any(run and run["state"] in BUSY for run in runs.values()),
            "served": _served(root, born),
            "rankings": {key: [row(r) for r in found] for key, found in ranked.items()},
            "history": [row(r) for r in reversed(records[-cap:])], "history_total": len(records)}
