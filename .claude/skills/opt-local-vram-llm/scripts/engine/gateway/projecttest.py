# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Full level of the bench: a model alone writes a whole program with Aider, seven plans, then hidden checks give the score. No cloud model, no reviewer.
Usage: python projecttest.py LABEL [--port 8090] [--effort off] [--seeds 1,2,3] [--task robot] [--plans N] [--minutes M]        python projecttest.py --tests     unit tests of the current folder, protected
Output in LLMSERVE_OUT: LABEL-project.csv (one line per run: checks passed, time, tokens, speed, power), LABEL-run-SEED\\ (the program), its .logs\\result.json.
Every program written by the model runs in sandbox.py, Aider itself in aiderbox.py. The hidden checks are read after the last plan, never copied into the project.
Aider starts with the options of the kit (folder "fast" of task.json): files in a fixed order, no model asked for a commit message, short outputs. After M minutes no new work starts: the program is scored as it is.
Two forms of task.json. One language: "plans" is a list of Python modules, tested by unittest. Several languages: each plan names its files, its tests and its suite ("suites": program of the
closed box, arguments, expression that counts the tests), "given" files are copied and protected, "hidden" says in which folder each hidden file goes, "box" changes the limits of the box."""
import argparse, csv, json, os, re, shutil, subprocess, sys, time
import home, sandbox
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
FIRST = ("Execute {0}. Follow the working protocol you were given. A file that appears empty in the chat is a NEW file this plan asks you to create: write its whole content now with an edit block, "
         "and never ask to see it first. Every source file you create or change must have a matching test file of its own in a test folder (never test code inside the source file), written in the same "
         "step as the code and not deferred: a step is not done until its test exists and passes. Tick every completed step in the '## {0}' section of progress.md as you finish it, mark a blocked step "
         "[!] with one line saying what blocked it, and write into progress.md anything the next plan needs to know. Do not read or act on any other plan, and do not move or rename any file.")
FIX = "The tests of the project fail. Output:\n\n{1}\n\nFix the cause in the files of {0}, in the code or in the test, whichever is wrong according to spec.md. Do not weaken a test to make it pass."


LAUNCHER = os.path.join('.logs', 'tests.cmd')   # Aider started under PowerShell runs `powershell -Command ...`, which drops quotes and cuts a path at its space: the command must have neither (measured 2026-12-27)


def launcher_text():
    """Purpose: content of LAUNCHER, the tests of the current folder. Output: text of a cmd file; the console reads it as UTF-8, a % of a path is doubled."""
    return '@chcp 65001 >nul\n@"{}" -B "{}" --tests\n'.format(*(x.replace('%', '%%') for x in (sys.executable, os.path.abspath(__file__))))


FAST = dict(AIDER_STABLE_PROMPT='1', AIDER_PLAIN_COMMIT='1', AIDER_SHORT_TESTS='1', AIDER_SHORT_LEDGER='1', AIDER_KEEP_EDITS='1', AIDER_NO_BROWSER='1')   # a commit message asked to the model replaces the prompt that the engine holds: 90,844 of 1,909,080 tokens reused (2026-12-28)


def boxed(task): return dict(sandbox.settings(), **task.get('box', {}))


def tree(folder):
    """Output: list of (file, its folder inside the given one), empty when the folder does not exist."""
    return [(os.path.join(d, f), os.path.relpath(d, folder)) for d, _, names in os.walk(folder) for f in names]


def plan_of(task, i):
    """Purpose: one form for both kinds of task. Inputs: task, plan number from 1. Output: dict with files and tests (paths written by the model), suite (None: Python unittest), read (files of the plans before, same suite)."""
    if isinstance(task['plans'][0], str):
        n = task['plans'][i - 1]; return dict(files=[*task['data'], n + '.py'], tests=[f"{task['testFolder']}/test_{n}.py"], suite=None, read=[x + '.py' for x in task['plans'][:i - 1]])
    x = task['plans'][i - 1]; seen = [f for y in task['plans'][:i - 1] for f in y['files'] if y['suite'] == x['suite'] or f in task['shared']]; return dict(x, read=[f for f in dict.fromkeys(seen) if f not in x['files']])


def end_of(text, size=6000):
    """Purpose: the part of the output of the tests that is worth a message. Inputs: text, longest size. Output: its end; when Go stopped a blocked test, the part that names it, because the list of all its threads would hide it."""
    m = re.search(r'panic: test timed out after', text); start = max(0, m.start() - size // 3) if m else max(0, len(text) - size); return text[start:start + size]


def suite_tests(folder, seconds, suite, box):
    """Purpose: tests of one language, protected. Inputs: project, time limit, suite of the task, settings of the box. Output: as unit_tests."""
    code, text = sandbox.run(suite['arguments'], folder, box, seconds, program=suite.get('program')); n = sum(map(int, re.findall(suite['count'], text))) if suite.get('sum') else len(re.findall(suite['count'], text))
    return code == 0 and n > 0, end_of(text) + (f'\nSTOPPED: the tests ran for more than {seconds} s' if code == sandbox.TOO_LONG else ''), n


def all_tests(folder, task, done=None):
    """Purpose: every test of the project. Inputs: project, task, number of plans finished (None: all). Output: as unit_tests, one text."""
    if isinstance(task['plans'][0], str): return unit_tests(folder, task['testSeconds'], task['testFolder'])
    r = [suite_tests(folder, task['testSeconds'], task['suites'][s], boxed(task)) for s in dict.fromkeys(p['suite'] for p in task['plans'][:done])]; return all(x[0] for x in r), '\n\n'.join(x[1] for x in r if not x[0])[-6000:] or r[-1][1], sum(x[2] for x in r)


def unit_tests(folder, seconds, tests='Test'):
    """Purpose: unit tests of a project, protected. Inputs: project, time limit, folder of the tests. Output: (all pass and at least one test, end of the text, number of tests)."""
    code, text = sandbox.run(['-m', 'unittest', 'discover', '-s', tests, '-p', 'test_*.py'], folder, sandbox.settings(), seconds); m = re.findall(r'Ran (\d+) test', text); n = int(m[-1]) if m else 0
    return code == 0 and n > 0, text[-6000:] + (f'\nSTOPPED: the tests ran for more than {seconds} s' if code == sandbox.TOO_LONG else ''), n


def hidden_checks(folder, task, where):
    """Purpose: score of a finished program. Inputs: project, task, folder of the task. Output: list of (name, passed, reason); a check without answer counts as failed."""
    more = [(os.path.join(where, 'hidden', f), to) for f, to in task.get('hidden', {}).items()] + tree(os.path.join(where, 'given'))   # the given files again: a model may have changed them
    _, text = sandbox.run(['accept.py', '.'], folder, boxed(task), task['acceptSeconds'], files=[os.path.join(where, 'accept.py'), *more])
    r = [(m[2].strip(), m[1] == 'PASS') for m in re.finditer(r'(?m)^(PASS|FAIL) (.*)$', text)][:task['checks']]; return r + [('no answer: stopped or crashed', False)] * (task['checks'] - len(r))


def requests_of(path, skip):
    """Inputs: file of the measures of the server, number of lines already used. Output: the new lines."""
    if not os.path.exists(path): return []
    with open(path, encoding='utf-8', newline='') as f: return list(csv.DictReader(f))[skip:]


def total(rows, wall_ms):
    """Purpose: one line of measures for a run, from its requests. Inputs: requests, duration of the run in ms. Output: dict; a measure that the engine does not give is left out."""
    n = lambda k: [float(r[k]) for r in rows if r.get(k) not in (None, '')]
    out = dict(requests=len(rows), prompt_tokens=int(sum(n('prompt_tokens'))), output_tokens=int(sum(n('output_tokens'))), decode_ms=round(sum(n('decode_ms')), 1), total_ms=round(wall_ms, 1)); w = n('total_ms')
    for k, how in dict(jitter_ms=None, power_mean_w=None, temp_mean_c=None, power_min_w=min, temp_min_c=min, power_max_w=max, temp_max_c=max, vram_max_mib=max).items():
        v = n(k)
        if v and len(v) == len(w): out[k] = how(v) if how else round(sum(a * b for a, b in zip(v, w)) / sum(w), 1)
    return out


class Project:
    """One program written from nothing."""

    def __init__(self, folder, task, where, port, effort, seed, minutes=None):
        """Inputs: new folder, task, folder of the task, port of the model, effort, seed, limit of the run in minutes (None: no limit). Raises FileExistsError when the folder exists."""
        self.p, self.task, self.effort = folder, task, effort; self.plans = os.path.join(folder, 'docs', 'plans'); self.logs = os.path.join(folder, '.logs'); self.kit = os.path.join(ROOT, task['kit']); fast = os.path.join(ROOT, task['fast']); self.end = time.time() + minutes * 60 if minutes else float('inf')
        self.python = os.path.expandvars(task['aiderPython']); need = [self.python, os.path.join(fast, 'sitecustomize.py'), *(os.path.join(self.kit, x) for x in ('conventions.md', 'rules.md', 'aider.conf.yml'))]; missing = [x for x in need if not os.path.exists(x)]
        if missing: raise RuntimeError('missing: ' + ', '.join(missing))
        os.makedirs(folder); shutil.copytree(os.path.join(where, 'plans'), self.plans); os.makedirs(self.logs)
        given = tree(os.path.join(where, 'given')); self.given = ['/'.join(os.path.normpath(os.path.join(to, os.path.basename(f))).split(os.sep)) for f, to in given]
        for f, to in given: os.makedirs(os.path.join(folder, to), exist_ok=True); shutil.copy(f, os.path.join(folder, to));
        most = task['maxTokens'][effort]; self.write('.gitignore', '.logs/\n.aider*\n__pycache__/\n'); self.write(LAUNCHER, launcher_text())
        self.write('.logs/settings.yml', f'- name: openai/local\n  edit_format: diff\n  use_repo_map: true\n  use_temperature: {task["temperature"]}\n  editor_edit_format: editor-diff\n  extra_params:\n    top_p: {task["topP"]}\n    max_tokens: {most}\n    extra_body:\n      reasoning_effort: "{effort}"\n      seed: {seed}\n')
        self.write('.logs/meta.json', json.dumps({'openai/local': dict(max_input_tokens=65536, max_output_tokens=most, max_tokens=most, input_cost_per_token=0, output_cost_per_token=0, litellm_provider='openai', mode='chat')}))
        self.env = dict(os.environ, OPENAI_API_BASE=f'http://127.0.0.1:{port}/v1', OPENAI_API_KEY='local', PYTHONUTF8='1', AIDER_ANALYTICS='false', LITELLM_LOCAL_MODEL_COST_MAP='True', PYTHONDONTWRITEBYTECODE='1', SANDBOX_SECONDS=str(task['testSeconds']), PROJECT_TESTED=os.path.abspath(os.path.join(self.logs, 'tested.txt')), PROJECT_GIVEN=';'.join(self.given), PYTHONPATH=fast, **FAST); [self.env.pop(k, None) for k in ('AIDER_READY', 'AIDER_TEST_MEMO')]
        for x in (['init', '-b', 'work'], ['config', 'user.name', 'local-model'], ['config', 'user.email', 'local-model@example.org'], ['config', 'core.hooksPath', '.logs/none'], ['add', '-A'], ['commit', '-qm', 'plans']): self.git(*x)

    def write(self, name, text):
        with open(os.path.join(self.p, name), 'w', encoding='utf-8', newline='\n') as f: f.write(text)

    def git(self, *x, must=True): return subprocess.run(['git', *x], cwd=self.p, capture_output=True, text=True, check=must, timeout=60)

    def aider(self, i, message, log):
        """Purpose: one pass of Aider on one plan. Inputs: plan number, message, name of the log. Raises RuntimeError when Aider itself fails, subprocess.TimeoutExpired after the limit of the task or of the run."""
        left = min(self.task['minutesPerPlan'] * 60, self.end - time.time())
        if left <= 0: raise subprocess.TimeoutExpired('aider', 0)
        j = lambda *x: os.path.join(self.p, *x); x = plan_of(self.task, i); edit = [os.path.join(self.plans, 'progress.md'), *map(j, x['files']), *map(j, x['tests'])]; self.env['PROJECT_SUITE'] = json.dumps(dict(self.task['suites'][x['suite']], box=self.task.get('box', {}))) if x['suite'] else ''
        for f in edit: os.makedirs(os.path.dirname(f), exist_ok=True); open(f, 'a').close()
        self.write(f'.logs/{log}-message.txt', message); read = [os.path.join(self.kit, x) for x in ('conventions.md', 'rules.md')] + [os.path.join(self.plans, x) for x in ('spec.md', f'plan{i}.md')] + [j(f) for f in x['read'] + [g for g in self.given if not g.endswith('.lock')] if os.path.exists(j(f))]
        c = [self.python, os.path.join(HERE, 'aiderbox.py'), '--config', os.path.join(self.kit, 'aider.conf.yml'), '--model', 'openai/local', '--model-settings-file', j('.logs', 'settings.yml'), '--model-metadata-file', j('.logs', 'meta.json'), '--map-tokens', str(self.task['mapTokens']), '--max-chat-history-tokens', str(self.task['chatHistoryTokens']),
             '--auto-test', '--test-cmd', LAUNCHER]
        for r in read: c += ['--read', r]
        c += edit + ['--message-file', j('.logs', log + '-message.txt'), '--yes', '--no-check-update', '--no-suggest-shell-commands', '--no-detect-urls', '--no-analytics', '--no-show-model-warnings', '--no-pretty', '--no-stream', '--timeout', '900', '--llm-history-file', j('.logs', log + '-llm.txt')]
        with open(j('.logs', log + '.log'), 'w', encoding='utf-8') as f: r = subprocess.run(c, cwd=self.p, env=self.env, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=left)
        if r.returncode: raise RuntimeError(f'Aider stopped with code {r.returncode}, see {log}.log')
        with open(j('.logs', log + '.log'), encoding='utf-8', errors='replace') as f: edited = re.search(r'(?m)^Applied edit to ', f.read())
        if edited and not os.path.exists(self.env['PROJECT_TESTED']): raise RuntimeError(f'Aider changed files but its test command never ran, the score would be false: see {log}.log')

    def build(self, plans):
        """Purpose: all the plans, one after the other. Input: number of plans. Output: list of dict, one per plan. A plan that takes too long is kept as it is: the checks will tell. A plan that never started, for lack of time, is green False without test."""
        out = []
        for i in range(1, plans + 1):
            s, n, late = time.time(), 0, False
            if s >= self.end: out.append(dict(plan=i, green=False, tests=0, fixes=0, seconds=0, too_long=True)); print(out[-1], flush=True); continue
            try:
                self.aider(i, FIRST.format(f'plan{i}.md'), f'plan{i}'); ok, text, k = self.tests(i)
                while not ok and n < self.task['fixes']: n += 1; self.aider(i, FIX.format(f'plan{i}.md', text), f'plan{i}-fix{n}'); ok, text, k = self.tests(i)
            except subprocess.TimeoutExpired: late = True; ok, text, k = self.tests(i)
            self.git('add', '-A'); self.git('commit', '-qm', f'after plan {i}', must=False); out.append(dict(plan=i, green=ok, tests=k, fixes=n, seconds=round(time.time() - s, 1), too_long=late)); print(out[-1], flush=True)
        return out

    def tests(self, i): return all_tests(self.p, self.task, i)


def main():
    """Purpose: command line. Output: exit code (0 finished, 1 failure of the tools; a bad program is a result, not a failure)."""
    a = argparse.ArgumentParser(); a.add_argument('label', nargs='?'); a.add_argument('--port', type=int, default=8090); a.add_argument('--effort', default='off'); a.add_argument('--seeds', default='1,2,3'); a.add_argument('--task', default='robot'); a.add_argument('--plans', type=int); a.add_argument('--minutes', type=float); a.add_argument('--tests', action='store_true'); a = a.parse_args()
    if a.tests and os.environ.get('PROJECT_TESTED'): open(os.environ['PROJECT_TESTED'], 'a').close()   # proof that the model received the result of its tests
    if a.tests: s = json.loads(os.environ.get('PROJECT_SUITE') or 'null'); limit = int(os.environ.get('SANDBOX_SECONDS', '120')); ok, text, _ = suite_tests('.', limit, s, boxed(s)) if s else unit_tests('.', limit); sys.stdout.reconfigure(encoding='utf-8', errors='replace'); print(text); return 0 if ok else 1
    out = os.environ.get('LLMSERVE_OUT') or home.data('results', 'gateway'); where = os.path.join(ROOT, 'bench', a.task); task = sandbox.settings(os.path.join(where, 'task.json')); lines = []; f = os.path.join(out, a.label + '-requests.csv')
    for seed in map(int, a.seeds.split(',')):
        skip, t = len(requests_of(f, 0)), time.time(); p = Project(os.path.join(out, f'{a.label}-run-{seed}'), task, where, a.port, a.effort, seed, a.minutes); plans = p.build(a.plans or len(task['plans'])); wall = (time.time() - t) * 1000
        checks = hidden_checks(p.p, task, where); m = total(requests_of(f, skip), wall)
        if not m['requests']: raise RuntimeError('the server recorded no request')
        r = dict(seed=seed, passed=sum(ok for _, ok in checks), checks=len(checks), plans_green=sum(x['green'] for x in plans), fixes=sum(x['fixes'] for x in plans), own_tests=max(x['tests'] for x in plans), time_over=int(any(x['too_long'] for x in plans)), **m); lines.append(r)
        p.write('.logs/result.json', json.dumps(dict(r, plans=plans, hidden=checks), indent=1)); print(f"{a.label} run {seed}: {r['passed']} of {r['checks']} hidden checks, {r['plans_green']} of {len(plans)} plans green, {wall / 1000:.0f} s", flush=True)
        with open(os.path.join(out, a.label + '-project.csv'), 'w', newline='', encoding='utf-8') as h: w = csv.DictWriter(h, sorted({k for x in lines for k in x}, key=[*dict.fromkeys(k for x in lines for k in x)].index)); w.writeheader(); w.writerows(lines)   # after every run, an interruption keeps the finished ones
    return 0


if __name__ == '__main__': sys.exit(main())
