# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude Opus 5.6
# Created: 2026-12-26
"""Stable Aider prompts, so that a local engine can reuse the part it has already read.

Purpose: Aider keeps its files in Python sets, whose order changes at every start. The same rules, specification and
code then arrive in another order for each plan and the engine reads everything again. This module gives the files a
fixed order, from the least to the most changing. The installed Aider is not modified.
Use: put this folder in PYTHONPATH and set AIDER_STABLE_PROMPT=1. Second option, AIDER_PLAIN_COMMIT=1: the commit
message names the changed files and no model is asked (measured 2026-12-27: 6.4 s of reading for a message of 11
tokens). Third option, AIDER_READY=1: Aider imports everything, then waits on its standard input for one order from
aider-speed.ps1, so the next step starts without the import time. Fourth option, AIDER_SHORT_TESTS=1: the output of
the failed tests is sent once instead of twice, and one cause of failure is given in full only once (measured
2026-12-27: tests stopped by one missing key filled a context of 65,536 tokens). Fifth option, AIDER_SHORT_LEDGER=1: progress.md
is shown with the section of the current plan and the notes of the others, and audit.md is not added to the chat
because a message names it (measured 2026-12-27 on seven plans: finished plans filled up to 20,500 of the 40,000 tokens
of a prompt). The files stay whole. Sixth option,
AIDER_TEST_MEMO=<file>: the result of each test run is noted with its commit, so that the driver does not run the tests
of the same version again (measured 2026-12-27: about 160 s of a run of 2,016 s). Seventh option, AIDER_KEEP_EDITS=1: the edits of an answer are
applied even when its text names a file that is not in the chat. Aider 0.86.2 adds that file and drops the whole answer (measured 2026-12-28: 16 of 30
lost answers of the bench, up to 13,000 tokens each). Eighth option, AIDER_NO_BROWSER=1: no web page is opened. With --yes, Aider answers yes to
its own question "Open URL for more info?" when an answer reaches the token limit (seen 2026-12-28 during an unattended run). Without these variables, or outside Aider, nothing is done. If Aider changed and the patch no longer applies, Aider stops with an error that names the missing piece.
"""
import base64
import importlib.machinery
import json
import os
import re
import sys

# Working documents of a plan change at every plan, so they come after the code.
MOVING = re.compile(r"(?:plan\d+|progress|audit)\.md$", re.IGNORECASE)
PLAN = re.compile(r"plan\d+\.md$", re.IGNORECASE)
REVIEW = re.compile(r"-(plan\d+)-audit-sandbox$", re.IGNORECASE)  # folder that the driver gives to the reviewer
EDIT = re.compile(r"^>{5,9} REPLACE\s*$", re.MULTILINE)  # end of an edit block, as aider reads it
TASK = re.compile(r"\s*[-*] \[.\] ")
SHOWN_PLAN = [None]  # plan whose section of progress.md is in the prompt


def file_key(path, root):
    """
    --------------------------------------------------------------------------
    Purpose: Give the place of a file in the prompt, the least changing first.
    Inputs:  path (str): absolute path of the file. root (str): project folder.
    Outputs: tuple: (group, time of the last change, path). Groups: 0 files of
             the kit, 1 project documents, 2 skills of the kit (they change with
             the kind of step), 3 code, 4 plan and progress.
    --------------------------------------------------------------------------
    """
    full = os.path.normcase(os.path.abspath(path))
    if not full.startswith(os.path.normcase(os.path.abspath(root)) + os.sep):
        return (2 if os.sep + "skills" + os.sep in full else 0, 0, full)
    if MOVING.search(full):
        return (4, 0, full)
    if full.endswith(".md"):
        return (1, 0, full)
    try:
        return (3, os.stat(path).st_mtime_ns, full)
    except OSError:  # a file named by the plan but not created yet
        return (3, sys.maxsize, full)


