# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-09-25

"""
Offline tests for the aider adapter. No network, no model, no ResearchTools
clone: every fixture is a temporary directory and the clock is injected.

The cases that matter are the negative ones. A dashboard panel that reports a
dead run as live, or silently drops a record it cannot parse, is worse than a
panel that is absent - it is a panel that lies while looking healthy.
"""
import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "adapters"))
import aider  # noqa: E402


class Context(object):
    """The slice of AdapterContext this adapter actually reads."""

    def __init__(self, home, now, config=None):
        self.home = Path(home)
        self.repo_root = Path(home)
        self.now = now
        self.config = config if config is not None else {
            "staleness_seconds": {"session_idle": 900}}

    @property
    def stamp(self):
        return self.now.isoformat(timespec="seconds")


NOW = datetime.datetime(2026, 9, 3, 22, 0, 0)


def write_record(home, name, **fields):
    runs = Path(home) / ".aider-plan" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    record = {
        "schema": "aider-plan/run-record/1",
        "run_id": name,
        "pid": os.getpid(),
        "project": str(Path(home) / "work" / "demo"),
        "state": "writing",
        "state_since": "2026-09-03T21:50:00",
        "branch": "student/night-2026-09-03",
        "plan": "plan1.md",
        "round": 1,
        "plan_count": 2,
        "plans_done": 0,
        "steps_done": 1,
        "steps_open": 3,
        "steps_blocked": 0,
        "audit_bytes": 0,
        "window": 262144,
        "working_set": 224336,
        "skills": True,
    }
    record.update(fields)
    path = runs / (name + ".json")
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


class ProbeTests(unittest.TestCase):

    def test_absent_directory_is_not_installed(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertFalse(aider.probe(Context(home, NOW)))

    def test_empty_directory_is_not_installed(self):
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / ".aider-plan" / "runs").mkdir(parents=True)
            self.assertFalse(aider.probe(Context(home, NOW)),
                             "a directory with no record is a machine that has "
                             "never run the pipeline")

    def test_one_record_is_installed(self):
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "aaaaaaaa")
            self.assertTrue(aider.probe(Context(home, NOW)))


