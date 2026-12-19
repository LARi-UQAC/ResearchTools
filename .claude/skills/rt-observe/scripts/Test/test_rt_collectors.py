# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-08-30

"""
test_rt_collectors - the core collectors: registry, repo, progress, graph, services.

Offline. Every case builds its tree under tempfile; `shutil.which` and
`subprocess.run` are patched, so no binary is executed, no network is touched and
no port is bound (R21).

The recurring assertion, in every collector, is the one the degradation contract
turns on: a thing that cannot be answered is reported UNAVAILABLE WITH ITS
REASON, never as a zero, an empty list or a blank panel. An empty MCP roster
reads as "no servers configured"; a missing green stamp reads as "green"; a
leftover lock reads as "running". Each of those is a wrong answer that looks like
a right one, so each has its own test here.
"""
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import collect_graph  # noqa: E402
import collect_progress  # noqa: E402
import collect_registry  # noqa: E402
import collect_repo  # noqa: E402
import collect_services  # noqa: E402

NOW = datetime(2026, 8, 30, 12, 0, 0, tzinfo=timezone.utc)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return path


def no_binaries():
    """Patch every binary away.

    Without this, a services test invokes the REAL `claude mcp list`, which
    reaches the network for every configured server. Measured while writing this
    suite: three cases did exactly that and the run took 55 seconds instead of
    0.4. An offline suite that quietly goes online is not offline, and it then
    fails on a machine with no network for reasons that have nothing to do with
    the code it is meant to be testing.
    """
    return mock.patch.object(collect_services.shutil, "which", return_value=None)


