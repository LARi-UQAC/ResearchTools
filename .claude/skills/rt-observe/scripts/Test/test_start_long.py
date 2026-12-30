# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""
test_start_long - the comparison of the engines and the speech bench are started and stopped from the
dashboard (Issue #154). Offline: nothing real is started, a fictitious process stands for both (R21).

Run:
    python .claude/skills/rt-observe/scripts/Test/test_start_long.py
"""
import json
import subprocess
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import collect_models  # noqa: E402
import start_long  # noqa: E402
import test_collect_models as base  # noqa: E402

NOW = datetime(2026, 12, 29, 12, 0, 0)


class LongCase(base.ScriptsCase):
    def start(self, name="comparison", model="model-a", spawn=None, **k):
        """Start with a process that writes its progress at once."""
        self.spawned = []

        def writes(argv, **options):
            self.spawned.append((argv, options))
            self.write("state/%s" % start_long.STATES[name], {"state": "running"})
        return start_long.start(name, model, base.CONFIG, self.repo, spawn=spawn or writes,
                                sleep=lambda s: None, **k)

    def test_it_starts_the_second_copy_with_a_model_of_the_list(self):
        self.start()
        argv, options = self.spawned[0]
        self.assertEqual(["comparison", "--follow"], argv[2:4])
        self.assertEqual(["--model", "model-a"], argv[-2:])
        self.assertEqual({subprocess.DEVNULL}, {options[k] for k in ("stdin", "stdout", "stderr")})

    def test_what_is_refused(self):
        with self.assertRaisesRegex(ValueError, "not a model of the measuring scripts"):
            self.start(model="model-z")
        with self.assertRaisesRegex(ValueError, "speech-reference.txt first"):
            self.start("speech", None)
        with self.assertRaisesRegex(ValueError, "one measurement at a time: model-b runs"):
            self.start(states=lambda file: {"state": "running", "model": "model-b"})
        self.assertEqual([], self.spawned)
        with self.assertRaisesRegex(RuntimeError, "no progress after 1 s"):
            self.start(spawn=lambda *a, **k: None)

    def test_the_speech_bench_runs_on_the_card_of_the_speech_model(self):
        (self.root / start_long.REFERENCE).write_text("a.wav | words", encoding="utf-8")
        self.start("speech", None, card={"uuid": "GPU-y"})
        self.assertEqual("GPU-y", self.spawned[0][1]["env"]["CUDA_VISIBLE_DEVICES"])
        self.start()
        self.assertIsNone(self.spawned[0][1]["env"], "the comparison chooses its own card")

    def test_the_commands_are_the_existing_programs(self):
        argv = start_long.command("comparison", "model-a", self.root, self.root, self.repo)
        self.assertEqual(["-Model", "model-a", "-Campaign", "model-a-dashboard"], argv[-4:])
        (self.root / start_long.REFERENCE).write_text("a.wav | words", encoding="utf-8")
        argv = start_long.command("speech", None, self.root, self.root, self.repo)
        real = Path(__file__).resolve().parents[5]
        for script in (real / ".claude/skills/opt-local-stt-vram/scripts/stt_bench.py",
                       collect_models.engine_root(base.rt_state.load_config(), real)
                       / "Compare-Engines.ps1"):
            self.assertTrue(script.is_file())
        self.assertTrue(argv[1].endswith("stt_bench.py"))

    def test_the_end_is_written_with_its_reason(self):
        path, log = self.root / "state/comparison.json", self.root / "results/comparison.txt"

        def program(code, text):
            def run(argv, stdout=None, **_):
                self.assertEqual("running", json.loads(path.read_text())["state"])
                stdout.write(text)
                return subprocess.CompletedProcess(argv, code)
            return run
        for code, state, reason in ((0, "done", None), (2, "refused", "REFUSED: card busy"),
                                    (1, "failed", "REFUSED: card busy")):
            self.assertEqual(code, start_long.follow(
                ["x"], path, log, "model-a", clock=lambda: NOW,
                run=program(code, "\nREFUSED: card busy\n")))
            held = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((state, reason, "model-a"), (held["state"], held["reason"], held["model"]))

    def test_the_tab_shows_it_as_the_measurement_in_progress(self):
        self.write("state/comparison.json", {"state": "running", "pid": 7, "model": "model-a",
                                             "updated": base.NOW.isoformat(),
                                             "started": base.NOW.isoformat()})
        section = self.collect(born=lambda pid: base.NOW)
        self.assertTrue(section["busy"])
        self.assertEqual(("comparison", None), (section["board"]["running"]["program"],
                                                section["board"]["running"]["live"]))

    def test_stop_takes_only_the_process_of_the_progress_file(self):
        self.assertFalse(start_long.stop("comparison", base.CONFIG, self.repo))
        self.write("state/comparison.json", {"state": "running", "pid": 7, "updated": "x"})
        calls = []

        def run(code):
            return lambda argv, **k: calls.append(argv) or subprocess.CompletedProcess(
                argv, code, "", "access denied")
        running = {"state": "running"}
        with self.assertRaisesRegex(RuntimeError, "still running: access denied"):
            start_long.stop("comparison", base.CONFIG, self.repo, run(1), running)
        self.assertTrue(start_long.stop("comparison", base.CONFIG, self.repo, run(0), running))
        self.assertIn("7", calls[0])
        self.assertEqual("stopped", json.loads(
            (self.root / "state/comparison.json").read_text(encoding="utf-8"))["state"])


if __name__ == "__main__":
    unittest.main()
