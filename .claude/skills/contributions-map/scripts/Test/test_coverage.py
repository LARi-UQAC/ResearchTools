# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Tests For Date-Aware Coverage Matching — Task 2 Of The Plan."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from coverage import Apply_Judgements, Match_Coverage  # noqa: E402
from map_common import Corpus, FutureWork, Load_Map_Config, Paper  # noqa: E402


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
        # TheThresholdComesFromTheConfigurationFile — Raising It Above Any
        # Possible Overlap Turns The Same Pair Into An Uncovered Future Work.
        strict_config = dict(Load_Map_Config(), coverage_overlap_threshold=1.01)
        strict_rows = Match_Coverage(Build_Sample_Corpus(), config=strict_config)
        assert strict_rows[0].status == "uncovered"
        # AMissingConfigurationKeyIsAnErrorNamingKeyAndFile (R3)
        with tempfile.TemporaryDirectory() as tmp_dir:
            broken_path = Path(tmp_dir) / "map_config.json"
            broken_path.write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "coverage_overlap_threshold.*map_config.json"):
                Load_Map_Config(broken_path)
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
        # EvidenceBeforeTheGate — The Status Stays Unjudgeable, But The Agent
        # Is Told How Many Readable Papers Were Compared (smith, lee, kim).
        assert rows[2].checked_count == 3
        # ApplyJudgements — The Agent's Final Statuses Are Recorded, Never Guessed
        corpus = Build_Sample_Corpus()
        good = {
            "fw_a": {"status": "covered", "covering_citekey": "smith2024", "reason": "Same controller."},
            "fw_b": {"status": "partially-covered", "covering_citekey": "kim2024", "reason": "Same year, simulation only."},
            "fw_c": {"status": "uncovered", "covering_citekey": "", "reason": "No later paper scales it."},
            "fw_a_dup": {"status": "uncovered", "covering_citekey": "", "reason": "Own paper only."},
        }
        final_rows = Apply_Judgements(corpus, rows, good)
        assert [row.status for row in final_rows] == [
            "covered", "partially-covered", "uncovered", "uncovered"
        ]
        assert final_rows[0].contribution_citekey == "smith2024"
        assert final_rows[0].reason == "Same controller."
        assert rows[0].status == "candidate-covered"  # the input rows are not mutated
        # EveryRefusalNamesTheFutureWork (R8, R20)
        def judged(fw_id, **changes):
            return dict(good, **{fw_id: dict(good[fw_id], **changes)})

        refusals = (
            ({k: v for k, v in good.items() if k != "fw_c"}, "fw_c"),  # missing judgement
            (dict(good, fw_zzz=good["fw_c"]), "fw_zzz"),  # unknown future work
            (judged("fw_c", status="maybe"), "fw_c"),  # unknown status
            (judged("fw_c", reason=" "), "fw_c"),  # no reason
            (judged("fw_b", status="covered"), "fw_b"),  # same year cannot cover
            (judged("fw_a", covering_citekey="smith2021"), "fw_a"),  # own paper
            (judged("fw_a", covering_citekey="nobody2030"), "fw_a"),  # not in the corpus
            (judged("fw_c", covering_citekey="smith2024"), "fw_c"),  # uncovered names a paper
        )
        for bad_judgements, fw_id in refusals:
            with self.assertRaisesRegex(ValueError, fw_id):
                Apply_Judgements(corpus, rows, bad_judgements)


if __name__ == "__main__":
    unittest.main()