class TempTree(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "repo"
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir(parents=True, exist_ok=True)


class RegistryTest(TempTree):

    def _agent(self, name, text):
        write(self.repo / ".claude" / "agents" / (name + ".md"), text)

    def test_a_well_formed_set_is_clean(self):
        self._agent("alpha", "---\nname: alpha\ndescription: \"does a thing\"\n---\n\nbody\n")
        write(self.repo / ".claude" / "skills" / "s1" / "SKILL.md",
              "---\nname: s1\ndescription: \"a skill\"\n---\n\nbody\n")
        state = collect_registry.collect(self.repo, now=NOW)
        self.assertEqual(state["status"], "ok")
        self.assertTrue(state["clean"])
        self.assertEqual(state["counts"]["skills"], 1)

    def test_frontmatter_name_disagreeing_with_the_filename_is_a_problem(self):
        """A harness that indexes by one and loads by the other silently misses
        the definition, and every mirror of it looks perfectly healthy."""
        self._agent("alpha", "---\nname: beta\ndescription: \"x\"\n---\n\nbody\n")
        state = collect_registry.collect(self.repo, now=NOW)
        self.assertFalse(state["clean"])
        self.assertIn("but the file is named", state["findings"][0]["problems"][0])

    def test_a_missing_description_is_a_problem(self):
        self._agent("alpha", "---\nname: alpha\n---\n\nbody\n")
        state = collect_registry.collect(self.repo, now=NOW)
        self.assertFalse(state["clean"])

    def test_a_skill_directory_without_a_skill_md_is_reported(self):
        write(self.repo / ".claude" / "agents" / "alpha.md",
              "---\nname: alpha\ndescription: \"x\"\n---\n\nbody\n")
        (self.repo / ".claude" / "skills" / "empty").mkdir(parents=True)
        state = collect_registry.collect(self.repo, now=NOW)
        self.assertFalse(state["clean"])
        self.assertTrue(any(f["name"] == "empty" for f in state["findings"]))

    def test_a_command_without_frontmatter_is_not_a_problem(self):
        """install.ps1 promotes a frontmatter-less command's H1 to a description,
        so flagging it would be noise on a form the generator supports."""
        write(self.repo / ".claude" / "commands" / "doc.md", "# doc\n\nbody\n")
        state = collect_registry.collect(self.repo, now=NOW)
        self.assertTrue(state["clean"])

    def test_mixed_language_is_an_advisory_and_never_a_problem(self):
        """R22 is real, but this check cannot tell a rule written in French from
        an English rule quoting a French deliverable string, which is allowed. It
        reports; it never fails a run."""
        self._agent("alpha",
                    "---\nname: alpha\ndescription: \"x\"\n---\n\n"
                    "Cette règle est écrite dans la langue des livrables.\n")
        state = collect_registry.collect(self.repo, now=NOW)
        self.assertTrue(state["clean"])
        self.assertEqual(state["advisory_count"], 1)

    def test_no_claude_directory_is_unavailable_not_empty(self):
        state = collect_registry.collect(self.repo, now=NOW)
        self.assertEqual(state["status"], "unavailable")


class RepoStateTest(TempTree):

    def test_a_bom_stamp_is_read_rather_than_raising(self):
        """PowerShell writes .rt-green.json with a UTF-8 BOM and plain utf-8
        RAISES on it. Measured 2026-08-30."""
        blob = json.dumps({"generated": "2026-08-30T21:43:59", "suites": {},
                           "outcomes": [1, 2], "code_hashes": {"a": "b"},
                           "elapsed_s": 12})
        (self.repo).mkdir(parents=True, exist_ok=True)
        with io.open(self.repo / ".rt-green.json", "w",
                     encoding="utf-8-sig", newline="\n") as handle:
            handle.write(blob)
        state = collect_repo.collect(self.repo, NOW, 604800)
        self.assertEqual(state["green"]["status"], "ok")
        self.assertEqual(state["green"]["value"], "green")
        self.assertEqual(state["green"]["code_files_hashed"], 1)

    def test_the_stamp_reports_which_interpreter_produced_it(self):
        """Code-review finding: a stamp written under a PATH python did not exercise the
        suites whose packages that python lacks, and nothing said so."""
        for source in ("path-fallback", "main-repo-venv"):
            write(self.repo / ".rt-green.json", json.dumps(
                {"generated": "2026-10-16T12:00:00", "suites": {}, "outcomes": [],
                 "code_hashes": {}, "interpreter_source": source}))
            with self.subTest(source=source):
                state = collect_repo.collect(self.repo, NOW, 604800)
                self.assertEqual(source, state["green"]["interpreter_source"])

    def test_an_old_stamp_without_a_source_reports_none_not_a_guess(self):
        write(self.repo / ".rt-green.json", json.dumps(
            {"generated": "2026-10-16T12:00:00", "suites": {}, "outcomes": [], "code_hashes": {}}))
        state = collect_repo.collect(self.repo, NOW, 604800)
        self.assertIsNone(state["green"]["interpreter_source"])

    def test_an_absent_stamp_is_not_proven_never_green(self):
        """The runner DELETES the stamp on any failure, so absence is the failure
        signal. Reading it as 'nothing to report' inverts the meaning exactly."""
        self.repo.mkdir(parents=True, exist_ok=True)
        state = collect_repo.collect(self.repo, NOW, 604800)
        self.assertEqual(state["green"]["status"], "unavailable")
        self.assertEqual(state["green"]["value"], "not proven")
        self.assertIn("DELETES", state["green"]["reason"])

    def test_an_old_stamp_is_green_but_flagged_aged(self):
        blob = json.dumps({"generated": "2026-08-01T00:00:00", "suites": {},
                           "outcomes": [], "code_hashes": {}})
        write(self.repo / ".rt-green.json", blob)
        import os
        old = (NOW - timedelta(days=30)).timestamp()
        os.utime(self.repo / ".rt-green.json", (old, old))
        state = collect_repo.collect(self.repo, NOW, 604800)
        self.assertTrue(state["green"]["aged"])
        self.assertIn("passed then", state["green"]["reason"])

    def test_the_branch_is_read_from_head_as_a_file(self):
        """Never a git command: this toolkit's sessions may not invoke git at
        all, and .git/HEAD is ordinary text."""
        write(self.repo / ".git" / "HEAD", "ref: refs/heads/feat/rt-dashboard\n")
        state = collect_repo.collect(self.repo, NOW, 604800)
        self.assertEqual(state["branch"]["value"], "feat/rt-dashboard")

    def test_a_detached_head_is_said_rather_than_guessed(self):
        write(self.repo / ".git" / "HEAD", "9f1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c\n")
        state = collect_repo.collect(self.repo, NOW, 604800)
        self.assertEqual(state["branch"]["value"], "detached")

    def test_a_profile_selector_naming_a_missing_file_is_reported(self):
        write(self.repo / ".claude" / "CLAUDE.md",
              "```yaml\nactive_profile: ghost\n```\n")
        state = collect_repo.collect(self.repo, NOW, 604800)
        self.assertEqual(state["profile"]["value"], "ghost")
        self.assertFalse(state["profile"]["profile_file_exists"])
        self.assertIn("does not exist", state["profile"]["reason"])


class InterpreterStateTest(TempTree):
    """The suite interpreter, reported with its reason. Added 2026-10-16 after
    .venv-skills was emptied on 2026-10-06 and nothing said so for a week."""

    @property
    def alien_home(self):
        """A home that is none of the fixture's paths, so the redaction (tested on its
        own below) does not rewrite the full paths the older cases compare against."""
        return Path(self._tmp.name) / "unrelated-home"

    def _venv(self, root, layout="Scripts/python.exe"):
        write(root / ".venv-skills" / layout, "stub")

    def _worktree(self):
        """A main clone and a linked worktree laid out the way git writes them,
        without running git: .git is a file naming a private gitdir whose
        `commondir` points back at the main clone's .git."""
        base = Path(self._tmp.name)
        main = base / "alpha-clone"
        worktree = base / "alpha-linked"
        private = main / ".git" / "worktrees" / "alpha-linked"
        write(private / "commondir", "../..\n")
        write(worktree / ".git", "gitdir: %s\n" % private.as_posix())
        return main, worktree

    def test_an_own_environment_is_reported_with_its_path(self):
        self._venv(self.repo)
        state = collect_repo.collect(self.repo, NOW, 604800, home=self.alien_home)["interpreter"]
        self.assertEqual(state["status"], "ok")
        self.assertTrue(state["value"].endswith("python.exe"))
        self.assertEqual(state["source"], "venv")

    def test_the_posix_layout_counts_too(self):
        self._venv(self.repo, "bin/python")
        state = collect_repo.collect(self.repo, NOW, 604800, home=self.alien_home)["interpreter"]
        self.assertEqual(state["status"], "ok")

    def test_no_environment_is_unavailable_with_the_rebuild_command(self):
        """The failure path (R20): absence must be said, never read as fine and
        never replaced by whatever python happens to be on PATH."""
        self.repo.mkdir(parents=True, exist_ok=True)
        state = collect_repo.collect(self.repo, NOW, 604800, home=self.alien_home)["interpreter"]
        self.assertEqual(state["status"], "unavailable")
        self.assertEqual(state["value"], "no interpreter")
        self.assertIn("setup.ps1 -InstallPython", state["reason"])
        self.assertIn("PATH", state["reason"])
        self.assertIn(str(self.repo / ".venv-skills"), state["reason"])

    def test_an_emptied_environment_is_named_as_empty(self):
        """The exact 2026-10-06 state: the folder exists, the interpreter is gone."""
        (self.repo / ".venv-skills").mkdir(parents=True)
        state = collect_repo.collect(self.repo, NOW, 604800, home=self.alien_home)["interpreter"]
        self.assertEqual(state["status"], "unavailable")
        self.assertIn("EMPTY", state["reason"])

    def test_a_worktree_finds_the_main_clone_environment_without_a_link(self):
        main, worktree = self._worktree()
        self._venv(main)
        state = collect_repo.collect(worktree, NOW, 604800, home=self.alien_home)["interpreter"]
        self.assertEqual(state["status"], "ok")
        self.assertEqual(state["source"], "main-repo-venv")
        self.assertFalse((worktree / ".venv-skills").exists())

    def test_a_worktree_with_no_environment_anywhere_names_both_paths(self):
        main, worktree = self._worktree()
        state = collect_repo.collect(worktree, NOW, 604800, home=self.alien_home)["interpreter"]
        self.assertEqual(state["status"], "unavailable")
        self.assertIn(str(worktree / ".venv-skills"), state["reason"])
        self.assertIn(str(main / ".venv-skills"), state["reason"])
        self.assertIn("run from %s" % main, state["reason"])

    def test_a_stub_whose_base_interpreter_is_gone_is_broken_not_ok(self):
        """Code-review finding: python.exe outlives the interpreter it launches, so a
        file-exists check called a dead environment healthy."""
        self._venv(self.repo)
        gone = Path(self._tmp.name) / "removed-python-home"
        write(self.repo / ".venv-skills" / "pyvenv.cfg", "home = %s\nversion = 3.11.0\n" % gone)
        state = collect_repo.collect(self.repo, NOW, 604800, home=self.alien_home)["interpreter"]
        self.assertEqual("unavailable", state["status"])
        self.assertIn("BROKEN", state["reason"])
        self.assertIn(str(gone), state["reason"])
        gone.mkdir()
        healed = collect_repo.collect(self.repo, NOW, 604800, home=self.alien_home)["interpreter"]
        self.assertEqual("ok", healed["status"])
        (self.repo / ".venv-skills" / "pyvenv.cfg").unlink()
        nocfg = collect_repo.collect(self.repo, NOW, 604800, home=self.alien_home)["interpreter"]
        self.assertEqual("ok", nocfg["status"], "no pyvenv.cfg proves nothing")

    def test_no_account_path_reaches_the_snapshot(self):
        """The snapshot is rendered in a browser and screenshotted (rt_redact, measured
        2026-08-31), so the interpreter paths and the refusal reason must show `~`."""
        home = Path(self._tmp.name) / "fictitious-home"
        self.repo = home / "work" / "clone"
        self.repo.mkdir(parents=True)
        absent = collect_repo.collect(self.repo, NOW, 604800, home=home)["interpreter"]
        self.assertNotIn(str(home), absent["reason"])
        self.assertNotIn(str(home).replace("\\", "/"), absent["reason"])
        self.assertIn("~", absent["reason"])
        self._venv(self.repo)
        present = collect_repo.collect(self.repo, NOW, 604800, home=home)["interpreter"]
        self.assertNotIn(str(home), present["value"])
        self.assertTrue(present["value"].startswith("~"))

    def test_the_redaction_has_a_failure_path_a_foreign_home_changes_nothing(self):
        """Control: with a different home the paths stay as they are, so the test above
        is proving the rewrite and not an accident of the temp layout."""
        self.repo.mkdir(parents=True, exist_ok=True)
        elsewhere = Path(self._tmp.name) / "someone-else"
        state = collect_repo.collect(self.repo, NOW, 604800, home=elsewhere)["interpreter"]
        self.assertIn(str(self.repo / ".venv-skills"), state["reason"])

    def test_an_unreadable_git_pointer_degrades_to_the_clone_itself(self):
        write(self.repo / ".git", "this is not a gitdir line\n")
        self.assertEqual(collect_repo.main_clone_root(self.repo), self.repo)
        write(self.repo / ".git", "gitdir: %s\n" % (self.repo / "nowhere").as_posix())
        self.assertEqual(collect_repo.main_clone_root(self.repo), self.repo)


class ProgressTest(TempTree):

    def _progress(self, body):
        write(self.repo / "PROGRESS.md", body)

    def _plan(self, rel, phases):
        text = "# plan\n\n" + "\n".join(
            "### Phase %d - %s\n\nbody\n" % (n, label) for n, label in phases)
        write(self.repo / rel, text)

    def test_a_done_phase_without_evidence_is_unproven_not_green(self):
        """Nothing in a Markdown file proves work happened, so a bare tick is
        rendered unproven. This is the whole reason the panel is trustworthy."""
        self._progress("- [x] Phase 1 - policy extraction\n")
        state = collect_progress.collect(self.repo, now=NOW)
        self.assertEqual(state["phases"][0]["state"], "unproven")
        self.assertIn("no `| evidence:`", state["phases"][0]["reason"])

    def test_a_done_phase_with_evidence_is_done(self):
        self._progress("- [x] Phase 1 - policy | evidence: 62 suites green\n")
        state = collect_progress.collect(self.repo, now=NOW)
        self.assertEqual(state["phases"][0]["state"], "done")
        self.assertEqual(state["phases"][0]["evidence"], "62 suites green")

    def test_a_phase_in_the_plan_and_absent_from_progress_is_unreported(self):
        """The failure mode of every hand-maintained progress file: it stops
        being updated while still looking complete."""
        self._plan("plan.md", [(1, "one"), (2, "two"), (3, "three")])
        self._progress("plan: plan.md\n\n- [x] Phase 1 - one | evidence: x\n")
        state = collect_progress.collect(self.repo, now=NOW)
        states = {p["number"]: p["state"] for p in state["phases"]}
        self.assertEqual(states[1], "done")
        self.assertEqual(states[2], "unreported")
        self.assertEqual(states[3], "unreported")
        self.assertEqual(state["crosscheck"]["unreported"], [2, 3])
        self.assertFalse(state["crosscheck"]["agrees"])

    def test_a_progress_phase_unknown_to_the_plan_is_reported(self):
        """The other direction: a phase nobody planned is as suspect as a phase
        nobody reported."""
        self._plan("plan.md", [(1, "one")])
        self._progress("plan: plan.md\n\n- [x] Phase 1 - one | evidence: x\n"
                       "- [ ] Phase 9 - invented\n")
        state = collect_progress.collect(self.repo, now=NOW)
        self.assertEqual(state["crosscheck"]["unknown_to_the_plan"], [9])

    def test_agreement_is_reported_when_the_two_match(self):
        self._plan("plan.md", [(1, "one"), (2, "two")])
        self._progress("plan: plan.md\n\n- [x] Phase 1 - one | evidence: x\n"
                       "- [~] Phase 2 - two\n")
        state = collect_progress.collect(self.repo, now=NOW)
        self.assertTrue(state["crosscheck"]["agrees"])

    def test_a_missing_plan_line_disables_only_the_crosscheck(self):
        self._progress("- [x] Phase 1 - one | evidence: x\n")
        state = collect_progress.collect(self.repo, now=NOW)
        self.assertEqual(state["status"], "ok")
        self.assertEqual(state["crosscheck"]["status"], "unavailable")

    def test_the_next_action_line_is_extracted_and_its_absence_stated(self):
        self._progress("- [x] Phase 1 | evidence: x\n\n**NEXT ACTION**: run Phase 2\n")
        state = collect_progress.collect(self.repo, now=NOW)
        self.assertEqual(state["next_action"], "run Phase 2")
        self._progress("- [x] Phase 1 | evidence: x\n")
        state = collect_progress.collect(self.repo, now=NOW)
        self.assertIsNone(state["next_action"])
        self.assertIn("cold session", state["next_action_missing_reason"])

    def test_no_progress_file_infers_nothing_from_the_plan(self):
        self._plan("plan.md", [(1, "one")])
        state = collect_progress.collect(self.repo, now=NOW)
        self.assertEqual(state["status"], "unavailable")
        self.assertIn("nothing is inferred", state["reason"])

    def test_every_marker_maps_to_a_state(self):
        self._progress("- [x] Phase 1 | evidence: e\n- [ ] Phase 2\n"
                       "- [~] Phase 3\n- [!] Phase 4\n- [R] Phase 5\n- [-] Phase 6\n")
        state = collect_progress.collect(self.repo, now=NOW)
        got = {p["number"]: p["state"] for p in state["phases"]}
        self.assertEqual(got, {1: "done", 2: "todo", 3: "in-progress",
                               4: "blocked", 5: "review", 6: "deferred"})


class GraphPanelTest(TempTree):

    def test_an_absent_snapshot_names_the_dispatch_rather_than_blanking(self):
        state = collect_graph.collect("~/rt-graph-snapshot.json", self.home,
                                      NOW, 86400)
        self.assertEqual(state["status"], "unavailable")
        self.assertIn("never reads the graph itself", state["reason"])
        self.assertIn("local-writer", state["refresh"])

    def test_the_absent_snapshot_reason_hides_the_home_directory(self):
        """Measured 2026-08-31 on the live /api/state: this reason named the
        snapshot's absolute path, so the account name reached the rendered page
        and every screenshot of it. The adapters redacted; the collectors did
        not, which is why the redaction is now one shared helper."""
        state = collect_graph.collect("~/rt-graph-snapshot.json", self.home,
                                      NOW, 86400)
        self.assertNotIn(str(self.home), state["reason"])
        self.assertIn("~", state["reason"])

    def test_a_snapshot_is_rendered_with_its_age(self):
        write(self.home / "rt-graph-snapshot.json", json.dumps({
            "generated": "2026-08-30T11:00:00", "nodes": 5683, "links": 7869,
            "origins": {"ast": 5683}, "file_types": {".py": 100}}))
        state = collect_graph.collect("~/rt-graph-snapshot.json", self.home,
                                      NOW, 86400)
        self.assertEqual(state["status"], "ok")
        self.assertEqual(state["nodes"], 5683)
        self.assertFalse(state["stale"])
        self.assertTrue(state["ast_only"])
        self.assertIn("why-question belongs to the vault", state["ast_only_reason"])

    def test_an_old_snapshot_is_stale_rather_than_current(self):
        path = write(self.home / "rt-graph-snapshot.json",
                     json.dumps({"generated": "x", "nodes": 1, "links": 1,
                                 "origins": {"ast": 1}, "file_types": {}}))
        import os
        old = (NOW - timedelta(days=5)).timestamp()
        os.utime(path, (old, old))
        state = collect_graph.collect("~/rt-graph-snapshot.json", self.home,
                                      NOW, 86400)
        self.assertTrue(state["stale"])
        self.assertIn("as it was, not as it is", state["reason"])

    def test_missing_fields_are_named_rather_than_rendered_as_zero(self):
        write(self.home / "rt-graph-snapshot.json", json.dumps({"nodes": 3}))
        state = collect_graph.collect("~/rt-graph-snapshot.json", self.home,
                                      NOW, 86400)
        self.assertIn("links", state["missing_fields"])
        self.assertIn("because the data is absent", state["missing_fields_reason"])

    def test_an_unparsable_snapshot_degrades_with_its_reason(self):
        write(self.home / "rt-graph-snapshot.json", "{ broken ")
        state = collect_graph.collect("~/rt-graph-snapshot.json", self.home,
                                      NOW, 86400)
        self.assertEqual(state["status"], "unavailable")
        self.assertIn("does not parse", state["reason"])


class ServicesTest(TempTree):

    def _values(self):
        """What the SERVICES section needs. mcp_timeout_s is deliberately
        absent: since 2026-08-31 MCP is its own section on its own timer, so a
        services collection that still reached for that key would be the split
        only half done."""
        return {"subprocess_timeout_s": 5,
                "outbox_root": str(self.home / "outbox"),
                "daemon_lock_path": str(self.home / "vault-daemon.lock"),
                "lock_stale_after_s": 900,
                "outbox_listed": 3,
                "lock_boot_skew_tolerance_s": 0}

    def _mcp_values(self):
        return {"mcp_timeout_s": 5}

    def test_the_reported_outbox_path_hides_the_home_directory(self):
        """The second of the two leaks measured 2026-08-31 on the live
        /api/state. The outbox necessarily lives under the home directory, so
        reporting it verbatim published the account name."""
        (self.home / "outbox" / "raw").mkdir(parents=True)
        with no_binaries():
            state = collect_services.collect(self.repo, self.home,
                                             self._values(), now=NOW)
        daemon = state["vault_daemon"]
        self.assertNotIn(str(self.home), json.dumps(state))
        self.assertTrue(daemon["outbox"].startswith("~"), daemon["outbox"])

    def test_the_services_section_never_shells_out_to_claude(self):
        """The point of the 2026-08-31 split. The services section runs on a
        60s timer; if it still invoked `claude mcp list` it would reach 28
        servers over the network on that timer, which is what made
        ttl_seconds.mcp_live dead config in the first place."""
        seen = []

        def fake_run(argv, **kwargs):
            seen.append(argv)
            return mock.Mock(returncode=0, stdout="NAME\n", stderr="")

        with mock.patch.object(collect_services.shutil, "which",
                               side_effect=lambda n: "C:/fake/%s.CMD" % n),              mock.patch.object(collect_services.subprocess, "run", fake_run):
            state = collect_services.collect(self.repo, self.home,
                                             self._values(), now=NOW)
        self.assertNotIn("mcp", state,
                         "the services section still carries the MCP roster")
        for argv in seen:
            self.assertNotIn("mcp", argv, argv)

    def test_without_claude_the_roster_falls_to_tier_two_and_says_so(self):
        write(self.repo / ".mcp.json",
              json.dumps({"mcpServers": {"alpha": {}, "beta": {}}}))
        with mock.patch.object(collect_services.shutil, "which",
                               return_value=None):
            mcp = collect_services.collect_mcp(self.repo, self.home,
                                               self._mcp_values(), now=NOW)
        self.assertEqual(mcp["tier"], 2)
        self.assertEqual(mcp["liveness"], "unavailable")
        self.assertEqual(mcp["counts"]["configured"], 2)

    def test_a_timing_out_claude_is_unavailable_never_an_empty_roster(self):
        """An empty roster reads as 'no servers configured', which is a wrong
        answer that looks like a right one (R8)."""
        import subprocess as sp
        write(self.repo / ".mcp.json", json.dumps({"mcpServers": {"alpha": {}}}))
        with mock.patch.object(collect_services.shutil, "which",
                               side_effect=lambda n: "C:/fake/%s.CMD" % n), \
             mock.patch.object(collect_services.subprocess, "run",
                               side_effect=sp.TimeoutExpired("claude", 5)):
            mcp = collect_services.collect_mcp(self.repo, self.home,
                                               self._mcp_values(), now=NOW)
        self.assertEqual(mcp["tier"], 2)
        self.assertIn("did not answer within", mcp["tier1_reason"])
        self.assertEqual(mcp["counts"]["configured"], 1)

    def test_the_binary_is_invoked_by_resolved_path_not_by_bare_name(self):
        """On Windows the launcher is claude.CMD and a bare name fails with
        [WinError 2], which silently demoted a machine that HAS claude to the
        tier-2 roster. Measured 2026-08-30."""
        seen = {}

        def fake_run(argv, **kwargs):
            seen["argv"] = argv
            return mock.Mock(returncode=0,
                             stdout="alpha: ok - ✔ Connected\n", stderr="")

        with mock.patch.object(collect_services.shutil, "which",
                               side_effect=lambda n: "C:/fake/%s.CMD" % n), \
             mock.patch.object(collect_services.subprocess, "run", fake_run):
            collect_services.collect_mcp(self.repo, self.home,
                                         self._mcp_values(), now=NOW)
        self.assertTrue(seen["argv"][0].endswith(".CMD"), seen["argv"])

    def test_the_three_live_states_are_parsed(self):
        out = ("alpha: cmd - ✔ Connected\n"
               "beta: cmd - ! Needs authentication\n"
               "gamma: cmd - ✘ Failed to connect\n")

        def fake_run(argv, **kwargs):
            if "mcp" in argv:
                return mock.Mock(returncode=0, stdout=out, stderr="")
            return mock.Mock(returncode=0, stdout="NAME\n", stderr="")

        with mock.patch.object(collect_services.shutil, "which",
                               side_effect=lambda n: "C:/fake/%s.CMD" % n), \
             mock.patch.object(collect_services.subprocess, "run", fake_run):
            mcp = collect_services.collect_mcp(self.repo, self.home,
                                               self._mcp_values(), now=NOW)
        self.assertEqual(mcp["counts"],
                         {"connected": 1, "needs-auth": 1, "failed": 1})

    def test_a_server_name_containing_colons_keeps_its_whole_name(self):
        """Measured 2026-08-31 on the rendered page: five plugin servers all
        appeared as one name, "plugin", because the parser split on the FIRST
        colon and a plugin server is named `plugin:canva:canva`. Five
        indistinguishable rows where the roster's whole job is to name each one.
        The separator is a colon followed by a SPACE, which a URL's `https://`
        does not contain."""
        out = ("plugin:canva:canva: npx thing - \u2718 Failed to connect\n"
               "plugin:linear:linear: npx thing - ! Needs authentication\n"
               "context7: https://mcp.example/mcp - \u2714 Connected\n")

        def fake_run(argv, **kwargs):
            if "mcp" in argv:
                return mock.Mock(returncode=0, stdout=out, stderr="")
            return mock.Mock(returncode=0, stdout="NAME\n", stderr="")

        with mock.patch.object(collect_services.shutil, "which",
                               side_effect=lambda n: "C:/fake/%s.CMD" % n), \
             mock.patch.object(collect_services.subprocess, "run", fake_run):
            mcp = collect_services.collect_mcp(self.repo, self.home,
                                               self._mcp_values(), now=NOW)
        names = [s["name"] for s in mcp["servers"]]
        self.assertIn("plugin:canva:canva", names)
        self.assertIn("plugin:linear:linear", names)
        self.assertIn("context7", names)
        self.assertEqual(3, len(set(names)), names)

    def test_a_leftover_lock_with_a_dead_holder_reports_not_running(self):
        """Reading a leftover lock as 'running' reports exactly backwards: a
        daemon killed mid-run leaves its singleton lock behind."""
        lock_module = mock.Mock()
        lock_module.held_by_live_holder.return_value = False
        write(self.repo / ".claude" / "skills" / "obsidian-cli" / "scripts"
              / "vault_lock.py", "def held_by_live_holder(p, s, t=0):\n    return False\n")
        (self.home / "outbox" / "raw").mkdir(parents=True)
        write(self.home / "outbox" / "raw" / "drop.md", "x")
        with no_binaries():
            state = collect_services.collect(self.repo, self.home,
                                             self._values(), now=NOW)
        daemon = state["vault_daemon"]
        self.assertFalse(daemon["running"])
        self.assertIn("nothing will consume them", daemon["alert"])

    def test_a_live_holder_reports_running_and_raises_no_alert(self):
        write(self.repo / ".claude" / "skills" / "obsidian-cli" / "scripts"
              / "vault_lock.py", "def held_by_live_holder(p, s, t=0):\n    return True\n")
        (self.home / "outbox" / "raw").mkdir(parents=True)
        write(self.home / "outbox" / "raw" / "drop.md", "x")
        with no_binaries():
            state = collect_services.collect(self.repo, self.home,
                                             self._values(), now=NOW)
        self.assertTrue(state["vault_daemon"]["running"])
        self.assertIsNone(state["vault_daemon"]["alert"])

    def test_a_missing_boot_skew_key_is_not_silently_read_as_zero(self):
        """R8/M-B from the round-4 review: collect()'s own
        config_values.get("lock_boot_skew_tolerance_s", 0.0) used to read a
        missing key as 0 silently, exactly the failure class the margin
        itself exists to prevent - a clock step read as a real reboot. Now
        a bare KeyError, which _guarded (rt_state.py) turns into an
        unavailable services panel rather than a wrong answer."""
        values = self._values()
        del values["lock_boot_skew_tolerance_s"]
        with no_binaries():
            with self.assertRaises(KeyError):
                collect_services.collect(self.repo, self.home, values, now=NOW)

    def test_the_liveness_read_carries_the_configured_boot_skew_margin(self):
        """PR #42 round-2 review (M-B, mutation-testing gap S1): dropping
        the margin from this call site survived every existing test, since
        none of them read back what argument actually reached
        held_by_live_holder - only whether it returned True or False.
        collect_services._load_module re-execs the fake module fresh on
        every call and registers it under a fixed name in sys.modules
        (collect_services.py:215), which is what lets this test read the
        SAME instance collect() just used, straight after the call."""
        write(self.repo / ".claude" / "skills" / "obsidian-cli" / "scripts"
              / "vault_lock.py",
              "calls = []\n"
              "def held_by_live_holder(p, s, t=0):\n"
              "    calls.append((p, s, t))\n"
              "    return True\n")
        values = self._values()
        values["lock_boot_skew_tolerance_s"] = 123
        with no_binaries():
            collect_services.collect(self.repo, self.home, values, now=NOW)
        spy = sys.modules["rt_observe_vault_lock"]
        self.assertEqual(spy.calls, [spy.calls[0]])
        self.assertEqual(spy.calls[0][2], 123)

    def test_the_outbox_names_what_is_waiting_and_not_only_how_much(self):
        """A count answers whether the queue is moving; the NAMES answer whether
        the note you just wrote is in it, which is what someone watching a write
        actually wants to know. Rebuilt from the filesystem on every collection,
        so a note the daemon consumes leaves the list by itself."""
        (self.home / "outbox" / "raw").mkdir(parents=True)
        write(self.home / "outbox" / "one.md", "staged note")
        write(self.home / "outbox" / "raw" / "drop.md", "a raw drop")
        with no_binaries():
            state = collect_services.collect(self.repo, self.home,
                                             self._values(), now=NOW)
        daemon = state["vault_daemon"]
        names = dict((entry["name"], entry["state"])
                     for entry in daemon["pending"])
        self.assertEqual({"one.md": "staged", "drop.md": "raw"}, names)
        self.assertEqual(2, daemon["pending_total"])
        for entry in daemon["pending"]:
            with self.subTest(entry=entry["name"]):
                self.assertIn("age_seconds", entry)

    def test_the_named_list_is_capped_while_the_total_is_not(self):
        """The list is read on hover, standing up. The count behind it is not
        capped, or a queue of forty would report as three."""
        (self.home / "outbox").mkdir(parents=True)
        for index in range(6):
            write(self.home / "outbox" / ("note%d.md" % index), "x")
        with no_binaries():
            state = collect_services.collect(self.repo, self.home,
                                             self._values(), now=NOW)
        daemon = state["vault_daemon"]
        self.assertEqual(3, len(daemon["pending"]))
        self.assertEqual(6, daemon["pending_total"])

    def test_an_empty_outbox_reports_an_empty_list_not_a_missing_one(self):
        (self.home / "outbox").mkdir(parents=True)
        with no_binaries():
            state = collect_services.collect(self.repo, self.home,
                                             self._values(), now=NOW)
        self.assertEqual([], state["vault_daemon"]["pending"])
        self.assertEqual(0, state["vault_daemon"]["pending_total"])

    def test_an_absent_vault_lock_module_says_so_rather_than_guessing(self):
        with no_binaries():
            state = collect_services.collect(self.repo, self.home,
                                             self._values(), now=NOW)
        daemon = state["vault_daemon"]
        self.assertIsNone(daemon["running"])
        self.assertIn("does NOT mean a daemon is running", daemon["reason"])

    def test_ollama_absent_is_stated_rather_than_reported_as_zero_models(self):
        with mock.patch.object(collect_services.shutil, "which",
                               return_value=None):
            state = collect_services.collect(self.repo, self.home,
                                             self._values(), now=NOW)
        self.assertEqual(state["local_models"]["status"], "unavailable")
        self.assertIn("not on PATH", state["local_models"]["reason"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
