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

The settings of the scripts are in their folder. What belongs to this computer (engines, results,
progress, machine.json) is in the data folder named by RT_ENGINE_HOME. Without the scripts or without
that variable there is no action and an `unavailable` section WITH ITS REASON (R8, R11): the engines
are not installed, and every skill works on Ollama.

The buttons "Use" and "Back to Ollama" are entries of the same whitelist. model_choice.py writes the
choice, and `active` in the section says which choices the files hold, read again after each write.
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
import model_choice
import tuning_history
from collect_local import ConfigKeyError, _cfg

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
GROUP = "models"  # the tab that shows these actions; the Actions panel leaves them out
BUSY = ("running", "auditing")
OLLAMA_HOSTS = ("ollama.com", "registry.ollama.ai")  # the shop of Ollama, left out of the name of a tag
RUN_FILES = {"optimizer": "tuning.json", "bench": "bench.json", "comparison": "comparison.json",
             "speech": "speech.json"}
HOME_KEY = "RT_ENGINE_HOME"
SPEECH_SETTINGS = ".claude/skills/opt-local-stt-vram/stt-bench-config.json"
POWERSHELL = ["{powershell}", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
# The one action the page names itself; the page contract test reads it here.
STOP_ACTION = "measure.stop"
OPTIMIZED_ENGINE = "strata"  # the engine of a report written before the engines were compared
_BENCH = {}  # bench modules already loaded, by path
_CARDS = []  # the cards of this machine, read once: a card does not appear while the page runs


class NotInstalled(ValueError):
    """The engines are not on this computer: the message is shown on the page."""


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


def folders(config, repo_root):
    """
    --------------------------------------------------------------------------
    Purpose:
        The folder of the scripts and the folder of what belongs to this computer.

    Inputs:
        config (dict): parsed observe-config.json
        repo_root (Path): the repository root

    Outputs:
        root, data (Path, Path)

    Raises:
        NotInstalled: one of them is missing, with the reason shown on the page.
    --------------------------------------------------------------------------
    """
    root = engine_root(config, repo_root)
    if not (root / "Bench-Model.ps1").is_file():
        raise NotInstalled("the measuring scripts are not in the folder named by "
                         "paths.engine_scripts in observe-config.json")
    named = os.environ.get(HOME_KEY, "").strip()
    if not named or not Path(named).is_absolute() or not Path(named).is_dir():
        raise NotInstalled("the fast engines are not installed on this computer: the variable %s %s. "
                         "The skills use Ollama." % (HOME_KEY, "names no folder" if named
                                                     else "is not set"))
    return root, Path(named).resolve()


def _settings(root, data, name):
    """
    --------------------------------------------------------------------------
    Purpose:
        One settings file, from the place where the scripts read it (gateway/home.py).

    Inputs:
        root (Path), data (Path): see folders
        name (str): machine, gateway or another name, without .json

    Outputs:
        content (dict)

    Raises:
        OSError: the file is missing or does not parse.
    --------------------------------------------------------------------------
    """
    own = data / "config" / ("%s.json" % name)
    path = own if name == "machine" or (name == "gateway" and own.exists()) else (
        root / "config" / ("%s.json" % name))
    content = _read(path)
    if content is None:
        raise OSError("%s is missing or does not parse" % path)
    return content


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


def _choices(root, data):
    """
    --------------------------------------------------------------------------
    Purpose:
        What the owner can choose: models, engines of each model, levels, sets, card.

    Inputs:
        root (Path), data (Path): see folders

    Outputs:
        choices (dict): models [{name, engines}], levels [{id, role, checks}], sets [{id, role}],
        gpu (str), limits {temperature_c, shared_mib}, plus the parsed settings under `bench` and
        `gateway`

    Raises:
        ValueError: a name that goes into a command line is not a plain name.
        OSError, KeyError: a settings file is missing or incomplete.
    --------------------------------------------------------------------------
    """
    bench = _bench(root)
    settings = {key: _settings(root, data, key) for key in ("bench-coding", "gateway", "machine")}
    try:
        known = bench.known_models(settings["bench-coding"])
    except SystemExit as exc:  # how the scripts refuse; it must not end the dashboard
        raise OSError(getattr(exc, "message", "the measuring scripts refused")) from exc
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
    return dict(choices, bench=settings["bench-coding"], gateway=settings["gateway"])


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
        cards (list[dict]): name, vram_mib, index and uuid, in the order of nvidia-smi; empty without the tool.
    --------------------------------------------------------------------------
    """
    if not _CARDS:
        try:
            done = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,index,uuid", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=timeout_s, check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return []
        for line in done.stdout.splitlines():
            part = [text.strip() for text in line.split(",")]
            if len(part) == 4 and part[1].isdigit() and part[2].isdigit():
                _CARDS.append({"name": part[0], "vram_mib": int(part[1]), "index": int(part[2]),
                               "uuid": part[3]})
    return [dict(card) for card in _CARDS]


def cards_of(config):
    """Purpose: the cards of this machine. Inputs: config (dict). Outputs: list, see _read_cards."""
    return _read_cards(_cfg(config, "timeouts_seconds", "card_list"))


def speech_card(config, cards, environ=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        The card of the speech model. It leaves the card of the engines free when there is another
        one (owner, 2026-12-29): an optimization refuses a card that is in use, and two models
        fill it.

    Inputs:
        config (dict): parsed observe-config.json, with the choice of the dashboard
        cards (list[dict]): see _read_cards
        environ (dict | None): the variables, os.environ by default

    Outputs:
        card (dict | None): None when speech does not use CUDA, when no card is known, or when the
        user already limits the cards of CUDA with a variable.

    Raises:
        ValueError: the chosen card is absent. Speech never moves to another card in silence (R8).
    --------------------------------------------------------------------------
    """
    environ = os.environ if environ is None else environ
    stt = config["voice"]["stt"]
    if (not cards or stt["device"]["value"] != "cuda" or environ.get("CUDA_VISIBLE_DEVICES")
            or environ.get("CUDA_DEVICE_ORDER")):
        return None
    wanted = (stt.get("card") or {}).get("value")
    if wanted:
        for card in cards:
            if card["name"] == wanted:
                return card
        raise ValueError("%s, chosen for speech, is not in this computer: choose another card in "
                         "the models of the dashboard" % wanted)
    home = environ.get(HOME_KEY)
    machine = (_read(Path(home) / "config" / "machine.json") if home else None) or {}
    others = [card for card in cards if card.get("uuid") != machine.get("gpuUuid")]
    if len(others) in (0, len(cards)):  # one card, or none of them is the one of the engines
        return max(cards, key=lambda card: card["vram_mib"])
    return others[0]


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


def optimized(data, known, sizes):
    """
    --------------------------------------------------------------------------
    Purpose:
        The last finished optimization of each model.

    Inputs:
        data (Path): the data folder
        known (iterable[str]): names of the models; the report of a set of models is left out
        sizes (dict): settings of the measures, see _meters

    Outputs:
        found (dict): model -> {engine, finished, values (collect_meters.summarize)}.
    --------------------------------------------------------------------------
    """
    found = {}
    for path in sorted((data / "results" / "tuning").glob("*/report.json")):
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


def installed(data, settings):
    """
    --------------------------------------------------------------------------
    Purpose:
        The models that Ollama keeps on the disk and that the measuring scripts do not know yet.

    Inputs:
        data (Path): the data folder
        settings (dict): the bench settings; an engine option that names a tag links it to a model

    Outputs:
        models (dict): tag -> size of its files in MiB (float), sorted by tag. The files are read,
        Ollama is not called.
    --------------------------------------------------------------------------
    """
    machine = _read(data / "config" / "machine.json") or {}
    if not machine.get("ollamaFolder"):
        return {}
    store = Path(os.path.expandvars(machine["ollamaFolder"]))
    linked = {str(option) for engines in settings.get("models", {}).values()
              for options in engines.values() for option in options}
    found = {}
    for folder in ("manifests-v2", "manifests"):  # the layout of today first, then the older one Ollama keeps
        for path in (store / folder).glob("*/*/*/*"):
            host, owner, name, tag = path.relative_to(store / folder).parts
            parts = (owner, name) if host in OLLAMA_HOSTS else (host, owner, name)
            full = "%s:%s" % (name if owner == "library" else "/".join(parts), tag)
            if path.is_file() and full not in linked and full not in found:
                layers = (_read(path) or {}).get("layers") or []
                found[full] = sum(layer.get("size", 0) for layer in layers) / 1048576 or None
    return dict(sorted(found.items()))


def progress(root, data, note, settings, now):
    """
    --------------------------------------------------------------------------
    Purpose:
        How far a measurement is.

    Inputs:
        root (Path), data (Path): see folders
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
        if (data / "results").resolve() in folder.parents:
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


def board(root, data, choices, settings, ranked, runs, now, config, cards=(), roles=None, ctx=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        The table of the tab: one line per model, and what runs now with its live values.

    Inputs:
        root (Path), data (Path): see folders
        choices (dict): see _choices
        settings (dict): the bench settings
        ranked (list[dict]): ranking of the level that gives the roles, best first
        runs (dict): optimizer and bench, see run_state
        now (datetime): injected (R19)
        config (dict): parsed observe-config.json
        cards (iterable[dict]): the cards of the machine, see _read_cards
        roles (dict | None): role -> tag of the resolver, see assigned
        ctx (dict | None): what the choices need, see choice_context; None offers no choice

    Outputs:
        board (dict): `level`, `tasks` [{id, label, scored, now, back, rows}], where rows is [{role, title, model, known, engine, cards, optimize, bench, audits,
        testing, action {optimize, bench}, refused {optimize, bench}, use [{title, id, why}]}],
        `running` {program, model,
        text, share, elapsed_s, remaining_s, live} or None, and `scales` of the meters.
    --------------------------------------------------------------------------
    """
    sizes, level = _meters(config), _cfg(config, "meters", "role_level")
    names = [m["name"] for m in choices["models"]]
    tuned = optimized(data, names, sizes)
    best = {}
    for record in ranked:  # one line per model, its best engine: the ranking is already in order
        best.setdefault(record["model"], record)
    program = next((k for k, run in runs.items() if run and run["state"] in BUSY), None)
    running = None
    if program:
        note = _read(data / "state" / RUN_FILES[program]) or {}
        part = progress(root, data, note, settings, now)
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

    others = installed(data, settings)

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
            folder = data / "results" / "bench" / str(record["id"])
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

    def uses(task_id, task, name):
        """Purpose: the choices of one line. Inputs: task_id (str), task (dict), name (str).
        Outputs: list of dict, one per role of the task."""
        found = []
        for role, spec in task["roles"].items() if ctx and name in names else ():
            why = model_choice.offer(ctx, task_id, role, name)["why"]
            found.append({"title": spec["title"], "why": why,
                          "id": None if why else "use.%s.%s.%s" % (task_id, role, name)})
        return found

    def used(task):
        """Purpose: what a task uses now, in words. Inputs: task (dict). Outputs: str."""
        if not ctx or not task.get("writes"):
            return ""
        if task["writes"] == "kit":
            if not ctx["kit"]["chosen"]:
                return "Ollama, settings of the skill"
            if ctx["kit"]["stale"]:
                return ("a choice made before the last change of the skill, which the kit refuses: "
                        "choose again")
            held = ctx["kit"]
        else:
            held = {role: (ctx["roles"].get(role) or {}).get("tag") for role in task["roles"]}
        return ", ".join("%s: %s" % (spec["title"], held.get(role) or "none")
                         for role, spec in task["roles"].items())

    tasks, by_tag = [], {}
    for name, engines in settings.get("models", {}).items():
        by_tag.update({str(option): name for options in engines.values() for option in options})
    by_tag.update(model_choice.engine_tags(ctx["gateway"]) if ctx else {})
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
            elif ctx and task.get("writes") == "kit" and ctx["kit"]["now"].get(role):
                tag = ctx["kit"]["now"][role]  # no bench gives this role yet: what works now
                name = by_tag.get(tag, next((t for t in (tag, tag + ":latest") if t in others), tag))
                if name not in [entry["model"] for entry in lines]:
                    lines.append(line(name, role, spec["title"], task, spec.get("card")))
        held = {entry["model"] for entry in lines}
        lines += [line(name, "challenger", "Challenger", task, None)
                  for name in [*order, *others] if name not in held]
        for entry in lines:
            entry["use"] = uses(key, task, entry["model"])
        tasks.append({"id": key, "label": task["label"], "scored": task["scored"], "rows": lines,
                      "now": used(task), "note": task.get("note", ""),
                      "back": "ollama.%s" % key if ctx and task.get("writes") else None})
    machine = _read(data / "config" / "machine.json") or {}
    scales = {key: _cfg(config, "meters", key) for key in ("speed", "power", "temperature")}
    scales["memory"] = [0, machine.get("vramMiB")]
    return {"level": level, "tasks": tasks, "running": running, "scales": scales,
            "marks": {"power": machine.get("powerLimitW"),
                      "temperature": choices["limits"]["temperature_c"]}}


def model_names(config, repo_root):
    """Purpose: the models of the measuring scripts. Inputs: config (dict), repo_root (Path).
    Outputs: list[str]. Raises: ValueError, OSError, KeyError, see folders and _choices."""
    return [m["name"] for m in _choices(*folders(config, repo_root))["models"]]


def speech_models(config, repo_root):
    """Purpose: the speech models that opt-local-stt-vram measures. Inputs: config (dict), not used,
    repo_root (Path). Outputs: list[str], NAME:COMPUTE; empty when its settings are absent."""
    listed = (_read(Path(repo_root) / SPEECH_SETTINGS) or {}).get("default_candidates", {})
    return [name for name in listed.get("value", [])
            if len(name.split(":")) == 2 and all(NAME.match(part) for part in name.split(":"))]


def speech_section(config, repo_root, cards):
    """
    --------------------------------------------------------------------------
    Purpose:
        What listens and what speaks: role, model and card of each.

    Inputs:
        config (dict), repo_root (Path), cards (list[dict]): see collect

    Outputs:
        speech (dict): `choices` (models), `cards` (identifiers of the actions), `now` (str) and
        `rows` [{role, model, engine, gpu}].
    --------------------------------------------------------------------------
    """
    speech = {"choices": speech_models(config, repo_root), "now": "", "rows": [],
              "cards": ["speech.card.%s" % model_choice.slug(card["name"]) for card in cards]}
    if "voice" not in config:
        return speech
    stt = model_choice.with_speech(config, repo_root)["voice"]["stt"]
    speech["now"] = "%s, %s" % (stt["model_size"]["value"], stt["compute_type"]["value"])
    device = (stt.get("device") or {}).get("value")
    try:
        card = speech_card({"voice": {"stt": dict(stt, device={"value": device})}}, cards)
        gpu = card["name"] if card else "chosen by CUDA" if device == "cuda" else "none, processor"
    except ValueError as exc:
        gpu = "refused: %s" % exc
    speech["rows"] = [
        {"role": "Speech to text (STT)", "model": speech["now"],
         "engine": (stt.get("engine") or {}).get("value"), "gpu": gpu},
        {"role": "Text to speech (TTS)", "model": "voice of the browser",
         "engine": "speechSynthesis", "gpu": "none, the browser speaks"}]
    return speech


def choice_context(config, repo_root, born=_born, cards=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Everything model_choice.offer looks at, read now.

    Inputs:
        config (dict): parsed observe-config.json
        repo_root (Path): the repository root
        born (callable), cards (list[dict] | None): injected for the tests, see collect

    Outputs:
        ctx, where (dict, dict): the context of model_choice.offer, then `data` (Path) and `server`
        (address of the models of the card).

    Raises:
        ValueError, OSError, KeyError: see folders and _choices.
        model_choice.Refused: a file of the choices cannot be read.
    --------------------------------------------------------------------------
    """
    root, data = folders(config, repo_root)
    choices = _choices(root, data)
    if cards is None:
        cards = _read_cards(_cfg(config, "timeouts_seconds", "card_list"))
    names = [m["name"] for m in choices["models"]]
    fit = optimized(data, names, _meters(config))
    need = {name: (fit[name]["values"] or {}).get("vram_mib") for name in fit}
    return ({"tasks": _cfg(config, "meters", "tasks"), "fit": fit, "gpu": choices["gpu"],
             "cards": {name: card_choices(cards, choices["gpu"], need[name]) for name in fit},
             "gateway": choices["gateway"], "running": _served(data, born),
             "roles": model_choice.role_entries(repo_root, _cfg(config, "paths", "model_state")),
             "kit": model_choice.kit_models(repo_root, data)},
            {"data": data, "server": "http://127.0.0.1:%d" % choices["gateway"].get("frontPort", 0)})


def _choice_actions(config, repo_root, choices):
    """
    --------------------------------------------------------------------------
    Purpose:
        The entries that write a choice, and the two long programs that have no page of their own.
        A choice that is not possible now stays in the list: model_choice.py refuses it.

    Inputs:
        config (dict), repo_root (Path)
        choices (dict | None): see _choices, None when the engines are not installed

    Outputs:
        entries (list[dict])
    --------------------------------------------------------------------------
    """
    here = Path(__file__).resolve().parent
    long_s = _cfg(config, "timeouts_seconds", "engine_detach")
    change_s = 2 * _cfg(config, "timeouts_seconds", "role_change")

    def entry(key, label, what, script, args, confirm, verify, timeout_s=change_s):
        """Purpose: one whitelist entry. The interpreter is the one of the dashboard."""
        return {"id": key, "label": label, "what": "%s: %s" % (" ".join([script, *args]), what),
                "argv": [sys.executable, str(here / script), *args], "group": GROUP,
                "destructive": True, "confirm": confirm, "verify": verify,
                "invalidate": ["models"], "timeout_seconds": timeout_s}

    entries = []
    for name in speech_models(config, repo_root):
        model, _, compute = name.partition(":")
        entries.append(entry(
            "speech.%s.%s" % (model, compute), "Speech: %s, %s" % (model, compute),
            "writes the speech model of this computer, read at each recording.",
            "model_choice.py", ["--task", "speech", "--model", name],
            "The next recording will load %s and wait for it. Write it?" % name,
            "choice_active"))
    entries.append(entry(
        "speech.default", "Speech: model of the repository", "takes the choice away.",
        "model_choice.py", ["--task", "speech", "--default"],
        "The next recording will load the model of the repository and wait for it. Write it?",
        "choice_active"))
    for card in cards_of(config):
        entries.append(entry(
            "speech.card.%s" % model_choice.slug(card["name"]), "Speech on: %s" % card["name"],
            "writes the card of the speech model of this computer.",
            "model_choice.py", ["--task", "speech", "--card", card["name"]],
            "The next recording will load the speech model on the %s and wait for it. Write it?"
            % card["name"], "choice_active"))
    if choices is None:
        return entries
    names = [m["name"] for m in choices["models"]]
    for key, task in _cfg(config, "meters", "tasks").items():
        if not task.get("writes"):
            continue
        for role, spec in task["roles"].items():
            for name in names:
                entries.append(entry(
                    "use.%s.%s.%s" % (key, role, name),
                    "%s, %s: use %s" % (task["label"], spec["title"], name),
                    "writes the settings of this task. No model is started.",
                    "model_choice.py", ["--task", key, "--role", role, "--model", name],
                    " ".join(filter(None, (
                        "%s will use %s as %s from its next start."
                        % (task["label"], name, spec["title"]), task.get("note"), "Write it?"))),
                    "choice_active"))
        entries.append(entry(
            "ollama.%s" % key, "%s: back to Ollama" % task["label"],
            "gives back the settings and the models used before.",
            "model_choice.py", ["--task", key, "--default"],
            "%s will use Ollama again from its next start. Write it?" % task["label"],
            "choice_active",
            _cfg(config, "timeouts_seconds", "role_change") * (len(task["roles"]) + 1)))
    for name in sorted(set(model_choice.engine_tags(choices["gateway"]).values()) & set(names)):
        for effort in _cfg(config, "meters", "efforts"):
            entries.append(entry(
                "effort.%s.%s" % (name, effort), "Thinking of %s: %s" % (name, effort),
                "read by ollama_bridge.py, for the grading, the review and the plan checks. The kit "
                "keeps its own setting.",
                "model_choice.py", ["--model", name, "--effort", effort],
                "The thinking takes a part of the length of the answer, and only 'off' was measured "
                "with these skills. Write it?" if effort != model_choice.OFF else
                "%s will answer without thinking first. Write it?" % name, "choice_active"))
    for name in names:
        entries.append(entry(
            "compare.%s" % name, "Compare the engines: %s" % name,
            "measures every engine and the effect of each setting, for a publication. After a stop "
            "it continues where it was.", "start_long.py", ["comparison", "--model", name],
            "This uses the %s for several hours. Run it?" % choices["gpu"],
            "measurement_started", long_s))
    entries.append(entry(
        "speech.bench", "Bench of the speech models", "needs %s in the data folder. It downloads the "
        "models that are missing." % "config/speech-reference.txt", "start_long.py", ["speech"],
        "This downloads the speech models that are missing and uses the card of the voice panel. "
        "Run it?", "measurement_started", long_s))
    for name, label in (("comparison", "comparison"), ("speech", "speech bench")):
        entries.append(entry(
            "stop.%s" % name, "Stop the %s" % label, "with the programs it started, and nothing "
            "else.", "start_long.py", [name, "--stop"], "Stop the %s?" % label,
            "measurement_stopped", long_s))
    return entries


def actions(config, repo_root):
    """
    --------------------------------------------------------------------------
    Purpose:
        The fixed commands of the tab, one entry per possible choice, in the form of actions.json.

    Inputs:
        config (dict): parsed observe-config.json
        repo_root (Path): the repository root

    Outputs:
        entries (list[dict]): only the choice of the speech model when the scripts are absent or
        cannot be read, which the `models` section then explains.
    --------------------------------------------------------------------------
    """
    try:
        root, data = folders(config, repo_root)
        choices = _choices(root, data)
        level = _cfg(config, "meters", "role_level")
        fit = optimized(data, [m["name"] for m in choices["models"]], _meters(config))
    except Exception:  # noqa: BLE001 - the section reports the reason, the other actions stay
        try:
            return _choice_actions(config, repo_root, None)
        except ConfigKeyError:  # settings of another version: the rest of the page stays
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
    return entries + _choice_actions(config, repo_root, choices)


def _served(data, born):
    """
    --------------------------------------------------------------------------
    Purpose:
        The models kept in memory by Start-Gateway.ps1.

    Inputs:
        data (Path): the data folder
        born (callable): process number -> start time or None

    Outputs:
        names (list[str]): the programs of the state file that still live, without the front.
    --------------------------------------------------------------------------
    """
    parts = _read(data / "state" / "gateway.json") or []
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
        score, spread, time, speed, power, audit with its auditor), `history`, `tuning_history` (last
        optimizations) and `active` (choices held by the files); or `status: unavailable` with the
        reason.
    --------------------------------------------------------------------------
    """
    if cards is None:
        cards = cards_of(config)
    speech = speech_section(config, repo_root, cards)
    try:
        root, data = folders(config, repo_root)
    except NotInstalled as exc:
        return {"status": "unavailable", "collected_at": now.isoformat(), "reason": str(exc),
                "speech": speech, "active": model_choice.speech_in_force(repo_root)}
    ctx, _ = choice_context(config, repo_root, born, cards)
    choices = _choices(root, data)
    choices.pop("gateway")
    settings, bench = choices.pop("bench"), _bench(root)
    records = _lines(data / settings["history"])
    audits = {}
    for audit in _lines(data / settings["audits"]):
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

    runs = {name: run_state(data / "state" / file, born) for name, file in RUN_FILES.items()}
    cap = _cfg(config, "caps", "models_history")
    ranked = {level["id"]: bench.ranking(records, level["id"]) for level in choices["levels"]}
    kept = tuning_history.read(data)
    # The measuring programs write local times without a zone, the server injects a UTC clock.
    local = now.astimezone().replace(tzinfo=None) if now.tzinfo else now
    return {"board": board(root, data, choices, settings,
                           ranked.get(_cfg(config, "meters", "role_level"), []), runs, local, config,
                           cards, assigned(Path(repo_root) / _cfg(config, "paths", "model_state")),
                           ctx),
            "active": model_choice.in_force(ctx, repo_root, data), "speech": speech,
            "efforts": {"levels": _cfg(config, "meters", "efforts"), "models": sorted(
                set(model_choice.engine_tags(ctx["gateway"]).values()) & {
                    m["name"] for m in choices["models"]})},
            "tuning_history": [{key: r.get(key) for key in ("finished", "model", "accepted")}
                               for r in reversed(kept[-cap:])],
            "status": "ok", "collected_at": now.isoformat(), "choices": choices, "runs": runs,
            "busy": any(run and run["state"] in BUSY for run in runs.values()),
            "served": _served(data, born),
            "rankings": {key: [row(r) for r in found] for key, found in ranked.items()},
            "history": [row(r) for r in reversed(records[-cap:])], "history_total": len(records)}
