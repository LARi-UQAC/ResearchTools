# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""
test_model_choice - a choice in the tab `Models & Resolver` writes the configuration, and nothing
else does (Issue #154).

Offline. A fictitious repository, a fictitious data folder and a fictitious resolver: no card, no
model, no Ollama (R19, R21). Proves: what each choice writes, that "Back to Ollama" gives the
settings used before, that a refused choice writes nothing, that a resolver which says 0 without
writing is a failure, and that every button is an entry of the closed list, verified by reading the
files again.

Run:
    python .claude/skills/rt-observe/scripts/Test/test_model_choice.py
"""
import json
import subprocess
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import collect_models  # noqa: E402
import model_choice  # noqa: E402
import rt_actions  # noqa: E402
import rt_state  # noqa: E402
import test_collect_models as base  # noqa: E402

TASKS = {
    "coding": {"label": "Coding", "scored": True, "writes": "kit", "set": "coding", "roles": {
        "coder": {"title": "Coder"}, "auditor": {"title": "Auditor"}}},
    "grading": {"label": "Grading", "scored": False, "writes": "roles", "set": "grading", "roles": {
        "ugs-grader": {"title": "Grader"}, "ugs-vision": {"title": "Vision"}}},
    "writing": {"label": "Writing", "scored": False, "roles": {
        "writer": {"title": "Writer", "card": "Card Y"}}},
    "review": {"label": "Review", "scored": False, "writes": "roles",
               "note": "claude-ollama uses the same role.", "roles": {
        "session": {"title": "Reviewer"}}}}
CONFIG = dict(base.CONFIG, meters=dict(base.CONFIG["meters"], tasks=base.value(TASKS)),
              voice={"stt": {"device": base.value("cuda"), "model_size": base.value("medium"),
                             "compute_type": base.value("int8")}})
OLD = {"ugs-grader": {"tag": "old:1", "manual": True, "num_ctx": 6000, "reason": "chosen before"},
       "ugs-vision": {"tag": "old:2", "manual": True, "num_ctx": 3000, "reason": "chosen before"},
       "session": {"tag": "old:3", "manual": True, "reason": "chosen before"}}


class ChoiceCase(base.ScriptsCase):
    """model-a and model-b are optimized and served, model-c is optimized and in no set."""

    def setUp(self):
        super().setUp()
        self.settings["models"]["model-c"] = {}
        self.write("config/bench-coding.json", self.settings)
        for name in ("model-a", "model-b", "model-c"):
            self.tune(name)
        both = [{"name": "model-a:card", "profile": "a", "context": 8000, "port": 1},
                {"name": "model-b:card", "profile": "b", "context": 4000, "port": 2}]
        self.write("config/gateway.json", {"frontPort": 11444, "sets": {
            "coding": {"description": "two models", "models": both},
            "grading": {"description": "two models", "context": 6000, "models": [
                {k: v for k, v in item.items() if k != "context"} for item in both]}}})
        self.write("state/gateway.json", [{"name": "model-a:card", "pid": 1},
                                          {"name": "model-b:card", "pid": 1}])
        kit = self.repo / ".claude/skills/aider-setup/config"
        for name, text in (("rules.md", "rules"), ("aider.conf.yml", "model: ollama_chat/small\n"),
                           ("context-budget.json", '{"audit": {"model": "ollama_chat/small-2"}}')):
            (kit / name).write_text(text, encoding="utf-8")
        assets = self.repo / ".claude/skills/work-ugs-audit/assets"
        assets.mkdir(parents=True)
        (assets / "ugs_config.rtx8000.json").write_text('{"of": "the card"}', encoding="utf-8")
        speech = self.repo / ".claude/skills/opt-local-stt-vram"
        speech.mkdir(parents=True)
        (speech / "stt-bench-config.json").write_text(json.dumps(
            {"default_candidates": {"value": ["medium:int8", "large-v3:int8", "a b:int8"]}}))
        self.state(OLD)
        self.calls = []

    def state(self, roles):
        """Write the roles of the fictitious resolver."""
        (self.repo / ".claude/local-model-state.json").write_text(
            json.dumps({"current_by_role": roles}), encoding="utf-8")

    def config(self):
        """The settings, with the real place of the state file."""
        return dict(CONFIG, paths=dict(CONFIG["paths"], model_state=base.value(
            ".claude/local-model-state.json")))

    def context(self, cards=base.CARDS, alive=True):
        """The context of a choice, with every engine alive unless told otherwise."""
        return collect_models.choice_context(
            self.config(), self.repo, lambda pid: base.NOW if alive else None, cards)

    def resolver(self, writes=True, code=0):
        """A resolver that adopts the role it is asked for, or only says so."""
        def run(argv, env=None, **_):
            self.calls.append((argv[2:], env.get("RT_OLLAMA_URL")))
            if writes:
                held = model_choice.role_entries(self.repo)
                held[argv[3]] = {"tag": argv[4], "manual": True, "reason": argv[6]}
                if "--num-ctx" in argv:
                    held[argv[3]]["num_ctx"] = int(argv[-1])
                self.state(held)
            return subprocess.CompletedProcess(argv, code, "", "no such model")
        return run

    def use(self, task, role, model, dry_run=False, run=None, **context):
        """Write one choice."""
        ctx, more = self.context(**context)
        return model_choice.use(ctx, dict(more, repo_root=self.repo, timeout_s=5, dry_run=dry_run),
                                task, role, model, "2026-12-29", run or self.resolver())

    def back(self, task, dry_run=False, run=None):
        """Go back to Ollama."""
        ctx, more = self.context()
        return model_choice.back(ctx, dict(more, repo_root=self.repo, timeout_s=5, dry_run=dry_run),
                                 task, "2026-12-29", run or self.resolver())

    def files(self):
        """Every file of the data folder that a choice can write, with its content."""
        return {str(p.relative_to(self.root)): p.read_bytes()
                for p in (self.root / "config").rglob("*") if p.is_file()}

    def active(self):
        """The choices in force."""
        ctx, more = self.context()
        return set(model_choice.in_force(ctx, self.repo, more["data"]))

    def section(self, cards=base.CARDS):
        """The section of the page."""
        return collect_models.collect(self.config(), self.repo, base.NOW, lambda pid: base.NOW, cards)


class KitTest(ChoiceCase):
    def test_the_complete_settings_of_the_card_are_written_with_the_two_models(self):
        self.assertIn("ollama.coding", self.active())
        self.use("coding", "auditor", "model-b")
        kit = self.root / "config/aider"
        self.assertEqual("rules", (kit / "rules.md").read_text(encoding="utf-8"))
        self.assertIn("model: ollama_chat/model-a:card",
                      (kit / "aider.conf.yml").read_text(encoding="utf-8"))
        budget = json.loads((kit / "context-budget.json").read_text(encoding="utf-8"))
        self.assertEqual("ollama_chat/model-b:card", budget["audit"]["model"])
        self.assertFalse((kit / "rtx8000").exists())
        self.assertLessEqual({"use.coding.coder.model-a", "use.coding.auditor.model-b"},
                             self.active())
        self.assertNotIn("ollama.coding", self.active())
        self.assertEqual([], self.calls, "no role of the resolver for the kit")

    def test_back_to_ollama_takes_the_folder_away_and_keeps_it(self):
        self.use("coding", "coder", "model-a")
        (self.root / "config/aider/rules.md").write_text("changed by hand", encoding="utf-8")
        self.back("coding")
        self.assertFalse((self.root / "config/aider").exists())
        self.assertEqual("changed by hand", (self.root / "config/aider.previous/rules.md")
                         .read_text(encoding="utf-8"))
        self.assertIn("ollama.coding", self.active())
        self.use("coding", "coder", "model-a")
        self.back("coding")
        self.back("coding")  # nothing left to take away

    def test_a_choice_made_from_older_files_of_the_repository_is_not_in_force(self):
        self.use("coding", "coder", "model-a")
        mark = json.loads((self.root / "config/aider/choice.json").read_text(encoding="utf-8"))
        self.assertIn("rules.md", mark["sources"])
        rules = self.repo / ".claude/skills/aider-setup/config/rules.md"
        rules.write_text("new rules", encoding="utf-8")
        self.assertFalse([a for a in self.active() if "coding" in a], "the buttons are offered again")
        ctx, _ = self.context()
        self.assertTrue(ctx["kit"]["stale"])
        self.use("coding", "coder", "model-a")
        self.assertEqual("new rules", (self.root / "config/aider/rules.md").read_text(encoding="utf-8"))
        self.assertIn("use.coding.coder.model-a", self.active())

    def test_a_folder_that_the_dashboard_did_not_write_is_not_touched(self):
        (self.root / "config/aider").mkdir()
        before = self.files()
        for action in (lambda: self.use("coding", "coder", "model-a"), lambda: self.back("coding")):
            with self.assertRaisesRegex(model_choice.Refused, "not written by the dashboard"):
                action()
        self.assertEqual(before, self.files())

    def test_a_role_keeps_its_window_and_a_model_does_not_audit_itself(self):
        for role, model, reason in (("coder", "model-b", "has the other role"),
                                    ("auditor", "model-a", "has the other role"),
                                    ("coder", "model-c", "no set 'coding' with this model")):
            with self.subTest(role=role, model=model), \
                    self.assertRaisesRegex(model_choice.Refused, reason):
                self.use("coding", role, model)
        ctx, _ = self.context()
        ctx["kit"]["auditor"] = "another"
        self.assertIn("a window of 4000 tokens and the role needs 8000",
                      model_choice.offer(ctx, "coding", "coder", "model-b")["why"])


class RoleTest(ChoiceCase):
    def test_a_role_is_given_with_its_window_and_the_grading_gets_its_settings(self):
        self.use("grading", "ugs-grader", "model-a")
        argv, server = self.calls[0]
        self.assertEqual(["--adopt-role", "ugs-grader", "model-a:card"], argv[:3])
        self.assertEqual(["--num-ctx", "6000"], argv[-2:], "the window of the role does not change")
        self.assertEqual("http://127.0.0.1:11444", server)
        self.assertFalse((self.root / "config/ugs_config.json").exists(),
                         "the settings of the card wait for the last role")
        self.assertEqual(["ugs-vision"], self.use("grading", "ugs-grader", "model-b",
                                                  dry_run=True)["waits_for"])
        self.use("grading", "ugs-vision", "model-b")
        self.assertEqual("ugs_config.rtx8000.json", json.loads(
            (self.root / "config/ugs_config.json").read_text(encoding="utf-8"))["settings"])
        self.assertIn("use.grading.ugs-grader.model-a", self.active())
        self.assertNotIn("ollama.grading", self.active())

    def test_back_to_ollama_gives_the_models_and_the_windows_of_before(self):
        self.use("grading", "ugs-grader", "model-a")
        self.use("grading", "ugs-vision", "model-b")
        self.use("grading", "ugs-grader", "model-b")  # the first choice is not taken for the past
        self.calls.clear()
        with mock.patch.dict("os.environ", {"RT_OLLAMA_URL": "http://127.0.0.1:11444"}):
            self.back("grading")
        self.assertEqual({None}, {server for _, server in self.calls}, "the installed Ollama")
        held = model_choice.role_entries(self.repo)
        self.assertEqual([("old:1", 6000), ("old:2", 3000), ("old:3", None)],
                         [(held[r]["tag"], held[r].get("num_ctx")) for r in OLD])
        self.assertFalse((self.root / "config/ugs_config.json").exists())
        self.assertLessEqual({"ollama.grading", "ollama.review"}, self.active())

    def test_a_role_without_a_window_gets_the_one_that_is_served(self):
        self.use("review", "session", "model-a")
        self.assertEqual(["--num-ctx", "8000"], self.calls[0][0][-2:])
        self.assertFalse((self.root / "config/ugs_config.json").exists())

    def test_a_resolver_that_says_yes_and_writes_nothing_is_a_failure(self):
        for run in (self.resolver(writes=False), self.resolver(writes=False, code=1)):
            with self.assertRaisesRegex(model_choice.Failed, "is still old:1: no such model"):
                self.use("grading", "ugs-grader", "model-a", run=run)
            self.assertFalse((self.root / "config/ugs_config.json").exists())

        def late(*_, **__):
            raise subprocess.TimeoutExpired("resolver", 5)
        with self.assertRaisesRegex(model_choice.Failed, "did not answer"):
            self.use("grading", "ugs-grader", "model-a", run=late)

    def test_the_way_back_is_refused_when_the_past_is_not_known(self):
        self.state(dict(OLD, **{"ugs-grader": {"tag": "model-a:card"}}))
        with self.assertRaisesRegex(model_choice.Refused, "not known for ugs-grader"):
            self.back("grading")
        self.assertEqual([], self.calls)


class RefusalTest(ChoiceCase):
    def test_a_role_with_no_model_of_its_own_is_refused_before_anything_is_written(self):
        self.state({"ugs-grader": OLD["ugs-grader"]})
        with self.assertRaisesRegex(model_choice.Refused, "has no model of its own"):
            self.use("grading", "ugs-vision", "model-a")
        self.assertEqual([], self.calls, "or the way back would be closed")

    def test_what_is_refused_and_writes_nothing(self):
        before = self.files()
        cases = [
            ("coding", "auditor", "model-z", {}, "optimize this model first"),
            ("coding", "driver", "model-a", {}, "does not exist"),
            ("other", "coder", "model-a", {}, "does not exist"),
            ("writing", "writer", "model-a", {}, "keeps its own model"),
            ("grading", "ugs-grader", "model-a", {"alive": False}, "start the models first"),
            ("coding", "coder", "model-a", {"cards": base.CARDS[1:]}, "Card X is not connected"),
            ("coding", "coder", "model-a", {"cards": [{"name": "Card X", "vram_mib": 9000}]},
             "does not fit"),
        ]
        for task, role, model, context, reason in cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(model_choice.Refused, reason):
                self.use(task, role, model, **context)
        with self.assertRaisesRegex(model_choice.Refused, "no choice to take back"):
            self.back("writing")
        self.assertEqual((before, []), (self.files(), self.calls))

    def test_a_dry_run_writes_nothing(self):
        before = self.files()
        self.assertIn("aider", self.use("coding", "coder", "model-a", dry_run=True)["writes"][0])
        self.use("grading", "ugs-grader", "model-a", dry_run=True)
        for task in ("coding", "grading"):
            self.back(task, dry_run=True)
        self.assertEqual((before, []), (self.files(), self.calls))

    def test_a_file_that_cannot_be_read_is_never_replaced(self):
        path = self.root / "config/model-efforts.json"
        path.write_text("{", encoding="utf-8")
        ctx, more = self.context()
        with self.assertRaisesRegex(model_choice.Refused, "cannot be read"):
            model_choice.set_effort(ctx, dict(more, dry_run=False), "model-a", "xhigh", ["xhigh"])
        self.assertEqual("{", path.read_text(encoding="utf-8"))


class EffortAndSpeechTest(ChoiceCase):
    def effort(self, model, effort):
        """Write one effort."""
        ctx, more = self.context()
        return model_choice.set_effort(ctx, dict(more, dry_run=False), model, effort,
                                       ["off", "xhigh"])

    def test_the_effort_of_a_model(self):
        self.assertIn("effort.model-a.off", self.active())
        self.effort("model-a", "xhigh")
        self.assertLessEqual({"effort.model-a.xhigh", "effort.model-b.off"}, self.active())
        path = self.root / "config/model-efforts.json"
        self.assertEqual({"model-a:card": "xhigh"}, json.loads(path.read_text(encoding="utf-8")))
        self.effort("model-a", "off")
        self.assertEqual({}, json.loads(path.read_text(encoding="utf-8")))
        for model, effort in (("model-a", "huge"), ("old", "xhigh")):
            with self.assertRaises(model_choice.Refused):
                self.effort(model, effort)

    def test_the_speech_model_of_this_computer(self):
        config, where = self.config(), {"repo_root": self.repo, "dry_run": False}
        self.assertIs(config, model_choice.with_speech(config, self.repo), "no choice, no change")
        names = collect_models.speech_models(config, self.repo)
        self.assertEqual(["medium:int8", "large-v3:int8"], names, "a name that is not plain is left out")
        model_choice.set_speech(where, "large-v3:int8", names)
        changed = model_choice.with_speech(config, self.repo)["voice"]["stt"]
        self.assertEqual("large-v3", changed["model_size"]["value"])
        self.assertEqual("medium", config["voice"]["stt"]["model_size"]["value"])
        self.assertIn("speech.large-v3.int8", self.active())
        used = []
        transcribe = rt_state.voice_callables(
            dict(rt_state.load_config(), voice=config["voice"]), None, self.repo,
            transcribe=lambda audio, settings, language: used.append(
                settings["voice"]["stt"]["model_size"]["value"]),
            current=lambda: model_choice.with_speech(config, self.repo))[0]
        transcribe(b"x")
        model_choice.set_speech(where, "medium:int8", names)
        transcribe(b"x")
        self.assertEqual(["large-v3", "medium"], used, "no restart between the two")
        self.assertEqual("medium, int8", self.section()["speech"]["now"])
        model_choice.set_speech(where, "large-v3:int8", names)
        self.assertEqual("large-v3, int8", self.section()["speech"]["now"])
        with self.assertRaises(model_choice.Refused):
            model_choice.set_speech(where, "tiny:int8", names)
        model_choice.set_speech(where, None, names)
        self.assertIn("speech.default", self.active())
        (self.repo / model_choice.SPEECH).write_text('{"model_size": 3}', encoding="utf-8")
        with self.assertRaisesRegex(model_choice.Refused, "has no model_size"):
            model_choice.with_speech(config, self.repo)


    def test_the_card_of_the_speech_model(self):
        config, where = self.config(), {"repo_root": self.repo, "dry_run": False}
        names = collect_models.speech_models(config, self.repo)
        with self.assertRaisesRegex(model_choice.Refused, "not a card"):
            model_choice.set_speech_card(where, "Card Z", ["Card X", "Card Y"])
        model_choice.set_speech_card(where, "Card Y", ["Card X", "Card Y"])
        stt = model_choice.with_speech(config, self.repo)["voice"]["stt"]
        self.assertEqual(("Card Y", "medium"), (stt["card"]["value"], stt["model_size"]["value"]))
        self.assertEqual({"speech.card.card-y"}, {a for a in self.active() if a.startswith("speech")})
        model_choice.set_speech(where, "large-v3:int8", names)
        stt = model_choice.with_speech(config, self.repo)["voice"]["stt"]
        self.assertEqual(("Card Y", "large-v3"), (stt["card"]["value"], stt["model_size"]["value"]),
                         "a new model keeps the card")
        self.assertEqual({"speech.card.card-y", "speech.large-v3.int8"},
                         {a for a in self.active() if a.startswith("speech")})
        model_choice.set_speech(where, None, names)
        self.assertNotIn("card", model_choice.with_speech(config, self.repo)["voice"]["stt"])

    def test_speech_shows_its_roles_and_its_card(self):
        rows = self.section()["speech"]["rows"]
        self.assertEqual(["Speech to text (STT)", "Text to speech (TTS)"], [r["role"] for r in rows])
        self.assertTrue(all(r["model"] and r["gpu"] for r in rows))
        self.assertIn("Card X", rows[0]["gpu"])
        self.assertIn("none", rows[1]["gpu"])

    def test_one_button_for_each_card_of_the_computer(self):
        with mock.patch.object(collect_models, "cards_of", return_value=base.TWO):
            entry = {a["id"]: a for a in collect_models.actions(self.config(), self.repo)}[
                "speech.card.card-y-small"]
        self.assertEqual(["--task", "speech", "--card", "Card Y small"], entry["argv"][-4:])
        self.assertEqual("choice_active", entry["verify"])

    def test_coding_shows_what_the_kit_uses_when_no_bench_gives_the_role(self):
        rows = self.section()["board"]["tasks"][0]["rows"]
        self.assertEqual([("Coder", "small"), ("Auditor", "small-2")],
                         [(r["title"], r["model"]) for r in rows if r["role"] != "challenger"])
        self.assertTrue(all(r["cards"] for r in rows))


class ButtonTest(ChoiceCase):
    def entries(self):
        """The whitelist, by identifier."""
        return {a["id"]: a for a in collect_models.actions(self.config(), self.repo)}

    def test_every_button_is_an_entry_of_the_list(self):
        entries, tasks = self.entries(), self.section()["board"]["tasks"]
        offered = {use["id"] for task in tasks for row in task["rows"] for use in row["use"]} - {None}
        self.assertEqual({"use.coding.coder.model-a", "use.coding.auditor.model-b",
                          "use.grading.ugs-grader.model-a", "use.grading.ugs-grader.model-b",
                          "use.grading.ugs-vision.model-a", "use.grading.ugs-vision.model-b",
                          "use.review.session.model-a", "use.review.session.model-b"}, offered)
        self.assertLessEqual(offered | {t["back"] for t in tasks if t["back"]}, set(entries))
        self.assertIsNone(next(t for t in tasks if t["id"] == "writing")["back"])
        for entry in entries.values():
            with self.subTest(action=entry["id"]):
                self.assertTrue(entry["destructive"] and entry["confirm"])
                self.assertIn(entry["verify"], rt_actions.VERIFIERS)
                self.assertFalse([a for a in entry["argv"] if "{" in a and a != "{powershell}"])

    def test_the_confirmation_says_what_else_the_choice_changes(self):
        """The note of the task is on the page after the choice, too late for the owner."""
        entries = self.entries()
        self.assertIn("claude-ollama", entries["use.review.session.model-a"]["confirm"])
        self.assertNotIn("claude-ollama", entries["use.coding.coder.model-a"]["confirm"])
        self.assertNotIn("restart", entries["speech.default"]["confirm"])

    def test_without_the_card_no_model_of_the_card_is_offered(self):
        for task in self.section(base.CARDS[1:])["board"]["tasks"]:
            for row in task["rows"]:
                for use in row["use"]:
                    self.assertIsNone(use["id"])
                    self.assertRegex(use["why"], "not connected|its own model")

    def test_a_button_is_judged_by_the_files(self):
        """The real runner: exit 0 is not enough, the choice must be in force."""
        done = subprocess.CompletedProcess([], 0, "", "")
        runner = rt_actions.Runner(
            self.repo, self.repo, {"timeout_s": 5, "action_log": str(self.repo / "log.jsonl"),
                                   "inbox_root": "x", "message_chars": 1, "output_tail_chars": 100},
            catalog={"actions": list(self.entries().values())}, run=lambda *a, **k: done,
            section_fn=lambda name: self.section())
        ask = {"id": "use.coding.coder.model-a", "confirm": True}
        self.assertEqual(("failed", False), tuple(runner.run(ask)[k] for k in ("status", "verified")))
        self.use("coding", "coder", "model-a")
        self.assertEqual(("ok", True), tuple(runner.run(ask)[k] for k in ("status", "verified")))
        self.assertEqual(409, runner.run({"id": ask["id"]})["http_status"])
        self.assertEqual(404, runner.run({"id": "use.coding.coder.x", "confirm": True})["http_status"])

    def test_the_speech_choice_is_judged_without_the_engines(self):
        with mock.patch.dict("os.environ", {"RT_ENGINE_HOME": ""}):
            section = self.section()
            self.assertEqual(("unavailable", ["speech.default"]),
                             (section["status"], section["active"]))
            self.assertEqual({"speech.default", "speech.medium.int8", "speech.large-v3.int8"},
                             set(self.entries()))
            runner = rt_actions.Runner(
                self.repo, self.repo, {"timeout_s": 5, "action_log": str(self.repo / "log.jsonl"),
                                       "inbox_root": "x", "message_chars": 1,
                                       "output_tail_chars": 100},
                catalog={"actions": list(self.entries().values())},
                run=lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""),
                section_fn=lambda name: self.section())
            self.assertTrue(runner.run({"id": "speech.default", "confirm": True})["verified"])
            self.assertFalse(runner.run({"id": "speech.medium.int8", "confirm": True})["verified"])


class CommandLineTest(unittest.TestCase):
    """The program itself, on the real repository and without a data folder."""

    def test_refusals_have_exit_code_2_and_a_reason(self):
        import os
        env = dict(os.environ, RT_ENGINE_HOME="")
        script = str(Path(model_choice.__file__))
        for args, reason in ((["--task", "coding", "--default"], "not installed on this computer"),
                             (["--task", "speech", "--model", "x:y"], "is not in stt-bench-config")):
            done = subprocess.run([sys.executable, script, *args], capture_output=True, text=True,
                                  env=env, timeout=60)
            self.assertEqual(2, done.returncode, done.stderr)
            self.assertIn(reason, done.stderr)

    def test_the_shipped_settings_are_complete(self):
        config = rt_state.load_config()
        tasks = rt_state.config_value(config, "meters", "tasks")
        self.assertEqual({"coding": "kit", "grading": "roles", "review": "roles", "writing": None},
                         {name: task.get("writes") for name, task in tasks.items()})
        self.assertEqual("off", rt_state.config_value(config, "meters", "efforts")[0])
        root = collect_models.engine_root(config, rt_state.REPO_ROOT)
        gateway = json.loads((root / "config/gateway.json").read_text(encoding="utf-8-sig"))
        kit = model_choice.kit_models(rt_state.REPO_ROOT, Path("no-such-folder"))
        for role in ("coder", "auditor"):
            self.assertTrue(model_choice.served_window(gateway, tasks["coding"]["set"], kit[role]),
                            "the set of the kit serves the models of its settings")
        self.assertIn(tasks["grading"]["set"], gateway["sets"])


if __name__ == "__main__":
    unittest.main()