class CollectTests(unittest.TestCase):

    def test_a_running_project_is_reported(self):
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "aaaaaaaa")
            state = aider.collect(Context(home, NOW))
            self.assertEqual(state["status"], "ok")
            self.assertEqual(state["counts"]["projects"], 1)
            session = state["sessions"][0]
            self.assertEqual(session["branch"], "student/night-2026-09-03")
            self.assertEqual(session["mode"], "skills")
            self.assertEqual(session["progress"]["steps_open"], 3)

    def test_no_home_path_reaches_the_snapshot(self):
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "aaaaaaaa")
            state = aider.collect(Context(home, NOW))
            dumped = json.dumps(state)
            self.assertNotIn(str(home), dumped,
                             "the dashboard is screenshotted; a home path must "
                             "never reach the payload")
            self.assertIn("~", state["sessions"][0]["project"])

    def test_a_dead_pid_is_reported_dead_with_its_reason(self):
        with tempfile.TemporaryDirectory() as home:
            # A pid that cannot be running: 0 is refused by the check, and a
            # very high one is not allocated here.
            write_record(home, "aaaaaaaa", pid=999999)
            session = aider.collect(Context(home, NOW))["sessions"][0]
            self.assertIn(session["live"], (False, None))
            if session["live"] is False:
                self.assertIsNotNone(session["live_reason"])

    def test_a_live_pid_is_reported_live(self):
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "aaaaaaaa", pid=os.getpid())
            session = aider.collect(Context(home, NOW))["sessions"][0]
            self.assertTrue(session["live"])
            self.assertIsNone(session["live_reason"])

    def test_windows_liveness_never_calls_os_kill(self):
        """Measured 2026-09-24: `os.kill(pid, 0)` on Windows maps to
        GenerateConsoleCtrlEvent(CTRL_C_EVENT, ...) (CTRL_C_EVENT == 0), which
        can deliver Ctrl+C to every process sharing the caller's console -
        reproduced killing the PARENT PowerShell process with zero output,
        under a Start-Process invocation with redirected stderr. The fix
        (`_alive_windows`, OpenProcess/CloseHandle) must be the path taken on
        win32, and os.kill must never be reached there at all."""
        from unittest import mock
        with mock.patch.object(aider.sys, "platform", "win32"), \
             mock.patch.object(aider.os, "kill",
                               side_effect=AssertionError(
                                   "os.kill must not be called on win32")):
            with mock.patch.object(aider, "_alive_windows", return_value=True) as fake:
                self.assertTrue(aider._alive(os.getpid()))
                fake.assert_called_once_with(os.getpid())

    def test_windows_liveness_reports_a_dead_pid_as_false(self):
        from unittest import mock
        with mock.patch.object(aider.sys, "platform", "win32"), \
             mock.patch.object(aider, "_alive_windows", return_value=False):
            self.assertFalse(aider._alive(999999))

    def test_an_unparsable_record_is_named_not_dropped(self):
        with tempfile.TemporaryDirectory() as home:
            runs = Path(home) / ".aider-plan" / "runs"
            runs.mkdir(parents=True)
            (runs / "broken.json").write_text("{not json", encoding="utf-8")
            state = aider.collect(Context(home, NOW))
            self.assertEqual(state["counts"]["projects"], 0)
            self.assertEqual(state["counts"]["unreadable"], 1)
            self.assertEqual(state["unreadable"][0]["file"], "broken.json")

    def test_an_unknown_schema_is_refused_rather_than_guessed(self):
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "aaaaaaaa", schema="aider-plan/run-record/99")
            state = aider.collect(Context(home, NOW))
            self.assertEqual(state["counts"]["projects"], 0)
            self.assertIn("refusing to guess", state["unreadable"][0]["reason"])

    def test_one_bad_record_does_not_hide_a_good_one(self):
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "aaaaaaaa")
            runs = Path(home) / ".aider-plan" / "runs"
            (runs / "broken.json").write_text("{not json", encoding="utf-8")
            state = aider.collect(Context(home, NOW))
            self.assertEqual(state["counts"]["projects"], 1)
            self.assertEqual(state["counts"]["unreadable"], 1)