class OrderedFiles(set):
    """A set of paths that is always read in the order of file_key. It behaves as a set for everything else."""

    def __init__(self, items=(), root="."):
        """Purpose: Keep the project folder with the paths. Inputs: items (iterable of str), root (str). Outputs: None."""
        super().__init__(items)
        self.root = root

    def __iter__(self):
        """Purpose: Read the paths in prompt order. Inputs: None. Outputs: iterator of str."""
        return iter(sorted(set.__iter__(self), key=lambda p: file_key(p, self.root)))


def ordered_attribute(name):
    """
    --------------------------------------------------------------------------
    Purpose: Build the property that turns each set given to Aider's attribute
             `name` into an OrderedFiles.
    Inputs:  name (str): attribute of aider's Coder.
    Outputs: property: reads and writes the ordered set. None stays None.
    --------------------------------------------------------------------------
    """
    slot = "_ordered_" + name

    def read(self):
        files = getattr(self, slot, None)
        if files is not None:  # the project folder is known only after the first files are added
            files.root = getattr(self, "root", None) or os.getcwd()
        return files

    def write(self, value):
        setattr(self, slot, None if value is None else OrderedFiles(set(value)))

    return property(read, write)


def plan_section(text, plan):
    """
    --------------------------------------------------------------------------
    Purpose: Find the section of one plan in progress.md.
    Inputs:  text (str): the file. plan (str): e.g. "plan2.md".
    Outputs: tuple: (start, end) of the section, heading included, or None.
    --------------------------------------------------------------------------
    """
    start = re.search(r"^##[ \t]+%s[ \t]*\r?$" % re.escape(plan), text, re.MULTILINE | re.IGNORECASE)
    if not start:
        return None
    after = re.compile(r"^##[ \t]", re.MULTILINE).search(text, start.end())
    return (start.start(), after.start() if after else len(text))


def short_ledger(text, plan):
    """
    --------------------------------------------------------------------------
    Purpose: Keep what a step needs of progress.md: the section of its plan,
             word for word, and before it the lines of the other sections that
             are not tasks (the notes left for the next plans).
    Inputs:  text (str): the file. plan (str): e.g. "plan2.md".
    Outputs: str: the shorter text, the whole text when the plan has no section.
    --------------------------------------------------------------------------
    """
    place = plan_section(text, plan)
    if place is None:
        return text
    notes = []
    for part in re.split(r"(?m)^(?=##[ \t])", text[: place[0]] + text[place[1]:]):
        lines = [line for line in part.splitlines(keepends=True) if not TASK.match(line)]
        if any(line.strip() and not line.startswith("## ") for line in lines):
            notes += lines
    before = "".join(notes).rstrip()
    return (before + "\n\n" if before else "") + text[place[0]:place[1]]


def current_plan(coder):
    """Purpose: Name the plan of this session. Inputs: coder (Coder). Outputs: str, or None unless exactly one plan is in the chat."""
    files = set(coder.abs_fnames or ()) | set(coder.abs_read_only_fnames or ())
    plans = {os.path.basename(f) for f in files if PLAN.match(os.path.basename(f))}
    plans |= {found.group(1) + ".md" for f in files if (found := REVIEW.search(os.path.dirname(f)))}  # the reviewer reads the plan in the message
    return plans.pop() if len(plans) == 1 else None


def patch_ledger(module):
    """
    --------------------------------------------------------------------------
    Purpose: Show the short progress.md, and leave audit.md out of the files
             added because a message names them.
    Inputs:  module: the loaded aider.coders.base_coder.
    Outputs: None. The class is changed in this process only.
    Raises:  RuntimeError: an expected method of Coder does not exist.
    --------------------------------------------------------------------------
    """
    for name in ("get_abs_fnames_content", "get_file_mentions"):
        if not hasattr(module.Coder, name):
            raise RuntimeError(f"aider-fast: Coder.{name} not found, this version of aider is not supported")
    contents, mentions = module.Coder.get_abs_fnames_content, module.Coder.get_file_mentions

    def shown(self):
        SHOWN_PLAN[0] = plan = current_plan(self)
        for fname, content in contents(self):
            yield fname, short_ledger(content, plan) if plan and os.path.basename(fname) == "progress.md" else content

    def named(self, *others, **more):
        return {f for f in mentions(self, *others, **more) if os.path.basename(f.replace("\\", "/")) != "audit.md"}

    module.Coder.get_abs_fnames_content, module.Coder.get_file_mentions = shown, named


