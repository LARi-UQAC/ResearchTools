# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-09-25

"""
aider - report what the nightly coding pipeline is doing, from its run records.

Written 2026-09-03, OUTSIDE the ResearchTools clone, ready to be dropped into
`.claude/skills/rt-observe/scripts/adapters/` with one line added to
`harnesses.json`. Nothing here needs a core edit; that is the contract stated in
`adapters/__init__.py` and enforced by a test that registers a fake adapter and
checks the snapshot grows.

Why a record rather than a scan
-------------------------------
Claude Code is observable because `~/.claude/projects/` is a MACHINE-level
directory: one place to look, whatever project a session is in. Aider has no
equivalent - its state is per project, in the working tree. Scanning the disk for
`.aider*` is not an answer: unbounded, slow, and it would make a dashboard panel
depend on how many drives are mounted.

So the driver writes one small record per project under `<home>/.aider-plan/runs/`,
rewritten whole and atomically at every state change. This adapter reads those
and nothing else. It never opens a project, never runs git, and never invokes a
model.

What it deliberately does NOT report
------------------------------------
A token percentage is honest here, unlike the Claude Code panel where it is
refused: a transcript never records the window its tokens sit in, but the driver
computes and records both `window` and `working_set`. That difference is stated
in the payload rather than left for a reader to assume the two panels mean the
same thing.
"""
import io
import json
import datetime
import os
import re
import sys
from pathlib import Path

# The live context. The driver writes one log per aider process into the plans
# folder of the project, and aider prints one line per request with the prompt
# tokens it sent ("Tokens: 21k sent, 479 received."). That prompt is the context
# the model holds at that moment, so the last such line is the live number. This
# is the ONE place the adapter opens a project, and only to read the tail of a
# few log files, bounded by two caps of observe-config.json. Only a run that is
# still going is read: finished records are many and are read on every poll.
_LOGS_PARTS = ("docs", "superpowers", "plans", ".logs")
_TOKENS_SENT = re.compile(r"Tokens:\s*([0-9]+(?:\.[0-9]+)?)(k?)\s+sent")
_TICKS_PER_K = 1000  # aider prints thousands as "k": a unit, not a setting
_UTF16_BOM = b"\xff\xfe"


def _sent_tokens(text):
    """The prompt tokens of the LAST request in a log text, or None."""
    found = _TOKENS_SENT.findall(text)
    if not found:
        return None
    number, unit = found[-1]
    return int(round(float(number) * (_TICKS_PER_K if unit else 1)))


def _read_tail(path, size):
    """The last `size` bytes of a log as text. The driver writes its logs through
    Windows PowerShell 5.1, which saves UTF-16 with a byte-order mark, so the
    encoding is read from the first two bytes and a UTF-16 tail starts on an
    even offset."""
    with io.open(path, "rb") as handle:
        utf16 = handle.read(len(_UTF16_BOM)) == _UTF16_BOM
        handle.seek(0, os.SEEK_END)
        start = max(0, handle.tell() - size)
        if utf16:
            start -= start % 2
        handle.seek(start)
        data = handle.read()
    return data.decode("utf-16-le" if utf16 else "utf-8", errors="replace")


_PLANS_PARTS = ("docs", "superpowers", "plans")
_LEDGER_SECTION = re.compile(r"^##\s+(plan[0-9]+\.md)\s*$", re.M)
_LEDGER_MARK = re.compile(r"^\s*-\s*\[(.)\]", re.M)
_TITLE = re.compile(r"^#\s+(?:Plan\s+[0-9]+\s*[-:]\s*)?(.+?)\s*$", re.M)


def _plan_title(plans, name, size):
    """The first heading of a plan file, without its "Plan N -" prefix. An
    archived plan sits in `todo/`. Empty when neither file can be read."""
    for folder in (plans, plans / "todo"):
        try:
            head = _read_head(folder / name, size)
        except OSError:
            continue
        found = _TITLE.search(head)
        if found:
            return found.group(1)
    return ""


def _read_head(path, size):
    with io.open(path, "rb") as handle:
        return handle.read(size).decode("utf-8-sig", errors="replace")


