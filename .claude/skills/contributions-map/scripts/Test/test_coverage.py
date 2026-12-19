# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Tests For Date-Aware Coverage Matching — Task 2 Of The Plan."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from coverage import Match_Coverage  # noqa: E402
from map_common import Corpus, FutureWork, Paper  # noqa: E402


def Build_Sample_Corpus():
    """Build A Sample Corpus: Later, Same-Year And Unreadable Cases."""
    papers = {
        "smith2021": Paper(citekey="smith2021", year=2021, contribution_status="ok"),
        "smith2024": Paper(
            citekey="smith2024",
            year=2024,
            contribution_status="ok",
            sentences=[
                {
                    "kind": "method",
                    "marker": "we propose",
                    "position": 12,
                    "text": "We propose a multi-contact grasp controller.",
                }
            ],
        ),
        "lee2024": Paper(
            citekey="lee2024",
            year=2024,
            contribution_status="ok",
            sentences=[
                {
                    "kind": "evaluation",
                    "marker": "we validate",
                    "position": 8,
                    "text": "We validate the model on a real robot.",
                }
            ],
        ),
        "kim2024": Paper(
            citekey="kim2024",
            year=2024,
            contribution_status="ok",
            sentences=[
                {
                    "kind": "evaluation",
                    "marker": "we validate",
                    "position": 8,
                    "text": "We validate the model on a real robot.",
                }
            ],
        ),
        "jones2022": Paper(
            citekey="jones2022", year=2022, contribution_status="unreadable"
        ),
    }
    future_works = [
        FutureWork(
            fw_id="fw_a",
            citekey="smith2021",
            year=2021,
            statement="Propose a multi-contact grasp controller for real robots.",
            category="control",
            effort=3,
            impact=4,
        ),
        FutureWork(
            fw_id="fw_b",
            citekey="lee2024",
            year=2024,
            statement="Validate the model on a real robot.",
            category="validation",
            effort=2,
            impact=3,
        ),
        FutureWork(
            fw_id="fw_c",
            citekey="jones2022",
            year=2022,
            statement="Scale the approach to industrial robots.",
            category="control",
            effort=4,
            impact=2,
        ),
        # SameFutureWorkTwice — A Recurrent Repeat Of fw_a, Same Words
        FutureWork(
            fw_id="fw_a_dup",
            citekey="smith2024",
            year=2024,
            statement="Propose a multi-contact grasp controller for real robots.",
            category="control",
            effort=3,
            impact=4,
        ),
    ]
    return Corpus(papers=papers, future_works=future_works, contributions={})


class TestMatchCoverage(unittest.TestCase):
    def test_Match_Coverage_AcceptsLaterContribution(self):
        rows = Match_Coverage(Build_Sample_Corpus())
        assert rows[0].status == "candidate-covered"
        # RecurrentRepeatRecomputed — fw_a_dup shares fw_a's statement but its
        # source is smith2024 itself, so the representative's covering paper
        # (smith2024, same year, own paper) is invalid for it: uncovered.
        assert rows[3].status == "uncovered"
        assert rows[3].contribution_citekey == ""

    def test_Match_Coverage_LimitsSameYearAndFlagsMissingText(self):
        rows = Match_Coverage(Build_Sample_Corpus())
        assert rows[1].status == "candidate-partial"
        assert rows[1].contribution_citekey == "kim2024"
        assert rows[2].status == "unjudgeable"


if __name__ == "__main__":
    unittest.main()
