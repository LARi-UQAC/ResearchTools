# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude Opus 5.6
# Created: 2026-12-26
"""Proves the order of the files in the prompt, that nothing happens without the option, and the refusal of an unknown Aider."""
import base64
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

SOURCE = pathlib.Path(__file__).resolve().parents[1] / "aider-fast" / "sitecustomize.py"


def load(option):
    """Purpose: Load the module with the option set or not. Inputs: option (str or None). Outputs: (module, hooks added)."""
    before, saved = list(sys.meta_path), os.environ.pop("AIDER_STABLE_PROMPT", None)
    if option is not None:
        os.environ["AIDER_STABLE_PROMPT"] = option
    try:
        spec = importlib.util.spec_from_file_location("aider_fast_under_test", SOURCE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module, len(sys.meta_path) - len(before)
    finally:
        sys.meta_path[:] = before
        os.environ.pop("AIDER_STABLE_PROMPT", None)
        if saved is not None:
            os.environ["AIDER_STABLE_PROMPT"] = saved


class AiderFastTest(unittest.TestCase):
    """Order, option and refusal."""

    def test_order_from_least_to_most_changing(self):
        module, _ = load(None)
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as kit:
            names = ["plan2.md", "progress.md", "new.py", "old.py", "spec.md"]
            for name in names:
                pathlib.Path(root, name).write_text("x")
            pathlib.Path(kit, "rules.md").write_text("x")
            os.utime(os.path.join(root, "old.py"), (1000, 1000))
            os.utime(os.path.join(root, "new.py"), (2000, 2000))
            coder = type("Coder", (), {"files": module.ordered_attribute("files"), "root": root})()
            coder.files = {os.path.join(root, n) for n in names + ["missing.py"]} | {os.path.join(kit, "rules.md")}
            order = [os.path.basename(p) for p in coder.files]
            self.assertEqual(order, ["rules.md", "spec.md", "old.py", "new.py", "missing.py", "plan2.md", "progress.md"])

    def test_still_a_set(self):
        module, _ = load(None)
        files = module.OrderedFiles({"b", "a"})
        files.add("c")
        files.discard("a")
        self.assertEqual(files | {"d"}, {"b", "c", "d"})
        self.assertNotIn("a", files)

    def test_nothing_without_the_option(self):
        self.assertEqual(load(None)[1], 0)
        self.assertEqual(load("0")[1], 0)
        self.assertEqual(load("1")[1], 1)

    def test_commit_message_without_a_model(self):
        module, _ = load(None)
        diffs = "diff --git a/world.py b/world.py\n+x\ndiff --git a/Test/t.py b/Test/t.py\n-y\n"
        repo = types.SimpleNamespace(GitRepo=type("GitRepo", (), {"get_commit_message": None}))
        module.patch_commit(repo)
        self.assertEqual(repo.GitRepo().get_commit_message(diffs, "context", "English"), "chore: update world.py, Test/t.py")
        self.assertIsNone(module.plain_message("nothing changed"))
        self.assertEqual(module.plain_message("Added Test\\new.py\n"), "chore: update Test/new.py")
        with self.assertRaises(RuntimeError):
            module.patch_commit(types.SimpleNamespace(GitRepo=type("GitRepo", (), {})))
        self.assertEqual(list(module.PATCHES), [])

    def test_failed_tests_are_sent_once_and_grouped(self):
        module, _ = load(None)
        line, dash = "=" * 70 + "\n", "-" * 70 + "\n"

        def failure(name, text, at=5):
            return (f"{line}ERROR: {name}\n{dash}Traceback (most recent call last):\n  File \"t.py\", line {len(name)}, in x\n"
                    f"    y()\n  File \"world.py\", line {at}, in need\n    raise KeyError(k)\n{text}\n\n")

        end = f"{dash}Ran 5 tests in 0.1s\n\nFAILED (errors=5)\n"
        text = "EEEEE\n" + failure("a", "KeyError: 'k'") + failure("bb", "KeyError: 'k'") + failure("ccc", "KeyError: 'other'") \
            + failure("dddd", "KeyError: 'k'", at=6) + failure("eeeee", "KeyError: 'k'") + end
        short = module.group_failures(text)
        self.assertEqual(short.count("Traceback"), 3)  # one per cause: same text at another line is another cause
        self.assertIn("Same error at the same line in 2 more:\nbb\neeeee\n", short)
        self.assertTrue(short.endswith(end))
        self.assertTrue(all(name in short for name in ("ccc", "dddd", "KeyError: 'other'")))
        for other in ("no failure block", "EE\n" + failure("a", "KeyError: 'k'") + end, line + "x\n" + line + "y\n"):
            self.assertEqual(module.group_failures(other), other)

        def cmd_test(self, args):
            if args == "ok":
                return None
            self.coder.cur_messages += [{"role": "user", "content": text}, {"role": "assistant", "content": "Ok."}]
            return text

        commands = types.SimpleNamespace(Commands=type("Commands", (), {"cmd_test": cmd_test}))
        module.patch_tests(commands)
        one = commands.Commands()
        one.coder = types.SimpleNamespace(cur_messages=[{"role": "user", "content": "task"}])
        self.assertIsNone(one.cmd_test("ok"))
        self.assertEqual(one.cmd_test("bad"), short)
        self.assertEqual([m["content"] for m in one.coder.cur_messages], ["task"])
        with self.assertRaises(RuntimeError):
            module.patch_tests(types.SimpleNamespace(Commands=type("Commands", (), {})))

    def test_a_result_is_noted_with_its_commit(self):
        module, _ = load(None)
        real = lambda command, **more: (1, "Ran 2 tests \u00e9\nFAILED (errors=1)")

        def cmd_test(self, args):
            return commands.run_cmd(args)[1]

        commands = types.SimpleNamespace(run_cmd=real, Commands=type("Commands", (), {"cmd_test": cmd_test}))
        with tempfile.TemporaryDirectory() as folder:
            memo = os.path.join(folder, "results.jsonl")
            module.patch_memo(commands, memo)
            one, dirty = commands.Commands(), [False]
            commit = types.SimpleNamespace(hexsha="abc")
            git = types.SimpleNamespace(head=types.SimpleNamespace(commit=commit), is_dirty=lambda untracked_files: dirty[0])
            one.coder = types.SimpleNamespace(repo=types.SimpleNamespace(repo=git))
            self.assertIn("FAILED", one.cmd_test("run"))
            dirty[0] = True  # a change that is not committed: the commit is not what was tested
            one.cmd_test("run")
            one.coder.repo = None  # the reviewer works without git
            one.cmd_test("run")
            with open(memo, encoding="ascii") as f:
                lines = [json.loads(line) for line in f]
        self.assertEqual(lines, [{"commit": "abc", "output": "Ran 2 tests \u00e9\nFAILED (errors=1)"}])
        self.assertIs(commands.run_cmd, real)
        with self.assertRaises(RuntimeError):
            module.patch_memo(types.SimpleNamespace(Commands=type("Commands", (), {})), "unused")

    def test_waiting_aider_takes_one_order(self):
        module, _ = load(None)
        seen = []
        order = base64.b64encode(json.dumps({"cwd": os.getcwd(), "argv": ["--message", "h\u00e9"]}).encode()) + b"\n"
        for given, code, after in ((order, 7, ["ready", ["--message", "h\u00e9"]]), (b"", 0, ["ready"])):
            seen.clear()
            stdin = types.SimpleNamespace(buffer=io.BytesIO(given))
            with mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "argv", ["aider"]), mock.patch.object(os, "dup2"):
                main = types.SimpleNamespace(main=lambda: seen.append(sys.argv[1:]) or 7, load_slow_imports=lambda swallow: seen.append("ready"))
                module.patch_main(main)
                self.assertEqual(main.main(), code)
            self.assertEqual(seen, after)
        with self.assertRaises(RuntimeError):
            module.patch_main(types.SimpleNamespace(main=None))

    def test_faster_start_only_with_the_option_and_never_over_a_choice(self):
        names = ("LITELLM_LOCAL_MODEL_COST_MAP", "AIDER_CHECK_UPDATE")
        clean = {k: v for k, v in os.environ.items() if k not in names}
        with mock.patch.dict(os.environ, clean, clear=True):
            load("0")
            self.assertFalse(any(n in os.environ for n in names))
            os.environ["AIDER_CHECK_UPDATE"] = "true"  # a value chosen by the user is kept
            load("1")
            self.assertEqual([os.environ.get(n) for n in names], ["True", "true"])

    LEDGER = ("# Progress\n\nMarks explained.\n- [x] audit: old line without a section\n\n## plan1.md\n- [x] tests pass\n- [ ] tests pass\n\n"
              "Note: angles are in degrees.\n\n## plan2.md\n- [x] world.py\n- [ ] tests pass\n\n## plan3.md\n- [ ] app.py\n")

    def test_only_the_current_plan_and_the_notes_of_the_others(self):
        module, _ = load(None)
        short = module.short_ledger(self.LEDGER, "plan2.md")
        self.assertTrue(short.endswith("## plan2.md\n- [x] world.py\n- [ ] tests pass\n\n"))
        self.assertIn("Note: angles are in degrees.", short)
        self.assertNotIn("old line", short)
        self.assertNotIn("plan3.md", short)
        self.assertNotIn("app.py", short)
        self.assertEqual(module.short_ledger(self.LEDGER, "plan9.md"), self.LEDGER)
        crlf = self.LEDGER.replace("\n", "\r\n")
        self.assertEqual(module.short_ledger(crlf, "plan2.md").replace("\r\n", "\n"), short)

    def fake_aider(self, module, chat, read):
        """Purpose: A small Coder with the methods that are changed. Inputs: module, editable paths, read-only paths. Outputs: Coder."""
        ledger = self.LEDGER

        class Coder:
            abs_fnames, abs_read_only_fnames = chat, read

            def get_abs_fnames_content(self):
                for name in self.abs_fnames:
                    yield name, ledger

            def get_file_mentions(self, content, ignore_current=False):
                return {"docs\\audit.md", "world.py"}

        module.patch_ledger(types.SimpleNamespace(Coder=Coder))
        return Coder()

    def test_the_prompt_is_short_and_the_report_is_not_added(self):
        module, _ = load(None)
        coder = self.fake_aider(module, ["/p/progress.md", "/p/world.py"], ["/p/plan2.md"])
        shown = dict(coder.get_abs_fnames_content())
        self.assertNotIn("plan3.md", shown["/p/progress.md"])
        self.assertEqual(shown["/p/world.py"], self.LEDGER)
        self.assertEqual(coder.get_file_mentions("see audit.md"), {"world.py"})
        for plans in ([], ["/p/plan1.md", "/p/plan2.md"]):  # the final audit has no plan, or several: the whole file
            self.assertEqual(dict(self.fake_aider(module, ["/p/progress.md"], plans).get_abs_fnames_content())["/p/progress.md"], self.LEDGER)
        review = self.fake_aider(module, [os.path.join("logs", "20261227-plan2-audit-sandbox", "progress.md")], [])
        self.assertNotIn("plan3.md", "".join(dict(review.get_abs_fnames_content()).values()))
        with self.assertRaises(RuntimeError):
            module.patch_ledger(types.SimpleNamespace(Coder=type("Coder", (), {})))

    def test_edits_are_kept_when_the_answer_names_another_file(self):
        module, _ = load(None)
        asked = []
        coder = type("Coder", (), {"check_for_file_mentions": lambda self, content: asked.append(content) or "added"})
        module.patch_keep_edits(types.SimpleNamespace(Coder=coder))
        edit = "See service/server.go.\n\na.py\n<<<<<<< SEARCH\n=======\nx = 1\n>>>>>>> REPLACE\n"
        self.assertIsNone(coder().check_for_file_mentions(edit))
        self.assertEqual(asked, [])
        for text in ("I need service/server.go.", "a >>>>>>> REPLACE inside a line", ""):
            self.assertEqual(coder().check_for_file_mentions(text), "added")
        with self.assertRaises(RuntimeError):
            module.patch_keep_edits(types.SimpleNamespace(Coder=type("Other", (), {})))

    def test_no_web_page_is_opened(self):
        folder = str(pathlib.Path(__file__).resolve().parent.parent / "aider-fast")
        code = "import webbrowser, sys; o = webbrowser.open; sys.exit(3 if o.__name__ == 'open' else int(o('http://127.0.0.1:9')))"
        env = {k: v for k, v in os.environ.items() if not k.startswith("AIDER_")}
        for value, expected in ((None, 3), ("1", 0)):  # without the option, the function of Python stays
            asked = dict(env, PYTHONPATH=folder, **({"AIDER_NO_BROWSER": value} if value else {}))
            self.assertEqual(subprocess.run([sys.executable, "-c", code], env=asked, timeout=60).returncode, expected)

    def test_an_edit_lands_in_the_section_shown(self):
        module, _ = load(None)
        calls = []

        def replace(fname, content, before, after, fence=None):
            calls.append(content)
            return (content + after if not before else content.replace(before, after, 1)) if before in content else None

        edit = types.SimpleNamespace(do_replace=replace)
        module.patch_ledger_edit(edit)
        module.SHOWN_PLAN[0] = "plan2.md"
        done = edit.do_replace("/p/progress.md", self.LEDGER, "- [ ] tests pass", "- [x] tests pass")
        self.assertEqual(done, self.LEDGER.replace("world.py\n- [ ] tests", "world.py\n- [x] tests"))
        added = edit.do_replace("/p/progress.md", self.LEDGER, "", "- [ ] audit: new\n")
        self.assertIn("- [ ] tests pass\n\n- [ ] audit: new\n## plan3.md", added)
        self.assertIn("degrees!", edit.do_replace("/p/progress.md", self.LEDGER, "degrees.", "degrees!"))  # a note of another plan
        self.assertIsNone(edit.do_replace("/p/progress.md", self.LEDGER, "absent", "x"))
        calls.clear()
        edit.do_replace("/p/world.py", self.LEDGER, "- [ ] tests pass", "x")
        self.assertEqual(calls, [self.LEDGER])  # another file is untouched by the option
        with self.assertRaises(RuntimeError):
            module.patch_ledger_edit(types.SimpleNamespace())

    def test_skills_after_the_specification(self):
        module, _ = load(None)
        root, kit = os.path.join(os.sep, "p"), os.path.join(os.sep, "kit")
        paths = [os.path.join(kit, "skills", "tdd", "SKILL.md"), os.path.join(root, "spec.md"), os.path.join(kit, "rules.md")]
        self.assertEqual([os.path.basename(p) for p in sorted(paths, key=lambda p: module.file_key(p, root))], ["rules.md", "spec.md", "SKILL.md"])

    def test_unknown_aider_is_refused(self):
        module, _ = load(None)
        with self.assertRaises(RuntimeError):
            module.patch(types.SimpleNamespace(Coder=type("Coder", (), {"abs_fnames": None})))


if __name__ == "__main__":
    unittest.main()