def _plan_ledger(project, current, caps):
    """
    Purpose:
        The plans of a run still going, each with its steps ticked and open,
        read from the project's own ledger (progress.md) and plan files.
    Inputs:
        project (str): the project path of a run record
        current (str): the plan the run is on
        caps (dict): observe-config `caps`, `aider_log_tail_bytes` bounds every read
    Outputs:
        list of {"name", "title", "done", "total", "blocked", "state"}, `state`
        being done, blocked, in-progress or todo; empty when the ledger cannot
        be read. No path is returned.
    """
    def plain(key):
        entry = caps[key]
        return entry["value"] if isinstance(entry, dict) else entry

    try:
        size = int(plain("aider_log_tail_bytes"))
        plans = Path(project).joinpath(*_PLANS_PARTS)
        text = _read_head(plans / "progress.md", size)
    except (KeyError, TypeError, ValueError, OSError):
        return []
    sections = list(_LEDGER_SECTION.finditer(text))
    rows = []
    for index, section in enumerate(sections):
        end = sections[index + 1].start() if index + 1 < len(sections) else len(text)
        marks = [m.group(1) for m in _LEDGER_MARK.finditer(text[section.end():end])]
        done = sum(1 for m in marks if m in ("x", "X"))
        blocked = sum(1 for m in marks if m == "!")
        name = section.group(1)
        if blocked:
            state = "blocked"
        elif name == current:
            # Ticked steps are not enough: the plan is archived only once its
            # audit is clean, so the plan the run is on is still in progress.
            state = "in-progress"
        elif marks and done == len(marks):
            state = "done"
        else:
            state = "todo"
        rows.append({"name": name, "title": _plan_title(plans, name, size),
                     "done": done, "total": len(marks), "blocked": blocked,
                     "state": state})
    return rows


def _live_context(project, caps):
    """
    Purpose:
        Read the context the model holds right now from the newest aider logs
        of a project.
    Inputs:
        project (str): the project path of a run record
        caps (dict): observe-config `caps`, with `aider_log_tail_bytes` and
            `aider_log_files`
    Outputs:
        (tokens, reason): the prompt tokens of the last request and None, or
        None and why nothing could be read. The reason holds no path.
    """
    def plain(key):
        # observe-config.json wraps each value as {value, unit, provenance}; a
        # bare number (a test fixture) is read as it is.
        entry = caps[key]
        return entry["value"] if isinstance(entry, dict) else entry

    try:
        tail = int(plain("aider_log_tail_bytes"))
        count = int(plain("aider_log_files"))
    except (KeyError, TypeError, ValueError):
        return None, "observe-config caps aider_log_tail_bytes and aider_log_files are missing"
    if tail <= 0 or count <= 0 or not project:
        return None, "no project or no positive cap to read the logs with"
    try:
        logs = Path(project).joinpath(*_LOGS_PARTS)
        # Newest first: during a test run the newest log holds no request line,
        # so the search goes on to the next one rather than reporting nothing.
        files = sorted(logs.glob("*.log"), key=lambda p: p.stat().st_mtime,
                       reverse=True)[:count]
    except OSError:
        return None, "the project has no readable log folder yet"
    for path in files:
        try:
            sent = _sent_tokens(_read_tail(path, tail))
        except OSError:
            continue
        if sent is not None:
            return sent, None
    return None, "no request has been logged yet"

# Every state the driver can write, in the order it walks them. The adapter is
# the ONE place this vocabulary lives on the viewer side: a page that carried its
# own copy would drift from the driver the first time a state was added.
FLOW_STATES = [
    ("starting",  "starting",   "setup"),
    ("writing",   "writing",    "model"),
    ("testing",   "testing",    "gate"),
    ("evicting",  "swapping",   "machine"),
    ("auditing",  "reviewing",  "model"),
    ("archiving", "archiving",  "setup"),
    ("done",      "done",       "terminal"),
    # A run that did everything it was asked to do and produced work a person
    # must now read: aider-plan.ps1:1129 writes it when every plan ran and at
    # least one carries a [!] in progress.md. Neither clean nor stopped, and a
    # dashboard showing it green hides the very lines the student is meant to
    # open.
    ("done_with_blocked", "done, needs reading", "terminal"),
    ("failed",    "stopped",    "terminal"),
]

