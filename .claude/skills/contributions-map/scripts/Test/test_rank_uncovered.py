# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Tests For The Open-Future-Work Ranking And The Hypothesis Hand-Off."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from coverage import Coverage  # noqa: E402
from map_common import Corpus, FutureWork, Load_Map_Config, Paper  # noqa: E402
from rank_uncovered import Main, Rank_Future_Works, Rank_Uncovered  # noqa: E402


def Build_Rank_Sample_Corpus(bad_effort=None):
    """Build A Corpus: A Recurrent Pair, A Partial, A Frontier, Unrated, Unjudgeable."""
    papers = {
        "smith2021": Paper(citekey="smith2021", year=2021, contribution_status="ok"),
        "smith2024": Paper(citekey="smith2024", year=2024, contribution_status="ok"),
        "jones2022": Paper(
            citekey="jones2022", year=2022, contribution_status="unreadable"
        ),
    }

    def future_work(fw_id, citekey, year, statement, effort, impact):
        return FutureWork(
            fw_id=fw_id,
            citekey=citekey,
            year=year,
            statement=statement,
            category="control",
            effort=effort,
            impact=impact,
        )

    future_works = [
        future_work("fw_recurrent_high_impact", "smith2021", 2021,
                    "Improve the grasp controller accuracy.", 1, 4),
        future_work("fw_recurrent_high_impact_again", "smith2024", 2024,
                    "Improve the grasp controller accuracy.", 1, 4),
        future_work("fw_low", "smith2021", 2021,
                    "Document the controller parameters.", 4, 2),
        future_work("fw_partial", "smith2021", 2021,
                    "Validate the controller on hardware.", 2, 3),
        future_work("fw_frontier", "smith2024", 2024,
                    "Extend the method to underwater grippers.", 3, 3),
        future_work("fw_unrated", "smith2021", 2021,
                    "Study the thermal drift of the sensors.", 0, 3),
        future_work("fw_unjudgeable", "jones2022", 2022,
                    "Scale the approach to industrial robots.", 3, 3),
    ]
    if bad_effort is not None:
        future_works.append(
            future_work("fw_bad", "smith2021", 2021, "Bad rating row.", bad_effort, 3)
        )
    return Corpus(papers=papers, future_works=future_works, contributions={})


def Build_Sample_Coverage(bad=False):
    """Build Final Coverage Rows (Statuses Are The Agent's Judgement)."""
    rows = [
        Coverage(fw_id="fw_recurrent_high_impact", contribution_citekey="", score=0.0,
                 status="uncovered", checked_count=2, reason="Nothing later covers it."),
        Coverage(fw_id="fw_low", contribution_citekey="", score=0.0, status="uncovered",
                 unchecked_citekeys=["jones2022"], checked_count=1, reason="One paper unreadable."),
        Coverage(fw_id="fw_partial", contribution_citekey="smith2024", score=0.4,
                 status="partially-covered", checked_count=1, reason="Simulation only."),
        Coverage(fw_id="fw_frontier", contribution_citekey="", score=0.0, status="uncovered",
                 checked_count=0, reason="Nothing later than 2024 in the corpus."),
        Coverage(fw_id="fw_unrated", contribution_citekey="", score=0.0, status="uncovered",
                 checked_count=2, reason="Open."),
        Coverage(fw_id="fw_unjudgeable", contribution_citekey="", score=0.0,
                 status="unjudgeable", checked_count=2, reason="No full text."),
    ]
    if bad:
        rows.append(Coverage(fw_id="fw_bad", contribution_citekey="", score=0.0,
                             status="uncovered", checked_count=1, reason="x"))
    return rows


