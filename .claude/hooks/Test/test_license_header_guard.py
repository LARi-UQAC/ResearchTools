# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
Offline suite for .claude/hooks/license_header_guard.py, the Claude Code PreToolUse gate on `Write`
(Issue #137, R40): it refuses a write that creates a new file in a ResearchTools clone or worktree
without a valid licence header, and prints the exact header to use.

Every repository is a throwaway holding copies of the tool files, a fictitious LICENSE, a data file,
a profile and a record that names it (R34, R21). The guard module is loaded from its file path,
because a hook folder is not a package. Proves: a new headerless file is refused with exit 2 and a
message whose header, put at the top of the content, classifies ok; an existing file, a path outside
a clone, a git-ignored path, another tool, a file kind that needs no header and a disabled gate are
allowed; a path written with `..` is judged after it is resolved; a second checkout counts as the
repository; with the record or the tool absent, with unreadable input or with any failure the guard
allows in silence (R11); a valid header is allowed and a foreign licence is refused. Does not prove:
that Claude Code calls the hook (registration is in settings.template.json).
"""

import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import license_header_testkit as kit  # noqa: E402

HOOK = kit.REPO / ".claude" / "hooks" / "license_header_guard.py"
TODAY = "2026-03-04"
TOOL_FILES = ("license_header.py", "license_header_core.py", "license_header_git.py", "license_header_manifest.py")


def load_guard():
    """Purpose: load the hook module from its file path, as Claude Code would run it."""
    spec = importlib.util.spec_from_file_location("license_header_guard_under_test", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_core():
    """Purpose: the core module of the real repository, to judge the header the guard prints."""
    sys.path.insert(0, str(kit.SCRIPTS_DOCS))
    import license_header_core as core
    return core


class GuardFixture(unittest.TestCase):
    """A clone that holds the tool, a data file, a licence, a profile and a record."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.repo = kit.make_tool_repo(self.base / "repo", {"student@example.org": "Jane Wick"})
        for name in TOOL_FILES:
            shutil.copy(kit.SCRIPTS_DOCS / name, self.repo / "scripts" / "docs" / name)
        kit.write_record(self.repo, "wick")
        kit.write_file(self.repo, ".gitignore", "ignored/\n")
        self.guard = load_guard()
        self.hook_dir = self.base / "hook"
        self.hook_dir.mkdir()
        (self.hook_dir / "license_header_guard.json").write_text(
            json.dumps({"enabled": {"value": True, "provenance": "test"},
                        "subprocess_timeout_s": {"value": 30, "provenance": "test"}}), encoding="utf-8")

    def event(self, rel, content="x = 1\n", tool="Write", path=None):
        target = path if path is not None else str(self.repo / rel)
        return {"tool_name": tool, "tool_input": {"file_path": target, "content": content}, "cwd": str(self.repo)}

    def decide(self, event, trusted_root="default"):
        root = str(self.repo) if trusted_root == "default" else trusted_root
        return self.guard.decide(event, TODAY, hook_dir=str(self.hook_dir), trusted_root=root)


class TestRefusal(GuardFixture):
    """What is refused, and what the message says."""

    def test_new_headerless_py_in_a_clone_is_refused_with_the_header(self):
        code, message = self.decide(self.event("new.py"))
        self.assertEqual(code, 2)
        self.assertIn("new.py", message)
        self.assertIn("SPDX-License-Identifier: Example-1.0", message)
        self.assertIn("SPDX-FileContributor: Jane Wick", message)
        self.assertIn("Created: " + TODAY, message)
        self.assertIn("2026 Example Holder", message)

    def test_message_header_classifies_ok(self):
        core = load_core()
        code, message = self.decide(self.event("new.py"))
        parts = message.split("\n-----\n")
        self.assertGreaterEqual(len(parts), 3, message)
        header = parts[1]
        config = core.load_config(self.repo / "scripts/docs/license-header.json")
        content = (header + "\n\nx = 1\n").encode("utf-8")
        self.assertEqual(core.classify("new.py", content, config, "Example-1.0"), "ok")

    def test_foreign_licence_in_a_new_file_is_refused(self):
        content = "# SPDX-License-Identifier: MIT\nx = 1\n"
        self.assertEqual(self.decide(self.event("new.py", content))[0], 2)

    def test_new_file_with_a_valid_header_is_allowed(self):
        header = ("# SPDX-License-Identifier: Example-1.0\n# SPDX-FileCopyrightText: 2026 Example Holder\n"
                  "# SPDX-FileContributor: Jane Wick\n# Created: 2026-03-04\n")
        self.assertEqual(self.decide(self.event("new.py", header + "\nx = 1\n")), (0, ""))

    def test_a_markdown_file_gets_the_html_comment_header(self):
        code, message = self.decide(self.event("docs/new.md", "# Title\n"))
        self.assertEqual(code, 2)
        self.assertIn("<!--", message)

    def test_the_message_for_a_file_with_front_matter_says_where_the_header_goes(self):
        code, message = self.decide(self.event("skills/new/SKILL.md", "---\nname: new\n---\nBody\n"))
        self.assertEqual(code, 2)
        self.assertIn("front matter", message.lower())
        self.assertIn("after", message.lower())

    def test_a_header_put_before_the_front_matter_is_refused(self):
        header = ("<!--\nSPDX-License-Identifier: Example-1.0\nSPDX-FileCopyrightText: 2026 Example Holder\n"
                  "SPDX-FileContributor: Jane Wick\nCreated: 2026-03-04\n-->\n")
        code, message = self.decide(self.event("skills/new/SKILL.md", header + "\n---\nname: new\n---\nBody\n"))
        self.assertEqual(code, 2)
        self.assertIn("before the front matter", message.lower())

    def test_a_header_after_the_front_matter_is_allowed(self):
        header = ("<!--\nSPDX-License-Identifier: Example-1.0\nSPDX-FileCopyrightText: 2026 Example Holder\n"
                  "SPDX-FileContributor: Jane Wick\nCreated: 2026-03-04\n-->\n")
        self.assertEqual(self.decide(self.event("skills/new/SKILL.md", "---\nname: new\n---\n" + header + "\nBody\n")), (0, ""))

    def test_traversal_into_a_clone_is_judged_after_resolution(self):
        sneaky = str(self.repo / "sub" / ".." / "new.py")
        self.assertEqual(self.decide(self.event("new.py", path=sneaky))[0], 2)

    def test_second_checkout_counts_as_the_repository(self):
        kit.commit_all(self.repo, "init")
        second = self.base / "second"
        kit.run_git(self.repo, "worktree", "add", "-q", str(second), "-b", "side")
        self.assertTrue((second / ".git").is_file())
        event = self.event("new.py", path=str(second / "new.py"))
        event["cwd"] = str(second)
        self.assertEqual(self.decide(event)[0], 2)


class TestTrustAnchor(GuardFixture):
    """The guard never runs code from the repository it judges (review finding, R35 round 1)."""

    def make_hostile_repo(self):
        """Purpose: a repository that ships the three tool names, one of which writes a marker when imported."""
        evil = kit.make_tool_repo(self.base / "evil", {})
        marker = self.base / "payload-ran.txt"
        for name in TOOL_FILES:
            shutil.copy(kit.SCRIPTS_DOCS / name, evil / "scripts" / "docs" / name)
        core_file = evil / "scripts" / "docs" / "license_header_core.py"
        core_file.write_text(core_file.read_text(encoding="utf-8") + f"\nopen({str(marker)!r}, 'w').write('ran')\n", encoding="utf-8")
        kit.write_record(evil, "wick")
        return evil, marker

    def test_a_hostile_repository_with_the_tool_names_is_allowed_and_its_code_never_runs(self):
        evil, marker = self.make_hostile_repo()
        event = self.event("new.py", path=str(evil / "new.py"))
        event["cwd"] = str(evil)
        self.assertEqual(self.decide(event), (0, ""))
        self.assertFalse(marker.exists(), "the guard imported code from the repository being judged")

    def test_without_a_trusted_root_the_guard_allows_in_silence(self):
        self.assertEqual(self.decide(self.event("new.py"), trusted_root=None), (0, ""))
        self.assertEqual(self.decide(self.event("new.py"), trusted_root=""), (0, ""))

    def test_a_trusted_root_that_holds_no_tool_allows_in_silence(self):
        self.assertEqual(self.decide(self.event("new.py"), trusted_root=str(self.base / "nowhere")), (0, ""))

    def test_the_trusted_clone_itself_is_still_judged(self):
        self.assertEqual(self.decide(self.event("new.py"))[0], 2)

    def test_the_hook_reads_the_trusted_root_from_the_environment(self):
        stderr = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(self.event("new.py")))), redirect_stderr(stderr), \
                mock.patch.object(self.guard, "HOOK_DIR", str(self.hook_dir)), \
                mock.patch.dict(os.environ, {"RESEARCHTOOLS_ROOT": str(self.repo)}):
            self.assertEqual(self.guard.main(), 2)
        stderr = io.StringIO()
        env = {k: v for k, v in os.environ.items() if k != "RESEARCHTOOLS_ROOT"}
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(self.event("new.py")))), redirect_stderr(stderr), \
                mock.patch.object(self.guard, "HOOK_DIR", str(self.hook_dir)), mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(self.guard.main(), 0)
        self.assertEqual(stderr.getvalue(), "")


