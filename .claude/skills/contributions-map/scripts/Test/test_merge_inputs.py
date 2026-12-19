# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Tests For The Input Loader — Task 1 Of The Contributions-Map-Viewer Plan."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from merge_inputs import Load_Corpus  # noqa: E402

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"


class TestLoadCorpus(unittest.TestCase):
    def test_Load_Corpus_MergesFutureWorksWithLaterContributionYears(self):
        corpus = Load_Corpus(
            str(FIXTURES_DIR / "sample_corpus_futurework.json"),
            str(FIXTURES_DIR / "sample_contributions.json"),
        )
        assert corpus.future_works[0].year == 2021
        assert corpus.papers["smith2024"].year == 2024

    def test_Load_Corpus_KeepsMissingFullTextUnreadable(self):
        corpus = Load_Corpus(
            str(FIXTURES_DIR / "sample_corpus_futurework.json"),
            str(FIXTURES_DIR / "sample_contributions.json"),
        )
        assert corpus.papers["jones2022"].contribution_status == "unreadable"
        # MissingYear — A Paper With No Year Anywhere Raises A ValueError
        with tempfile.TemporaryDirectory() as tmp_dir:
            contributions_path = Path(tmp_dir) / "contributions.json"
            contributions_path.write_text(
                '{"papers": [{"citekey": "noyear2024", "status": "ok", "sentences": []}]}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "no year"):
                Load_Corpus(
                    str(FIXTURES_DIR / "sample_corpus_futurework.json"),
                    str(contributions_path),
                )


if __name__ == "__main__":
    unittest.main()
