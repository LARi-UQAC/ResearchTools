# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-10-02

"""
test_definitions_generic.py - R7 regression guard for the skill, agent,
command and templates: no owner identity, the agent's tool surface and
pause/checklist contract, the update-flow contract of both surfaces (plan 5,
owner decision 3), and the example mapping's own validity.

Reads the five files as text; no model, no network.
"""
import json
import unittest
from pathlib import Path

import _fixtures  # noqa: F401

import render
import push_wp

_TEST_DIR = Path(__file__).resolve().parent
_SKILL_DIR = _TEST_DIR.parents[1]
_REPO_ROOT = _TEST_DIR.parents[4]

SKILL_MD = _SKILL_DIR / "SKILL.md"
MAPPING_EXAMPLE = _SKILL_DIR / "templates" / "mapping.example.yaml"
COOKIES_EXAMPLE = _SKILL_DIR / "templates" / "cookies.json.example"
AGENT_MD = _REPO_ROOT / ".claude" / "agents" / "wp-portfolio-agent.md"
COMMAND_MD = _REPO_ROOT / ".claude" / "commands" / "portfolio.md"

ALL_FILES = (SKILL_MD, MAPPING_EXAMPLE, COOKIES_EXAMPLE, AGENT_MD, COMMAND_MD)


class TestNoOwnerIdentity(unittest.TestCase):
    def test_no_owner_identity(self):
        for path in ALL_FILES:
            text = path.read_text(encoding="utf-8")
            # The holder and the author of a file are named by its licence header (R40), not by its content.
            text = "\n".join(line for line in text.splitlines() if "SPDX-File" not in line)
            for forbidden in ("Otis", "martinotis", "/martinotis"):
                self.assertNotIn(forbidden, text, "%s contains %r" % (path, forbidden))


class TestAgentContract(unittest.TestCase):
    def setUp(self):
        self.text = AGENT_MD.read_text(encoding="utf-8")

    def test_agent_tools_read_bash_only(self):
        lines = [l.strip() for l in self.text.splitlines() if l.strip().startswith("tools:")]
        self.assertEqual(lines, ["tools: Read, Bash"])

    def test_agent_has_pause_and_checklist(self):
        self.assertIn("PIPELINE-PAUSED @ preview-approval", self.text)
        self.assertIn("--apply --yes", self.text)
        self.assertIn("PIPELINE INCOMPLETE", self.text)

    def test_agent_has_two_distinct_approval_pauses(self):
        # PR #50 review, M6: a clean preview (Step 3) must not by itself authorize
        # the write (Step 5) - Step 4's own dry run needs its own pause.
        self.assertIn("PIPELINE-PAUSED @ apply-approval", self.text)
        step4_index = self.text.index("### Step 4")
        step5_index = self.text.index("### Step 5")
        self.assertIn("PIPELINE-PAUSED @ apply-approval", self.text[step4_index:step5_index])

    def test_agent_one_shot_rule(self):
        step4_index = self.text.index("### Step 4")
        step5_index = self.text.index("### Step 5")
        step4_text = self.text[step4_index:step5_index]
        self.assertIn("would-change", step4_text)
        self.assertIn("source", step4_text)


