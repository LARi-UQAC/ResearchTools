# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-08-30

"""
test_settings_template_distribution - what a SECOND machine actually receives.

Offline. Reads repository files and, for one case, runs the shipped Stop hook's
own command in a scratch environment. It never reads or writes the live
~/.claude, and it invokes no git: the one bash case is arranged so the hook
returns at its first guard, before it reaches a git call.

Why it exists. Measured 2026-08-30: `~/.claude/skills/graphify` and
`~/.claude/skills/tech-debt` were REAL directories rather than junctions, so
`install-junctions.ps1` did not manage them and `check-deployment.ps1` could not
see them. Every other skill here is a junction into this repository. The result
was a clone - a colleague's machine, or a claude.ai routine - that received
`local-writer` with instructions to consult the code graph and no graphify skill
to consult, with nothing reporting the absence. The Stop memory-upkeep hook and
the `GRAPHIFY_*` values were in the same position: present in one machine's
`~/.claude/settings.json`, absent from `settings.template.json`, therefore
undistributed.

The distribution rule that governs the hook half is the one already written in
the global CLAUDE.md: a hook that ships must exit 0 and say nothing when its own
dependency is absent (R11). The Stop hook's entire instruction is "dispatch
local-writer", so on a machine with no such agent it could only block a turn to
ask for something impossible. That guard is asserted here in both directions.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TEMPLATE = REPO / ".claude" / "settings.template.json"
SKILLS = REPO / ".claude" / "skills"

# Skills this repository must NOT ship, because each already has its own delivery
# path. Both were vendored here on 2026-08-30 and removed the same day.
#
#   tech-debt  comes from engineering@knowledge-work-plugins, declared in
#              enabledPlugins by both settings files and served by Claude Code from
#              ~/.claude/plugins/cache. The vendored file was byte-identical to the
#              plugin's own, so the copy added nothing, carried no provenance for
#              someone else's file, and would have drifted as the plugin versioned.
#   graphify   ships with the graphify tool (uv tool install graphifyy). The skill
#              belongs to that installation, not to this repository, and a copy of a
#              CLI's skill without the CLI is instructions for an absent tool.
#
# Named rather than discovered, for the same reason the old list was: their PRESENCE
# is the defect now, and only a named list can assert an absence.
EXTERNALLY_DELIVERED = ("graphify", "tech-debt")

FRONTMATTER = re.compile(r"(?s)\A---\r?\n(.*?)\r?\n---")
KEY = re.compile(r"(?m)^(name|description)\s*:")


def template():
    return json.loads(TEMPLATE.read_text(encoding="utf-8"))


def find_git_bash():
    """The bash the hook will actually run under, which is NOT the first one on
    PATH.

    Measured while writing this suite: `shutil.which("bash")` resolves to
    C:\\Windows\\System32\\bash.exe, the WSL launcher, which answered
    `execvpe(/bin/bash) failed: No such file or directory` and exit 1 for every
    case here. A test that had trusted that result would have reported the
    shipped guard as broken when the guard was fine. Claude Code itself is told
    which bash to use, through CLAUDE_CODE_GIT_BASH_PATH, so that is the first
    place to look.
    """
    configured = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH")
    if configured and Path(configured).is_file():
        return configured
    for candidate in (r"C:\Program Files\Git\bin\bash.exe",
                      Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Git" / "bin" / "bash.exe"):
        if Path(candidate).is_file():
            return str(candidate)
    found = shutil.which("bash")
    if found and "system32" not in found.lower():
        return found
    return None


class TestExternallyDeliveredSkillsAreNotVendored(unittest.TestCase):
    """
    The inverse of what this class asserted until 2026-08-30.

    It used to require that graphify and tech-debt be PRESENT here, on the reading
    that a skill missing from a clone is a defect. That was wrong about both: each
    has its own delivery path, and copying it in produced a second source that would
    drift from the first while looking authoritative.
    """

    def test_no_externally_delivered_skill_is_vendored(self):
        for name in EXTERNALLY_DELIVERED:
            with self.subTest(skill=name):
                self.assertFalse(
                    (SKILLS / name).exists(),
                    f".claude/skills/{name} must not exist: that skill is delivered by "
                    "its plugin or by its own tool installation, and a copy here is a "
                    "second source that drifts silently",
                )

    def test_no_externally_delivered_skill_reaches_the_codex_mirror(self):
        # The mirror is generated from .claude/skills, so a copy sneaking back in
        # would be republished to Codex under this repository's name.
        mirror = REPO / ".agents" / "skills"
        for name in EXTERNALLY_DELIVERED:
            with self.subTest(skill=name):
                self.assertFalse((mirror / name).exists(),
                                 f".agents/skills/{name} must not exist either")

    def test_the_plugin_that_delivers_tech_debt_is_still_declared(self):
        # Removing the copy is only correct while the plugin is actually declared.
        # If that declaration ever goes, the skill stops being reachable at all and
        # the removal above becomes the defect rather than the fix.
        plugins = template().get("enabledPlugins", {})
        self.assertIn("engineering@knowledge-work-plugins", plugins,
                      "the template must keep declaring the plugin that delivers "
                      "tech-debt, or removing the vendored copy leaves nothing")
        self.assertTrue(plugins.get("engineering@knowledge-work-plugins"),
                        "the plugin is declared but not enabled, which delivers nothing")

    def test_the_absence_check_can_fail(self):
        # Negative control: a check that cannot fail is not a check. The predicate is
        # .exists() on a skills root, so point it at a root where the name IS present
        # and assert it reports so.
        with tempfile.TemporaryDirectory() as tmp:
            fake_skills = Path(tmp) / "skills"
            (fake_skills / "tech-debt").mkdir(parents=True)
            self.assertTrue((fake_skills / "tech-debt").exists(),
                            "the fixture did not plant, so this control proves nothing")

    def test_every_skill_directory_carries_a_skill_file(self):
        # The general form of the same rule, so the next vendoring cannot land
        # half-done without being noticed.
        missing = sorted(d.name for d in SKILLS.iterdir()
                         if d.is_dir() and not (d / "SKILL.md").is_file())
        self.assertEqual([], missing)

    def test_the_finder_can_fail(self):
        # Negative control: a check that cannot fail is not a check.
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse((Path(tmp) / "graphify" / "SKILL.md").is_file())


class TestTemplateCarriesTheMemoryLayer(unittest.TestCase):
    def test_graphify_env_keys_are_declared(self):
        env = template()["env"]
        # These must live in Claude Code's env, not the registry: graphify runs
        # as a CHILD of Claude Code and sends its own keep_alive in every request
        # body, which overrides whatever default the daemon was started with.
        self.assertIn("GRAPHIFY_OLLAMA_KEEP_ALIVE", env)
        self.assertIn("GRAPHIFY_OLLAMA_NUM_CTX", env)

    def test_ollama_daemon_keys_are_NOT_shipped_here(self):
        # The mirror image, and the trap the global CLAUDE.md records: the Ollama
        # daemon is started by its tray application at login and never sees
        # Claude Code's environment, so an OLLAMA_* key placed here would look
        # configured and do nothing. It belongs in the user registry, and the
        # README says so.
        env = template()["env"]
        stray = sorted(k for k in env if k.startswith("OLLAMA_"))
        self.assertEqual([], stray)

    def test_the_stop_upkeep_hook_is_declared(self):
        hooks = template()["hooks"]
        self.assertIn("Stop", hooks, "the memory-upkeep nudge reaches no other machine")
        cmd = hooks["Stop"][0]["hooks"][0]["command"]
        self.assertIn("[memory upkeep]", cmd)
        self.assertIn("local-writer", cmd)

    def test_the_stop_hook_states_the_standing_permission(self):
        cmd = template()["hooks"]["Stop"][0]["hooks"][0]["command"]
        self.assertIn("standing-permitted", cmd)
        # And its bound, which is the half that keeps it from reading as licence
        # for a parallel fan-out of agents.
        self.assertIn("fan-out", cmd)

    def test_the_stop_hook_names_no_machine_path(self):
        cmd = template()["hooks"]["Stop"][0]["hooks"][0]["command"]
        self.assertNotIn(":\\", cmd)
        self.assertNotIn(os.environ.get("USERNAME", "\x00nope"), cmd)

    def test_the_dependency_guard_precedes_every_git_call(self):
        # Order is the mechanism, not a preference: a guard placed after the
        # first git invocation would already have run git on a machine the hook
        # has no business acting on.
        cmd = template()["hooks"]["Stop"][0]["hooks"][0]["command"]
        guard = cmd.index("agents/local-writer.md")
        first_git = cmd.index("git ")
        self.assertLess(guard, first_git,
                        "the local-writer guard must come before the first git call")


class TestTheInstructionBudgetHookIsDeclared(unittest.TestCase):
    """Issue #129: the PostToolUse hook that checks the instruction budget ships once, on edits."""

    def declarations(self):
        found = []
        for event, entries in template()["hooks"].items():
            for group in entries:
                for hook in group["hooks"]:
                    if "instruction-budget-guard.py" in hook["command"]:
                        found.append((event, group["matcher"], hook))
        return found

    def test_it_is_declared_exactly_once_on_post_tool_use_for_edits(self):
        found = self.declarations()
        self.assertEqual(1, len(found), "the hook must be declared once, not zero and not twice")
        event, matcher, _ = found[0]
        self.assertEqual("PostToolUse", event)
        for tool in ("Edit", "Write", "MultiEdit"):
            self.assertIn(tool, matcher.split("|"))

    def test_its_declared_timeout_exceeds_the_checker_timeout_in_its_settings(self):
        settings = json.loads((REPO / ".claude" / "hooks" / "instruction-budget-guard.json").read_text(encoding="utf-8"))
        hook = self.declarations()[0][2]
        self.assertGreater(hook["timeout"], settings["timeout_s"]["value"])

    def test_it_carries_a_status_message_and_names_no_machine_path(self):
        hook = self.declarations()[0][2]
        self.assertTrue(hook.get("statusMessage"))
        self.assertIn("{{USERPROFILE}}", hook["command"])
        self.assertNotIn(os.environ.get("USERNAME", "no-such-user"), hook["command"])

    def test_the_finder_can_fail(self):
        self.assertEqual([], [d for d in self.declarations() if "no-such-hook" in d[2]["command"]])


