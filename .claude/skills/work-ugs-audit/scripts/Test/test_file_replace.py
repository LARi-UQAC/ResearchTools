# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis, Claude (co-author)
# Created: 2026-12-27
"""file_replace: a file held for a moment by another program does not lose the step, and a real refusal is still reported."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import file_replace  # noqa: E402
import ugs_ledger  # noqa: E402


class Replace(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target = Path(folder.name) / "ledger.md"
        self.target.write_text("old", encoding="utf-8")
        self.real, self.calls = os.replace, 0
        pause = mock.patch.object(file_replace.time, "sleep")
        self.sleep = pause.start()
        self.addCleanup(pause.stop)

    def refuse(self, times, error=PermissionError):
        def fake(source, target):
            self.calls += 1
            if self.calls <= times:
                raise error("held")
            self.real(source, target)
        return mock.patch.object(file_replace.os, "replace", fake)

    def test_a_short_refusal_is_waited_for(self):
        with self.refuse(2):
            ugs_ledger.write(self.target, "new")
        self.assertEqual((self.target.read_text(encoding="utf-8"), self.calls), ("new", 3))
        self.assertEqual(self.sleep.call_count, 2)

    def test_a_lasting_refusal_is_reported_and_leaves_the_old_file_alone(self):
        with self.refuse(10**6), self.assertRaises(PermissionError):
            ugs_ledger.write(self.target, "new")
        self.assertEqual([p.name for p in self.target.parent.iterdir()], ["ledger.md"])
        self.assertEqual(self.target.read_text(encoding="utf-8"), "old")

    def test_another_error_is_not_tried_again(self):
        with self.refuse(10**6, FileNotFoundError), self.assertRaises(FileNotFoundError):
            ugs_ledger.write(self.target, "new")
        self.assertEqual(self.calls, 1)


if __name__ == "__main__":
    unittest.main()
