# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Offline tests of gateway\\convert.py with small fake conversion programs: no model, no card.
Proves: steps run once and in order, a failed step leaves no false result, the model is recorded and known by the optimizer, wrong inputs are refused.
Usage: python Test\\test_convert.py"""
import hashlib, json, os, pathlib, shutil, subprocess, sys, tempfile, unittest
import enginefixture

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = "import os, sys\no = sys.argv[sys.argv.index('--out') + 1]\nopen(o, 'w').write('half')\nif os.path.exists('fail'): print('no room'); sys.exit(3)\nopen('calls', 'a').write(os.path.basename(o) + '\\n')\n"


class ConvertTest(unittest.TestCase):
    """Each test works in its own copy of the project."""

    def setUp(self):
        self.t = pathlib.Path(tempfile.mkdtemp(prefix='convert-test-')); self.addCleanup(shutil.rmtree, self.t, True)
        for d in ('gateway', 'config', 'src/tools', 'draft'): (self.t / d).mkdir(parents=True)
        enginefixture.project(self, self.t)
        for f in ('convert.py', 'tune.py', 'bench.py', 'profiles.py', 'switches.json', 'runner.py'): shutil.copy(ROOT / 'gateway' / f, self.t / 'gateway' / f)
        for f in ('engines.json', 'bench-coding.json'): shutil.copy(ROOT / 'config' / f, self.t / 'config' / f)
        (self.t / 'gateway/gguftok.py').write_text("def metadata(f): return {'general.architecture': open(f).read()}\n"); (self.t / 'src/tools/a.py').write_text(TOOL)
        (self.t / 'src/tools/dflash2_pack.py').write_text("import sys\nopen(sys.argv[3], 'w').write('pack')\n")
        s = lambda n: dict(name=n, makes=n + '.bin', arguments=['tools/a.py', '--gguf', '{gguf}', '--out', '{out}\\' + n + '.bin'])
        (self.t / 'config/convert.json').write_text(json.dumps(dict(sources=str(self.t / 'src'), converted=str(self.t / 'out'), spaceFactor=1, architectures=dict(qwen4exp=dict(family='qwen4', steps=[s('one'), s('two')]), **{'muse-glimmer': dict(family='glimmer', steps=[])}))))
        for i in (1, 2): (self.t / f'm-0000{i}-of-00002.gguf').write_text('qwen4exp')
        (self.t / 'g.gguf').write_text('muse-glimmer'); (self.t / 'x.gguf').write_text('other'); (self.t / 'draft/config.json').write_text('{}'); (self.t / 'draft/model.safetensors').write_text('w')

    def go(self, *a):
        """Output: (exit code, text)."""
        r = subprocess.run([sys.executable, '-B', str(self.t / 'gateway/convert.py'), *map(str, a)], capture_output=True, text=True, timeout=60); return r.returncode, r.stdout + r.stderr

    def test_steps_run_once_and_the_model_is_known(self):
        m = self.t / 'm-00001-of-00002.gguf'; h = hashlib.sha256(b'w').hexdigest(); code, text = self.go('new', m, '--draft-folder', self.t / 'draft', '--draft-sha256', h); self.assertEqual(code, 0, text)
        r = json.loads((self.t / 'config/converted.json').read_text())['new']; self.assertTrue(r['table'].endswith('00002-of-00002.gguf')); self.assertTrue(os.path.exists(r['draftPack'])); self.assertEqual((self.t / 'src/calls').read_text().split(), ['one.bin', 'two.bin'])
        self.assertEqual(self.go('new', m)[0], 0); self.assertEqual(len((self.t / 'src/calls').read_text().split()), 2)
        shutil.copy(ROOT / 'config/tuning.json', self.t / 'config/tuning.json'); r = subprocess.run([sys.executable, '-B', str(self.t / 'gateway/tune.py'), 'new', '--dry-run'], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertIn('method           coding   -', r.stdout)   # no DFlash2 pack recorded the second time: not proposed

    def test_a_failed_step_leaves_nothing_that_looks_done(self):
        (self.t / 'src/fail').write_text(''); m = self.t / 'm-00001-of-00002.gguf'; code, text = self.go('new', m); self.assertEqual(code, 1, text); self.assertIn('no room', text); self.assertFalse((self.t / 'out/new/one.bin').exists()); self.assertFalse((self.t / 'config/converted.json').exists())
        (self.t / 'src/fail').unlink(); self.assertEqual(self.go('new', m)[0], 0)

    def test_refusals(self):
        m = self.t / 'm-00001-of-00002.gguf'
        for a, word in (((('n', self.t / 'x.gguf')), 'no conversion'), (('n', self.t / 'none.gguf'), 'missing file'), (('../n', m), 'letters'), (('n', self.t / 'g.gguf'), 'draft model'), (('n', m, '--draft-folder', self.t / 'draft'), 'needs --draft-sha256'), (('n', m, '--draft-folder', self.t / 'draft', '--draft-sha256', '00'), 'wrong checksum')):
            code, text = self.go(*a); self.assertEqual(code, 2, text); self.assertIn(word, text)
        (self.t / 'm-00002-of-00002.gguf').unlink(); self.assertIn('missing file', self.go('n', m)[1]); self.assertFalse((self.t / 'out').exists())

    def test_glimmer_needs_no_step(self):
        code, text = self.go('g', self.t / 'g.gguf', '--draft', self.t / 'x.gguf'); self.assertEqual(code, 0, text); self.assertEqual(json.loads((self.t / 'config/converted.json').read_text())['g']['family'], 'glimmer')


if __name__ == '__main__': unittest.main()
