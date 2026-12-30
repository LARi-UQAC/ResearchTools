# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Measures and live file of llmserve.py, without a card, an engine or a model."""
import csv, datetime as dt, os, subprocess, sys, tempfile, threading, time, unittest, unittest.mock
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'gateway'))
import enginefixture, live, llmserve, profiles, runner


class ServerTest(unittest.TestCase):
    def setUp(self):
        """An engine object that never started: only its files exist."""
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        e = self.e = object.__new__(llmserve.Engine); e.path, e.label, e.files = folder.name + '/x', 'x', threading.Lock()
        old = dt.datetime.now() - dt.timedelta(seconds=60)
        self.card(old, 299); Path(e.path + '-mem.csv').write_text('2026/12/28 00:00:00.000,1500,100,1500\n2026/12/28 00:00:00.500,1400,30')
        e._files(); self.addCleanup(e.live.close)

    def card(self, at, watts):
        with open(self.e.path + '-card.csv', 'a') as f: f.write(f"{at.strftime('%Y/%m/%d %H:%M:%S.%f')[:-3]}, {watts}, 99, 50, 47, 1600, 25000\n")

    def request(self, wait, watts=200):
        """One request of 0.1 s with two readings of the card, one of them after its end."""
        w0, s, size = time.time(), time.perf_counter(), os.path.getsize(self.e.path + '-card.csv'); time.sleep(0.05); self.card(dt.datetime.now(), watts); time.sleep(0.05)
        d = 'DONE 100 0 50.0 500.0 stop 10 20'.split()
        r = self.e._measure(w0, s, 1000, 'off', 'temperature=0', d, [s + .01, s + .02], 0, None, 1, size, wait); return r

    def rows(self): return list(csv.DictReader(Path(self.e.path + '-requests.csv').read_text(encoding='utf-8').splitlines()))

    def test_only_the_readings_of_the_request_count(self):
        r = self.request(True)
        self.assertEqual((200, 200, 25000, 200.0), (r['power_max_w'], r['power_min_w'], r['vram_max_mib'], r['decode_tok_s']))
        self.assertEqual((1500, 100), (r['ram_max_mib'], r['shared_max_mib']), 'a line that is not finished is not read')
        with open(self.e.path + '-mem.csv', 'a') as f: f.write('0,1400\n2026/12/28 00:00:01.000,1600,90,1600\n')
        r = self.request(True, 250); self.assertEqual((250, 1600, 300), (r['power_min_w'], r['ram_max_mib'], r['shared_max_mib']), 'and is read when it is')
        self.assertEqual(2, len(self.rows()))

    def test_the_answer_does_not_wait_and_the_line_is_complete(self):
        r = self.request(False); self.assertNotIn('power_max_w', r); self.assertFalse(os.path.exists(self.e.path + '-requests.csv'))
        for t in self.e.later: t.join(5)
        self.assertEqual(['200.0', '100'], [self.rows()[0][k] for k in ('power_max_w', 'output_tokens')])

    def test_the_time_of_a_measure_does_not_grow_with_the_run(self):
        line = '2026/12/27 00:00:00.000, 200, 99, 50, 47, 1600, 25000\n'
        with open(self.e.path + '-card.csv', 'a') as f: f.write(line * 200000)
        s = time.perf_counter(); self.request(True); self.assertLess(time.perf_counter() - s, 0.6, 'reading all of it takes more than a second')

    def test_no_reading_is_empty_and_not_zero(self):
        os.remove(self.e.path + '-card.csv'); Path(self.e.path + '-card.csv').write_text(''); Path(self.e.path + '-mem.csv').write_text('')
        r = self.e._measure(time.time(), time.perf_counter(), 10, 'off', 'temperature=0', 'DONE 1 0 5 5 stop 0 0'.split(), [], 0, None); self.assertEqual(('', '', ''), (r['power_max_w'], r['ram_max_mib'], r['joules_per_token']))

    def test_the_live_file_follows_a_request_and_ends_after_an_error(self):
        def tokens(fail):
            for i in range(3): yield 0.0, i
            if fail: raise RuntimeError('engine')
            yield None, 'DONE'
        self.assertEqual([0, 1, 2, 'DONE'], [i for _, i in self.e._watched(tokens(False))])
        with self.assertRaises(RuntimeError): list(self.e._watched(tokens(True)))
        lines = [x.split(',') for x in Path(self.e.path + '-live.csv').read_text().splitlines()]; one = ['reading', 'writing', 'writing', 'idle']
        self.assertEqual(['idle'] + one * 2, [x[1] for x in lines]); self.assertEqual([0, 0, 0, 2, 2, 2, 2, 4, 4], [int(x[2]) for x in lines], 'the first token opens the writing: two intervals for three tokens')
        dt.datetime.fromisoformat(lines[0][0])


