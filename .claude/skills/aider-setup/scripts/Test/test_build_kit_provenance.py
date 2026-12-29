# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
Offline suite for .claude/skills/aider-setup/scripts/build/kit_provenance.py, the step of the kit
build that writes provenance.json into the assembled kit and declares it (Issue #137).

build_kit.py runs the whole build when it is loaded, so the provenance step lives in its own module
and build_kit.py calls it once; this suite loads only that module. Every repository and kit is a
throwaway with fixed dates and fictitious identities (R34, R21). Proves: provenance.json is written
at the kit root and listed in the declaration (publish_kit.ps1 refuses an undeclared file), entries
are keyed by kit path, a copied file carries its dates and contributors, a generated file (no source
in the repository) carries licence and holder only, no e-mail address reaches the file, and a
declared kit file with no entry is impossible. Does not prove: the whole build.
"""

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO / ".claude" / "hooks" / "Test"))
sys.path.insert(0, str(REPO / ".claude" / "skills" / "aider-setup" / "scripts" / "build"))
import license_header_testkit as kit  # noqa: E402
import kit_manifest  # noqa: E402
import kit_provenance  # noqa: E402


class ProvenanceFixture(unittest.TestCase):
    """A repository with one committed source, a profile, and an assembled kit folder."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.repo = kit.make_tool_repo(self.base / "repo", {})
        for name in ("license_header_core.py", "license_header_git.py", "license_header_manifest.py"):
            shutil.copy(kit.SCRIPTS_DOCS / name, self.repo / "scripts" / "docs" / name)
        kit.write_file(self.repo, "skill/tool.py", "x = 1\n")
        kit.write_file(self.repo, "profiles/wick.yaml",
                       'name: wick\nauthor:\n  name: Jane Wick\n  email: student@example.org\n  orcid: "0000-0002-1825-0097"\n')
        kit.commit_all(self.repo, "add", date=kit.FIRST_DATE)
        self.out = self.base / "kit"
        self.out.mkdir()
        (self.out / "tool.py").write_text("x = 1\n", encoding="utf-8")
        (self.out / "generated.md").write_text("made by the build\n", encoding="utf-8")
        self.sources = [("skill/tool.py", "tool.py")]
        self.declared = {"tool.py", "generated.md"}

    def write(self):
        return kit_provenance.write_provenance(self.out, self.sources, self.declared, self.repo)


class TestDriverPartsShipped(unittest.TestCase):
    """Every file the driver loads from beside itself is in the kit and in its installer."""

    SCRIPTS = REPO / ".claude" / "skills" / "aider-setup" / "scripts"

    def parts(self):
        """The names the driver and its loaded parts join to their own folder, watchdog program apart."""
        found = set()
        for name in ("aider-plan.ps1", "aider-speed.ps1", "aider-attempts.ps1", "aider-keep-loaded.ps1"):
            text = (self.SCRIPTS / name).read_text(encoding="utf-8")
            found |= set(re.findall(r'Join-Path \$PSScriptRoot "([^"]+)"', text))
        return {("aider-fast/sitecustomize.py" if n == "aider-fast" else n) for n in found}

    def missing_from(self, script, separator):
        text = (self.SCRIPTS / "build" / script).read_text(encoding="utf-8")
        return sorted(n for n in self.parts() if '"bin%s%s"' % (separator, n.replace("/", separator)) not in text)

    def test_the_build_ships_every_part_the_driver_loads(self):
        self.assertIn("aider-speed.ps1", self.parts())
        self.assertEqual(self.missing_from("build_kit.py", "/"), [])

    def test_the_installer_writes_every_part_the_driver_loads(self):
        self.assertEqual(self.missing_from("patch_setup.py", "\\"), [])


class TestDocumentsWithoutHeader(unittest.TestCase):
    """A document a model reads leaves the build without its header; code keeps it."""

    def test_only_the_documents_of_the_models_lose_the_header(self):
        comment = "<!--\nSPDX-License-Identifier: X\n-->\n\n"
        for rel in ("config/conventions.md", "config/rules.md", "config/skills/a/SKILL.md",
                    "examples/robot-planner-plans/plan1.md"):
            self.assertEqual("# T\n", kit_provenance.without_header(rel, comment + "# T\n"), rel)
        for rel, text in (("bin/a.py", "# SPDX-License-Identifier: X\nx = 1\n"),
                          ("MANUAL.md", comment + "# T\n"), ("config/skills.json", "{}")):
            self.assertEqual(text, kit_provenance.without_header(rel, text), rel)


class TestWriteProvenance(ProvenanceFixture):
    """The file, its declaration and its content."""

    def test_provenance_file_is_written_and_declared(self):
        path = self.write()
        self.assertEqual(path, self.out / "provenance.json")
        self.assertTrue(path.is_file())
        declared = kit_manifest.manifest_path(self.out).read_text(encoding="utf-8").split()
        self.assertIn("provenance.json", declared)

    def test_provenance_has_no_at_sign(self):
        self.assertNotIn("@", self.write().read_text(encoding="utf-8"))

    def test_entries_are_keyed_by_kit_path_and_carry_dates_and_contributors(self):
        data = json.loads(self.write().read_text(encoding="utf-8"))
        entry = {f["path"]: f for f in data["files"]}["tool.py"]
        self.assertEqual(entry["created"], "1999-01-15")
        self.assertEqual(entry["contributors"][0]["name"], "Jane Wick")
        self.assertEqual(entry["contributors"][0]["orcid"], "0000-0002-1825-0097")
        self.assertEqual(entry["licence"], "Example-1.0")

    def test_generated_file_gets_licence_and_holder_only(self):
        data = json.loads(self.write().read_text(encoding="utf-8"))
        entry = {f["path"]: f for f in data["files"]}["generated.md"]
        self.assertEqual(entry, {"path": "generated.md", "licence": "Example-1.0", "holder": "Example Holder"})

    def test_every_declared_file_has_an_entry_and_the_order_is_fixed(self):
        data = json.loads(self.write().read_text(encoding="utf-8"))
        paths = [f["path"] for f in data["files"]]
        self.assertEqual(paths, sorted(self.declared | {"provenance.json"}), "the file lists itself too, so verify() sees it complete")
        first = self.write().read_bytes()
        self.assertEqual(first, self.write().read_bytes())

    def test_backslash_declared_paths_are_normalised(self):
        self.declared = {"sub\\file.md", "tool.py"}
        data = json.loads(self.write().read_text(encoding="utf-8"))
        self.assertIn("sub/file.md", [f["path"] for f in data["files"]])

    def test_a_source_that_is_not_in_the_repository_is_an_error(self):
        self.sources = [("skill/absent.py", "tool.py")]
        with self.assertRaises(ValueError) as ctx:
            self.write()
        self.assertIn("absent.py", str(ctx.exception))


class TestRefreshAfterTheLaterBuildSteps(ProvenanceFixture):
    """finish_kit.py, newproject_ps1.py and patch_setup.py declare files after build_kit.py (review finding)."""

    def test_a_file_declared_after_the_first_write_gets_an_entry_on_refresh(self):
        kit_provenance.save_sources(self.out, self.sources)
        self.write()
        (self.out / "new-project.ps1").write_text("later step\n", encoding="utf-8")
        kit_manifest.declare(self.out, ["new-project.ps1"])
        kit_provenance.refresh(self.out, self.repo)
        data = json.loads((self.out / "provenance.json").read_text(encoding="utf-8"))
        entries = {f["path"]: f for f in data["files"]}
        self.assertEqual(entries["new-project.ps1"], {"path": "new-project.ps1", "licence": "Example-1.0", "holder": "Example Holder"})
        self.assertEqual(entries["tool.py"]["created"], "1999-01-15", "a copied file lost its history on refresh")
        self.assertIn("provenance.json", entries)

    def test_verify_names_a_declared_file_without_an_entry(self):
        self.write()
        kit_manifest.declare(self.out, ["late.md"])
        self.assertEqual(kit_provenance.verify(self.out), ["late.md"])
        kit_provenance.refresh(self.out, self.repo)
        self.assertEqual(kit_provenance.verify(self.out), [])

    def test_the_command_line_refuses_an_incomplete_file_and_repairs_it(self):
        self.write()
        kit_manifest.declare(self.out, ["late.md"])
        self.assertEqual(kit_provenance.main([str(self.out), "--verify"]), 2)
        self.assertEqual(kit_provenance.main([str(self.out), "--repo-root", str(self.repo)]), 0)
        self.assertEqual(kit_provenance.main([str(self.out), "--verify"]), 0)

    def test_refresh_without_the_sources_file_still_covers_every_declared_file(self):
        kit_manifest.declare(self.out, ["tool.py", "generated.md"])
        kit_provenance.refresh(self.out, self.repo)
        self.assertEqual(kit_provenance.verify(self.out), [])


if __name__ == "__main__":
    unittest.main()
