# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Tests For Research Axes And Overlap Zones — Task 3 Of The Plan."""

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from axes import Compute_Layout  # noqa: E402
from map_common import Corpus, FutureWork, Paper  # noqa: E402


def Build_Layout_Fixture():
    """Build A Corpus With Two Distinct Concept Groups."""
    papers = {
        "smith2024": Paper(
            citekey="smith2024",
            year=2024,
            contribution_status="ok",
            sentences=[
                {
                    "kind": "method",
                    "marker": "we propose",
                    "position": 3,
                    "text": "Grasp controller haptic force feedback.",
                }
            ],
        ),
        "lee2024": Paper(
            citekey="lee2024",
            year=2024,
            contribution_status="ok",
            sentences=[
                {
                    "kind": "method",
                    "marker": "we propose",
                    "position": 3,
                    "text": "Path planning navigation mobile robot.",
                }
            ],
        ),
    }
    future_works = [
        FutureWork(
            fw_id="fw_a",
            citekey="smith2021",
            year=2021,
            statement="Grasp controller haptic force.",
            category="control",
        ),
        FutureWork(
            fw_id="fw_b",
            citekey="lee2021",
            year=2021,
            statement="Path planning navigation mobile.",
            category="planning",
        ),
    ]
    return Compute_Layout(
        Corpus(papers=papers, future_works=future_works, contributions={}), []
    )


def Build_Single_Concept_Layout():
    """Build A Layout From A Corpus With One Single Concept And One Node."""
    papers = {
        "smith2024": Paper(
            citekey="smith2024",
            year=2024,
            contribution_status="ok",
            sentences=[],
        )
    }
    future_works = [
        FutureWork(
            fw_id="fw_only",
            citekey="smith2021",
            year=2021,
            statement="Grasp.",
            category="grasp",
        )
    ]
    return Compute_Layout(
        Corpus(papers=papers, future_works=future_works, contributions={}), []
    )


class TestComputeLayout(unittest.TestCase):
    def test_Compute_Layout_SeparatesTwoConceptGroups(self):
        layout = Build_Layout_Fixture()
        assert layout.points["fw_a"][0] < layout.points["fw_b"][0]

    def test_Compute_Layout_HandlesSingleConceptCorpus(self):
        layout = Build_Single_Concept_Layout()
        assert len(layout.points) == 1
        assert all(
            math.isfinite(x) and math.isfinite(y) for x, y in layout.points.values()
        )


if __name__ == "__main__":
    unittest.main()
