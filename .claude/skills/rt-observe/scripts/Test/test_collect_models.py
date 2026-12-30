# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude (Anthropic)
# Created: 2026-12-27

"""
test_collect_models - the `models` section, the actions of the tab `Models & Resolver` and the
page functions that draw them (Issue #154), with the table and the meters (collect_meters).

Offline. A fictitious scripts folder with a small bench.py stands for the real one, so no card, no
model and no process are needed (R19, R21). Proves: one fixed command per possible choice and
nothing else, a request that names anything else is refused, a settings name that is not a plain
name offers no action, a measurement whose program ended is not shown as running, and a clone
without the scripts says so.

Run:
    python .claude/skills/rt-observe/scripts/Test/test_collect_models.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import collect_meters  # noqa: E402
import collect_models  # noqa: E402
import rt_actions  # noqa: E402
import rt_server  # noqa: E402
import rt_state  # noqa: E402

NOW = datetime(2026, 12, 27, 12, 0, 0)
SKILL = Path(__file__).resolve().parents[2]
FAKE_BENCH = '''
def known_models(settings):
    return {name: ("p", 1, dict(engines, strata=[])) for name, engines in settings["models"].items()}
def ranking(runs, level, gpu=None):
    found = sorted((r for r in runs if r["level"] == level), key=lambda r: -r["score"])
    return [dict(r, place=i + 1) for i, r in enumerate(found)]
'''


def value(content):
    """Wrap a value the way observe-config.json does."""
    return {"value": content, "provenance": "test fixture"}


CONFIG = {"paths": {"engine_scripts": value("engine"), "model_state": value("roles.json")},
          "caps": {"models_history": value(2)},
          "timeouts_seconds": {"engine_start": value(480), "engine_detach": value(90),
                               "card_list": value(1), "role_change": value(7),
                               "long_start": value(1)},
          "meters": {"efforts": value(["off", "xhigh"]),
                     "window_s": value(10), "instant_s": value(1.5), "silent_s": value(5),
                     "tail_bytes": value(4096), "short_tokens": value(1000),
                     "long_tokens": value(10000), "role_level": value("full"),
                     "speed": value([0, 350]), "power": value([0, 300]),
                     "temperature": value([20, 80]),
                     "tasks": value({
                         "coding": {"label": "Coding", "scored": True, "roles": {
                             "coder": {"title": "Coder"}, "auditor": {"title": "Auditor"}}},
                         "grading": {"label": "Grading", "scored": False, "roles": {
                             "grader": {"title": "Grader"},
                             "vision": {"title": "Vision", "card": "Card Y"}}}})}}
# Entries of the choices and of the long programs, tested in test_model_choice.py.
OTHERS = ("speech.", "stop.", "compare.")
CARDS = [{"name": "Maker Card X", "vram_mib": 48000}, {"name": "Maker Card Y", "vram_mib": 6000}]
HEAD = ("prompt_tokens,reused_tokens,prompt_ms,first_token_ms,output_tokens,decode_ms,decode_tok_s,"
        "total_ms,temp_max_c,temp_mean_c,power_max_w,power_mean_w,jitter_ms,joules_per_token,"
        "vram_max_mib\n")
SHORT = "500,0,100,200,100,500,200,1000,50,45,250,200,1,1,20000\n"
LONG = "20000,0,10000,10500,300,3000,100,3000,60,55,280,240,3,2,21000\n"


class ScriptsCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.root = self.repo / "engine"
        # One folder stands for the scripts and for the data; HomeTest separates them.
        home = mock.patch.dict(os.environ, {"RT_ENGINE_HOME": str(self.root)})
        home.start()
        self.addCleanup(home.stop)
        cards = mock.patch.object(collect_models, "cards_of", return_value=[])  # never the real ones
        cards.start()
        self.addCleanup(cards.stop)
        kit = self.repo / ".claude/skills/aider-setup/config/rtx8000"
        kit.mkdir(parents=True)
        (kit / "aider.conf.yml").write_text("model: ollama_chat/model-a:card\n", encoding="utf-8")
        (kit / "context-budget.json").write_text(json.dumps(
            {"audit": {"model": "ollama_chat/model-b:card"}}), encoding="utf-8")
        for name in ("config", "gateway", "state", "results"):
            (self.root / name).mkdir(parents=True)
        for name in ("Bench-Model", "Optimize-Gateway", "Stop-Measurement", "Start-Gateway",
                     "Stop-Gateway"):
            (self.root / (name + ".ps1")).write_text("exit 0", encoding="utf-8")
        (self.root / "gateway" / "bench.py").write_text(FAKE_BENCH, encoding="utf-8")
        self.settings = {
            "history": "results/history.jsonl", "audits": "results/audits.jsonl",
            "engines": {"strata": {}, "ollama": {}},
            "levels": {"quick": {"role": "ten programs", "checks": 10},
                       "full": {"role": "one application", "checks": 25}},
            "models": {"model-a": {"ollama": []}, "model-b": {}}}
        self.write("config/bench-coding.json", self.settings)
        self.write("config/gateway.json", {"frontPort": 11444, "sets": {
            "coding": {"description": "two models"}}})
        self.write("config/machine.json", {"gpuName": "Card X", "maxTemperatureC": 65,
                                           "maxSharedMemoryMiB": 400})

    def write(self, name, content):
        """Write a file of the fictitious folder, with the mark PowerShell puts first."""
        (self.root / name).write_text(json.dumps(content), encoding="utf-8-sig")

    def lines(self, name, records, tail=""):
        """Write a JSON lines file."""
        (self.root / name).write_text(
            "".join(json.dumps(r) + "\n" for r in records) + tail, encoding="utf-8")

    def actions(self):
        """The generated entries, by identifier."""
        return {a["id"]: a for a in collect_models.actions(CONFIG, self.repo)}

    def collect(self, born=lambda pid: None):
        """The section, with every process ended unless `born` says otherwise."""
        return collect_models.collect(CONFIG, self.repo, NOW, born=born, cards=CARDS)

    def tune(self, model, rows=SHORT + LONG, finished="2026-12-27T10:00:00", name=None):
        """A finished optimization of a model, with its requests."""
        folder = self.root / "results" / "tuning" / (name or model)
        folder.mkdir(parents=True)
        (folder / "9-best-requests.csv").write_text(HEAD + rows, encoding="utf-8")
        (folder / "report.json").write_text(json.dumps(
            {"model": model, "finished": finished, "best": {"label": "9-best"}}), encoding="utf-8")

    def rows(self, task=0, **k):
        """The lines of one task of the table."""
        return self.collect(**k)["board"]["tasks"][task]["rows"]


TWO = [{"name": "Card Y small", "vram_mib": 6000, "index": 0, "uuid": "GPU-y"},
       {"name": "Card X", "vram_mib": 48000, "index": 1, "uuid": "GPU-x"}]


class SpeechCardTest(ScriptsCase):
    """Speech keeps the card of the engines free, and never moves to another card in silence."""

    def card(self, cards, wanted=None, **environ):
        self.write("config/machine.json", {"gpuName": "Card X", "gpuUuid": "GPU-x"})
        stt = {"device": value("cuda"), "card": value(wanted)}
        found = collect_models.speech_card({"voice": {"stt": stt}}, cards, dict(
            {collect_models.HOME_KEY: str(self.root)}, **environ))
        return found and found["name"]

    def test_the_other_card_when_both_are_present(self):
        self.assertEqual("Card Y small", self.card(TWO))

    def test_the_only_card(self):
        for one in TWO:
            self.assertEqual(one["name"], self.card([one]))

    def test_no_engines_or_no_file_the_largest_card(self):
        self.assertEqual("Card X", self.card(TWO, **{collect_models.HOME_KEY: ""}))
        self.assertEqual("Card X", self.card(TWO, **{collect_models.HOME_KEY: "/absent"}))

    def test_the_choice_of_the_owner_wins(self):
        self.assertEqual("Card X", self.card(TWO, wanted="Card X"))

    def test_a_chosen_card_that_is_absent_is_refused(self):
        with self.assertRaisesRegex(ValueError, "Card X.*not in this computer"):
            self.card(TWO[:1], wanted="Card X")

    def test_the_variables_of_the_user_are_respected(self):
        self.assertIsNone(self.card(TWO, CUDA_VISIBLE_DEVICES="1"))
        self.assertIsNone(self.card([]))


class ActionsTest(ScriptsCase):
    def test_one_fixed_command_per_possible_choice(self):
        self.tune("model-a")
        self.assertEqual(
            {"optimize.model-a", "optimize.model-b", "bench.quick.model-a.strata",
             "bench.full.model-a.strata", "bench.quick.model-a.ollama",
             "bench.full.model-a.ollama", "bench.quick.model-b.strata",  # b is not optimized
             "measure.stop", "engine.start.coding", "engine.stop"},
            {key for key in self.actions() if not key.startswith(OTHERS)})
        argv = self.actions()["bench.quick.model-a.ollama"]["argv"]
        self.assertEqual(["-Model", "model-a", "-Engine", "ollama", "-Level", "quick", "-Detach"],
                         argv[-7:])
        for entry in self.actions().values():
            with self.subTest(action=entry["id"]):
                self.assertTrue(entry["destructive"] and entry["confirm"])
                self.assertIn(entry["verify"], rt_actions.VERIFIERS)

    def test_a_name_that_is_not_plain_offers_nothing(self):
        for name in ("a b", "x;calc", "-Apply", "../up", "{repo_root}"):
            with self.subTest(name=name):
                self.write("config/bench-coding.json", dict(self.settings, models={name: {}}))
                self.assertEqual({"speech.default"}, set(self.actions()))
                with self.assertRaisesRegex(ValueError, "not a plain name"):
                    self.collect()

    def test_a_clone_without_the_scripts_offers_nothing(self):
        shutil.rmtree(self.root)
        self.assertEqual({"speech.default"}, set(self.actions()))
        section = self.collect()
        self.assertEqual("unavailable", section["status"])
        self.assertIn("paths.engine_scripts", section["reason"])

    def runner(self, busy, calls):
        """The real runner on the generated list, with a fake process and PATH."""
        done = subprocess.CompletedProcess([], 0, "", "")
        catalog = {"argv_tokens": {"binaries": {"powershell": ["powershell"]}},
                   "actions": list(self.actions().values())}
        return rt_actions.Runner(
            self.repo, self.repo, {"timeout_s": 5, "action_log": str(self.repo / "log.jsonl"),
                                   "inbox_root": "x", "message_chars": 1,
                                   "output_tail_chars": 100},
            catalog=catalog, which=lambda name: name,
            run=lambda argv, **k: calls.append((argv, k["timeout"])) or done,
            section_fn=lambda name: {"status": "ok", "busy": busy, "served": [], "runs": {}})

    def test_the_request_chooses_an_identifier_and_nothing_else(self):
        calls = []
        runner = self.runner(True, calls)
        self.assertEqual(404, runner.run({"id": "bench.quick.model-z.strata",
                                          "confirm": True})["http_status"])
        self.assertEqual(409, runner.run({"id": "bench.quick.model-a.strata"})["http_status"])
        self.assertEqual([], calls)
        answer = runner.run({"id": "bench.quick.model-a.strata", "confirm": True,
                             "argv": ["calc"], "model": "model-z"})
        self.assertEqual(("ok", True), (answer["status"], answer["verified"]))
        self.assertEqual(self.actions()["bench.quick.model-a.strata"]["argv"][1:], calls[0][0][1:])
        self.assertEqual(90, calls[0][1])
        self.assertEqual({"models"}, {e["group"] for e in runner.catalogue()})

    def test_a_start_with_no_measurement_after_it_is_a_failure(self):
        answer = self.runner(False, []).run({"id": "optimize.model-a", "confirm": True})
        self.assertEqual(("failed", False), (answer["status"], answer["verified"]))
        answer = self.runner(True, []).run({"id": "measure.stop", "confirm": True})
        self.assertEqual("failed", answer["status"], "still busy after the stop")


class HomeTest(ScriptsCase):
    def test_without_the_data_folder_the_engines_are_not_installed(self):
        for named, reason in ((None, "is not set"), ("Z:/no/such/folder", "names no folder"),
                              ("relative", "names no folder")):
            with self.subTest(named=named), mock.patch.dict(os.environ):
                os.environ.pop("RT_ENGINE_HOME")
                if named:
                    os.environ["RT_ENGINE_HOME"] = named
                section = self.collect()
                self.assertEqual("unavailable", section["status"])
                self.assertIn("RT_ENGINE_HOME " + reason, section["reason"])
                self.assertIn("The skills use Ollama", section["reason"])
                self.assertEqual({"speech.default"}, set(self.actions()))

    def test_the_files_of_the_computer_are_read_in_the_data_folder(self):
        data = self.repo / "data"
        (data / "config").mkdir(parents=True)
        os.replace(self.root / "config/machine.json", data / "config/machine.json")
        with mock.patch.dict(os.environ, {"RT_ENGINE_HOME": str(data)}):
            self.assertEqual(["coding"], [s["id"] for s in self.collect()["choices"]["sets"]])
            (data / "config/gateway.json").write_text(json.dumps(
                {"sets": {"own": {"description": "set of this computer"}}}), encoding="utf-8")
            self.assertEqual(["own"], [s["id"] for s in self.collect()["choices"]["sets"]])

    def test_a_refusal_of_the_scripts_does_not_end_the_dashboard(self):
        (self.root / "gateway" / "bench.py").write_text(
            "def known_models(settings):\n    raise SystemExit(2)\n", encoding="utf-8")
        self.assertEqual({"speech.default"}, set(self.actions()))
        with self.assertRaises(OSError):
            self.collect()


class SectionTest(ScriptsCase):
    def test_ranking_history_and_audit(self):
        run = {"model": "model-a", "engine": "strata", "checks": 10, "secret": "not shown"}
        self.lines("results/history.jsonl",
                   [dict(run, id="1", level="quick", score=5), dict(run, id="2", level="full", score=9),
                    dict(run, id="3", level="quick", score=8)], tail='{"id": "4", "lev')
        self.lines("results/audits.jsonl", [{"run": "3", "auditor": "model-b", "score": 40},
                                            {"run": "3", "auditor": "model-b", "score": 70}])
        section = self.collect()
        self.assertEqual(["3", "1"], [r["id"] for r in section["rankings"]["quick"]])
        self.assertEqual((70, "model-b"), (section["rankings"]["quick"][0]["audit"],
                                           section["rankings"]["quick"][0]["auditor"]))
        self.assertNotIn("audit", section["rankings"]["quick"][1])
        self.assertEqual((["3", "2"], 3), ([r["id"] for r in section["history"]],
                                           section["history_total"]))
        self.assertNotIn("not shown", json.dumps(section))
        self.assertEqual({"temperature_c": 65, "shared_mib": 400}, section["choices"]["limits"])

    def test_a_program_that_ended_is_not_running(self):
        note = {"state": "running", "pid": 7, "model": "model-a", "updated": NOW.isoformat()}
        self.write("state/bench.json", note)
        cases = {"alive": (lambda pid: NOW - timedelta(minutes=5), "running", True),
                 "ended": (lambda pid: None, "interrupted", False),
                 "number given to another program": (lambda pid: NOW + timedelta(minutes=5),
                                                     "interrupted", False)}
        for name, (born, state, busy) in cases.items():
            with self.subTest(case=name):
                section = self.collect(born)
                self.assertEqual((state, busy), (section["runs"]["bench"]["state"],
                                                 section["busy"]))
        self.assertIsNone(self.collect()["runs"]["optimizer"])
        self.write("state/bench.json", dict(note, state="done", score=9.5))
        self.assertEqual((9.5, False), (self.collect()["runs"]["bench"]["score"],
                                        self.collect()["busy"]))

    def test_models_in_memory_are_the_ones_that_live(self):
        self.write("state/gateway.json", [{"name": "a:x", "pid": 1}, {"name": "b:x", "pid": 2},
                                          {"name": "front", "pid": 1}])
        self.assertEqual(["a:x"], self.collect(lambda pid: NOW if pid == 1 else None)["served"])

    def test_the_real_process_reader(self):
        import os
        born = collect_models._born(os.getpid())
        self.assertIsNotNone(born)
        self.assertLessEqual(born, datetime.now() + timedelta(seconds=1))
        ended = subprocess.Popen([sys.executable, "-c", "pass"])
        ended.wait(30)
        self.assertIsNone(collect_models._born(ended.pid))

    def test_the_section_is_wired_with_its_timer(self):
        config = rt_state.load_config()
        self.assertIn("models", rt_state.section_builders(self.repo, self.repo, config))
        self.assertEqual("models", rt_server.SECTION_TTL_KEY["models"])
        for path in (("ttl_seconds", "models"), ("paths", "engine_scripts"),
                     ("caps", "models_history"), ("timeouts_seconds", "engine_detach"),
                     ("timeouts_seconds", "engine_start")):
            self.assertTrue(rt_state.config_value(config, *path))


class MetersTest(ScriptsCase):
    def test_summary_of_the_requests(self):
        self.tune("model-a")
        found = self.rows()[0]["optimize"]
        self.assertEqual((200, 114.3), (found["writing_max"], found["writing_mean"]),
                         "all the tokens over all the time, not the mean of the speeds")
        self.assertEqual((2000, 10.5, 20000), (found["reading"], found["first_answer_s"],
                                               found["long_prompt"]))
        self.assertEqual((60, 52.5, 280, 230), (found["temp_max"], found["temp_mean"],
                                                found["power_max"], found["power_mean"]))
        self.assertEqual(200, found["latency_ms"])
        reused = collect_meters.summarize([dict(prompt_tokens="20000", reused_tokens="19000",
                                                prompt_ms="100", first_token_ms="150")], 1000, 10000)
        self.assertIsNone(reused["reading"], "a prompt kept in memory is not a reading speed")
        self.assertIsNone(reused["writing_mean"])

    def running(self, seconds_ago=0.0, live=True):
        """A bench in progress, with readings that end `seconds_ago` before NOW."""
        folder = self.root / "results" / "bench" / "run"
        folder.mkdir(parents=True)
        at = [NOW - timedelta(seconds=seconds_ago + 0.5 * i) for i in range(30, -1, -1)]
        (folder / "quick-card.csv").write_text("".join(
            "%s, %d, 99, 50, 47, 1600, 25000\n" % (t.strftime("%Y/%m/%d %H:%M:%S.%f"), 200 + i)
            for i, t in enumerate(at)) + "2026/12/27 12:0", encoding="utf-8")
        (folder / "quick-mem.csv").write_text(
            at[-1].strftime("%Y/%m/%d %H:%M:%S.%f") + ",1200,410,1200\n", encoding="utf-8")
        if live:
            (folder / "quick-live.csv").write_text("".join("%s,%s,%d\n" % (
                t.isoformat(timespec="microseconds"), "writing" if i > 14 else "reading",
                100 * max(0, i - 15)) for i, t in enumerate(at)), encoding="utf-8")
        (folder / "quick-requests.csv").write_text(HEAD + SHORT * 3 + "500,0,1", encoding="utf-8")
        self.settings["levels"]["quick"].update(rowsPerSeed=10, seeds=[1])
        self.write("config/bench-coding.json", self.settings)
        self.write("state/bench.json", {
            "state": "running", "pid": 7, "model": "model-b", "level": "quick",
            "updated": NOW.isoformat(), "folder": str(folder),
            "started": (NOW - timedelta(seconds=60)).isoformat()})
        return self.collect(lambda pid: NOW - timedelta(minutes=5))["board"]

    def test_live_values_of_the_model_under_test(self):
        found = self.running()["running"]
        self.assertEqual(("bench", "model-b", "task 4 of 10", 0.3, 60, 140),
                         tuple(found[k] for k in ("program", "model", "text", "share", "elapsed_s",
                                                  "remaining_s")))
        now, mean = found["live"]["now"], found["live"]["mean"]
        self.assertEqual((200, 230, 47, 25000, 410), (now["writing"], now["power"], now["temp"],
                                                      now["vram_mib"], now["shared_mib"]))
        self.assertEqual((200, 220), (mean["writing"], mean["power"]), "the last ten seconds")

    def test_a_long_reading_keeps_its_phase(self):
        self.running()
        folder = self.root / "results" / "bench" / "run"
        (folder / "quick-live.csv").write_text(
            (NOW - timedelta(seconds=40)).isoformat(timespec="microseconds") + ",reading,5\n")
        live = self.collect(lambda pid: NOW - timedelta(minutes=5))["board"]["running"]["live"]
        self.assertEqual(("reading", None), (live["phase"], live["now"]["writing"]))

    def test_no_old_value_is_shown_as_live(self):
        self.assertIsNone(self.running(seconds_ago=6)["running"]["live"])

    def test_the_clock_of_the_page_carries_a_time_zone_and_the_files_do_not(self):
        """rt_state.py injects a UTC clock. Measured 2026-12-29: the whole tab failed during a run."""
        expected = self.running()["running"]
        found = collect_models.collect(CONFIG, self.repo, NOW.astimezone(timezone.utc),
                                       born=lambda pid: NOW - timedelta(minutes=5),
                                       cards=CARDS)["board"]["running"]
        self.assertEqual(60, found["elapsed_s"])
        self.assertIsNotNone(found["live"])
        self.assertEqual(expected, found)

    def test_without_the_live_file_the_speed_is_not_known(self):
        self.assertIsNone(self.running(live=False)["running"]["live"]["now"]["writing"])

    def test_a_folder_outside_the_results_is_not_read(self):
        self.running()
        self.write("state/bench.json", {
            "state": "running", "pid": 7, "model": "model-b", "level": "quick",
            "updated": NOW.isoformat(), "folder": str(self.root / "results" / ".." / "config")})
        found = self.collect(lambda pid: NOW - timedelta(minutes=5))["board"]["running"]
        self.assertEqual((None, None), (found["live"], found["share"]))


class BoardTest(ScriptsCase):
    def ranked(self):
        """Model-b first, model-a second, both optimized."""
        self.tune("model-a")
        self.tune("model-b")
        run = {"level": "full", "checks": 25, "date": "2026-12-27"}
        self.lines("results/history.jsonl", [
            dict(run, id="1", model="model-a", engine="strata", score=5),
            dict(run, id="2", model="model-b", engine="strata", score=20),
            dict(run, id="3", model="model-b", engine="ollama", score=9)])

    def test_the_best_is_the_coder_and_the_second_the_auditor(self):
        self.assertEqual({"challenger"}, {r["role"] for r in self.rows()}, "no score, no role")
        self.ranked()
        self.assertEqual([("coder", "model-b", 20), ("auditor", "model-a", 5)],
                         [(r["role"], r["model"], r["bench"]["score"]) for r in self.rows()])

    def test_the_best_other_model_audits_during_a_test(self):
        self.ranked()
        for tested, judge in (("model-a", "model-b"), ("model-b", "model-a")):
            self.write("state/bench.json", {"state": "running", "pid": 7, "model": tested,
                                            "level": "full", "updated": NOW.isoformat()})
            rows = self.rows(born=lambda pid: NOW - timedelta(minutes=5))
            self.assertEqual([judge], [r["model"] for r in rows if r["audits"]])
            self.assertEqual([tested], [r["model"] for r in rows if r["testing"]])

    def test_no_bench_before_the_optimization(self):
        self.tune("model-a")
        rows = {r["model"]: r for r in self.rows()}
        self.assertEqual("bench.full.model-a.strata", rows["model-a"]["action"]["bench"])
        self.assertIn(rows["model-a"]["action"]["bench"], self.actions())
        self.assertIsNone(rows["model-b"]["action"]["bench"])
        self.assertIn("optimize this model first", rows["model-b"]["refused"]["bench"])

    def test_the_last_optimization_counts_and_a_name_of_file_is_checked(self):
        self.tune("model-a", name="old", finished="2026-12-26T10:00:00", rows=SHORT)
        self.tune("model-a", name="new")
        self.assertEqual(2000, self.rows()[0]["optimize"]["reading"])
        (self.root / "results/tuning/new/report.json").write_text(json.dumps(
            {"model": "model-a", "finished": "2026-12-28", "best": {"label": "../x"}}))
        self.assertIsNone(self.rows()[0]["optimize"]["reading"], "the label is not a plain name")

    def test_the_engine_that_won_the_optimization_is_shown_and_benched(self):
        self.tune("model-a")
        path = self.root / "results/tuning/model-a/report.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        report["fastest"] = {"label": "9-best", "engine": "ollama"}
        report["best"] = {"label": "3-strata"}
        path.write_text(json.dumps(report), encoding="utf-8")
        row = self.rows()[0]
        self.assertEqual(("ollama", 2000, "bench.full.model-a.ollama"),
                         (row["engine"], row["optimize"]["reading"], row["action"]["bench"]))
        report["fastest"]["engine"] = "../x"
        path.write_text(json.dumps(report), encoding="utf-8")
        self.assertEqual([None, None], [r["optimize"] for r in self.rows()],
                         "the engine is not a plain name")

    def test_a_model_that_does_not_fit_is_refused_and_not_moved(self):
        self.tune("model-a")  # 21000 MiB measured
        cards = self.rows()[0]["cards"]
        self.assertEqual([(None, True), (False, False)],
                         [(c["refused"] and False, c["chosen"]) for c in cards])
        self.assertIn("does not fit: this model needs 20.5 GiB, the card has 5.9", cards[1]["refused"])
        self.assertIn("no settings for this card", self.rows()[1]["cards"][1]["refused"])

    def test_the_roles_of_another_task_come_from_the_resolver(self):
        self.settings["models"]["model-a"]["ollama"] = ["--tag", "tag-a:1"]
        self.write("config/bench-coding.json", self.settings)
        (self.repo / "roles.json").write_text(json.dumps({"current_by_role": {
            "grader": {"tag": "tag-a:1"}}}), encoding="utf-8")
        grader, vision, other = self.rows(1)
        self.assertEqual(("Grader", "model-a"), (grader["title"], grader["model"]))
        self.assertIn("no quality test", grader["refused"]["bench"])
        self.assertEqual(("Vision", None, "no model has this role"),
                         (vision["title"], vision["model"], vision["refused"]["optimize"]))
        self.assertEqual([False, True], [c["chosen"] for c in vision["cards"]])
        self.assertEqual("model-b", other["model"])

    def test_the_models_of_ollama_are_listed_without_an_action(self):
        folder = self.repo / "ollama" / "manifests" / "registry" / "library" / "big"
        folder.mkdir(parents=True)
        (folder / "70b").write_text(json.dumps({"layers": [{"size": 60000 * 1048576}]}))
        self.write("config/machine.json", {"gpuName": "Card X", "maxTemperatureC": 65,
                                           "maxSharedMemoryMiB": 400,
                                           "ollamaFolder": str(self.repo / "ollama")})
        last = self.rows()[-1]
        self.assertEqual(("big:70b", False, None), (last["model"], last["known"],
                                                    last["action"]["optimize"]))
        self.assertTrue(all("does not fit" in c["refused"] for c in last["cards"]))
        self.assertNotIn("big", json.dumps(sorted(self.actions())))

    def test_the_models_of_both_folders_of_ollama_are_listed_once(self):
        """Ollama of today writes manifests-v2/ollama.com and keeps the older folder."""
        for top, name in (("manifests/registry.ollama.ai", "old"), ("manifests/registry.ollama.ai", "both"),
                          ("manifests-v2/ollama.com", "both"), ("manifests-v2/ollama.com", "new")):
            folder = self.repo / "ollama" / top / "library" / name
            folder.mkdir(parents=True)
            size = 2 if "v2" in top else 1
            (folder / "latest").write_text(json.dumps({"layers": [{"size": size * 1048576}]}))
        self.write("config/machine.json", {"ollamaFolder": str(self.repo / "ollama")})
        self.assertEqual({"both:latest": 2.0, "new:latest": 2.0, "old:latest": 1.0},
                         collect_models.installed(self.root, {}))


class PageTest(unittest.TestCase):
    """The functions of the page, run by node."""

    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which("node")
        if not cls.node:
            raise unittest.SkipTest("node is not on PATH; the page functions cannot run")
        page = (SKILL / "assets" / "rt_state.html").read_text(encoding="utf-8")
        cls.script = ("var modelChoice = { model: null, engine: null, level: null, cards: {} };\n"
                      + re.search(r"^var METER_COLOURS.*$", page, re.M).group(0) + "\n") + "\n".join(
            re.search(r"^function %s\(.*?^\}" % name, page, re.S | re.M).group(0)
            for name in ("currentChoice", "runText", "benchRows", "boardNumber", "boardCells",
                         "currentTask", "chosenCard", "boardButton", "choiceButtons", "meterShape", "duration"))

    def run_js(self, code):
        """Run code after the page functions and return what it prints as JSON."""
        done = subprocess.run([self.node, "-e", self.script + "\nconsole.log(JSON.stringify("
                               + code + "));"], capture_output=True, text=True, timeout=60)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def test_a_choice_no_longer_offered_is_corrected(self):
        section = json.dumps({"choices": {
            "models": [{"name": "a", "engines": ["strata", "ollama"]},
                       {"name": "b", "engines": ["strata"]}],
            "levels": [{"id": "quick"}, {"id": "full"}]}})
        code = ("(function () { var s = %s, out = [currentChoice(s)];"
                " modelChoice = {model: 'a', engine: 'ollama', level: 'full'}; out.push(currentChoice(s));"
                " modelChoice.model = 'b'; out.push(currentChoice(s));"
                " out.push(currentChoice({})); return out.map(function (c) {"
                " return [c.model, c.engine, c.level]; }); })()" % section)
        self.assertEqual([["a", "strata", "quick"], ["a", "ollama", "full"],
                          ["b", "strata", "full"], [None, None, None]], self.run_js(code))

    def test_a_value_above_its_limit_is_marked_and_a_missing_one_is_a_dash(self):
        rows = json.dumps([{"place": 1, "model": "a", "engine": "e", "score": 9.5, "checks": 10,
                            "scores": [9, 10], "temp_max_c": 70, "shared_max_mib": 100}])
        cells = self.run_js("benchRows(%s, {temperature_c: 65, shared_mib: 400})" % rows)[0]
        self.assertEqual("9.5 of 10", cells[3]["text"])
        self.assertEqual(("70", True), (cells[8]["text"], cells[8]["bad"]))
        self.assertEqual(("100", False), (cells[11]["text"], cells[11]["bad"]))
        self.assertEqual("-", cells[7]["text"])
        self.assertEqual("-", cells[12]["text"])

    def button(self, program, running=None, tick="'a'", **row):
        """What a button of the table does for a line."""
        line = dict({"model": "a", "action": {"optimize": "optimize.a", "bench": None},
                     "refused": {"bench": "optimize this model first"}, "cards": []}, **row)
        section = {"board": {"running": running, "tasks": [{"id": "coding", "rows": [line]}]}}
        return self.run_js("boardButton('%s', %s, %s)" % (program, json.dumps(section), tick))

    def test_what_the_two_buttons_do(self):
        self.assertEqual("optimize.a", self.button("optimizer")["id"])
        self.assertEqual((None, "optimize this model first"),
                         tuple(self.button("bench")[k] for k in ("id", "why")))
        self.assertIsNone(self.button("optimizer", tick="null")["id"])
        run = {"program": "bench"}
        self.assertEqual(("measure.stop", "Stop Bench"),
                         tuple(self.button("bench", run)[k] for k in ("id", "text")))
        self.assertIsNone(self.button("optimizer", run)["id"], "one measurement at a time")
        small = [{"name": "small", "refused": "does not fit", "chosen": True}]
        answer = self.button("optimizer", cards=small)
        self.assertEqual((None, "a on small: does not fit"), (answer["id"], answer["why"]))

    def test_the_choices_of_the_ticked_model(self):
        section = {"active": ["use.grading.g.a", "effort.a.off"],
                   "efforts": {"models": ["a"], "levels": ["off", "xhigh"]}}
        task = {"id": "grading", "back": "ollama.grading", "rows": [{"model": "a", "use": [
            {"id": "use.grading.g.a", "title": "Grader", "why": None},
            {"id": None, "title": "Vision", "why": "start the models first"}]}]}

        def shown(tick, **more):
            return [(b["id"], b["text"], b["on"]) for b in self.run_js("choiceButtons(%s, %s, %s)" % (
                json.dumps(section), json.dumps(dict(task, **more)), json.dumps(tick)))]
        self.assertEqual([("use.grading.g.a", "Use a as Grader", True), (None, "Use a as Vision", False),
                          ("effort.a.off", "Thinking: off", True),
                          ("effort.a.xhigh", "Thinking: xhigh", False),
                          ("ollama.grading", "Back to Ollama", False)], shown("a"))
        self.assertEqual(["ollama.grading"], [b[0] for b in shown(None)])
        self.assertNotIn("effort.a.off", [b[0] for b in shown("a", id="coding")])
        self.assertEqual([], shown("a", back=None), "a task that keeps its model")

    def test_live_values_replace_the_old_ones_of_the_running_program_only(self):
        row = {"testing": True, "bench": {"score": 7, "checks": 10, "jitter_ms": 9},
               "optimize": {"writing_max": 300, "writing_mean": 150}}
        live = {"now": {"writing": 214, "power": 212}, "mean": {"writing": 201},
                "run": {"writing_max": 180, "jitter_ms": 3.2}}
        for program, score, jitter in (("bench", "plan 4 of 7", "3.2"),
                                       ("optimizer", "7 / 10", "9.0")):
            cells = self.run_js("boardCells(%s, %s)" % (json.dumps(row), json.dumps(
                {"program": program, "text": "plan 4 of 7", "live": live})))
            self.assertEqual([["214", True], ["201", True], ["-", True]], cells[:3])
            self.assertEqual((score, jitter), (cells[8][0], cells[10][0]))
        cells = self.run_js("boardCells(%s, null)" % json.dumps(dict(row, testing=False)))
        self.assertEqual([["300", False], ["150", False]], cells[:2])

    def test_the_needle_stays_on_the_scale(self):
        shape = self.run_js("[0, 350, 999, null].map(function (v) {"
                            " return meterShape(0, 350, v, null, true).needle; })")
        self.assertIn("L50.0 122.0", shape[0])
        self.assertIn("L210.0 122.0", shape[1])
        self.assertEqual(shape[1], shape[2])
        self.assertIsNone(shape[3])
        first = "meterShape(0, 1, 0, null, %s).segments[0].colour"
        self.assertNotEqual(self.run_js(first % "true"), self.run_js(first % "false"))

    def test_the_state_of_a_program_in_one_sentence(self):
        self.assertEqual("bench: never started", self.run_js("runText('bench', null)"))
        text = self.run_js("runText('bench', {state: 'failed', model: 'a', reason: 'card busy'})")
        self.assertEqual("bench: failed (a): card busy", text)


if __name__ == "__main__":
    unittest.main()
