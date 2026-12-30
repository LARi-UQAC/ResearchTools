# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Offline tests of gateway\\home.py and lib\\EngineHome.ps1. No card, no model.
Proves: a missing or wrong RT_ENGINE_HOME is refused with exit code 2 and named, both languages give the same paths, the settings of the computer come from the data folder,
no path or card identifier of one computer is left in the tracked files. Usage: python Test\\test_engine_home.py"""
import os, pathlib, re, shutil, subprocess, sys, tempfile, unittest
import enginefixture
ROOT = enginefixture.ROOT; KEY = enginefixture.KEY; sys.path.insert(0, str(ROOT / 'gateway'))
import home
OWN = re.compile(r'C:[\\/]+LLM\b|GPU-(?!(\w)\1{7}-)[0-9a-f]{8}-|[\\/]Users[\\/]+\w', re.I)   # GPU-00000000-... is the example


class HomeTest(unittest.TestCase):
    def setUp(self):
        self.t = pathlib.Path(tempfile.mkdtemp(prefix='home-test-')); self.addCleanup(shutil.rmtree, self.t, True); enginefixture.project(self, self.t)

    def refused(self, value, word):
        """Purpose: the same refusal in Python and in PowerShell."""
        env = {k: v for k, v in os.environ.items() if k != KEY}
        if value is not None: env[KEY] = value
        r = subprocess.run([sys.executable, '-B', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); import profiles', str(ROOT / 'gateway')], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 2, r.stderr); self.assertIn(KEY, r.stderr); self.assertIn(word, r.stderr); self.assertNotIn('Traceback', r.stderr)
        if os.name == 'nt':
            r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(ROOT / 'Stop-Gateway.ps1')], capture_output=True, text=True, env=env, timeout=60, stdin=subprocess.DEVNULL)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr); self.assertIn(word, r.stdout)

    def test_not_set(self): self.refused(None, 'is not set')
    def test_not_a_full_path(self): self.refused('engines', 'must be a full path')
    def test_absent_folder(self): self.refused(str(self.t / 'none'), 'does not exist')

    def test_missing_machine_file_names_the_example(self):
        os.remove(self.t / 'config/machine.json')
        with self.assertRaises(home.NotReady) as e: home.load(home.config('machine.json'))
        self.assertEqual(e.exception.code, 2); self.assertIn('machine.example.json', e.exception.message)

    def test_the_file_of_the_computer_wins(self):
        self.assertEqual(home.config('gateway.json'), str(ROOT / 'config' / 'gateway.json').replace('/', os.sep)); (self.t / 'config/gateway.json').write_text('{}')
        self.assertEqual(home.config('gateway.json'), str(self.t / 'config' / 'gateway.json')); self.assertEqual(home.config('bench.json'), str(ROOT / 'config' / 'bench.json'))

    def test_the_folder_is_filled_in_json(self):
        (self.t / 'x.json').write_text('{"a": "%RT_ENGINE_HOME%\\\\engines"}'); self.assertEqual(home.load(str(self.t / 'x.json'))['a'], str(self.t) + '\\engines')

    @unittest.skipUnless(os.name == 'nt', 'Windows PowerShell')
    def test_powershell_gives_the_same_paths(self):
        names = ['results\\a', 'state\\b.json', 'config\\machine.json', 'config\\tuned.json', 'config\\converted.json', 'config\\gateway.json', 'config\\bench.json', 'config\\models\\m.json']
        ask = f". '{ROOT}\\lib\\EngineHome.ps1'; " + '; '.join(f"Get-LlmPath '{n}'" for n in names) + f"; (Read-LlmJson '{ROOT}\\config\\writer.json').store"
        r = subprocess.run(['powershell', '-NoProfile', '-Command', ask], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL); self.assertEqual(r.returncode, 0, r.stderr)
        own = lambda n: home.data(*n.split('\\')) if n.startswith(('results', 'state', 'config\\models')) else home.config(n.split('\\')[1])
        self.assertEqual(r.stdout.split('\n')[:-1], [own(n) for n in names] + [home.load(home.config('writer.json'))['store']])

    def test_nothing_of_one_computer_is_left(self):
        self.assertTrue(all(OWN.search(x) for x in ('C:\\\\LLM\\x', 'c:/llm', 'GPU-' + '1a2b3c4d-', 'C:\\Users\\plantedname')))
        for f in ROOT.rglob('*'):
            if f.is_file() and f.suffix in ('.py', '.ps1', '.psm1', '.json', '.md', '.txt') and f.name != 'test_engine_home.py' and '__pycache__' not in f.parts:
                m = OWN.search(f.read_text(encoding='utf-8', errors='replace')); self.assertIsNone(m, f'{f}: {m and m[0]}')


if __name__ == '__main__': unittest.main()