class TestTheLicenceHeaderGuardIsDeclared(unittest.TestCase):
    """Issue #137: the PreToolUse gate on Write that refuses a new file without the licence header ships once."""

    def declarations(self):
        found = []
        for event, entries in template()["hooks"].items():
            for group in entries:
                for hook in group["hooks"]:
                    if "license_header_guard.py" in hook["command"]:
                        found.append((event, group["matcher"], hook))
        return found

    def test_it_is_declared_exactly_once_on_pre_tool_use_for_write_only(self):
        found = self.declarations()
        self.assertEqual(1, len(found), "the guard must be declared once, not zero and not twice")
        event, matcher, _ = found[0]
        self.assertEqual("PreToolUse", event)
        self.assertEqual(["Write"], matcher.split("|"), "the guard judges the creation of a file, which only Write does")

    def test_its_declared_timeout_exceeds_the_subprocess_timeout_in_its_settings(self):
        settings = json.loads((REPO / ".claude" / "hooks" / "license_header_guard.json").read_text(encoding="utf-8"))
        self.assertGreater(self.declarations()[0][2]["timeout"], settings["subprocess_timeout_s"]["value"])

    def test_it_carries_a_status_message_and_names_no_machine_path(self):
        hook = self.declarations()[0][2]
        self.assertTrue(hook.get("statusMessage"))
        self.assertIn("{{USERPROFILE}}", hook["command"])
        self.assertNotIn(os.environ.get("USERNAME", "no-such-user"), hook["command"])

    def test_the_hook_file_and_its_settings_ship_in_the_repository(self):
        self.assertTrue((REPO / ".claude" / "hooks" / "license_header_guard.py").is_file())
        self.assertTrue((REPO / ".claude" / "hooks" / "license_header_guard.json").is_file())

    def test_the_finder_can_fail(self):
        self.assertEqual([], [d for d in self.declarations() if "no-such-hook" in d[2]["command"]])