# Derived, never restated. The list above says which states are terminal, and a
# second literal copy of that answer is exactly the drift the comment on
# FLOW_STATES warns about - it had already happened: the ageing test below read
# ("done", "failed"), so a done_with_blocked record older than the idle
# threshold was reported as "idle", which is a claim that nothing happened about
# a run that finished and needs reading.
TERMINAL_STATES = frozenset(s[0] for s in FLOW_STATES if s[2] == "terminal")

_KNOWN_SCHEMA = "aider-plan/run-record/1"


def _runs_dir(context):
    return context.home / ".aider-plan" / "runs"


def probe(context):
    """Has this machine ever run the pipeline."""
    directory = _runs_dir(context)
    if not directory.is_dir():
        return False
    return any(directory.glob("*.json"))


def _redact(text, home):
    """Rewrite a path under the home directory to '~'.

    The dashboard is rendered in a browser and screenshotted, which is exactly
    how an account name reaches a slide. rt_redact does this for the rest of the
    skill; it is repeated here only so this file can be dropped in before that
    import path is settled, and should be replaced by it on integration.
    """
    if not text:
        return text
    home = str(home)
    return str(text).replace(home, "~").replace(home.replace("\\", "/"), "~")


def _alive_windows(pid):
    """Windows has no null signal: measured 2026-09-24, `os.kill(pid, 0)` maps
    to `GenerateConsoleCtrlEvent(CTRL_C_EVENT, ...)` there (CTRL_C_EVENT == 0),
    which does not merely check the target - it can deliver a Ctrl+C to every
    process sharing the caller's console, up to and including the caller
    itself. Reproduced with a two-line script under a redirected-output
    Start-Process: the parent PowerShell process died with no output at all.
    The safe Windows check is OpenProcess/CloseHandle, never a signal."""
    import ctypes
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = ctypes.windll.kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    ctypes.windll.kernel32.CloseHandle(handle)
    return True


def _process_start_windows(pid):
    """When the process began, as a naive local datetime, or None when unreadable.

    The run record stores local naive times (PowerShell's Get-Date), so the
    process time is converted to the same form to be compared with them."""
    import ctypes
    from ctypes import wintypes
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        created, ended, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(ended),
                                        ctypes.byref(kernel), ctypes.byref(user)):
            return None
    finally:
        kernel32.CloseHandle(handle)
    ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
    seconds = ticks / 10_000_000 - 11644473600  # FILETIME counts 100 ns from 1601
    return datetime.datetime.fromtimestamp(seconds)


def _alive(pid, last_write=None):
    """Is the process that wrote this record still running.

    Liveness is asked of the PROCESS, never of the file. A run killed by a
    shutdown leaves its last record behind, and reading that as "still running"
    reports exactly backwards - the same lesson the vault daemon's singleton lock
    already carries.

    A pid that exists is not proof: Windows hands a dead process's number to the
    next process that starts, so an old record read as live whenever an unrelated
    process held its pid, and flipped back to ended when that process exited -
    the intermittent "idle agent drawn as active" (measured 2026-11-10 on records
    from September and November). The writer began before it wrote its last
    record, so a process that began AFTER `last_write` (a naive local ISO time,
    the record's `updated`) is a stranger holding the number, and the run is gone.
    A start time that cannot be read keeps the plain answer, as before.
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if sys.platform == "win32":
        try:
            if not _alive_windows(pid):
                return False
            written = _parse_local_time(last_write)
            began = _process_start_windows(pid) if written is not None else None
            if began is not None and began > written:
                return False
            return True
        except (AttributeError, OSError):
            # ctypes/kernel32 unavailable for some reason: unknown is an
            # honest answer and False is not.
            return None
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _parse_local_time(text):
    """A record's naive ISO time as a datetime, or None when absent or malformed."""
    try:
        return datetime.datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None
    except (AttributeError, PermissionError):
        # A process owned by someone else: unknown is an honest answer and
        # False is not.
        return None


