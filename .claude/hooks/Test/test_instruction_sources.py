# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-09

"""
Offline suite for the single-source helper (`_instruction_sources.py`) and for the real instruction
files it describes (Issue #129).

Why it exists. The contract (R35, R36, R38, R39, "Improving ResearchTools", the routing table) used to
be written in two to four files, and 18 tests pinned each copy, so trimming one copy broke tests that
asserted the others. The topics now have ONE owner file listed in `instruction-sources.json`, the
other files carry a pointer, and the tests assert exactly that: the owner holds the load-bearing
phrases, each pointer file names its owner, and a phrase marked unique appears in no other loaded
file. The generated copy in `CLAUDE.template.md` is not searched: it is the owner's text spliced by
`scripts/lib/rt-contract.ps1` and is checked by `scripts/test/verify-rt-contract.ps1`.

Proves: the helper's three assertions on fixtures, each with a negative control (R20), a missing
provenance or topic named, and the real repository against its data file. Does not prove that a model
obeys the rules; only that they are written once and pointed at.
"""

import importlib.util
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]


def load_helper():
    """
    --------------------------------------------------------------------------
    Purpose:
        Import _instruction_sources.py by path (an underscore module is not discovered as a suite).

    Inputs:
        None

    Outputs:
        module: the loaded helper.
    --------------------------------------------------------------------------
    """
    spec = importlib.util.spec_from_file_location("instruction_sources_under_test", HERE / "_instruction_sources.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


HELPER = load_helper()


def fixture_repo(testcase, owner_text, other_text, topics=None, provenance="fixture, 2026-12-07"):
    """
    --------------------------------------------------------------------------
    Purpose:
        Build a throwaway repository with an owner file, one other file and a data file.

    Inputs:
        testcase (unittest.TestCase): owner of the cleanup.
        owner_text (str): content of the owner file.
        other_text (str): content of the other file.
        topics (dict | None): replacement `topics` map.
        provenance (str): provenance written on every topic.

    Outputs:
        tuple: (root Path, data file Path).
    --------------------------------------------------------------------------
    """
    tmp = tempfile.TemporaryDirectory()
    testcase.addCleanup(tmp.cleanup)
    root = Path(tmp.name)
    (root / "owner.md").write_text(owner_text, encoding="utf-8")
    (root / "other.md").write_text(other_text, encoding="utf-8")
    topics = topics or {
        "demo": {
            "owner": "owner.md",
            "phrases": ["alpha clause"],
            "unique": ["alpha clause"],
            "pointers": {"other.md": "see owner.md"},
            "provenance": provenance,
        }
    }
    data = root / "sources.json"
    data.write_text(json.dumps({"topics": topics}), encoding="utf-8")
    return root, data


class HelperBehaviour(unittest.TestCase):
    """The three assertions, each with the case that makes it fail."""

    def test_a_consistent_fixture_passes_every_assertion(self):
        root, data = fixture_repo(self, "the alpha clause lives here", "see owner.md for it")
        sources = HELPER.load(data, root)
        sources.assert_owner_holds(self, "demo")
        sources.assert_pointers(self, "demo")
        sources.assert_single_source(self, "demo", ["owner.md", "other.md"])

    def test_an_owner_that_lost_a_phrase_fails_naming_topic_and_phrase(self):
        root, data = fixture_repo(self, "nothing relevant", "see owner.md for it")
        sources = HELPER.load(data, root)
        with self.assertRaises(AssertionError) as ctx:
            sources.assert_owner_holds(self, "demo")
        self.assertIn("demo", str(ctx.exception))
        self.assertIn("alpha clause", str(ctx.exception))

    def test_a_missing_pointer_fails_naming_the_file(self):
        root, data = fixture_repo(self, "the alpha clause lives here", "no pointer here")
        sources = HELPER.load(data, root)
        with self.assertRaises(AssertionError) as ctx:
            sources.assert_pointers(self, "demo")
        self.assertIn("other.md", str(ctx.exception))

    def test_a_copy_of_a_unique_phrase_in_another_file_fails(self):
        root, data = fixture_repo(self, "the alpha clause lives here", "see owner.md and also the alpha clause")
        sources = HELPER.load(data, root)
        with self.assertRaises(AssertionError) as ctx:
            sources.assert_single_source(self, "demo", ["owner.md", "other.md"])
        self.assertIn("other.md", str(ctx.exception))

    def test_an_unknown_topic_and_a_missing_provenance_are_named(self):
        root, data = fixture_repo(self, "x", "y")
        with self.assertRaises(HELPER.SourcesError) as ctx:
            HELPER.load(data, root).owner_text("nope")
        self.assertIn("nope", str(ctx.exception))
        root, data = fixture_repo(self, "x", "y", provenance="")
        with self.assertRaises(HELPER.SourcesError) as ctx:
            HELPER.load(data, root)
        self.assertIn("provenance", str(ctx.exception))


CUT_SENTENCE = re.compile(r",\.(\s|$)")


def cut_sentence_lines(text):
    """
    --------------------------------------------------------------------------
    Purpose:
        List the lines where a comma is followed by the end of the sentence, the trace a trimmed rule
        leaves when the end of its sentence was cut (a review finding of 2026-12-10 on R36).

    Inputs:
        text (str): the file text.

    Outputs:
        list[int]: 1-based line numbers.
    --------------------------------------------------------------------------
    """
    return [n for n, line in enumerate(text.splitlines(), 1) if CUT_SENTENCE.search(line)]


def scoped_globs(source):
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the globs of a rule's `paths:` frontmatter, whatever the quoting.

    Inputs:
        source (str): the rule file text.

    Outputs:
        list[str]: the globs, empty for an unscoped rule.
    --------------------------------------------------------------------------
    """
    match = re.match(r"---\r?\n(.*?)\r?\n---\r?\n", source, re.S)
    if not match or not re.search(r"(?m)^paths:", match.group(1)):
        return []
    lines = match.group(1).split("paths:", 1)[1].splitlines()
    return [ln.strip()[1:].strip().strip("\"'") for ln in lines if ln.strip().startswith("-")]


class Finders(unittest.TestCase):
    """The two finders below can report a defect (R20)."""

    def test_a_dangling_comma_at_the_end_of_a_sentence_is_found(self):
        self.assertEqual(cut_sentence_lines("fine.\nthat choice binds the whole piece of work,.\nnext"), [2])
        self.assertEqual(cut_sentence_lines("a, b. c,\n"), [])

    def test_scoped_globs_reads_quoted_single_quoted_and_bare_globs(self):
        head = "---\npaths:\n  - \"a/**\"\n  - 'b/*.md'\n  - c/x.py\n---\nbody"
        self.assertEqual(scoped_globs(head), ["a/**", "b/*.md", "c/x.py"])
        self.assertEqual(scoped_globs("no frontmatter"), [])
        self.assertEqual(scoped_globs("---\ntitle: x\n---\nbody"), [])


class RealRepository(unittest.TestCase):
    """The topics of the data file, against the files of this repository."""

    @classmethod
    def setUpClass(cls):
        cls.sources = HELPER.load(HERE / "instruction-sources.json", REPO)
        cls.loaded = [
            ".claude/CLAUDE.md", ".claude/rules/workflows.md", ".claude/rules/security.md",
            ".claude/rules/code-style.md", ".claude/rules/preferences.md", ".claude/rules/testing.md",
        ]

    def test_every_owner_holds_its_load_bearing_phrases(self):
        for topic in self.sources.topics:
            with self.subTest(topic=topic):
                self.sources.assert_owner_holds(self, topic)

    def test_every_other_file_points_at_the_owner(self):
        for topic in self.sources.topics:
            with self.subTest(topic=topic):
                self.sources.assert_pointers(self, topic)

    def test_a_unique_phrase_is_written_in_no_other_loaded_file(self):
        for topic in self.sources.topics:
            with self.subTest(topic=topic):
                self.sources.assert_single_source(self, topic, self.loaded)

    def test_no_rule_sentence_ends_cut_off(self):
        for rel in [*self.loaded, ".claude/contract/rt-contract.md"]:
            with self.subTest(file=rel):
                text = (REPO / rel).read_text(encoding="utf-8")
                self.assertEqual(cut_sentence_lines(text), [], f"{rel} has a sentence cut before its end")

    def test_the_contract_owner_is_not_an_auto_loaded_file(self):
        for topic, spec in self.sources.topics.items():
            if spec["owner"] == ".claude/contract/rt-contract.md":
                self.assertFalse(spec["owner"] in self.loaded, topic)


class ScopedRuleMirror(unittest.TestCase):
    """A rule scoped by `paths:` keeps its scope in the Copilot mirror (applyTo), not `**` (Issue #129)."""

    def test_every_scoped_rule_mirror_is_scoped_and_carries_no_claude_frontmatter(self):
        # A scoped rule whose globs the installer cannot read would silently become applyTo "**" and
        # load its tokens into every Copilot prompt (a review finding of 2026-12-10).
        scoped = 0
        for rule in sorted((REPO / ".claude" / "rules").glob("*.md")):
            globs = scoped_globs(rule.read_text(encoding="utf-8"))
            if not globs:
                continue
            scoped += 1
            with self.subTest(rule=rule.name):
                mirror = (REPO / ".github" / "instructions" / f"{rule.stem}.instructions.md").read_text(encoding="utf-8")
                head, _, body = mirror.partition("\n---\n")
                self.assertIn(f'applyTo: "{",".join(globs)}"', head)
                self.assertNotIn("\npaths:", body)
        self.assertGreaterEqual(scoped, 1, "no scoped rule found: the finder reads nothing")

    def test_an_unscoped_rule_keeps_applyTo_everything(self):
        mirror = (REPO / ".github" / "instructions" / "testing.instructions.md").read_text(encoding="utf-8")
        self.assertTrue(mirror.startswith('---\napplyTo: "**"\n---'))


if __name__ == "__main__":
    unittest.main()
