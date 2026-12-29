# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Offline tests of gateway\\tune.py: a fake engine with known speeds, the real coding and reading tests. No card, no model.
Proves: the best settings are found, a faster but less correct setting is refused, a failed setting is set aside, a campaign goes on where it stopped,
the best engine is named and one that fails or answers badly is not,
a busy port, a changed campaign, a missing file and an unknown model are refused, nothing stays running. Usage: python Test\\test_tune.py (73 s, or one test by name: TuneTest.test_...)"""
import json, os, pathlib, shutil, socket, subprocess, sys, tempfile, unittest
import enginefixture

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE = r'''
import http.server, json, os, re, sys, threading
a = sys.argv; port = int(a[a.index('--port') + 1]); label = a[a.index('--label') + 1]; args = [x for x in a if x.startswith('--args=')][0][7:].split(); env = dict(x.split('=', 1) for i, x in enumerate(a) if a[i - 1] == '--env')
if 'crash' in args: print('start failed: test'); sys.exit(1)
ROOT = os.environ['FAKE_ROOT']; tasks = json.load(open(ROOT + '/config/coding.json', encoding='utf-8-sig'))['tasks']
write = 100.0 * (1.5 if 'fast' in args else 2.0 if 'sloppy' in args else 1.0) * (1.2 if 'pair' in args and 'fast' in args else 1); read = 1000.0 * (2 if env.get('READ') == '1' else 3 if env.get('READ') == 'wrong' else 1)
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def out(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.out(dict(status='ok', load_s=1.0, vram_mib=20000))
    def do_POST(self):
        q = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        if self.path == '/shutdown': self.out({}); threading.Thread(target=s.shutdown).start(); return
        m = json.loads(q)['messages'][0]['content']; t = next((t for t in tasks if t['prompt'] == m), None)
        if t: x = '```python\n' + ('x = 1\n' if 'sloppy' in args else open(ROOT + '/solutions/' + t['id'] + '.py', encoding='utf-8').read()) + '\n```'
        else:
            v = {n: int(y) for n, y in re.findall(r'constexpr int (k\w+Limit) = (\d+);', m)}; l = re.findall(r'^\d+\. (?:value of )?(\w+)(?: \+ (\w+))?$', m, re.M); x = '\n'.join(f"{i + 1}. {v[p] + v.get(r, 0) + (env.get('READ') == 'wrong')}" for i, (p, r) in enumerate(l))
        if 'memory' in args: open(os.path.join(os.environ['LLMSERVE_OUT'], label + '-mem.csv.stop'), 'w').write('shared memory 900 MiB')
        n = 500; k = dict(thinking_tokens=0, answer_tokens=n, output_tokens=n, decode_tok_s=write, decode_ms=n / write * 1000, total_ms=6000, pass_ms_mean=40, pass_ms_p99=50, jitter_ms=1, finish='stop', prompt_tokens=8000, reused_tokens=0, prompt_ms=8000 / read * 1000,
            power_min_w=60, power_mean_w=240, power_max_w=280, temp_min_c=40, temp_mean_c=50, temp_max_c=54, vram_max_mib=21000, ram_max_mib=1400, shared_max_mib=180, slots_busy=1)
        self.out(dict(choices=[dict(message=dict(content=x))], measures=k))
s = http.server.ThreadingHTTPServer(('127.0.0.1', port), H); s.serve_forever()
'''

# The server of the other engines: its options are after --tag, the label is the second argument, and it measures less.
OTHER = FAKE.replace("a[a.index('--label') + 1]", "a[2]").replace("[x for x in a if x.startswith('--args=')][0][7:].split()", "a[a.index('--tag') + 1].split('+')").replace("pass_ms_mean=40, pass_ms_p99=50, jitter_ms=1,", "pass_ms_mean='',").replace(', ram_max_mib=1400, shared_max_mib=180, slots_busy=1', '')


def put(path, content):
    """Purpose: write a JSON file."""
    pathlib.Path(path).write_text(json.dumps(content), encoding='utf-8')


def get(path):
    """Output: content of a JSON file."""
    return json.loads(pathlib.Path(path).read_text(encoding='utf-8'))


class TuneTest(unittest.TestCase):
    """Each test works in its own copy of the project."""

    def setUp(self):
        self.t = tempfile.mkdtemp(prefix='tune-test-'); self.addCleanup(shutil.rmtree, self.t, True)
        for d in ('gateway', 'config/corpus', 'lib', 'solutions'): os.makedirs(f'{self.t}/{d}')
        enginefixture.project(self, self.t)
        for f in ('gateway/tune.py', 'gateway/profiles.py', 'gateway/switches.json', 'config/engines.json', 'config/bench.json', 'gateway/bench.py', 'gateway/runner.py', 'gateway/codetest.py', 'gateway/readtest.py', 'config/coding.json', 'config/corpus/code-cpp.txt', 'lib/code_check.py'): shutil.copy(f'{ROOT}/{f}', f'{self.t}/{f}')
        for f in os.listdir(f'{ROOT}/Test/coding'):
            if f.endswith('.py'): shutil.copy(f'{ROOT}/Test/coding/{f}', f'{self.t}/solutions/{f}')
        pathlib.Path(f'{self.t}/gateway/llmserve.py').write_text(FAKE, encoding='utf-8'); pathlib.Path(f'{self.t}/gateway/llamaserve.py').write_text(OTHER, encoding='utf-8'); self.engines = {}
        with socket.socket() as s: s.bind(('127.0.0.1', 0)); self.port = s.getsockname()[1]
        one = dict(options=['--seeds', '1'], kind='coding'); read = dict(options=['--prompts', '1'], kind='reading')
        self.conf = dict(port=self.port, maxTemperatureC=65, loadTimeoutS=20, stopTimeoutS=10, testTimeoutS=120, readingSource='config/corpus/code-cpp.txt', charsPerToken=3.7, budget=dict(inputTokens=8000, outputTokens=4000),
                         rules=dict(minGainPct=1.0, programsTolerance=1, maxFailuresInARow=2), tests={'screen-coding': one, 'final-coding': one, 'screen-reading': read, 'final-reading': read}, models=dict(m=dict(family='f', profile='p', ramMiB=1000)),
                         families=dict(f=dict(speed=dict(role='r', measure='coding', start='slow', plain='slow', values=dict(slow=dict(args=['slow']), crash=dict(args=['crash']), fast={'args': ['fast'], 'with': {'pair': 'yes'}}, absent=dict(args=['x'], files=['C:/none.bin']))),
                                              pair=dict(role='r', measure='coding', start='no', plain='no', when=dict(speed=['fast']), values=dict(no={}, yes=dict(args=['pair']))),
                                              read=dict(role='r', measure='reading', start='0', plain='0', values={'0': dict(env=dict(READ='0')), '1': dict(env=dict(READ='1')), 'wrong': dict(env=dict(READ='wrong'))}))))

    def run_it(self, *more, model='m', name='c'):
        """Output: (exit code, text)."""
        put(f'{self.t}/config/tuning.json', self.conf); put(f'{self.t}/config/bench-coding.json', dict(engines={k: dict(server='llamaserve.py', name=k) for k in ('one', 'two', 'three')}, models=dict(m={k: ['--tag', v] for k, v in self.engines.items()}))); r = subprocess.run([sys.executable, '-B', f'{self.t}/gateway/tune.py', model, '--campaign', name, *more], capture_output=True, text=True, encoding='utf-8', timeout=300, env=dict(os.environ, FAKE_ROOT=self.t, PYTHONUTF8='1'))
        return r.returncode, r.stdout + r.stderr

    def free(self):
        with socket.socket() as s: return s.connect_ex(('127.0.0.1', self.port)) != 0

    def state(self): return get(f'{self.t}/state/tuning.json')

    def test_best_found_applied_and_resumed(self):
        code, text = self.run_it('--apply'); self.assertEqual(code, 0, text)
        r = get(f'{self.t}/results/tuning/c/report.json'); self.assertEqual(r['settings'], dict(speed='fast', pair='yes', read='1')); self.assertEqual(r['best']['writing_tok_s'], 180.0); self.assertEqual(r['best']['passed'], 10)
        self.assertGreater(r['tokens_used']['written'], 0); self.assertIn('SET ASIDE', text); self.assertIn('C:/none.bin is not there', text)
        t = get(f'{self.t}/config/tuned.json')['p']; self.assertEqual((t['args'], t['env']), (['fast', 'pair'], {'READ': '1'})); self.assertEqual(self.state()['state'], 'done'); self.assertTrue(self.free())
        for f in ('report.md', 'trials.csv'): self.assertTrue(os.path.getsize(f'{self.t}/results/tuning/c/{f}'))
        n = len(pathlib.Path(f'{self.t}/results/tuning/c/trials.jsonl').read_text(encoding='utf-8').splitlines()); os.remove(f'{self.t}/config/tuned.json'); code, text = self.run_it()   # again: only the failed setting is tried again
        self.assertEqual(code, 0, text); self.assertEqual(len(pathlib.Path(f'{self.t}/results/tuning/c/trials.jsonl').read_text(encoding='utf-8').splitlines()), n + 1)
        self.conf['charsPerToken'] = 3.0; self.conf['budget']['inputTokens'] = 7000; code, text = self.run_it(); self.assertEqual(code, 2); self.assertIn('other settings', text)

    def test_the_best_engine_is_named(self):
        self.conf['families']['f'] = dict(speed=dict(role='r', measure='coding', start='slow', plain='slow', values=dict(slow={})))
        self.engines = dict(one='crash', two='fast', three='sloppy'); code, text = self.run_it('--apply'); self.assertEqual(code, 0, text)   # three is the fastest and its programs are wrong
        r = get(f'{self.t}/results/tuning/c/report.json'); self.assertEqual(('two', 150.0, 'two'), (r['engine'], r['fastest']['writing_tok_s'], r['fastest']['engine']))
        self.assertEqual(['strata', 'one', 'two', 'three'], [e['engine'] for e in r['engines']]); self.assertIn('start failed', r['engines'][1]['refused'][0]); self.assertEqual([], r['engines'][2]['refused']); self.assertIn('quality: 0', r['engines'][3]['refused'][0])
        self.assertIn('It starts Strata only: two', text); self.assertIn('**two**', pathlib.Path(f'{self.t}/results/tuning/c/report.md').read_text(encoding='utf-8')); self.assertTrue(self.free())
        code, text = self.run_it('--skip-engines', name='d'); r = get(f'{self.t}/results/tuning/d/report.json'); self.assertEqual((0, 'strata', 1), (code, r['engine'], len(r['engines'])), text)

    def test_a_slower_engine_takes_the_short_test_only(self):
        self.conf['families']['f'] = dict(speed=dict(role='r', measure='coding', start='fast', plain='slow', values=dict(slow={}, fast=dict(args=['fast']))))
        self.engines = dict(two='plain'); code, text = self.run_it(); self.assertEqual(code, 0, text); self.assertNotIn('final engine', text)
        e = get(f'{self.t}/results/tuning/c/report.json')['engines'][1]; self.assertIn('with strata', e['refused'][0]); self.assertEqual(100.0, e['writing_tok_s'])

    def test_faster_but_wrong_programs_is_refused(self):
        self.conf['families']['f'] = dict(speed=dict(role='r', measure='coding', start='slow', plain='slow', values=dict(slow={}, sloppy=dict(args=['sloppy']))))
        code, text = self.run_it('--apply'); self.assertEqual(code, 2, text); self.assertIn('quality: 0 correct programs, 10', text); self.assertFalse(os.path.exists(f'{self.t}/config/tuned.json')); self.assertEqual(self.state()['state'], 'refused')

    def test_wrong_reading_and_memory_stop_are_never_kept(self):
        f = self.conf['families']['f']; f['speed']['values'] = dict(slow={}, leak=dict(args=['fast', 'memory'])); f['read']['values'].pop('1'); del f['pair']
        code, text = self.run_it(); self.assertEqual(code, 0, text); self.assertIn('shared memory 900 MiB', text); self.assertIn('no better settings', text); self.assertEqual(get(f'{self.t}/results/tuning/c/report.json')['settings'], dict(speed='slow', read='0'))

    def test_start_settings_that_fail(self):
        self.conf['families']['f']['speed']['start'] = 'crash'; code, text = self.run_it(); self.assertEqual(code, 1, text); self.assertIn('start failed: test', text); self.assertEqual(self.state()['state'], 'failed'); self.assertTrue(self.free())

    def test_refusals_before_anything_starts(self):
        for more, k, word in (((), dict(model='zz'), 'unknown model'), ((), dict(name='../x'), 'holds no path')):
            code, text = self.run_it(*more, **k); self.assertEqual(code, 2, text); self.assertIn(word, text)
        self.conf['families']['f']['speed']['start'] = 'absent'; code, text = self.run_it(); self.assertEqual(code, 2, text); self.assertIn('C:/none.bin', text); self.conf['families']['f']['speed']['start'] = 'slow'
        with socket.socket() as s: s.bind(('127.0.0.1', self.port)); s.listen(); code, text = self.run_it(); self.assertEqual(code, 2, text); self.assertIn('already served', text)
        self.assertFalse(os.path.exists(f'{self.t}/results/tuning/c'))

    def test_profiles_take_measured_and_converted_models(self):
        shutil.copy(f'{ROOT}/gateway/profiles.py', f'{self.t}/gateway/profiles.py'); shutil.copy(f'{ROOT}/gateway/switches.json', f'{self.t}/gateway/switches.json'); shutil.copy(f'{ROOT}/config/engines.json', f'{self.t}/config/engines.json')
        put(f'{self.t}/config/tuned.json', dict(glimmer=dict(args=['--draft-k', '9'], env=dict(X='1')))); put(f'{self.t}/config/converted.json', dict(new=dict(family='qwen4', folder='C:\\n', table='C:\\t.gguf')))
        ask = "import json, sys; sys.path.insert(0, sys.argv[1]); import profiles as p; g = p.PROFILES['glimmer'](); print(json.dumps([g['args'](1)[-2:], g['env'].get('X'), p.PROFILES['new']()['args'](1)[2]]))"
        go = lambda **e: json.loads(subprocess.run([sys.executable, '-B', '-c', ask, f'{self.t}/gateway'], capture_output=True, text=True, check=True, env=dict(os.environ, **e)).stdout)
        self.assertEqual(go(), [['--draft-k', '9'], '1', 'C:\\n\\pack']); self.assertEqual(go(LLMSERVE_UNTUNED='1')[:2], [['--elastic', '0'], None])

    def test_real_settings_are_complete(self):
        c = get(f'{ROOT}/config/tuning.json'); sys.path.insert(0, f'{ROOT}/gateway'); import profiles
        for m in c['models'].values():
            self.assertIn(m['profile'], profiles.PROFILES)
            for k, x in c['families'][m['family']].items():
                for v in (x['start'], x['plain']): self.assertIn(v, x['values'], k)
                self.assertIn('screen-' + x['measure'], c['tests']); [self.assertIn(v, c['families'][m['family']][o]['values']) for y in x['values'].values() for o, v in y.get('with', {}).items()]


if __name__ == '__main__': unittest.main()
