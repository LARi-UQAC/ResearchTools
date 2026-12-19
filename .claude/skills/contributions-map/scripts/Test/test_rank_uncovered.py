# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Tests For The Uncovered Ranking — Task 5 Of The Plan."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest  # noqa: E402

from coverage import Coverage  # noqa: E402
from map_common import Corpus, FutureWork, Paper  # noqa: E402
from rank_uncovered import Rank_Uncovered  # noqa: E402


def Build_Rank_Sample_Corpus():
    """Build A Corpus With One Recurrent High-Impact Future Work."""
    papers = {
        "smith2021": Paper(citekey="smith2021", year=2021, contribution_status="ok"),
        "smith2024": Paper(citekey="smith2024", year=2024, contribution_status="ok"),
        "jones2022": Paper(
            citekey="jones2022", year=2022, contribution_status="unreadable"
        ),
    }
    future_works = [
        FutureWork(
            fw_id="fw_recurrent_high_impact",
            citekey="smith2021",
            year=2021,
            statement="Improve the grasp controller accuracy.",
            category="control",
            effort=1,
            impact=4,
        ),
        FutureWork(
            fw_id="fw_recurrent_high_impact_again",
            citekey="smith2024",
            year=2024,
            statement="Improve the grasp controller accuracy.",
            category="control",
            effort=1,
            impact=4,
        ),
        FutureWork(
            fw_id="fw_low",
            citekey="smith2021",
            year=2021,
            statement="Document the controller parameters.",
            category="documentation",
            effort=4,
            impact=2,
        ),
        FutureWork(
            fw_id="fw_unjudgeable",
            citekey="jones2022",
            year=2022,
            statement="Scale the approach to industrial robots.",
            category="control",
            effort=3,
            impact=3,
        ),
    ]
    return Corpus(papers=papers, future_works=future_works, contributions={})


def Build_Sample_Coverage():
    """Build Coverage Rows: Two Uncovered, One Unjudgeable."""
    return [
        Coverage(
            fw_id="fw_recurrent_high_impact",
            contribution_citekey="",
            score=0.0,
            status="uncovered",
        ),
        Coverage(
            fw_id="fw_low", contribution_citekey="", score=0.0, status="uncovered"
        ),
        Coverage(
            fw_id="fw_unjudgeable",
            contribution_citekey="",
            score=0.0,
            status="unjudgeable",
        ),
    ]


class TestRankUncovered(unittest.TestCase):
    def test_Rank_Uncovered_PutsRecurrentHighImpactFirst(self):
        ranked = Rank_Uncovered(Build_Rank_Sample_Corpus(), Build_Sample_Coverage())
        assert ranked[0].fw_id == "fw_recurrent_high_impact"
        self.assertAlmostEqual(ranked[0].pareto_score, 5.0, places=6)


if __name__ == "__main__":
    unittest.main()