class TestSkillDescription(unittest.TestCase):
    def test_skill_first_sentence_triggers(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        desc_line = next(l for l in text.splitlines() if l.strip().startswith("description:"))
        description = desc_line.split(":", 1)[1].strip().strip('"')
        first_sentence = description.split(". ")[0]
        self.assertIn("WordPress", first_sentence)
        self.assertIn("XML", first_sentence)
        self.assertGreaterEqual(len(first_sentence), 120)


class TestTemplates(unittest.TestCase):
    def test_template_cookies_is_json(self):
        data = json.loads(COOKIES_EXAMPLE.read_text(encoding="utf-8"))
        self.assertEqual(data, [])

    def test_template_mapping_valid(self):
        import yaml

        mapping = yaml.safe_load(MAPPING_EXAMPLE.read_text(encoding="utf-8"))
        render.load_render_settings(mapping, str(MAPPING_EXAMPLE))
        push_wp.validate_mapping(mapping)

        bad_mapping = dict(mapping)
        bad_mapping["entries"] = list(mapping["entries"]) + [
            {
                "cv_path": "financement",
                "page_id": 999,
                "mode": "split",
                "renderer": "phq",
                "recent_marker": "phq-recent",
                "history_marker": "phq-historique",
            }
        ]
        with self.assertRaises(Exception):
            push_wp.validate_mapping(bad_mapping)


# The update section's heading, verbatim: the suite slices the file at it
# and asserts the MIGRATION pauses are absent from the update flow (owner
# decision 3: the chain is automated; the anomaly stop is its only pause).
UPDATE_HEADING = "## Update mode - the recurring single-record chain"


class TestAgentUpdateFlowContract(unittest.TestCase):
    # Plan 5, task 1: the agent's update mode is the AUTOMATED chain - no
    # per-step approval - and its refusals to negotiate are part of the
    # contract, so they are pinned as prose the same way the migration's
    # pauses are (TestAgentContract above keeps the migration's two pauses
    # REQUIRED: both modes coexist in this file).

    def setUp(self):
        self.text = AGENT_MD.read_text(encoding="utf-8")
        i = self.text.find(UPDATE_HEADING)
        self.assertGreaterEqual(i, 0, "agent file carries no update-mode section")
        self.update = self.text[i:]

    def test_update_chain_is_automated_and_stops_only_on_anomalies(self):
        self.assertIn("no per-step approval", self.update)
        self.assertIn("PIPELINE-PAUSED @ anomaly", self.update)
        # the disagreement guard: migration's approval pauses must NOT
        # appear in the update flow, and the update's anomaly pause must
        # not appear in the migration half.
        for pause in ("PIPELINE-PAUSED @ preview-approval",
                      "PIPELINE-PAUSED @ apply-approval"):
            self.assertNotIn(pause, self.update, pause + " belongs to migration mode only")
        migration_half = self.text[:self.text.find(UPDATE_HEADING)]
        self.assertIn("PIPELINE-PAUSED @ preview-approval", migration_half)
        self.assertNotIn("PIPELINE-PAUSED @ anomaly", migration_half)

    def test_update_anomalies_named(self):
        for token in ("diff holding", "drift", "anti-leak"):
            self.assertIn(token, self.update)

    def test_update_consent_discipline(self):
        # owner decision 1 (2026-12-20): consent is recorded when the input
        # supplies one, never asked as a condition, never invented, never
        # asserted missing. Pin each clause phrase (R20: a missing clause
        # must fail this).
        low = self.update.lower()
        self.assertIn("never ask", low)          # no consent condition
        self.assertIn("invent", low)             # nothing fabricated
        self.assertIn("never assert", low)       # absence is unknowable
        self.assertIn("consent", low)

    def test_update_report_content(self):
        # owner decision 3's after-the-fact report: page link, record diff,
        # rolled items, withheld counts, drift status, consent-signal ids.
        for token in ("page link", "diff", "rolled", "withheld",
                      "drift", "consent"):
            self.assertIn(token, self.update.lower())
        self.assertIn("never", self.update.lower())   # values never quoted

    def test_accept_drift_stays_owner_gated(self):
        # the tool automates the chain, never the override.
        i = self.update.find("--accept-drift")
        self.assertGreaterEqual(i, 0)
        self.assertIn("instruction", self.update[i - 400:i + 400].lower())

    def test_update_write_goes_through_update_entry(self):
        # the agent still writes no files directly (tools: Read, Bash): the
        # dataset write is update_entry.py's.
        self.assertIn("update_entry.py", self.update)

    def test_update_requires_seeded_dataset(self):
        self.assertIn("seed", self.update.lower())


class TestCommandUpdateRouting(unittest.TestCase):
    # Plan 5, task 2: /portfolio update reaches the agent's automated
    # flow; the bare /portfolio migration text keeps its approval steps
    # (touched only by a pointer line).

    def setUp(self):
        self.text = COMMAND_MD.read_text(encoding="utf-8")

    def test_command_routes_update_subcommand(self):
        self.assertIn("/portfolio update", self.text)
        self.assertIn("update", self.text)

    def test_command_states_seeded_prerequisite(self):
        i = self.text.find("/portfolio update")
        self.assertGreaterEqual(i, 0)
        self.assertIn("seed", self.text[i:].lower())

    def test_migration_approvals_still_documented(self):
        self.assertIn("approval", self.text.lower())


if __name__ == "__main__":
    unittest.main()
