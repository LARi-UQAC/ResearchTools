# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Offline tests of gateway\\bench.py: a fake engine, the real coding test. No card, no model.
Proves: score, spread and history, ranking with equal models, the auditor is the best other model and never the coder, every engine gets its own command,
refusals before anything starts, a failed run adds nothing. Usage: python Test\\test_bench.py"""
import json, os, pathlib, shutil, socket, subprocess, sys, tempfile, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'gateway'), str(ROOT / 'Test')]
import enginefixture, bench
from runner import Refused
from test_tune import FAKE

R = lambda model, score, spread=0, time=60, engine='strata', **k: dict(dict(model=model, engine=engine, gpu='g', level='quick', score=score, spread=spread, seconds_per_repetition=time), **k)


class RankingTest(unittest.TestCase):
    def names(self, runs): return [(r['place'], r['model']) for r in bench.ranking(runs, 'quick')]

    def test_checks_first_then_time_inside_the_spread(self):
        self.assertEqual(self.names([R('a', 5, 1), R('b', 9, 0, 90), R('c', 8, 1, 30)]), [(1, 'c'), (1, 'b'), (3, 'a')])

    def test_only_the_last_run_counts_and_levels_stay_apart(self):
        self.assertEqual(self.names([R('a', 9), R('b', 7), R('a', 3), R('z', 10, level='full')]), [(1, 'b'), (2, 'a')]); self.assertEqual(self.names([]), [])

    def test_auditor_is_the_best_other_model(self):
        r = bench.ranking([R('best', 9), R('best', 8, engine='ollama'), R('second', 7), R('new', 2)], 'quick'); self.assertEqual([bench.auditor(r, x)['model'] for x in ('new', 'second', 'best')], ['best', 'best', 'second'])
        r = bench.ranking([R('best', 9), R('new', 10)], 'quick'); self.assertEqual(tuple(bench.auditor(r, x)['model'] for x in ('best', 'new', 'other')), ('new', 'best', 'new'))   # the new best audits from now on
        with self.assertRaises(Refused): bench.auditor(bench.ranking([R('new', 9)], 'quick'), 'new')


class RunTest(unittest.TestCase):
    def setUp(self):
        self.t = pathlib.Path(tempfile.mkdtemp(prefix='bench-test-')); self.addCleanup(shutil.rmtree, self.t, True)
        for d in ('gateway', 'config', 'lib', 'solutions'): (self.t / d).mkdir()
        enginefixture.project(self, self.t)
        self.d = self.t / 'data'; enginefixture.machine(self.d); os.environ[enginefixture.KEY] = str(self.d)   # apart from the project, as on a real computer
        for f in ('gateway/bench.py', 'gateway/profiles.py', 'gateway/switches.json', 'config/engines.json', 'config/bench.json', 'gateway/runner.py', 'gateway/codetest.py', 'config/coding.json', 'config/tuning.json', 'config/sandbox.json', 'lib/code_check.py'): shutil.copy(ROOT / f, self.t / f)
        for f in (ROOT / 'Test/coding').glob('*.py'): shutil.copy(f, self.t / 'solutions' / f.name)
        (self.t / 'gateway/llmserve.py').write_text(FAKE.replace("args = [x for x in a if x.startswith('--args=')][0][7:].split()", "args = ['sloppy'] if 'qwen4' in a else []"))
        (self.t / 'gateway/llamaserve.py').write_text("import sys; print('start failed:', *sys.argv[1:]); sys.exit(1)")
        with socket.socket() as s: s.bind(('127.0.0.1', 0)); self.port = s.getsockname()[1]
        c = json.loads((ROOT / 'config/bench-coding.json').read_text()); c.update(port=self.port, loadTimeoutS=20, stopTimeoutS=10); c['levels']['quick']['seeds'] = [1, 2]; (self.t / 'config/bench-coding.json').write_text(json.dumps(c))
        s = json.loads((self.t / 'config/sandbox.json').read_text()); s['folder'] = str(self.t / 'sandbox'); (self.t / 'config/sandbox.json').write_text(json.dumps(s))

    def go(self, *a):
        """Output: (exit code, text)."""
        r = subprocess.run([sys.executable, '-B', str(self.t / 'gateway/bench.py'), *a], capture_output=True, text=True, encoding='utf-8', timeout=200, env=dict(os.environ, FAKE_ROOT=str(self.t), PYTHONUTF8='1')); return r.returncode, r.stdout + r.stderr

    def lines(self): f = self.d / 'results/bench/benchmark-history.jsonl'; return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def test_two_models_scored_and_ranked(self):
        code, text = self.go('muse-glimmer-1.5', '--gpu', 'card'); self.assertEqual(code, 0, text); self.assertIn('no auditor', text); code, text = self.go('qwen4', '--gpu', 'card'); self.assertEqual(code, 0, text)
        a, b = self.lines(); self.assertEqual((a['scores'], a['spread'], b['scores'], a['writing_tok_s'], a['gpu'], a['power_max_w']), ([10, 10], 0, [0, 0], 100.0, 'card', 280)); self.assertIsNone(b['seconds_per_correct_program'])
        self.assertIn('Auditor of the code of qwen4: muse-glimmer-1.5', text); self.assertEqual(json.loads((self.d / 'state/bench.json').read_text())['state'], 'done')
        code, text = self.go('--ranking'); self.assertEqual(code, 0); self.assertLess(text.index('muse-glimmer'), text.index('qwen4'))
        with socket.socket() as s: self.assertNotEqual(s.connect_ex(('127.0.0.1', self.port)), 0)
        self.assertFalse((self.t / 'results').exists(), 'nothing is written in the project')

    def test_other_engine_gets_its_command_and_a_failure_adds_nothing(self):
        code, text = self.go('muse-glimmer-1.5', '--engine', 'ollama'); self.assertEqual(code, 1, text); self.assertIn('glimmer quick --engine ollama', text); self.assertIn('--tag muse-glimmer-1.5:latest', text); self.assertEqual(self.lines(), []); self.assertEqual(json.loads((self.d / 'state/bench.json').read_text())['state'], 'failed')

    def test_refusals(self):
        for a, word in ((('zz',), 'unknown model'), (('qwen4', '--engine', 'zz'), 'unknown engine'), (('swift-qwen4', '--engine', 'ollama'), 'no settings for ollama'), (('qwen4', '--level', 'full'), 'sandbox.py --install'), (('qwen4', '--level', 'zz'), 'unknown level')):
            code, text = self.go(*a); self.assertEqual(code, 2, text); self.assertIn(word, text)
        with socket.socket() as s: s.bind(('127.0.0.1', self.port)); s.listen(); code, text = self.go('qwen4'); self.assertEqual(code, 2, text)
        self.assertEqual(self.lines(), []); self.assertFalse((self.d / 'state').exists()); self.assertEqual(self.go('qwen4', '--dry-run')[0], 0)


if __name__ == '__main__': unittest.main()