def _flow(record, age_seconds, idle_after, live=None):
    """The step list the process tab draws, and the state it is in.

    `live` is (tokens, reason) from `_live_context`, or None when the run is
    finished and no log was read."""
    state = str(record.get("state") or "unknown")
    note = str(record.get("note") or "")

    steps = []
    plan = record.get("plan")
    if plan:
        rnd = record.get("round") or 1
        label = "%s, round %s" % (plan, rnd)
        steps.append({"kind": "plan", "name": label})
    if state in ("writing", "testing", "auditing", "evicting", "archiving"):
        steps.append({"kind": "state", "name": state, "detail": note})

    tests_exit = record.get("tests_exit")
    if tests_exit is not None:
        steps.append({"kind": "result", "name": "tests",
                      "error": bool(tests_exit)})
    if record.get("audit_bytes"):
        steps.append({"kind": "result", "name": "audit report",
                      "error": False})

    # A terminal state is never idle, however long ago it was written.
    if state in TERMINAL_STATES:
        shown = state
    elif age_seconds is not None and idle_after and age_seconds > idle_after:
        shown = "idle"
    else:
        shown = state

    window = record.get("window") or 0
    working = record.get("working_set") or 0
    # `status` and `held` are the keys the page reads from every harness.
    # `working_set` is the budget the driver LEAVES for the task (aider-plan.ps1
    # writes window minus always-on files, repo map, reply and harness reserves),
    # so what is already committed - the number a ring shows as held - is the
    # rest of the window. Reading `working_set` as held drew the ring backwards
    # (60 percent where 39.9 was committed). A record with no window reports
    # nothing held rather than a guess.
    #
    # While the reviewer audits, the model in memory is the reviewer, with its
    # own window (`audit_window`, recorded by the driver; 0 means unknown, and
    # the writer's window is kept). The writer's fixed reserve means nothing to
    # it, so nothing is held until a request of its own is logged.
    reviewer = state == "auditing" and (record.get("audit_window") or 0) > 0
    if reviewer:
        window, working = int(record["audit_window"]), 0
    held = 0 if reviewer else (max(0, window - working) if window else 0)
    # `ok` means measured. A record with no window measured nothing, so it is
    # unavailable with its reason (R8) rather than a zero the page would draw.
    tokens = {"status": "ok" if window else "unavailable", "held": held,
              "task_budget": working, "window": window, "working_set": working,
              "window_of": "reviewer" if reviewer else "writer"}
    live_tokens, live_reason = live if live else (None, None)
    if window:
        tokens["fixed_cost"] = None if reviewer else held
        if live_tokens is not None:
            # The ring and the meters read `held` and `percent`: they now show
            # the context the model holds, and the fixed cost stays beside it.
            tokens["held"] = live_tokens
            tokens["live_context"] = live_tokens
            tokens["percent"] = round(100.0 * live_tokens / window, 1)
            tokens["percent_of"] = ("the prompt of the last request, against "
                                    "the window the driver measured")
        elif reviewer:
            tokens["percent"] = 0.0
            tokens["percent_of"] = "no request of the reviewer has been logged yet"
            if live_reason:
                tokens["live_reason"] = live_reason
        else:
            tokens["percent"] = round(100.0 * (window - working) / window, 1)
            tokens["percent_of"] = "the fixed cost against the window the driver measured"
            if live_reason:
                tokens["live_reason"] = live_reason
    else:
        tokens["reason"] = "the record carries no window"
        tokens["percent"] = None
        tokens["percent_reason"] = "the record carries no window"

    return {"status": "ok", "state": shown, "steps": steps,
            "subagents": [], "hooks": [], "dropped": 0, "tokens": tokens}


