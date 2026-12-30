# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""The harder tasks of the bench (config\\coding-hard.json) are fair and strict: the reference solution passes in a few seconds, and a small mistake in it is refused.
Usage: python Test\\test_coding_hard.py"""
import json, pathlib, subprocess, sys, time, unittest
from concurrent.futures import ThreadPoolExecutor
ROOT = pathlib.Path(__file__).resolve().parent.parent; C = json.loads((ROOT / 'config/coding-hard.json').read_text(encoding='utf-8')); TASKS = {t['id']: t['tests'] for t in C['tasks']}
# One plausible mistake for each entry: (task, correct text, wrong text).
WRONG = [('grafcet', 'return turn == 0 and c[1:] in edges', 'return c[1:] in edges'), ('grafcet', '(active - off) | on', '(active | on) - off'), ('grafcet', 'raise ValueError', 'break; ValueError'),
         ('routh', 'x * y < 0', 'x * y <= 0 and x < 0'), ('routh', '10 ** 6 + 7919 * k', '1 + k'), ('margins', 'phases.append(d - 360 if d > 180 else d)', 'phases.append(d)'), ('margins', '-w * delay', 'w * delay'), ('margins', 'and u.real < 0 and v.real < 0', ''),
         ('faulttree', 'if not any(o <= s for o in out):', 'if s:'), ('faulttree', 'total += p', 'total = max(total, p)'), ('faulttree', 'key=lambda c: (len(c), c)', 'key=lambda c: c'),
         ('kalman', 'self.q * dt ** 3 / 2', '0'), ('kalman', 'y * y / s > self.gate', 'y * y > self.gate'), ('kalman', '2 * dt * self.b', 'dt * self.b'), ('arm', '(math.acos(c), -math.acos(c))', '(math.acos(c),)'), ('arm', '        k += 1\n', '        return\n'), ('arm', 'max(abs(i - current[0]), abs(j - current[1]))', 'abs(i - current[0]) + abs(j - current[1])'),
         ('axes', 'if d <= v * v / a else', 'if False else'), ('axes', '2 * abs(d) / (total + root / a)', '(a * total - root) / 2'), ('links', 't, s = 0.0, clamp(-c / a)', 't = 0.0'), ('links', 's = clamp((b * f - c * e) / n)', 's = ((b * f - c * e) / n)'),
         ('frames', 'elif self.escape:\n                    self.errors += 1', 'elif self.escape:\n                    pass'), ('frames', '0xFFFF\n    for', '0x0000\n    for'), ('frames', '> 260', '> 300'), ('realtime', '(w + jj)', 'w'), ('realtime', '-(-(w + jj) // tt)', 'int((w + jj) / tt + 0.999999)'), ('realtime', 'else None)', 'else d)')]


def check(task, code):
    """Output: (exit code, message) of lib\\code_check.py, as in the bench."""
    try: r = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'lib/code_check.py')], input=json.dumps(dict(code=code, tests=TASKS[task])), capture_output=True, text=True, encoding='utf-8', timeout=C['timeoutS'])
    except subprocess.TimeoutExpired: return 9, 'TIMEOUT'
    return r.returncode, r.stdout.strip()[:300]


class HardTest(unittest.TestCase):
    def test_reference_solutions_pass(self):
        def one(t): s = time.time(); return t, check(t, (ROOT / f'Test/coding-hard/{t}.py').read_text(encoding='utf-8')), time.time() - s
        with ThreadPoolExecutor(5) as e:
            for t, r, s in e.map(one, TASKS): self.assertEqual(r, (0, 'PASSED'), t); self.assertLess(s, C['timeoutS'] / 2, t)
        self.assertEqual(len(TASKS), 10)

    def test_names_of_the_tests_do_not_change_the_answer(self):
        code = (ROOT / 'Test/coding-hard/frames.py').read_text(encoding='utf-8'); self.assertIn('def crc', TASKS['frames']); self.assertEqual(check('frames', code)[0], 0); self.assertEqual(check('frames', code.replace('0x1021', '0x1023'))[0], 1)   # the test has its own crc

    def test_small_mistakes_are_refused(self):
        def one(w): t, a, b = w; code = (ROOT / f'Test/coding-hard/{t}.py').read_text(encoding='utf-8'); return w, code.count(a), check(t, code.replace(a, b))[0]
        with ThreadPoolExecutor(5) as e: bad = [(w[:2], n, r) for w, n, r in e.map(one, WRONG) if n != 1 or r not in (1, 9)]
        self.assertEqual(bad, []); self.assertEqual({w[0] for w in WRONG}, set(TASKS))

    def test_a_name_hidden_in_a_text_or_an_import_is_refused(self):
        for code in ('import operator\nx = operator.attrgetter("__class__")(1)', 'from operator import attrgetter as g\nx = g("a")', 'from operator import *\nx = attrgetter("real." + "imag")(1)', 'import operator\nx = operator.methodcaller("__reduce__")(1)',
                     'import operator\ng = operator.attrgetter', 'from collections import _sys', 'from enum import sys as s', 'match 1:\n    case object(__class__=c): pass'):
            r = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'lib/code_check.py')], input=json.dumps(dict(code=code, tests='')), capture_output=True, text=True, timeout=30); self.assertEqual(2, r.returncode, (code, r.stdout))

    def test_ordinary_uses_are_not_refused(self):
        code = 'import re\nfrom operator import attrgetter, itemgetter\nx = sorted([2j, 1j], key=attrgetter("imag"))\ny = re.compile("a").match("a")\nclass A:\n    def __init__(self): self.open = []\nA().open.append(itemgetter(0))'
        r = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'lib/code_check.py')], input=json.dumps(dict(code=code, tests='assert x == [1j, 2j]')), capture_output=True, text=True, timeout=30); self.assertEqual((0, 'PASSED'), (r.returncode, r.stdout.strip()))


if __name__ == '__main__': unittest.main()