class AnswerTest(unittest.TestCase):
    def answer(self, text, stop, effort='xhigh'):
        """Purpose: what the client receives for the words that the engine writes. Inputs: words, stop texts, effort. Output: dict of the text by kind."""
        from tokenizers import Tokenizer, models
        words = sorted(set(text)); e = object.__new__(llmserve.Engine); got = dict(thinking='', answer=''); folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); Path(folder.name + '/x-card.csv').write_text('')
        e.tok = Tokenizer(models.WordLevel({w: i for i, w in enumerate(words)}, unk_token=words[0])); e.ctx, e.path, e.slots, e.free, e.marks, e.profile = 4096, folder.name + '/x', 1, [0], None, dict(cancel='CANCEL'); e.think_end = [words.index('</t>')]
        e.send = lambda line: None; e._watched = lambda tokens: tokens; e._run = lambda *a: iter([(float(k), words.index(w)) for k, w in enumerate(text)] + [(None, 'DONE 1 0 1 1 stop 0 0'.split())]); e._measure = lambda *a: {}
        def emit(kind, piece): got[kind] += piece
        e.generate([1], 100, 'temperature=0', effort, stop, emit, 60); return {k: v.split() for k, v in got.items()}

    def test_a_stop_text_in_the_thinking_does_not_cut_the_answer(self):
        self.assertEqual(dict(thinking=['a', 'END'], answer=['b', 'c']), self.answer(['a', 'END', '</t>', 'b', 'c'], ['END']))

    def test_a_stop_text_in_the_answer_still_cuts_it(self):
        self.assertEqual(['b'], self.answer(['a', '</t>', 'b', 'END', 'c'], ['END'])['answer'])


class HeatTest(unittest.TestCase):
    def test_the_limit_is_the_one_of_the_card(self):
        for card, limit in (('', 65), ('a1000', 85)):
            r = subprocess.run([sys.executable, '-B', '-c', 'import sys, unittest.mock; sys.path.insert(0, sys.argv[1]); import llmserve; e = unittest.mock.Mock(side_effect=RuntimeError("no engine")); llmserve.Engine = e; sys.argv[1:] = [sorted(llmserve.profiles.PROFILES)[0]]; llmserve.main(); print("limit", e.call_args[0][6])', str(Path(llmserve.__file__).parent)],
                               capture_output=True, text=True, timeout=60, env=dict(os.environ, LLM_GPU=card)); self.assertIn(f'limit {limit}', r.stdout, r.stderr)

    def test_no_program_has_its_own_limit(self):
        root = Path(llmserve.__file__).parent.parent; self.assertIn("'-MaxC', str(profiles.MAX_C)", (root / 'gateway/llamaserve.py').read_text(encoding='utf-8'))
        for name in ('bench-coding', 'tuning'): self.assertNotIn('"maxTemperatureC":', (root / f'config/{name}.json').read_text(encoding='utf-8'), 'the limit has one place, machine.json')


class LiveTest(unittest.TestCase):
    def test_few_lines_and_several_requests(self):
        with tempfile.TemporaryDirectory() as t:
            f = live.Live(t + '/x', 60); f.start('a'); f.token('a'); f.start('b')
            for _ in range(1000): f.token('a')
            f.end('a'); f.end('b'); f.close(); f.end('b')   # after the close: no error
            self.assertEqual(['idle,0', 'reading,0', 'writing,0', 'writing,0', 'writing,1000', 'reading,1000', 'idle,1000'], [x.split(',', 1)[1] for x in Path(t + '/x').read_text().splitlines()])


class DateTest(unittest.TestCase):
    """The date that the template of Glimmer writes in the prompt."""
    def test_a_measuring_program_fixes_the_date_and_a_skill_does_not(self):
        with unittest.mock.patch.dict(os.environ, LLM_DATE='2026-12-27'): self.assertEqual('2026-12-27', profiles.today('%Y-%m-%d'))
        with unittest.mock.patch.dict(os.environ, LLM_DATE=''): self.assertEqual(dt.date.today().isoformat(), profiles.today('%Y-%m-%d'))
        with unittest.mock.patch.dict(os.environ, LLM_DATE='yesterday'), self.assertRaises(ValueError): profiles.today('%Y')

    def test_every_measured_model_gets_the_date_of_the_configuration(self):
        limits = dict(port=1); day = runner.load(os.path.join(runner.ROOT, 'config', 'bench.json'))['promptDate']
        self.assertEqual(day, runner.Served('llmserve.py', [], '.', 'x', limits).env['LLM_DATE']); dt.date.fromisoformat(day)
        with unittest.mock.patch.object(runner, 'load', return_value={}), self.assertRaises(KeyError): runner.Served('llmserve.py', [], '.', 'x', limits)


if __name__ == '__main__': unittest.main()
