# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude (Anthropic)
# Created: 2026-12-27

"""Offline tests of parallel_units: order with one question at a time, real overlap with several, nothing lost on an error, refusals."""

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))

import parallel_units
import ugs_config


class RunTest(unittest.TestCase):
    def test_one_at_a_time_keeps_the_order(self):
        steps = []
        parallel_units.run([1, 2, 3], lambda u: steps.append(("ask", u)) or u * 10, lambda u, r: steps.append(("save", u, r)), 1)
        self.assertEqual(steps, [("ask", 1), ("save", 1, 10), ("ask", 2), ("save", 2, 20), ("ask", 3), ("save", 3, 30)])

    def test_several_really_run_together_and_one_thread_saves(self):
        meet, savers, got = threading.Barrier(3, timeout=10), set(), {}
        def save(unit, result):
            savers.add(threading.get_ident())
            got[unit] = result
        parallel_units.run(range(6), lambda u: meet.wait() * 0 + u, save, 3)  # the barrier breaks when fewer than three overlap
        self.assertEqual(got, {n: n for n in range(6)})
        self.assertEqual(savers, {threading.get_ident()})

    def test_an_error_saves_the_running_ones_and_starts_no_other(self):
        for count in (1, 2):
            started, saved, both = [], [], threading.Barrier(count, timeout=10)
            def work(unit):
                started.append(unit)
                if unit < count:
                    both.wait()
                if unit == 0:
                    raise KeyError("first")
                return unit
            with self.assertRaises(KeyError):
                parallel_units.run(range(20), work, lambda u, r: saved.append(u), count)
            self.assertLessEqual(len(started), count + 1)  # one more when the good answer arrives before the error
            self.assertEqual(sorted(started)[1:], sorted(saved))

    def test_an_error_while_saving_is_raised(self):
        def save(unit, result):
            raise OSError("disk")
        for count in (1, 3):
            with self.assertRaises(OSError):
                parallel_units.run(range(5), lambda u: u, save, count)

    def test_nothing_to_do(self):
        for count in (1, 4):
            parallel_units.run([], self.fail, self.fail, count)


class WorkersTest(unittest.TestCase):
    def config(self, **values):
        raw = json.loads(ugs_config.default_path().read_text(encoding="utf-8"))
        for key, value in values.items():
            raw["driver." + key]["value"] = value
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "ugs_config.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        return path

    def test_value_and_refusals(self):
        self.assertEqual(parallel_units.workers(self.config(parallel_calls=8, keep_models_loaded=True)), 8)
        self.assertEqual(parallel_units.workers(self.config(parallel_calls=1, keep_models_loaded=False)), 1)
        for bad in (dict(parallel_calls=0), dict(parallel_calls=True), dict(parallel_calls="4"), dict(parallel_calls=2, keep_models_loaded=False)):
            with self.assertRaises(ugs_config.ConfigError):
                parallel_units.workers(self.config(**bad))


if __name__ == "__main__":
    unittest.main()
