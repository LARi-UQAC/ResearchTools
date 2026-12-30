# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Offline tests of gateway\\settune.py: two fake engines at the same time, the real coding and reading tests. No card, no model.
Proves: the best options of a set are found with both models up and written in gateway.json, a value that fills the card is set aside, present options that do not fit are replaced,
a faster but wrong value is refused, bad requests are refused, nothing stays running. Usage: python Test\\test_settune.py"""
import json, os, pathlib, shutil, socket, subprocess, sys, tempfile, time, unittest, unittest.mock
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'gateway'), str(ROOT / 'Test')]
import enginefixture, settune
from enginefixture import run_tree
from test_tune import FAKE

# The two engines must be up together: each one answers only when the other port does. `big` fills the card, `slots` serves several requests.
PAIR = FAKE.replace("k = dict(", "k = dict(time=__import__('datetime').datetime.now().isoformat(), first_token_ms=50, ").replace('vram_max_mib=21000', "vram_max_mib=49000 if 'big' in args else 41000")
PAIR = PAIR.replace("        if t: x =", "        for o in os.environ['PORTS'].split(): __import__('socket').create_connection(('127.0.0.1', int(o)), 5).close()\n        if t: x =", 1)

# Short questions and pictures: the fake engine finds the marks and the line in the prompt; with `keep` the second question on a picture is faster, with `blind` its words are wrong.
PAIR = PAIR.replace("        if t: x =", '''        if isinstance(m, list): __import__('time').sleep(0.05 if 'keep' in args and H.seen else 0.6); H.seen = True; x = '' if 'blind' in args else 'alpha beta'
        elif 'MARK' in m:
            l = dict(re.findall(r'^(L\\d+): (.*)$', m, re.M)); x = json.dumps(dict(description='d', marks=[int(v[8:]) for v in l.values() if v.startswith('// MARK ')], line=l[re.search(r'copy is (L\\d+)', m)[1]] + ('x' if 'sloppy' in args else '')))
        elif t: x =''', 1).replace("class H(http.server.BaseHTTPRequestHandler):", "class H(http.server.BaseHTTPRequestHandler):\n    seen = False", 1)


class SetTest(unittest.TestCase):
    def setUp(self):
        self.t = pathlib.Path(tempfile.mkdtemp(prefix='settune-test-')); self.addCleanup(shutil.rmtree, self.t, True)
        for d in ('gateway', 'config/corpus', 'lib', 'solutions'): (self.t / d).mkdir(parents=True)
        enginefixture.project(self, self.t)
        for f in ('gateway/settune.py', 'gateway/bench.py', 'gateway/profiles.py', 'gateway/switches.json', 'config/engines.json', 'config/bench.json', 'gateway/tune.py', 'gateway/runner.py', 'gateway/codetest.py', 'gateway/readtest.py', 'gateway/asktest.py', 'gateway/picturetest.py', 'config/coding.json', 'config/corpus/code-cpp.txt', 'lib/code_check.py'): shutil.copy(ROOT / f, self.t / f)
        for f in (ROOT / 'Test/coding').glob('*.py'): shutil.copy(f, self.t / 'solutions' / f.name)
        (self.t / 'gateway/llmserve.py').write_text(PAIR, encoding='utf-8'); self.ports = []
        socks = [socket.socket() for _ in range(2)]
        for s in socks: s.bind(('127.0.0.1', 0)); self.ports.append(s.getsockname()[1])
        for s in socks: s.close()
        self.gateway = dict(loadTimeoutS=20, sets=dict(both=dict(description='d', models=[dict(name=n, profile=n, port=p, ramMiB=1000, options=['--args=slow']) for n, p in zip(('one', 'two'), self.ports)])))
        c = json.loads((ROOT / 'config/settune.json').read_text()); self.conf = dict(c, stopTimeoutS=10, budget=dict(inputTokens=8000, outputTokens=4000), rules=dict(c['rules'], programsTolerance=1, maxFailuresInARow=3))
        self.conf['pictures'] = {}; (self.t / 'p.png').write_bytes(b'x'); (self.t / 'p.json').write_text('{"words": ["alpha", "beta"]}')
        for x in self.conf['tests'].values(): x['options'] = ['--questions', '6', '--jobs', '3'] if x['kind'] == 'asking' else [] if x['kind'] == 'picture' else ['--prompts', '1'] if x['kind'] == 'reading' else ['--seeds', '1'] + (['--jobs', '4'] if x['kind'] == 'together' else [])
        self.conf['sets'] = dict(both=dict(draft=dict(model='two', measure='coding', role='r', values=dict(big=dict(args='fast pair big'), fast=dict(args='fast')))))

    def go(self, *a, name='c'):
        """Output: (exit code, text)."""
        (self.t / 'config/gateway.json').write_text(json.dumps(self.gateway)); (self.t / 'config/settune.json').write_text(json.dumps(self.conf))
        r = run_tree([sys.executable, '-B', str(self.t / 'gateway/settune.py'), *a, '--campaign', name], timeout=200, env=dict(os.environ, FAKE_ROOT=str(self.t), PORTS=' '.join(map(str, self.ports)), PYTHONUTF8='1')); return r.returncode, r.stdout + r.stderr

    def get(self, f): return json.loads((self.t / f).read_text(encoding='utf-8'))

    def free(self):
        for p in self.ports:
            with socket.socket() as s: self.assertNotEqual(s.connect_ex(('127.0.0.1', p)), 0)

    def test_best_that_fits_is_written(self):
        self.gateway['sets']['both']['context'] = 32768; code, text = self.go('both', '--apply'); self.assertEqual(code, 0, text); self.assertIn('49000 MiB used', text); r = self.get('results/tuning/c/report.json'); self.assertEqual(r['context'], 32768)
        self.assertEqual((r['settings'], r['best']['two']['writing_tok_s'], r['best']['one']['writing_tok_s']), (dict(draft='fast'), 150.0, 100.0)); self.assertGreater(r['tokens_used']['written'], 0)
        m = self.get('config/gateway.json')['sets']['both']['models']; self.assertEqual([x['options'] for x in m], [['--args=slow'], ['--args=slow fast']]); self.assertEqual(self.get('state/tuning.json')['state'], 'done'); self.free()
        code, text = self.go('both'); self.assertEqual(code, 2, text); self.assertIn('exists', text)

    def test_several_requests_at_once(self):
        self.conf['sets']['both'] = dict(q=dict(model='one', measure='together', role='r', values={'4': dict(flags={'--slots': 4}, args='fast', env=dict(X='1'))}))
        code, text = self.go('both'); self.assertEqual(code, 0, text); r = self.get('results/tuning/c/report.json'); self.assertEqual(r['options']['one'], ['--slots', '4', '--env', 'X=1', '--args=slow fast'] if r['settings'] else ['--args=slow'])
        self.assertGreater(r['start']['one']['together_tok_s'], 0); self.assertEqual(r['start']['one']['together_passed'], 10); self.assertNotIn('together_tok_s', r['start']['two']); self.assertEqual(self.get('config/gateway.json'), self.gateway)   # nothing written without --apply

    def test_short_questions_and_pictures(self):
        self.conf['pictures'] = dict(both=dict(image='p.png', words='p.json'))
        self.conf['sets']['both'] = dict(memory=dict(model='one', measure='picture', role='r', values=dict(blind=dict(args='keep blind'), keep=dict(args='keep'))), q=dict(model='one', measure='asking', role='r', values={'4': dict(flags={'--slots': 4})}))
        code, text = self.go('both'); r = self.get('results/tuning/c/report.json'); self.assertEqual(r['settings'].get('memory'), 'keep', text); self.assertEqual(code, 0, text)
        self.assertEqual((r['best']['one']['together_passed'], r['best']['one']['picture_words'], r['best']['two']['picture_words_of']), (6, 4, 4)); self.assertLess(r['best']['one']['picture_again_ms'], r['start']['one']['picture_again_ms']); self.free()

    def test_present_options_that_do_not_fit_are_replaced(self):
        self.gateway['sets']['both']['models'][1]['options'] = ['--args=crash']; self.conf['sets']['both']['draft']['values'] = dict(fast=dict(args='fast'))
        (self.t / 'gateway/llmserve.py').write_text(PAIR.replace("if 'crash' in args:", "if args == ['crash']:"), encoding='utf-8')
        code, text = self.go('both', '--apply'); self.assertEqual(code, 0, text); r = self.get('results/tuning/c/report.json'); self.assertIsNone(r['start']); self.assertEqual(r['settings'], dict(draft='fast')); self.free()

    def test_options_that_do_not_fit_are_not_a_breakdown(self):
        self.conf['rules']['maxFailuresInARow'] = 2; self.conf['sets']['both']['draft']['values'] = {f'big{i}': dict(args=f'fast big {i}') for i in range(3)}
        code, text = self.go('both'); self.assertEqual(code, 0, text); self.assertEqual(text.count('SET ASIDE'), 3); self.assertEqual(self.get('results/tuning/c/report.json')['settings'], {}); self.free()

    def test_fallback_only_when_nothing_else_works(self):
        self.conf['sets']['both']['draft']['values'] = dict(last=dict(args='fast', fallback=True), big=dict(args='fast pair big'))
        code, text = self.go('both'); self.assertEqual(code, 0, text); self.assertNotIn('draft=last', text)
        self.gateway['sets']['both']['models'][1]['options'] = ['--args=crash']; (self.t / 'gateway/llmserve.py').write_text(PAIR.replace("if 'crash' in args:", "if args == ['crash']:"), encoding='utf-8')
        code, text = self.go('both', name='d'); self.assertEqual(code, 0, text); self.assertEqual(self.get('results/tuning/d/report.json')['settings'], dict(draft='last')); self.free()

    def test_faster_but_wrong_is_refused(self):
        self.conf['sets']['both']['draft']['values'] = dict(sloppy=dict(args='sloppy')); before = json.loads(json.dumps(self.gateway))
        code, text = self.go('both', '--apply'); self.assertEqual(code, 2, text); self.assertIn('two, quality: 0 correct programs, 10', text); self.assertEqual(self.get('config/gateway.json'), before); self.assertEqual(self.get('state/tuning.json')['state'], 'refused')

    def test_refusals(self):
        for a, k, word in ((('zz',), {}, 'unknown set'), (('both',), dict(name='../x'), 'holds no path')): code, text = self.go(*a, **k); self.assertEqual(code, 2, text); self.assertIn(word, text)
        with socket.socket() as s: s.bind(('127.0.0.1', self.ports[1])); s.listen(); code, text = self.go('both'); self.assertEqual(code, 2, text); self.assertIn('already served', text)
        self.gateway['sets']['both']['context'] = 11000; code, text = self.go('both'); self.assertEqual(code, 2, text); self.assertIn('does not fit in the context of the set both, 11000', text); del self.gateway['sets']['both']['context']
        self.assertEqual(self.go('both', '--dry-run')[0], 0); self.assertFalse((self.t / 'results').exists())


class TreeTest(unittest.TestCase):
    def test_the_time_limit_stops_the_programs_below(self):
        with tempfile.TemporaryDirectory() as t:
            f = pathlib.Path(t) / 'pid'; child = 'import time; time.sleep(60)'
            code = f"import subprocess, sys, time, pathlib; p = subprocess.Popen([sys.executable, '-c', {child!r}]); pathlib.Path({str(f)!r}).write_text(str(p.pid)); time.sleep(60)"
            with self.assertRaises(subprocess.TimeoutExpired): run_tree([sys.executable, '-c', code], timeout=5)
            pid = f.read_text(); time.sleep(0.5)
            self.assertNotIn(f'"{pid}"', subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/FO', 'CSV', '/NH'], capture_output=True, text=True, timeout=30).stdout)

    def test_the_text_and_the_code_come_back(self):
        r = run_tree([sys.executable, '-c', "import sys; print('é'); sys.exit(3)"], timeout=30, env=dict(os.environ, PYTHONUTF8='1')); self.assertEqual((r.returncode, r.stdout.strip()), (3, 'é'))


class OptionsTest(unittest.TestCase):
    def test_combine(self):
        self.assertEqual(settune.combine(['--vision', '--env', 'A=0', '--args=--x 1'], dict(args='--x 2', env=dict(A='1', B='2'), flags={'--slots': 8})), ['--vision', '--slots', '8', '--env', 'A=1', '--env', 'B=2', '--args=--x 1 --x 2']); self.assertEqual(settune.combine(['--vision'], {}), ['--vision'])

    def test_the_options_of_one_computer_never_go_in_the_repository(self):
        """Without a gateway.json in the data folder, --apply creates it there and leaves the shared file as it is."""
        shared = ROOT / 'config/gateway.json'; before = shared.read_bytes(); own = pathlib.Path(tempfile.mkdtemp(prefix='settune-own-')); self.addCleanup(shutil.rmtree, own, True)
        name, conf = next(iter(json.loads(before.decode('utf-8-sig'))['sets'].items()))
        with unittest.mock.patch.dict(os.environ, RT_ENGINE_HOME=str(own)), unittest.mock.patch.object(settune, 'GATEWAY', str(shared)):
            settune.keep(name, 'c', dict(options={m['name']: ['--args=new'] for m in conf['models']}, finished='d'))
        self.assertEqual(shared.read_bytes(), before); g = json.loads((own / 'config/gateway.json').read_text(encoding='utf-8'))['sets'][name]
        self.assertEqual([m['options'] for m in g['models']], [['--args=new']] * len(conf['models'])); self.assertEqual(g['measured'], dict(campaign='c', finished='d'))

    def test_real_settings_are_complete(self):
        c = json.loads((ROOT / 'config/settune.json').read_text()); g = json.loads((ROOT / 'config/gateway.json').read_text(encoding='utf-8-sig'))
        for s, axes in c['sets'].items():
            for x in axes.values(): self.assertIn(x['model'], [m['name'] for m in g['sets'][s]['models']]); self.assertIn('screen-' + x['measure'], c['tests'])


if __name__ == '__main__': unittest.main()