def patch_ledger_edit(module):
    """
    --------------------------------------------------------------------------
    Purpose: Apply an edit of progress.md in the section that was shown, so a
             line that several plans have, like "- [ ] tests pass", changes in
             the right one. The whole file is tried only after it.
    Inputs:  module: the loaded aider.coders.editblock_coder.
    Outputs: None. The module is changed in this process only.
    Raises:  RuntimeError: do_replace does not exist.
    --------------------------------------------------------------------------
    """
    if not hasattr(module, "do_replace"):
        raise RuntimeError("aider-fast: do_replace not found, this version of aider is not supported")
    real = module.do_replace

    def in_section(fname, content, before_text, after_text, fence=None):
        if content and SHOWN_PLAN[0] and os.path.basename(str(fname)) == "progress.md":
            place = plan_section(content, SHOWN_PLAN[0])
            if place:
                part = content[place[0]:place[1]]
                changed = real(fname, part if part.endswith("\n") else part + "\n", before_text, after_text, fence)
                if changed:
                    return content[: place[0]] + changed + content[place[1]:]
        return real(fname, content, before_text, after_text, fence)

    module.do_replace = in_section


def patch_keep_edits(module):
    """
    --------------------------------------------------------------------------
    Purpose: Apply the edits of an answer that also names files outside the
             chat. An answer without edit is a real request to see a file, it
             keeps the behaviour of Aider.
    Inputs:  module: the loaded aider.coders.base_coder.
    Outputs: None. The class is changed in this process only.
    Raises:  RuntimeError: Coder.check_for_file_mentions does not exist.
    --------------------------------------------------------------------------
    """
    if not hasattr(module.Coder, "check_for_file_mentions"):
        raise RuntimeError("aider-fast: Coder.check_for_file_mentions not found, this version of aider is not supported")
    real = module.Coder.check_for_file_mentions
    module.Coder.check_for_file_mentions = lambda self, content: None if EDIT.search(content or "") else real(self, content)


def patch(module):
    """
    --------------------------------------------------------------------------
    Purpose: Install the ordered sets in aider's Coder class.
    Inputs:  module: the loaded aider.coders.base_coder.
    Outputs: None. The class is changed in this process only.
    Raises:  RuntimeError: an attribute expected in Coder does not exist.
    --------------------------------------------------------------------------
    """
    for name in ("abs_fnames", "abs_read_only_fnames"):
        if not hasattr(module.Coder, name):
            raise RuntimeError(f"aider-fast: Coder.{name} not found, this version of aider is not supported")
        setattr(module.Coder, name, ordered_attribute(name))


def plain_message(diffs):
    """
    --------------------------------------------------------------------------
    Purpose: Write a commit message from the names of the changed files.
    Inputs:  diffs (str): the text of git diff, or "Added NAME" for a file
             that git does not know yet.
    Outputs: str: one line, or None when no file name is found (Aider then
             reports that it has no message).
    --------------------------------------------------------------------------
    """
    names = re.findall(r"^(?:diff --git \"?a/.*? \"?b/|Added )(.*?)\"?$", diffs, re.MULTILINE)
    return "chore: update " + ", ".join(dict.fromkeys(n.replace("\\", "/") for n in names)) if names else None


def patch_commit(module):
    """
    --------------------------------------------------------------------------
    Purpose: Replace the request to the model by plain_message.
    Inputs:  module: the loaded aider.repo.
    Outputs: None. The class is changed in this process only.
    Raises:  RuntimeError: GitRepo.get_commit_message does not exist.
    --------------------------------------------------------------------------
    """
    if not hasattr(module.GitRepo, "get_commit_message"):
        raise RuntimeError("aider-fast: GitRepo.get_commit_message not found, this version of aider is not supported")
    module.GitRepo.get_commit_message = lambda self, diffs, *others, **more: plain_message(diffs)