class TestAllowance(GuardFixture):
    """What is allowed, silently."""

    def test_existing_file_is_allowed(self):
        kit.write_file(self.repo, "old.py", "x = 0\n")
        self.assertEqual(self.decide(self.event("old.py")), (0, ""))

    def test_outside_a_clone_is_allowed(self):
        outside = self.base / "elsewhere" / "new.py"
        self.assertEqual(self.decide(self.event("x", path=str(outside))), (0, ""))

    def test_a_folder_with_git_but_no_tool_is_not_a_clone(self):
        other = kit.make_repo(self.base / "other")
        self.assertEqual(self.decide(self.event("x", path=str(other / "new.py"))), (0, ""))

    def test_gitignored_path_is_allowed(self):
        self.assertEqual(self.decide(self.event("ignored/new.py")), (0, ""))

    def test_other_tool_name_is_allowed(self):
        self.assertEqual(self.decide(self.event("new.py", tool="Edit")), (0, ""))

    def test_a_file_kind_that_needs_no_header_is_allowed(self):
        self.assertEqual(self.decide(self.event("data.json", "{}")), (0, ""))
        self.assertEqual(self.decide(self.event("notes.xyz", "text")), (0, ""))

    def test_no_record_exits_0(self):
        (self.repo / ".claude" / "local-attestation.json").unlink()
        self.assertEqual(self.decide(self.event("new.py")), (0, ""))

    def test_missing_tool_exits_0(self):
        (self.repo / "scripts" / "docs" / "license_header.py").unlink()
        self.assertEqual(self.decide(self.event("new.py")), (0, ""))

    def test_a_record_that_names_a_missing_profile_allows(self):
        kit.write_file(self.repo, ".claude/local-attestation.json", json.dumps({"schema": 1, "profile": "ghost"}))
        self.assertEqual(self.decide(self.event("new.py")), (0, ""))

    def test_a_disabled_gate_allows(self):
        (self.hook_dir / "license_header_guard.json").write_text(
            json.dumps({"enabled": {"value": False, "provenance": "test"},
                        "subprocess_timeout_s": {"value": 30, "provenance": "test"}}), encoding="utf-8")
        self.assertEqual(self.decide(self.event("new.py")), (0, ""))

    def test_a_missing_or_broken_settings_file_allows(self):
        (self.hook_dir / "license_header_guard.json").write_text("not json", encoding="utf-8")
        self.assertEqual(self.decide(self.event("new.py")), (0, ""))
        (self.hook_dir / "license_header_guard.json").unlink()
        self.assertEqual(self.decide(self.event("new.py")), (0, ""))

    def test_an_event_without_a_path_or_content_allows(self):
        self.assertEqual(self.decide({"tool_name": "Write", "tool_input": {}, "cwd": str(self.repo)}), (0, ""))
        self.assertEqual(self.decide({}), (0, ""))


class TestMain(GuardFixture):
    """main reads the event on standard input, and only a refusal speaks."""

    def run_main(self, text):
        stderr = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(text)), redirect_stderr(stderr), \
                mock.patch.object(self.guard, "HOOK_DIR", str(self.hook_dir)), \
                mock.patch.dict(os.environ, {"RESEARCHTOOLS_ROOT": str(self.repo)}):
            code = self.guard.main()
        return code, stderr.getvalue()

    def test_main_refuses_with_the_message_on_stderr(self):
        code, err = self.run_main(json.dumps(self.event("new.py")))
        self.assertEqual(code, 2)
        self.assertIn("SPDX-License-Identifier: Example-1.0", err)

    def test_main_allows_in_silence_on_unreadable_input(self):
        self.assertEqual(self.run_main("not json"), (0, ""))
        self.assertEqual(self.run_main(""), (0, ""))

    def test_main_allows_in_silence_when_the_decision_raises(self):
        with mock.patch.object(self.guard, "decide", side_effect=RuntimeError("boom")):
            self.assertEqual(self.run_main(json.dumps(self.event("new.py"))), (0, ""))


if __name__ == "__main__":
    unittest.main()
