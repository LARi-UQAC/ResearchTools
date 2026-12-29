# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""
test_tuning_history - every finished optimization is kept once, in the file and in the database when
there is one (Issue #154). Offline: a fictitious data folder and a fictitious connection (R21).

Run:
    python .claude/skills/rt-observe/scripts/Test/test_tuning_history.py
"""
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rt_state  # noqa: E402
import rt_store  # noqa: E402
import tuning_history  # noqa: E402


class HistoryCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.sent = []

    def report(self, campaign, finished, **more):
        """Write the report of one campaign."""
        folder = self.data / "results/tuning" / campaign
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "report.json").write_text(json.dumps(dict(
            {"model": "model-a", "campaign": campaign, "finished": finished, "accepted": True,
             "trials": ["not kept"]}, **more)), encoding="utf-8-sig")

    def store(self, fails=False):
        """A PostgresStore on a fictitious connection."""
        cursor = mock.MagicMock()
        cursor.__enter__.return_value = cursor
        cursor.execute.side_effect = (RuntimeError("no such table") if fails else
                                      lambda sql, values: self.sent.append(values[0]))
        connection = mock.MagicMock()
        connection.cursor.return_value = cursor
        return rt_store.PostgresStore({"host": "h", "port": 1, "dbname": "d", "user": "u"},
                                      connector=lambda **_: connection)

    def test_each_optimization_is_kept_once_oldest_first(self):
        self.report("late", "2026-12-28T10:00:00")
        self.report("early", "2026-12-27T10:00:00")
        self.assertEqual({"added": 2, "total": 2, "database": "not configured"},
                         tuning_history.keep(self.data))
        self.assertEqual(0, tuning_history.keep(self.data)["added"])
        self.report("late", "2026-12-29T10:00:00", accepted=False)  # the same campaign, run again
        self.assertEqual(1, tuning_history.keep(self.data)["added"])
        kept = tuning_history.read(self.data)
        self.assertEqual([("early", True), ("late", True), ("late", False)],
                         [(r["campaign"], r["accepted"]) for r in kept])
        self.assertNotIn("trials", kept[0])

    def test_a_report_that_is_not_finished_or_half_written_is_left_for_later(self):
        self.report("half", None)
        folder = self.data / "results/tuning/broken"
        folder.mkdir()
        (folder / "report.json").write_text('{"model": ', encoding="utf-8")
        self.assertEqual(0, tuning_history.keep(self.data)["total"])
        self.assertFalse((self.data / tuning_history.FILE).exists())

    def test_the_database_gets_the_new_ones_then_all_at_a_start(self):
        self.report("one", "2026-12-27T10:00:00")
        self.assertEqual("ok", tuning_history.keep(self.data, self.store())["database"])
        self.report("two", "2026-12-28T10:00:00")
        tuning_history.keep(self.data, self.store())
        self.assertEqual(["model-a|one|2026-12-27T10:00:00", "model-a|two|2026-12-28T10:00:00"],
                         self.sent)
        tuning_history.keep(self.data, self.store(), everything=True)
        self.assertEqual(4, len(self.sent))

    def test_a_database_that_fails_loses_nothing(self):
        self.report("one", "2026-12-27T10:00:00")
        answer = tuning_history.keep(self.data, self.store(fails=True))
        self.assertIn("rt_store.py --migrate --yes", answer["database"])
        self.assertEqual(1, len(tuning_history.read(self.data)))

    def test_only_the_server_writes(self):
        """keeping_history adds the state of the database to the section and never breaks it."""
        self.report("one", "2026-12-27T10:00:00")
        build = rt_state.keeping_history(lambda now: {"status": "ok"}, {}, self.data)
        with mock.patch.object(rt_state.collect_models, "folders", return_value=("x", self.data)):
            self.assertEqual({"status": "ok", "history_database": "not configured"},
                             build(datetime(2026, 12, 29)))
        self.assertEqual(1, len(tuning_history.read(self.data)))
        with mock.patch.object(rt_state.collect_models, "folders", side_effect=rt_state.collect_models.NotInstalled("none")):
            self.assertEqual({"status": "ok"}, build(datetime(2026, 12, 29)))


if __name__ == "__main__":
    unittest.main()