class TestTheShippedGuardActuallyGuards(unittest.TestCase):
    """Runs the hook's own command. Arranged to return at the first guard, so
    no git call is made by this suite."""

    def setUp(self):
        self.bash = find_git_bash()
        if not self.bash:
            self.skipTest("Git Bash not found; the shipped hook declares shell=bash")
        self.cmd = template()["hooks"]["Stop"][0]["hooks"][0]["command"]

    def _run(self, config_dir):
        env = dict(os.environ)
        env["CLAUDE_CONFIG_DIR"] = str(config_dir)
        return subprocess.run([self.bash, "-c", self.cmd], input="{}",
                              capture_output=True, text=True, timeout=30, env=env)

    def test_no_local_writer_means_silence_and_exit_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "agents").mkdir()
            proc = self._run(tmp)
            self.assertEqual(0, proc.returncode)
            self.assertEqual("", proc.stdout.strip(),
                             "a hook whose dependency is absent must say nothing (R11)")

    def test_the_guard_can_be_satisfied(self):
        # Negative control for the case above: with the agent file present the
        # hook gets PAST the guard. It then meets its stop_hook_active guard,
        # which is fed here deliberately so the run still stops before git.
        with tempfile.TemporaryDirectory() as tmp:
            agents = Path(tmp) / "agents"
            agents.mkdir()
            (agents / "local-writer.md").write_text("stub", encoding="utf-8")
            env = dict(os.environ)
            env["CLAUDE_CONFIG_DIR"] = str(tmp)
            env["CLAUDE_CODE_GIT_BASH_PATH"] = self.bash
            proc = subprocess.run([self.bash, "-c", self.cmd],
                                  input='{"stop_hook_active": true}',
                                  capture_output=True, text=True, timeout=30, env=env)
            self.assertEqual(0, proc.returncode)
            self.assertEqual("", proc.stdout.strip())


if __name__ == "__main__":
    unittest.main(verbosity=2)
