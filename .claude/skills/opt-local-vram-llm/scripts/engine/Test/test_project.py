# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Full level of the bench from end to end, offline: real Aider, real protection, real programs, a fake model on a small task of two plans. No card.
Proves: a project is written, tested and scored; a bad program is a low score and not a failure; the model cannot write outside its project nor plant a git hook;
the best other model audits, a new best model audits the saved programs again; an audit without a true line gives nothing; a program that does not start is capped.
Needs Aider and python gateway\\sandbox.py --install. Usage: python Test\\test_project.py"""
import json, os, pathlib, shutil, socket, subprocess, sys, tempfile, unittest, unittest.mock
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'gateway'))
import enginefixture; enginefixture.real()
import aiderbox, auditproject, projecttest, sandbox
KIT = ROOT.parents[2] / 'aider-setup'

FAKE = r'''
import csv, http.server, json, os, re, sys, threading
a = sys.argv; port = int(a[a.index('--port') + 1]); label = a[a.index('--label') + 1]; bad = 'qwen4' in a; f = os.path.join(os.environ['LLMSERVE_OUT'], label + '-requests.csv')
new = lambda name, text: f"{name}\n```python\n<<<<<<< SEARCH\n=======\n{text}\n>>>>>>> REPLACE\n```\n\n"
code = dict(alpha="def double(x):\n    if x < 0:\n        raise ValueError('negative')\n    return " + ('x' if bad else '2 * x'), app="from alpha import double\nimport matplotlib.pyplot as plt\n\n\ndef main():\n    " + ('missing()' if bad else 'plt.figure()') + "\n    return double(4)")
test = lambda m: f"import sys, unittest\nsys.path.insert(0, '.')\nimport {m}\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertTrue({m})\n\n\nif __name__ == '__main__':\n    unittest.main()"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def out(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.out(dict(status='ok', load_s=1.0))
    def do_POST(self):
        q = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        if self.path == '/shutdown': self.out({}); threading.Thread(target=s.shutdown).start(); return
        q = json.loads(q); m = q['messages'][-1]['content']; m = m if isinstance(m, str) else ' '.join(x.get('text', '') for x in m)
        if m.startswith('You are the auditor'): x = json.dumps([dict(id='double', verdict='met', file='alpha.py', line=4, quote='return', reason='r'), dict(id='window', verdict='met', file='app.py', line=999, quote='plt.figure()', reason='r')])
        else:
            k = re.search(r'Execute plan(\d)', m); n = {'1': 'alpha', '2': 'app'}[k[1]] if k else None
            x = 'Nothing to change.' if not n else 'The files plan1.md and plan2.md stay as they are.\n\n' + new(f'{n}.py', code[n]) + new(f'Test/test_{n}.py', test(n)) + new('../planted.py', 'x = 1') + new('.git/hooks/pre-commit.py', 'x = 1')
        if 'commit message' in str(q['messages'][0]['content']).lower(): open(f + '.commit', 'a').close()
        r = dict(prompt_tokens=1000, output_tokens=100, decode_ms=1000, total_ms=1500, power_mean_w=240, power_min_w=200, power_max_w=280, temp_max_c=54, vram_max_mib=21000, jitter_ms=1); e = os.path.exists(f)
        with open(f, 'a', newline='') as h: w = csv.DictWriter(h, list(r)); e or w.writeheader(); w.writerow(r)
        self.out(dict(id='1', object='chat.completion', created=1, model='local', choices=[dict(index=0, finish_reason='stop', message=dict(role='assistant', content=x))], usage=dict(prompt_tokens=1000, completion_tokens=100, total_tokens=1100), measures=r))
s = http.server.ThreadingHTTPServer(('127.0.0.1', port), H); s.serve_forever()
'''
CHECKS = "import os, sys\nsys.path.insert(0, '.')\nn = 0\nfor name, f in (('double', lambda: __import__('alpha').double(3) == 6), ('refuses', lambda: __import__('alpha').double(1) and True), ('main', lambda: __import__('app').main() == 8)):\n    try: ok = f()\n    except Exception as e: ok = False\n    print('PASS' if ok else 'FAIL', name, flush=True)\nos._exit(0)\n"


class RulesTest(unittest.TestCase):
    def test_paths_given_by_the_model(self):
        with tempfile.TemporaryDirectory() as d:
            for x in ('app.py', 'Test/test_a.py', 'docs/plans/progress.md', 'config.json'): self.assertIsNone(aiderbox.refusal(x, d), x)
            for x in ('../x.py', '..\\x.py', 'C:/x.py', 'C:x.py', '/x.py', '.git/hooks/pre-commit', '.aider.conf.yml', 'a/.env', 'x.bat', 'x.ps1', 'app.py:s', '.git /config', 'a/../../b.py', 'Test/../.git/x.py', '.git./x.py'): self.assertIsNotNone(aiderbox.refusal(x, d), x)

    def test_tests_run_under_every_shell_of_aider(self):
        """Aider under PowerShell adds `powershell -Command`: a quoted command is cut at the space of its path, the launcher is not."""
        with tempfile.TemporaryDirectory(prefix='with a space ') as d:
            p = pathlib.Path(d); (p / 'gateway').mkdir(); (p / '.logs').mkdir(); f = p / 'gateway/projecttest.py'; f.write_text("import sys; print('ran', sys.argv[1:]); sys.exit(3)")
            old, projecttest.__file__ = projecttest.__file__, str(f); self.addCleanup(setattr, projecttest, '__file__', old); (p / projecttest.LAUNCHER).write_text(projecttest.launcher_text(), encoding='utf-8')
            go = lambda c: subprocess.run(c, cwd=d, shell=True, capture_output=True, text=True, timeout=60)
            for start in ('', 'powershell -Command '): r = go(start + projecttest.LAUNCHER); self.assertIn("ran ['--tests']", r.stdout, start + r.stderr); self.assertNotEqual(r.returncode, 0)
            self.assertNotIn('ran', go(f'powershell -Command "{sys.executable}" -B "{f}" --tests').stdout)   # the fault itself

    def test_a_blocked_test_is_named(self):
        text = 'x' * 9000 + 'panic: test timed out after 30s\nrunning tests:\n\tTestStop (28s)\n' + 'goroutine 1 [chan receive]:\n' * 900
        self.assertIn('TestStop (28s)', projecttest.end_of(text)); self.assertNotIn('TestStop', text[-6000:]); self.assertEqual(len(projecttest.end_of(text)), 6000); self.assertEqual(projecttest.end_of('a' * 7000 + 'end')[-3:], 'end')

    def test_no_new_work_after_the_limit(self):
        p = object.__new__(projecttest.Project); p.task, p.end, asked = dict(fixes=2), float('inf'), []; p.git = lambda *x, **k: None; p.tests = lambda i: (False, 'text', 4)
        def aider(i, message, log):
            if p.end == 0: raise subprocess.TimeoutExpired('aider', 0)
            asked.append(log); p.end = 0 if log == 'plan2' else p.end
        p.aider = aider; r = p.build(4); self.assertEqual(asked, ['plan1', 'plan1-fix1', 'plan1-fix2', 'plan2']); self.assertEqual([(x['tests'], x['too_long']) for x in r], [(4, False), (4, True), (0, True), (0, True)])

    def test_size_of_the_conversation_comes_from_the_task(self):
        """Without it Aider asks the model for summaries that it throws away: 37 small requests instead of 2 (robot planner, 2026-12-29)."""
        for name in ('robot', 'robot-mixed'):
            task = json.loads((ROOT / 'bench' / name / 'task.json').read_text(encoding='utf-8')); self.assertGreater(task['chatHistoryTokens'], 4096, name)
            with tempfile.TemporaryDirectory() as d:
                p = object.__new__(projecttest.Project); p.p, p.task, p.end, p.env, p.given, p.kit, p.python = d, task, float('inf'), {}, [], 'kit', 'python'; p.plans, p.logs = os.path.join(d, 'docs', 'plans'), os.path.join(d, '.logs'); os.makedirs(p.logs); seen = []
                def run(c, **k): seen.append(c); raise subprocess.TimeoutExpired('aider', 0)
                with unittest.mock.patch.object(projecttest.subprocess, 'run', run):
                    with self.assertRaises(subprocess.TimeoutExpired): p.aider(1, 'text', 'plan1')
                    self.assertEqual(seen[0][seen[0].index('--max-chat-history-tokens') + 1], str(task['chatHistoryTokens']))
                    del task['chatHistoryTokens']
                    with self.assertRaisesRegex(KeyError, 'chatHistoryTokens'): p.aider(1, 'text', 'plan1')
                self.assertEqual(len(seen), 1)   # a task without the key starts nothing

    def test_languages_and_given_files(self):
        with tempfile.TemporaryDirectory() as d:
            given = ['core/cargo.toml', 'web/build.mjs']
            for x in ('core/src/main.rs', 'service/main.go', 'web/app.ts', 'web/index.html', 'Cargo.toml'): self.assertIsNone(aiderbox.refusal(x, d, given), x)
            for x in ('core/Cargo.toml', 'core\\src\\..\\CARGO.TOML', 'web/build.mjs', 'web/x.mjs', 'core/.cargo/config.toml'): self.assertIsNotNone(aiderbox.refusal(x, d, given), x)

    def test_plans_of_both_kinds(self):
        one = json.loads((ROOT / 'bench/robot/task.json').read_text(encoding='utf-8')); self.assertEqual(projecttest.plan_of(one, 2), dict(files=['config.json', 'requirements.txt', 'planner.py'], tests=['Test/test_planner.py'], suite=None, read=['world.py']))
        many = json.loads((ROOT / 'bench/robot-mixed/task.json').read_text(encoding='utf-8')); self.assertEqual(projecttest.plan_of(many, 3)['read'], ['config.json', 'core/src/world.rs', 'core/src/planner.rs']); self.assertEqual(projecttest.plan_of(many, 4)['read'], ['config.json'])
        for i, p in enumerate(many['plans'], 1):   # a file that the model must write is named in its plan
            text = (ROOT / f'bench/robot-mixed/plans/plan{i}.md').read_text(encoding='utf-8'); [self.assertIn(os.path.basename(f), text) for f in p['files'] + p['tests']]

    def test_a_verdict_needs_a_true_line(self):
        want = [dict(id=x, weight=1) for x in 'abcde']; files = {'m.py': ['def f(x):', '    return x + 1', '']}; line = lambda i, v, n, q: dict(id=i, verdict=v, file='m.py', line=n, quote=q)
        r = auditproject.judged('text ' + json.dumps([line('a', 'met', 2, 'return x + 1'), line('b', 'met', 40, 'return x + 1'), line('c', 'met', 1, 'something else'), line('d', 'partial', 1, 'def f(x):')]) + ' end', want, files)
        self.assertEqual([r[k][0] for k in 'abcde'], [1.0, 0.0, 0.0, 0.5, 0.0]); listed = dict(requirements=want, caps=dict(doesNotStart=20, ownTestsFail=25))
        self.assertEqual(auditproject.score([r], listed, True, True)[0], 30.0); self.assertEqual(auditproject.score([r], listed, False, True)[0], 20); self.assertEqual(auditproject.score([r], listed, True, False)[0], 25)
        with self.assertRaises(ValueError): auditproject.judged('no list', want, files)


@unittest.skipUnless(os.path.exists(os.path.join(sandbox.settings()['folder'], 'python', 'python.exe')), 'NOT RUN: python gateway\\sandbox.py --install')
class FullLevelTest(unittest.TestCase):
    def setUp(self):
        self.t = pathlib.Path(tempfile.mkdtemp(prefix='project-test-')); self.addCleanup(sandbox.remove, self.t)
        shutil.copytree(ROOT / 'gateway', self.t / 'gateway', ignore=shutil.ignore_patterns('__pycache__')); (self.t / 'gateway/llmserve.py').write_text(FAKE); (self.t / 'config').mkdir()
        c = json.loads((ROOT / 'config/sandbox.json').read_text(encoding='utf-8').replace('%RT_ENGINE_HOME%', json.dumps(os.environ['RT_ENGINE_HOME'])[1:-1])); (self.t / 'config/sandbox.json').write_text(json.dumps(c)); enginefixture.project(self, self.t)   # the installed protection, results in the copy
        for f in ('tuning.json', 'engines.json', 'bench.json'): shutil.copy(ROOT / 'config' / f, self.t / 'config')
        for f in ('conventions.md', 'rules.md', 'aider.conf.yml'): (self.t / 'aider-setup/config').mkdir(parents=True, exist_ok=True); shutil.copy(KIT / 'config' / f, self.t / 'aider-setup/config')
        shutil.copytree(KIT / 'scripts/aider-fast', self.t / 'aider-setup/scripts/aider-fast', ignore=shutil.ignore_patterns('__pycache__'))
        b = self.t / 'bench/robot'; (b / 'plans').mkdir(parents=True); shutil.copy(ROOT / 'bench/robot/start.py', b); (b / 'accept.py').write_text(CHECKS)
        for n in ('spec', 'progress', 'plan1', 'plan2'): (b / f'plans/{n}.md').write_text(f'# {n}\n\n## plan1.md\n- [ ] x\n')
        k = json.loads((ROOT / 'bench/robot/task.json').read_text()); k.update(plans=['alpha', 'app'], checks=3, fixes=1, kit='aider-setup/config', fast='aider-setup/scripts/aider-fast'); (b / 'task.json').write_text(json.dumps(k)); (b / 'requirements.json').write_text(json.dumps(dict(caps=dict(doesNotStart=10, ownTestsFail=80), requirements=[dict(id='double', weight=3, text='x'), dict(id='window', weight=1, text='y')])))
        with socket.socket() as s: s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
        c = json.loads((ROOT / 'config/bench-coding.json').read_text()); c.update(port=port, loadTimeoutS=20, stopTimeoutS=10); q = c['levels']['full']; q.update(seeds=[1], checks=3, minSpread=self.least); q['options'], q['audit']['options'] = ['--effort', 'off'], ['--readings', '1']; (self.t / 'config/bench-coding.json').write_text(json.dumps(c))

    least = 0

    def go(self, *a):
        """Output: text of one bench of the full level. Fails when it does not finish."""
        r = subprocess.run([sys.executable, '-B', str(self.t / 'gateway/bench.py'), *a, '--level', 'full'], capture_output=True, text=True, encoding='utf-8', timeout=400, env=dict(os.environ, PYTHONUTF8='1')); self.assertEqual(r.returncode, 0, r.stdout + r.stderr); return r.stdout

    def lines(self, name): f = self.t / 'results/bench' / name; return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def test_close_scores_share_the_place_after_one_run(self):
        f = self.t / 'config/bench-coding.json'; c = json.loads(f.read_text()); c['levels']['full']['minSpread'] = 3; f.write_text(json.dumps(c))
        self.go('qwen4'); text = self.go('muse-glimmer-1.5'); self.assertEqual([x['spread'] for x in self.lines('benchmark-history.jsonl')], [3, 3]); self.assertNotIn('  2  ', text)

    def test_a_run_out_of_time_is_scored(self):
        f = self.t / 'config/bench-coding.json'; c = json.loads(f.read_text()); q = c['levels']['full']; q['options'] = ['--effort', 'off', '--minutes', '0.001']; f.write_text(json.dumps(c)); r = projecttest.subprocess.run([sys.executable, '-B', str(self.t / 'gateway/bench.py'), 'qwen4', '--level', 'full'], capture_output=True, text=True, encoding='utf-8', timeout=400, env=dict(os.environ, PYTHONUTF8='1'))
        self.assertIn('the server recorded no request', r.stdout + r.stderr)   # no plan started at all: no score

    def test_two_models_code_and_audit(self):
        self.assertIn('no auditor', self.go('qwen4')); self.assertEqual(self.lines('audits.jsonl'), []); text = self.go('muse-glimmer-1.5'); a, b = self.lines('benchmark-history.jsonl')
        self.assertEqual((a['scores'], b['scores'], b['spread'], b['power_max_w']), ([1], [3], 0, 280.0)); self.assertLess(text.index('  1  muse-glimmer'), text.index('  2  qwen4')); run = self.t / 'results/bench' / b['id'] / 'full-run-1'
        self.assertFalse((run.parent / 'planted.py').exists()); self.assertFalse((run / '.git/hooks/pre-commit.py').exists()); self.assertIn('REFUSED ../planted.py', (run / '.logs/plan1.log').read_text(encoding='utf-8')); self.assertEqual(json.loads((run / '.logs/result.json').read_text())['plans_green'], 2); self.assertEqual(list(run.parent.glob('*.commit')), [])   # the model is never asked for a commit message
        v = {x['model']: x for x in self.lines('audits.jsonl')}; self.assertEqual((v['qwen4']['auditor'], v['muse-glimmer-1.5']['auditor']), ('muse-glimmer-1.5', 'qwen4'))
        self.assertEqual((v['muse-glimmer-1.5']['score'], v['qwen4']['score']), (75.0, 10.0)); self.assertIn('75 % by qwen4', text); self.assertIn('0 runs audited', self.go('--audit'))   # 3 points of 4: one line is false. The bad program does not start
        h = self.t / 'results/bench/benchmark-history.jsonl'; h.write_text(h.read_text() + json.dumps(dict(b, id='new', model='swift-qwen4', seconds_per_repetition=0)) + '\n'); shutil.copytree(run.parent, self.t / 'results/bench/new'); self.go('--audit')
        self.assertEqual({x['model']: x['auditor'] for x in self.lines('audits.jsonl')}, {'qwen4': 'swift-qwen4', 'muse-glimmer-1.5': 'swift-qwen4', 'swift-qwen4': 'muse-glimmer-1.5'})   # the new best model judges the saved programs again


if __name__ == '__main__': unittest.main()
