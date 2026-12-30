# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""
model_choice - a choice in the tab `Models & Resolver` writes the configuration (Issue #154).

What is written, and nothing else:
    coding            config/aider of the data folder: the settings of the kit for the card, with
                      the chosen coder and auditor
    grading, review   the role, through `model_resolver.py --adopt-role`; grading also gets
                      config/ugs_config.json of the data folder, which names the settings of the
                      card, once all its roles have a model of the card
    effort            config/model-efforts.json of the data folder, read by ollama_bridge.py
    speech            .claude/local-voice-stt.json, read at each recording of the voice panel
`--default` goes back to the settings used before. A file that is replaced or taken away is kept
beside its place with the word `previous`.

The page never names a model: every command of this program is one entry of the closed list built by
collect_models.actions(). The same function, `offer`, decides what the page shows and what this
program accepts.

Usage:
    python model_choice.py --task coding --role coder --model NAME [--dry-run]
    python model_choice.py --task grading --default
    python model_choice.py --effort xhigh --model NAME
    python model_choice.py --task speech --model NAME:COMPUTE
Exit codes (R12): 0 done and read back, 2 refused (nothing written), 1 failed.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

KIT = "config/aider"
GRADING = "config/ugs_config.json"
EFFORTS = "config/model-efforts.json"
BEFORE = "config/ollama-roles.json"
SPEECH = ".claude/local-voice-stt.json"
MARK = "choice.json"
SKILLS = ".claude/skills"
CARD_SETTINGS = "rtx8000"
CARD_GRADING = "ugs_config.rtx8000.json"
MODEL_LINE = re.compile(r"^model: \S+$", re.M)
OFF = "off"


class Refused(RuntimeError):
    """The choice is not possible: the message says why, and nothing was written."""


class Failed(RuntimeError):
    """The choice was possible and its effect did not happen."""


def _load(path, default=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        One JSON file.

    Inputs:
        path (Path): the file
        default (Any): the answer when the file does not exist

    Outputs:
        content (Any)

    Raises:
        Refused: the file exists and cannot be read. It is never replaced by a guess (R8).
    --------------------------------------------------------------------------
    """
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as exc:
        raise Refused("%s cannot be read: %s" % (path, exc)) from exc


def _save(path, content):
    """Purpose: write a JSON file in one step, so a reader never sees half of it.
    Inputs: path (Path), content (Any). Outputs: None."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(path.name + ".new")
    new.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(new, path)


def _set_aside(path):
    """Purpose: keep what a choice replaces, in place of the one kept before. Inputs: path (Path), a
    file or a folder. Outputs: None."""
    path = Path(path)
    if not path.exists():
        return
    kept = path.with_name("%s.previous%s" % (path.stem, path.suffix))
    if kept.is_dir():
        shutil.rmtree(kept)
    os.replace(path, kept)


# -- what is offered ---------------------------------------------------------
def served(gateway, wanted, model, engine):
    """
    --------------------------------------------------------------------------
    Purpose:
        Under which name and window a set of models serves one model.

    Inputs:
        gateway (dict): the parsed gateway.json
        wanted (str | None): the set of the task, None for the first set that has the model
        model (str), engine (str): the model and its best engine

    Outputs:
        found (dict | None): set, tag, window (int or None).
    --------------------------------------------------------------------------
    """
    for key, entry in gateway["sets"].items():
        if wanted and key != wanted:
            continue
        for item in entry.get("models", []):
            if (item["name"].partition(":")[0] == model
                    and (item.get("engine") or "strata") == engine):
                return {"set": key, "tag": item["name"],
                        "window": item.get("context") or entry.get("context")}
    return None


def engine_tags(gateway):
    """Purpose: the models of the sets. Inputs: gateway (dict). Outputs: dict, tag -> name of the
    model."""
    return {item["name"]: item["name"].partition(":")[0]
            for entry in gateway["sets"].values() for item in entry.get("models", [])}


def kit_sources(repo_root):
    """Purpose: the files of the skill that a choice for the kit is made from. Inputs: repo_root (Path).
    Outputs: dict, path in the config folder -> SHA-256. aider-plan.ps1 compares them (Get-StaleChoice)."""
    folder = Path(repo_root) / SKILLS / "aider-setup" / "config"
    return {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob("*")) if path.is_file()}


def kit_models(repo_root, data):
    """
    --------------------------------------------------------------------------
    Purpose:
        The two models of the kit: the ones of the choice in force, else the ones of the settings of
        the card.

    Inputs:
        repo_root (Path): the repository root
        data (Path): the data folder

    Outputs:
        found (dict): `chosen` (bool), `stale` (bool, a file of the skill has changed since the
        choice, so the kit refuses it), `coder` and `auditor` (tags), and `now`: the two tags
        that the kit uses today, those of Ollama without a choice.

    Raises:
        Refused: the settings of the card cannot be read.
    --------------------------------------------------------------------------
    """
    note = _load(Path(data) / KIT / MARK)
    if note:
        held = {"coder": note["coder"], "auditor": note["auditor"]}
        return dict(held, chosen=True, stale=note.get("sources") != kit_sources(repo_root), now=held)
    folder = Path(repo_root) / SKILLS / "aider-setup" / "config"
    broken = (OSError, AttributeError, KeyError, TypeError)
    try:
        now = _named(folder)
    except broken:
        now = {}  # only shown by the page: the line of the role is left out
    try:
        return dict(_named(folder / CARD_SETTINGS), chosen=False, stale=False, now=now)
    except broken as exc:
        raise Refused("the settings of the kit cannot be read: %r" % exc) from exc


def _named(folder):
    """Purpose: the two models named by a folder of settings of the kit. Inputs: folder (Path).
    Outputs: dict, `coder` and `auditor` (tags). Raises: OSError, AttributeError, KeyError, TypeError
    when a name is missing."""
    line = MODEL_LINE.search((folder / "aider.conf.yml").read_text(encoding="utf-8-sig"))
    return {"coder": line.group(0).rpartition("/")[2],
            "auditor": _load(folder / "context-budget.json")["audit"]["model"].rpartition("/")[2]}


def offer(ctx, task_id, role, model):
    """
    --------------------------------------------------------------------------
    Purpose:
        Whether one model can take one role, and the reason when it cannot.

    Inputs:
        ctx (dict): `tasks` (settings meters.tasks), `fit` (model -> its optimization), `gpu` (name
            of the card), `cards` (model -> card_choices), `gateway`, `roles` (role -> entry of the
            resolver), `running` (tags in memory), `kit` (see kit_models)
        task_id (str), role (str), model (str)

    Outputs:
        answer (dict): `why` (None when possible), `tag`, `window` and `set` when possible.
    --------------------------------------------------------------------------
    """
    def no(reason):
        """Purpose: a refusal. Inputs: reason (str). Outputs: dict."""
        return {"why": reason, "tag": None, "window": None, "set": None}

    task = ctx["tasks"].get(task_id)
    if not task or role not in task["roles"]:
        return no("this role does not exist")
    if not task.get("writes"):
        return no("this task keeps its own model and its own card")
    if model not in ctx["fit"]:
        return no("optimize this model first: its best engine is not known")
    card = next((c for c in ctx["cards"].get(model, []) if ctx["gpu"] in c["name"]), None)
    if card is None:
        return no("the card %s is not connected" % ctx["gpu"])
    if card["refused"]:
        return no(card["refused"])
    found = served(ctx["gateway"], task.get("set"), model, ctx["fit"][model]["engine"])
    if not found:
        return no("gateway.json has no set%s with this model on %s"
                  % (" '%s'" % task["set"] if task.get("set") else "", ctx["fit"][model]["engine"]))
    if task["writes"] == "kit":
        other = ctx["kit"]["auditor" if role == "coder" else "coder"]
        if found["tag"] == other:
            return no("this model has the other role: a model does not audit its own code")
        need = served_window(ctx["gateway"], task["set"], ctx["kit"][role])
    else:
        if not (ctx["roles"].get(role) or {}).get("tag"):
            return no("this role has no model of its own, so there would be no way back: give it its "
                      "Ollama model first, with model_resolver.py --adopt-role")
        need = ctx["roles"][role].get("num_ctx")
        if found["tag"] not in ctx["running"]:
            return no("start the models first (set '%s'): a role goes only to a model that answers"
                      % found["set"])
    if need and found["window"] and found["window"] < need:
        return no("the set '%s' gives this model a window of %d tokens and the role needs %d"
                  % (found["set"], found["window"], need))
    return dict(found, why=None, window=need or found["window"])


def served_window(gateway, wanted, tag):
    """Purpose: the window a set gives to a tag. Inputs: gateway (dict), wanted (str), tag (str).
    Outputs: int or None when the set does not have it."""
    entry = gateway["sets"].get(wanted) or {}
    return next((item.get("context") or entry.get("context")
                 for item in entry.get("models", []) if item["name"] == tag), None)


def in_force(ctx, repo_root, data):
    """
    --------------------------------------------------------------------------
    Purpose:
        The choices that the files hold now. The dashboard compares it with what a button claimed.

    Inputs:
        ctx (dict): see offer
        repo_root (Path), data (Path): the repository root and the data folder

    Outputs:
        active (list[str]): identifiers of actions.

    Raises:
        Refused: a file of the choices cannot be read.
    --------------------------------------------------------------------------
    """
    names, active = engine_tags(ctx["gateway"]), []
    for task_id, task in ctx["tasks"].items():
        held = {}
        if task.get("writes") == "kit":
            held = {role: ctx["kit"][role] for role in task["roles"]} if ctx["kit"]["chosen"] else {}
        elif task.get("writes") == "roles":
            held = {role: (ctx["roles"].get(role) or {}).get("tag") for role in task["roles"]}
            held = {role: tag for role, tag in held.items() if tag in names}
        else:
            continue
        if task["writes"] == "kit" and ctx["kit"]["stale"]:
            continue  # the kit refuses it: both buttons are offered again
        active += ["use.%s.%s.%s" % (task_id, role, names.get(tag, tag))
                   for role, tag in held.items()]
        if not held and not (task_id == "grading" and (Path(data) / GRADING).exists()):
            active.append("ollama.%s" % task_id)
    efforts = _load(Path(data) / EFFORTS, {})
    active += sorted({"effort.%s.%s" % (name, efforts.get(tag, OFF)) for tag, name in names.items()})
    return active + speech_in_force(repo_root)


def speech_in_force(repo_root):
    """Purpose: the choices of the speech model and of its card. Inputs: repo_root (Path). Outputs:
    list of identifiers of actions. Raises: Refused, unreadable file."""
    speech = _load(Path(repo_root) / SPEECH) or {}
    active = (["speech.%s.%s" % (speech.get("model_size"), speech.get("compute_type"))]
              if "model_size" in speech or "compute_type" in speech else [])
    if speech.get("card"):
        active.append("speech.card.%s" % slug(speech["card"]))
    return active or ["speech.default"]


def slug(name):
    """Purpose: a card name as a part of an identifier. Inputs: name (str). Outputs: str."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# -- what is written ---------------------------------------------------------
def write_kit(repo_root, data, coder, auditor):
    """
    --------------------------------------------------------------------------
    Purpose:
        Write the complete settings of the kit in the data folder: the common files of the skill,
        then the ones of the card, with the two chosen models.

    Inputs:
        repo_root (Path), data (Path)
        coder (str), auditor (str): tags served by the gateway

    Outputs:
        None. The kit reads this folder as soon as it exists (Get-ChosenKitConfig).

    Raises:
        Refused: the folder exists and was not written by this program, or a source file has changed
            its form.
    --------------------------------------------------------------------------
    """
    target = Path(data) / KIT
    if target.exists() and not (target / MARK).is_file():
        raise Refused("%s exists and was not written by the dashboard: move it first" % target)
    source = Path(repo_root) / SKILLS / "aider-setup" / "config"
    new = target.with_name(target.name + ".new")
    if new.exists():
        shutil.rmtree(new)
    shutil.copytree(source, new, ignore=shutil.ignore_patterns(CARD_SETTINGS))
    for path in (source / CARD_SETTINGS).iterdir():
        shutil.copy2(path, new / path.name)
    text, count = MODEL_LINE.subn("model: ollama_chat/%s" % coder,
                                  (new / "aider.conf.yml").read_text(encoding="utf-8"))
    budget = _load(new / "context-budget.json", {})
    if count != 1 or "model" not in budget.get("audit", {}):
        shutil.rmtree(new)
        raise Refused("the settings of the kit for the card do not name their two models")
    (new / "aider.conf.yml").write_text(text, encoding="utf-8")
    budget["audit"]["model"] = "ollama_chat/%s" % auditor
    _save(new / "context-budget.json", budget)
    _save(new / MARK, {"written_by": "rt-dashboard", "coder": coder, "auditor": auditor,
                       "sources": kit_sources(repo_root)})
    _set_aside(target)
    os.replace(new, target)


def adopt(repo_root, role, tag, window, reason, server, timeout_s, run=subprocess.run):
    """
    --------------------------------------------------------------------------
    Purpose:
        Give a role to a model with the resolver, then read the role again (R9).

    Inputs:
        repo_root (Path)
        role (str), tag (str), window (int | None), reason (str)
        server (str | None): address of the models of the card, None for the installed Ollama
        timeout_s (int): limit of the call
        run (callable): subprocess.run, injected for the tests

    Outputs:
        None

    Raises:
        Failed: the resolver refused, did not answer, or did not write the role.
    --------------------------------------------------------------------------
    """
    command = [sys.executable, str(Path(repo_root) / SKILLS / "loop-engineer/scripts/model_resolver.py"),
               "--adopt-role", role, tag, "--reason", reason]
    if window:
        command += ["--num-ctx", str(window)]
    env = {k: v for k, v in os.environ.items() if k != "RT_OLLAMA_URL"}
    if server:
        env["RT_OLLAMA_URL"] = server
    try:
        done = run(command, capture_output=True, text=True, errors="replace", timeout=timeout_s,
                   env=env, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Failed("the resolver did not answer: %s" % exc) from exc
    held = (role_entries(repo_root).get(role) or {}).get("tag")
    if done.returncode != 0 or held != tag:
        raise Failed("role %s is still %s: %s" % (
            role, held, (done.stderr or done.stdout or "").strip()[-400:] or "no message"))


def role_entries(repo_root, name=".claude/local-model-state.json"):
    """Purpose: the roles of the resolver. Inputs: repo_root (Path), name (str): its state file.
    Outputs: dict, role -> entry, empty without the file. Raises: Refused, unreadable file."""
    held = (_load(Path(repo_root) / name) or {}).get("current_by_role")
    return {role: entry for role, entry in (held or {}).items() if isinstance(entry, dict)}


def use(ctx, where, task_id, role, model, today, run=subprocess.run):
    """
    --------------------------------------------------------------------------
    Purpose:
        Write the choice of one model for one role.

    Inputs:
        ctx (dict): see offer
        where (dict): `repo_root`, `data`, `server` (address of the models), `timeout_s`, `dry_run`
        task_id (str), role (str), model (str)
        today (str): date of the choice (R19)
        run (callable): injected for the tests

    Outputs:
        report (dict): what was written.

    Raises:
        Refused, Failed
    --------------------------------------------------------------------------
    """
    found = offer(ctx, task_id, role, model)
    if found["why"]:
        raise Refused("%s for %s: %s" % (model, role, found["why"]))
    report = {"task": task_id, "role": role, "tag": found["tag"], "window": found["window"]}
    repo_root, data = Path(where["repo_root"]), Path(where["data"])
    if ctx["tasks"][task_id]["writes"] == "kit":
        pair = dict({key: ctx["kit"][key] for key in ("coder", "auditor")}, **{role: found["tag"]})
        report["writes"] = [str(data / KIT)]
        if not where["dry_run"]:
            write_kit(repo_root, data, pair["coder"], pair["auditor"])
            if kit_models(repo_root, data) != dict(pair, chosen=True, stale=False, now=pair):
                raise Failed("the settings of the kit do not hold the choice")
        return report
    report["writes"] = ["role %s of model_resolver.py" % role]
    names = engine_tags(ctx["gateway"])
    if task_id == "grading":
        # The settings of the card keep several models in memory: wrong while a role is on Ollama.
        report["waits_for"] = [other for other in ctx["tasks"][task_id]["roles"] if other != role
                               and (ctx["roles"].get(other) or {}).get("tag") not in names]
        if not report["waits_for"]:
            report["writes"].append(str(data / GRADING))
    if where["dry_run"]:
        return report
    held = ctx["roles"].get(role)
    if held and held.get("tag") not in names:
        # Kept before the write: "Back to Ollama" gives this model again.
        before = _load(data / BEFORE, {})
        before[role] = {key: held[key] for key in ("tag", "num_ctx", "reason") if key in held}
        _save(data / BEFORE, before)
    adopt(repo_root, role, found["tag"], found["window"], "chosen in rt-dashboard, %s" % today,
          where["server"], where["timeout_s"], run)
    if task_id == "grading" and not report["waits_for"] and not (data / GRADING).exists():
        _save(data / GRADING, {"written_by": "rt-dashboard", "settings": CARD_GRADING})
    return report


def back(ctx, where, task_id, today, run=subprocess.run):
    """
    --------------------------------------------------------------------------
    Purpose:
        Go back to Ollama for one task: the settings of the skill, and the models the roles had.

    Inputs:
        ctx (dict), where (dict), task_id (str), today (str), run (callable): see use

    Outputs:
        report (dict): what was written.

    Raises:
        Refused: a role has a model of the card and the model it had before is not known.
        Failed
    --------------------------------------------------------------------------
    """
    task = ctx["tasks"].get(task_id)
    if not task or not task.get("writes"):
        raise Refused("task %s has no choice to take back" % task_id)
    repo_root, data = Path(where["repo_root"]), Path(where["data"])
    if task["writes"] == "kit":
        if (data / KIT).exists() and not (data / KIT / MARK).is_file():
            raise Refused("%s was not written by the dashboard" % (data / KIT))
        if not where["dry_run"]:
            _set_aside(data / KIT)
        return {"task": task_id, "writes": [str(data / KIT)]}
    tags, before = engine_tags(ctx["gateway"]), _load(data / BEFORE, {})
    roles = [role for role in task["roles"] if (ctx["roles"].get(role) or {}).get("tag") in tags]
    lost = [role for role in roles if role not in before]
    if lost:
        raise Refused("the model used before is not known for %s: give it with model_resolver.py "
                      "--adopt-role" % ", ".join(lost))
    report = {"task": task_id, "writes": ["%s: %s" % (role, before[role]["tag"]) for role in roles]}
    if where["dry_run"]:
        return report
    for role in roles:
        old = before[role]
        adopt(repo_root, role, old["tag"], old.get("num_ctx"),
              old.get("reason") or "back to Ollama, %s" % today, None, where["timeout_s"], run)
    if task_id == "grading":
        _set_aside(data / GRADING)
    return report


def set_effort(ctx, where, model, effort, allowed):
    """
    --------------------------------------------------------------------------
    Purpose:
        Write how much a model of the card thinks before it answers the skills that use the bridge.

    Inputs:
        ctx (dict), where (dict): see use
        model (str), effort (str)
        allowed (list[str]): efforts of the settings, `off` included

    Outputs:
        report (dict)

    Raises:
        Refused: unknown model or effort.
    --------------------------------------------------------------------------
    """
    tags = [tag for tag, name in engine_tags(ctx["gateway"]).items() if name == model]
    if not tags or effort not in allowed:
        raise Refused("no effort %r for model %r" % (effort, model))
    path = Path(where["data"]) / EFFORTS
    if not where["dry_run"]:
        held = {tag: value for tag, value in _load(path, {}).items() if tag not in tags}
        _save(path, held if effort == OFF else dict(held, **{tag: effort for tag in tags}))
    return {"model": model, "effort": effort, "writes": [str(path)]}


def set_speech(where, name, candidates):
    """
    --------------------------------------------------------------------------
    Purpose:
        Write the speech model of this computer.

    Inputs:
        where (dict): see use
        name (str | None): NAME:COMPUTE, None for the model of the repository and no chosen card
        candidates (list[str]): the models measured by opt-local-stt-vram

    Outputs:
        report (dict). The voice panel reads the file at each recording.

    Raises:
        Refused: the model is not a candidate.
    --------------------------------------------------------------------------
    """
    path = Path(where["repo_root"]) / SPEECH
    if name is not None and name not in candidates:
        raise Refused("speech model %r is not in stt-bench-config.json" % name)
    if not where["dry_run"]:
        if name is None:
            _set_aside(path)
        else:
            model, _, compute = name.partition(":")
            _save(path, dict(_load(path) or {}, model_size=model, compute_type=compute))
    return {"speech": name or "default", "writes": [str(path)]}


def set_speech_card(where, name, cards):
    """Purpose: write the card of the speech model of this computer. Inputs: where (dict), see use;
    name (str); cards (list[str]), the names of the cards present. Outputs: report (dict).
    Raises: Refused, the name is not a card of this computer."""
    path = Path(where["repo_root"]) / SPEECH
    if name not in cards:
        raise Refused("%r is not a card of this computer: %s" % (name, ", ".join(cards) or "none"))
    if not where["dry_run"]:
        _save(path, dict(_load(path) or {}, card=name))
    return {"speech_card": name, "writes": [str(path)]}


def with_speech(config, repo_root):
    """
    --------------------------------------------------------------------------
    Purpose:
        Put the speech model of this computer in the settings of the dashboard.

    Inputs:
        config (dict): parsed observe-config.json
        repo_root (Path): the repository root

    Outputs:
        config (dict): the same one without a choice, else a copy with voice.stt changed.

    Raises:
        Refused: the file of the choice cannot be read or is not complete.
    --------------------------------------------------------------------------
    """
    chosen = _load(Path(repo_root) / SPEECH)
    if not chosen:
        return config
    config = json.loads(json.dumps(config))
    needed = ("model_size", "compute_type")
    if isinstance(chosen, dict) and set(chosen) == {"card"}:
        needed = ()
    for key in (*needed, *(["card"] if "card" in chosen else [])):
        if not isinstance(chosen, dict) or not isinstance(chosen.get(key), str):
            raise Refused("%s has no %s" % (SPEECH, key))
        config["voice"]["stt"][key] = {"value": chosen[key],
                                       "provenance": "chosen in the dashboard, %s" % SPEECH}
    return config


def main(argv=None):
    """Purpose: the command line. Inputs: argv (list[str] | None). Outputs: exit code (int), and the
    report as JSON on the output."""
    import collect_models
    import rt_state
    p = argparse.ArgumentParser(description="Write the choice of a local model.")
    p.add_argument("--task")
    p.add_argument("--role")
    p.add_argument("--model")
    p.add_argument("--effort")
    p.add_argument("--card", help="with --task speech: the card of the speech model")
    p.add_argument("--default", action="store_true", help="back to the settings used before")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--repo-root", default=str(rt_state.REPO_ROOT))
    a = p.parse_args(argv)
    try:
        config, today = rt_state.load_config(), datetime.now().date().isoformat()
        where = {"repo_root": a.repo_root, "dry_run": a.dry_run,
                 "timeout_s": rt_state.config_value(config, "timeouts_seconds", "role_change")}
        if a.task == "speech" and a.card:
            report = set_speech_card(where, a.card,
                                     [card["name"] for card in collect_models.cards_of(config)])
        elif a.task == "speech" and (a.model or a.default):
            report = set_speech(where, None if a.default else a.model,
                                collect_models.speech_models(config, a.repo_root))
        else:
            ctx, more = collect_models.choice_context(config, a.repo_root)
            where.update(more)
            if a.effort and a.model:
                report = set_effort(ctx, where, a.model, a.effort,
                                    rt_state.config_value(config, "meters", "efforts"))
            elif a.task and a.default:
                report = back(ctx, where, a.task, today)
            elif a.task and a.role and a.model:
                report = use(ctx, where, a.task, a.role, a.model, today)
            else:
                raise Refused("name a task with a role and a model, a task with --default, or a "
                              "model with --effort")
    except (Refused, collect_models.NotInstalled, rt_state.ConfigError) as exc:
        print("REFUSED: %s" % exc, file=sys.stderr)
        return 2
    except (Failed, OSError, ValueError, KeyError) as exc:
        print("FAILED: %s" % (exc if isinstance(exc, Failed) else repr(exc)), file=sys.stderr)
        return 1
    print(json.dumps(dict(report, dry_run=a.dry_run), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    # The module collect_models imports, so that its refusals are the ones caught here.
    import model_choice
    sys.exit(model_choice.main())