def split_failure(block):
    """
    --------------------------------------------------------------------------
    Purpose: Read one failure of unittest.
    Inputs:  block (str): the text after a line of "=".
    Outputs: tuple: (name of the test, cause). The cause is the last place in
             the code with the exception text, None when it is not recognised.
    --------------------------------------------------------------------------
    """
    title = re.match(r"(?:ERROR|FAIL): (.+)", block)
    frames = [m.end() for m in re.finditer(r"^  File .*$", block, re.MULTILINE)]
    if not title or not frames:
        return (None, None)
    place = block[: frames[-1]].rsplit("\n", 1)[-1]
    raised = re.search(r"^\S.*", block[frames[-1]:], re.MULTILINE | re.DOTALL)
    return (title.group(1).strip(), (place, raised.group(0).strip()) if raised else None)


def group_failures(text):
    """
    --------------------------------------------------------------------------
    Purpose: Give each cause of failure in full once, then the names of the
             other tests stopped by it. Only an identical exception text at
             the same line of the same file counts as one cause.
    Inputs:  text (str): what the test command printed.
    Outputs: str: the shorter text. A text in another format is unchanged.
    --------------------------------------------------------------------------
    """
    parts = re.split(r"^={70}\r?\n", text, flags=re.MULTILINE)
    if len(parts) < 3:
        return text
    tail, end = re.search(r"^-{70}\r?\nRan \d+ tests? in ", parts[-1], re.MULTILINE), ""
    if tail:
        parts[-1], end = parts[-1][: tail.start()], parts[-1][tail.start():]
    kept, first, others = [], {}, {}
    for block in parts[1:]:
        name, cause = split_failure(block)
        if cause is not None and cause in first:
            others.setdefault(first[cause], []).append(name)
            continue
        if cause is not None:
            first[cause] = len(kept)
        kept.append(block)
    for place, names in others.items():
        more = "\n\nSame error at the same line in %d more:\n%s\n\n" % (len(names), "\n".join(names))
        kept[place] = kept[place].rstrip() + more
    return parts[0] + "".join("=" * 70 + "\n" + block for block in kept) + end


def patch_tests(module):
    """
    --------------------------------------------------------------------------
    Purpose: Send the output of the failed tests once, with grouped failures.
    Details: cmd_run adds the output to the chat, then returns it, and the
             caller sends the returned text as the next message. The first
             copy is removed here.
    Inputs:  module: the loaded aider.commands.
    Outputs: None. The class is changed in this process only.
    Raises:  RuntimeError: Commands.cmd_test does not exist.
    --------------------------------------------------------------------------
    """
    if not hasattr(module.Commands, "cmd_test"):
        raise RuntimeError("aider-fast: Commands.cmd_test not found, this version of aider is not supported")
    real = module.Commands.cmd_test

    def once(self, args):
        before = len(self.coder.cur_messages)
        errors = real(self, args)
        if not isinstance(errors, str):
            return errors
        added = self.coder.cur_messages[before:]
        if added and added[0].get("content") == errors:
            del self.coder.cur_messages[before:]
        return group_failures(errors)

    module.Commands.cmd_test = once


def patch_memo(module, path):
    """
    --------------------------------------------------------------------------
    Purpose: Note the output of each test run with the commit it was run on.
    Details: One JSON object per line: "commit" and "output". Nothing is noted
             outside git or when a tracked file holds a change that is not
             committed, because the commit would then not be what was tested.
    Inputs:  module: the loaded aider.commands. path (str): file to add to.
    Outputs: None. The class is changed in this process only.
    Raises:  RuntimeError: cmd_test or run_cmd does not exist.
    --------------------------------------------------------------------------
    """
    if not hasattr(module.Commands, "cmd_test") or not hasattr(module, "run_cmd"):
        raise RuntimeError("aider-fast: cmd_test or run_cmd not found, this version of aider is not supported")
    real_test, real_run = module.Commands.cmd_test, module.run_cmd

    def noted(self, args):
        git, outputs = getattr(self.coder.repo, "repo", None), []
        commit = git.head.commit.hexsha if git and not git.is_dirty(untracked_files=False) else None

        def run(*others, **more):
            result = real_run(*others, **more)
            outputs.append(result[1])
            return result

        module.run_cmd = run
        try:
            errors = real_test(self, args)
        finally:
            module.run_cmd = real_run
        if commit and len(outputs) == 1 and isinstance(outputs[0], str):
            with open(path, "a", encoding="ascii") as memo:  # ASCII: read by PowerShell 5.1 whatever the code page
                memo.write(json.dumps({"commit": commit, "output": outputs[0]}) + "\n")
        return errors

    module.Commands.cmd_test = noted