class FlowTests(unittest.TestCase):

    def test_a_stale_running_state_reads_idle(self):
        with tempfile.TemporaryDirectory() as home:
            path = write_record(home, "aaaaaaaa", state="writing")
            old = NOW.timestamp() - 3600
            os.utime(path, (old, old))
            session = aider.collect(Context(home, NOW))["sessions"][0]
            self.assertEqual(session["flow"]["state"], "idle")

    def test_a_terminal_state_is_never_idle(self):
        with tempfile.TemporaryDirectory() as home:
            path = write_record(home, "aaaaaaaa", state="done")
            old = NOW.timestamp() - 86400
            os.utime(path, (old, old))
            session = aider.collect(Context(home, NOW))["sessions"][0]
            self.assertEqual(session["flow"]["state"], "done",
                             "a finished run is finished, however long ago")

    def test_done_with_blocked_is_a_state_of_its_own(self):
        ids = [s[0] for s in aider.FLOW_STATES]
        self.assertIn("done_with_blocked", ids,
                      "aider-plan.ps1:1129 writes it, so a viewer that does not "
                      "know it renders a blocked night as an unknown state")
        role = dict((s[0], s[2]) for s in aider.FLOW_STATES)["done_with_blocked"]
        self.assertEqual(role, "terminal",
                         "the run has finished; only the reading is outstanding")

    def test_every_terminal_state_survives_ageing(self):
        # Written over the defect rather than around it: the ageing check used to
        # read the literal ("done", "failed"), so a done_with_blocked record older
        # than the idle threshold was reported as "idle" - the dashboard claiming
        # nothing happened about a run that finished and needs reading. Driving it
        # from FLOW_STATES means the next state added is covered without a test
        # being remembered.
        terminal = [s[0] for s in aider.FLOW_STATES if s[2] == "terminal"]
        self.assertGreater(len(terminal), 2, "the vocabulary lost a terminal state")
        for name in terminal:
            with tempfile.TemporaryDirectory() as home:
                path = write_record(home, "aaaaaaaa", state=name)
                old = NOW.timestamp() - 86400
                os.utime(path, (old, old))
                session = aider.collect(Context(home, NOW))["sessions"][0]
                self.assertEqual(session["flow"]["state"], name,
                                 "%s aged into %s" % (name, session["flow"]["state"]))

    def test_a_non_terminal_state_still_ages_into_idle(self):
        # The negative control for the two above. Without it, marking every state
        # terminal would satisfy them and silently remove the idle report, which
        # is the one thing telling a reader a run has stopped moving.
        for name in [s[0] for s in aider.FLOW_STATES if s[2] != "terminal"]:
            with tempfile.TemporaryDirectory() as home:
                path = write_record(home, "aaaaaaaa", state=name)
                old = NOW.timestamp() - 86400
                os.utime(path, (old, old))
                session = aider.collect(Context(home, NOW))["sessions"][0]
                self.assertEqual(session["flow"]["state"], "idle",
                                 "%s should have aged into idle" % name)

    def test_evicting_is_a_state_of_its_own(self):
        ids = [s[0] for s in aider.FLOW_STATES]
        self.assertIn("evicting", ids,
                      "a model swap is three minutes of apparent silence; "
                      "without a name a reader calls it a hang")

    def test_the_token_percentage_is_computed_not_refused(self):
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "aaaaaaaa")
            tokens = aider.collect(Context(home, NOW))["sessions"][0]["flow"]["tokens"]
            self.assertIsNotNone(tokens["percent"])
            self.assertEqual(tokens["window"], 262144)

    def test_tokens_use_the_shape_the_page_reads_for_every_harness(self):
        """The page draws a token ring from `status`, `held` and (here) `window`.
        aider reported `working_set` only, so its sessions read 'tokens not
        reported' while the driver HAD measured both numbers (2026-10-17). The
        original keys stay, so nothing that read them breaks."""
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "aaaaaaaa")
            tokens = aider.collect(Context(home, NOW))["sessions"][0]["flow"]["tokens"]
            self.assertEqual("ok", tokens["status"])
            self.assertEqual(262144, tokens["window"])
            # `working_set` is what the driver LEAVES for the task: aider-plan.ps1
            # writes window minus the always-on files, the repo map, the reply
            # reserve and the harness reserve. What is already committed, and so
            # what a ring should show as held, is the rest of the window.
            self.assertEqual(tokens["window"] - tokens["working_set"],
                             tokens["held"])
            self.assertEqual(tokens["working_set"], tokens["task_budget"])

    def test_no_window_means_no_percentage_and_a_reason(self):
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "aaaaaaaa", window=0)
            tokens = aider.collect(Context(home, NOW))["sessions"][0]["flow"]["tokens"]
            self.assertIsNone(tokens["percent"])
            self.assertIn("no window", tokens["percent_reason"])

    def test_no_window_is_not_reported_as_a_measured_zero(self):
        """Code review 2026-10-17: `status` was `ok` with `held` 0 whatever the
        record said, so the page drew a meter at 0 used and a ring labelled
        '0K held' for a run that measured nothing. A page reads `ok` as
        'measured'; with no window the honest status is unavailable, and the
        reason travels with it (R8)."""
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "aaaaaaaa", window=0)
            tokens = aider.collect(Context(home, NOW))["sessions"][0]["flow"]["tokens"]
            self.assertEqual("unavailable", tokens["status"])
            self.assertIn("no window", tokens["reason"])
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "bbbbbbbb")
            tokens = aider.collect(Context(home, NOW))["sessions"][0]["flow"]["tokens"]
            self.assertEqual("ok", tokens["status"], "a measured window stays ok")

    def test_a_harness_without_hooks_declares_an_empty_roster(self):
        """The page reads a MISSING `hook_loops` as 'the server is older than the
        page', so a harness that has no hooks must say so with an empty list and
        not by omitting the key (measured 2026-10-17: the warning fired on every
        machine with aider installed, and hid the current Claude Code session)."""
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "aaaaaaaa")
            state = aider.collect(Context(home, NOW))
            self.assertIn("hook_loops", state)
            self.assertEqual([], state["hook_loops"])

    def test_the_inbox_is_unreachable_and_says_so(self):
        with tempfile.TemporaryDirectory() as home:
            write_record(home, "aaaaaaaa")
            inbox = aider.collect(Context(home, NOW))["sessions"][0]["inbox"]
            self.assertEqual(inbox["status"], "unreachable")
            self.assertIn("prompt-submit", inbox["reason"])