def collect(context):
    """
    --------------------------------------------------------------------------
    Purpose:
        Report every project this machine has run the pipeline on, with what the
        harness was doing and how far through the plans it is.

    Inputs:
        context (AdapterContext): injected home, repo root, config and clock

    Outputs:
        state (dict): {"status", "sessions", "counts", "flow_states"}
    --------------------------------------------------------------------------
    """
    directory = _runs_dir(context)
    idle_after = 0
    try:
        idle_after = int(context.config["staleness_seconds"]["session_idle"])
    except (KeyError, TypeError, ValueError):
        idle_after = 0

    sessions = []
    unreadable = []
    for path in sorted(directory.glob("*.json")):
        try:
            # A context manager, not the bare io.open(...).read() this repository
            # uses elsewhere. There it runs once per snapshot; here it runs once
            # per project on every poll of a page that refreshes every couple of
            # seconds, so a leaked descriptor is not theoretical. Surfaced by
            # ResourceWarning under the suite's verbose run, 2026-09-03.
            with io.open(path, encoding="utf-8-sig") as handle:
                record = json.loads(handle.read())
        except (OSError, ValueError) as exc:
            # Named, never dropped: a record that cannot be read is a project
            # whose state is unknown, which is not the same as a project with
            # nothing happening.
            unreadable.append({"file": path.name, "reason": str(exc)})
            continue

        schema = record.get("schema")
        if schema != _KNOWN_SCHEMA:
            unreadable.append({"file": path.name,
                               "reason": "schema %r is not %r; refusing to "
                                         "guess its shape" % (schema, _KNOWN_SCHEMA)})
            continue

        try:
            age = int(max(0.0, context.now.timestamp() - path.stat().st_mtime))
        except OSError:
            age = None

        alive = _alive(record.get("pid"), record.get("updated"))
        done = record.get("plans_done") or 0
        total = record.get("plan_count") or 0
        # Only a run still going is read: the finished ones are many.
        live = None
        plan_rows = []
        if str(record.get("state") or "") not in TERMINAL_STATES and alive is not False:
            caps = (context.config or {}).get("caps") or {}
            live = _live_context(record.get("project"), caps)
            plan_rows = _plan_ledger(record.get("project"), record.get("plan"), caps)

        sessions.append({
            "session_id": record.get("run_id") or path.stem,
            "project": _redact(record.get("project"), context.home),
            "cwd": _redact(record.get("project"), context.home),
            "branch": record.get("branch"),
            "mode": "skills" if record.get("skills") else "plain",
            "effort": None,
            "entrypoint": "aider-night",
            # Free text is where a path usually escapes, so this one is built
            # rather than copied: it names the plan and the progress, nothing else.
            "prompt": "%s, round %s  -  %s of %s plan(s) done" % (
                record.get("plan") or "no plan yet", record.get("round") or 0,
                done, total),
            "subagents": 0,
            "hook_errors": [],
            "age_seconds": age,
            "plan": record.get("plan"),
            "plans": plan_rows,
            "live": alive,
            "live_reason": ("the process that wrote this record is gone, so the "
                            "state below is where it stopped, not where it is"
                            if alive is False else None),
            "progress": {
                "plans_done": done,
                "plans_total": total,
                "plan_index": record.get("plan_index") or 0,
                "round": record.get("round") or 0,
                "steps_done": record.get("steps_done") or 0,
                "steps_open": record.get("steps_open") or 0,
                "steps_blocked": record.get("steps_blocked") or 0,
                "audit_bytes": record.get("audit_bytes") or 0,
            },
            "flow": _flow(record, age, idle_after, live),
            # Aider has no UserPromptSubmit event, so no inbox message can ever
            # reach it. Stated rather than omitted: a missing field would be read
            # as reachable.
            "inbox": {"status": "unreachable",
                      "reason": "aider has no prompt-submit hook, so a message "
                                "cannot be delivered into a run"},
        })

    sessions.sort(key=lambda s: (s["age_seconds"] is None, s["age_seconds"]))

    return {
        "status": "ok",
        "proven_by": "~/.aider-plan/runs/*.json",
        "proven_at": context.stamp,
        "counts": {"projects": len(sessions), "unreadable": len(unreadable)},
        "sessions": sessions,
        "unreadable": unreadable,
        "flow_states": [{"id": s[0], "label": s[1], "role": s[2]}
                        for s in FLOW_STATES],
        # aider has no hooks, and says so with an empty roster. The page reads a
        # MISSING `hook_loops` as "the server is older than the page", so
        # omitting the key made that warning fire on every machine with aider.
        "hook_loops": [],
    }