class TestRankUncovered(unittest.TestCase):
    def test_Rank_Uncovered_PutsRecurrentHighImpactFirst(self):
        ranked = Rank_Uncovered(Build_Rank_Sample_Corpus(), Build_Sample_Coverage())
        assert ranked[0].fw_id == "fw_recurrent_high_impact"
        self.assertAlmostEqual(ranked[0].pareto_score, 5.0, places=6)
        # OpenMeansUncoveredOrPartial — Ranked By Pareto Front Layer First:
        # (effort 1, impact 4) dominates all; (2,3) dominates (3,3) and (4,2).
        assert [item.fw_id for item in ranked] == [
            "fw_recurrent_high_impact", "fw_partial", "fw_frontier", "fw_low"
        ]
        assert [item.front_layer for item in ranked] == [1, 2, 3, 4]
        assert ranked[1].status == "partially-covered"
        assert ranked[1].covering_citekey == "smith2024"
        # ConfidenceIsLowWhenTheEvidenceIsIncomplete
        by_id = {item.fw_id: item for item in ranked}
        assert by_id["fw_recurrent_high_impact"].confidence == "normal"
        assert by_id["fw_low"].confidence == "low"
        assert by_id["fw_low"].confidence_reasons == ["unchecked_papers"]
        assert by_id["fw_frontier"].confidence_reasons == ["no_later_paper_in_corpus"]
        # TheHandOffFileIsAVersionedObject — The Entry Point For Issue 113
        with tempfile.TemporaryDirectory() as tmp_dir:
            Rank_Uncovered(
                Build_Rank_Sample_Corpus(), Build_Sample_Coverage(), "sample", tmp_dir
            )
            handoff = json.loads(
                (Path(tmp_dir) / "sample_uncovered_futurework.json").read_text(encoding="utf-8")
            )
            markdown = (Path(tmp_dir) / "sample_uncovered_futurework.md").read_text(encoding="utf-8")
        assert handoff["schema_version"] == Load_Map_Config()["handoff_schema_version"]
        assert [row["fw_id"] for row in handoff["ranked"]] == [item.fw_id for item in ranked]
        assert [row["fw_id"] for row in handoff["unrated"]] == ["fw_unrated"]
        assert [row["fw_id"] for row in handoff["unjudgeable"]] == ["fw_unjudgeable"]
        # RemainingEqualsUncoveredPlusPartiallyCovered, Counted On Future-Work Rows
        assert handoff["counts"] == {
            "uncovered": 4, "partially_covered": 1, "remaining": 5,
            "ranked_groups": 4, "unrated": 1, "unjudgeable": 1,
        }
        assert handoff["ranked"][1]["reason"] == "Simulation only."
        assert "Front" in markdown and "low" in markdown and "partially-covered" in markdown
        # TheSameRuleWithoutCoverage — extract-futureworks Step 4 (Rank Command)
        generic, generic_unrated = Rank_Future_Works(Build_Rank_Sample_Corpus().future_works)
        generic_by_id = {item.fw_id: item for item in generic}
        self.assertAlmostEqual(generic_by_id["fw_recurrent_high_impact"].pareto_score, 5.0, places=6)
        assert [item.fw_id for item in generic_unrated] == ["fw_unrated"]
        with tempfile.TemporaryDirectory() as tmp_dir:
            source = Path(tmp_dir) / "corpus_futurework.json"
            source.write_text(json.dumps({"future_works": [
                {"fw_id": "fw_x", "citekey": "a2020", "year": 2020, "statement": "Do x well.",
                 "category": "c", "effort": 2, "impact": 4},
                {"fw_id": "fw_y", "citekey": "b2021", "year": 2021, "statement": "Do y badly.",
                 "category": "c", "effort": 4, "impact": 2},
            ]}), encoding="utf-8")
            out_path = Path(tmp_dir) / "ranking.json"
            assert Main(["rank", "--fw", str(source), "--out", str(out_path)]) == 0
            rows = json.loads(out_path.read_text(encoding="utf-8"))["ranked"]
            assert [(row["fw_id"], row["front_layer"]) for row in rows] == [("fw_x", 1), ("fw_y", 2)]
        # FailurePaths (R20, R8) — A Rating Out Of Range Names The Future Work;
        # A Missing File Is A Refusal With Exit Code 2, Never A Silent Default.
        with self.assertRaisesRegex(ValueError, "fw_bad"):
            Rank_Uncovered(Build_Rank_Sample_Corpus(bad_effort=9), Build_Sample_Coverage(bad=True))
        assert Main(["rank", "--fw", "does-not-exist.json", "--out", "x.json"]) == 2


if __name__ == "__main__":
    unittest.main()