class RecycledPidTests(unittest.TestCase):
    """A record whose pid now belongs to a stranger is a run that ended (2026-11-10).

    Windows reuses a dead process's number, so a record from days ago read as
    live whenever some unrelated process held its pid, and as ended again when
    that process exited. The writer began before its last record, so a process
    that began after `updated` cannot be the writer."""

    def setUp(self):
        if sys.platform != "win32":
            self.skipTest("process start times are read through kernel32")
        self.pid = os.getpid()

    def began(self):
        return aider._process_start_windows(self.pid)

    def stamp(self, moment):
        return moment.isoformat(timespec="seconds")

    def test_the_start_of_a_running_process_is_readable(self):
        self.assertIsNotNone(self.began())

    def test_a_process_that_began_before_the_last_write_is_the_run(self):
        later = self.began() + datetime.timedelta(minutes=5)
        self.assertTrue(aider._alive(self.pid, self.stamp(later)))

    def test_a_process_that_began_after_the_last_write_is_a_stranger(self):
        earlier = self.began() - datetime.timedelta(days=3)
        self.assertFalse(aider._alive(self.pid, self.stamp(earlier)))

    def test_a_missing_or_malformed_last_write_keeps_the_plain_answer(self):
        self.assertTrue(aider._alive(self.pid))
        self.assertTrue(aider._alive(self.pid, "not a time"))

    def test_a_pid_that_does_not_exist_is_gone_whatever_the_time(self):
        self.assertFalse(aider._alive(2 ** 22 - 4, "2026-11-10T00:00:00"))

    def test_the_collector_passes_the_record_update_time(self):
        seen = []
        original = aider._alive
        aider._alive = lambda pid, last_write=None: seen.append(last_write) or False
        try:
            home = Path(tempfile.mkdtemp())
            runs = home / ".aider-plan" / "runs"
            runs.mkdir(parents=True)
            record = {"schema": "aider-plan/run-record/1", "run_id": "r1", "pid": 4,
                      "project": str(home), "state": "writing",
                      "started": "2026-11-07T10:30:11", "updated": "2026-11-07T10:30:35"}
            (runs / "r1.json").write_text(json.dumps(record), encoding="utf-8")
            aider.collect(Context(home, NOW))
        finally:
            aider._alive = original
        self.assertEqual(["2026-11-07T10:30:35"], seen)


class ContractTests(unittest.TestCase):
    """The adapter must be droppable in with no core edit."""

    def test_it_exposes_exactly_probe_and_collect(self):
        for name in ("probe", "collect"):
            self.assertTrue(callable(getattr(aider, name, None)),
                            "%s is required by adapters/__init__.py" % name)

    def test_it_reads_the_clock_from_the_context_only(self):
        source = (Path(aider.__file__)).read_text(encoding="utf-8")
        for forbidden in ("datetime.now(", "time.time(", "Path.home("):
            self.assertNotIn(forbidden, source,
                             "%s makes the snapshot depend on when it ran; the "
                             "context injects both (R19, R21)" % forbidden)

    def test_the_entry_fragment_matches_the_module_name(self):
        # harnesses-entry.json was the staging instruction for merging this
        # adapter's entry into harnesses.json (see its own "_how_to_apply");
        # once applied, the merged registry is the one source of truth, so this
        # checks THAT rather than keeping a second, driftable copy around.
        registry = json.loads(
            (Path(__file__).resolve().parents[2] / "harnesses.json")
            .read_text(encoding="utf-8"))
        entry = next(a for a in registry["adapters"] if a["id"] == "aider")
        self.assertEqual(entry["module"], "aider")
        self.assertEqual(entry["id"], "aider")


if __name__ == "__main__":
    unittest.main(verbosity=2)