def patch_main(module):
    """
    --------------------------------------------------------------------------
    Purpose: Make aider's main import everything, then wait for one order.
    Details: The order is one line of base64: JSON with "cwd" and "argv". An
             input that closes without an order means that the driver ended.
    Inputs:  module: the loaded aider.main.
    Outputs: None. The new main returns the exit code of aider, 0 when no
             order came.
    Raises:  RuntimeError: an expected function of aider.main does not exist.
    --------------------------------------------------------------------------
    """
    if not hasattr(module, "main") or not hasattr(module, "load_slow_imports"):
        raise RuntimeError("aider-fast: aider.main has changed, this version of aider is not supported")
    real = module.main

    def wait_then_run():
        module.main = real
        module.load_slow_imports(swallow=False)
        line = sys.stdin.buffer.readline().strip().lstrip(b"\xef\xbb\xbf")
        if not line:
            return 0
        order = json.loads(base64.b64decode(line, validate=True))
        os.dup2(sys.stdout.fileno(), sys.stderr.fileno())  # one stream, as with 2>&1
        os.chdir(order["cwd"])
        sys.argv[1:] = order["argv"]
        return real()

    module.main = wait_then_run


PATCHES = {}  # module of aider: functions that change it once loaded


class Finder:
    """Import hook: load aider's module as usual, then apply its patch."""

    @staticmethod
    def find_spec(name, path=None, target=None):
        """Purpose: Wrap the loader of the modules in PATCHES. Inputs: those of an import finder. Outputs: ModuleSpec or None."""
        if name not in PATCHES:
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec is not None:
            load = spec.loader.exec_module
            spec.loader.exec_module = lambda module: (load(module), [change(module) for change in PATCHES[name]])[0]
        return spec


if os.environ.get("AIDER_STABLE_PROMPT") == "1":
    PATCHES["aider.coders.base_coder"] = [patch]
    # Faster start: litellm uses the price list it was installed with instead of downloading one, no update check.
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    os.environ.setdefault("AIDER_CHECK_UPDATE", "false")
if os.environ.get("AIDER_PLAIN_COMMIT") == "1":
    PATCHES["aider.repo"] = [patch_commit]
if os.environ.get("AIDER_SHORT_TESTS") == "1":
    PATCHES["aider.commands"] = [patch_tests]
if os.environ.get("AIDER_TEST_MEMO"):
    PATCHES.setdefault("aider.commands", []).append(lambda module: patch_memo(module, os.environ["AIDER_TEST_MEMO"]))
if os.environ.get("AIDER_SHORT_LEDGER") == "1":
    PATCHES.setdefault("aider.coders.base_coder", []).append(patch_ledger)
    PATCHES["aider.coders.editblock_coder"] = [patch_ledger_edit]
if os.environ.get("AIDER_KEEP_EDITS") == "1":
    PATCHES.setdefault("aider.coders.base_coder", []).append(patch_keep_edits)
if os.environ.get("AIDER_NO_BROWSER") == "1":
    import webbrowser
    webbrowser.open = lambda *args, **options: False  # the address stays in the output of Aider
if os.environ.pop("AIDER_READY", None) == "1":
    PATCHES["aider.main"] = [patch_main]
if PATCHES:
    sys.meta_path.insert(0, Finder)
