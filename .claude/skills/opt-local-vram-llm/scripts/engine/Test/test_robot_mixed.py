# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Tests of bench\\robot-mixed in the closed box, no model and no card. Proves: the reference solution passes every hidden check, and each small mistake of
robot_mixed_mistakes.json is refused by the check that covers it. Needs: gateway\\sandbox.py --install and --install-tools.
Usage: python Test\\test_robot_mixed.py [--part 1/3]     about one minute for each mistake; the parts can run side by side."""
import json, os, pathlib, re, shutil, sys, tempfile, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT / 'gateway'))
import enginefixture; enginefixture.real()
import projecttest, sandbox
WHERE = ROOT / 'bench/robot-mixed'; TASK = json.loads((WHERE / 'task.json').read_text(encoding='utf-8')); MISTAKES = json.loads((ROOT / 'Test/robot_mixed_mistakes.json').read_text(encoding='utf-8'))['mistakes']
PART, OF = 1, 1


class MixedTest(unittest.TestCase):
    def score(self, change=None):
        """Input: mistake to add, or None. Output: list of (name, passed, reason) of the hidden checks."""
        t = pathlib.Path(tempfile.mkdtemp(prefix='mixed-test-')); self.addCleanup(shutil.rmtree, t, True); p = t / 'p'; shutil.copytree(WHERE / 'solution', p); shutil.copytree(WHERE / 'given', p, dirs_exist_ok=True)
        if change: f = p / change['file']; s = f.read_text(encoding='utf-8'); self.assertEqual(s.count(change['from']), 1, change); f.write_text(s.replace(change['from'], change['to']), encoding='utf-8')
        return projecttest.hidden_checks(str(p), TASK, str(WHERE))

    @unittest.skipIf(not os.path.exists(os.path.join(sandbox.settings()['folder'], 'rust')), 'NOT RUN: python gateway\\sandbox.py --install-tools')
    def test_reference_and_mistakes(self):
        for i, m in enumerate([None, *MISTAKES]):
            if i % OF != PART - 1: continue
            with self.subTest(m and m['file'] + ': ' + m['to']):
                r = self.score(m); bad = [n for n, ok in r if not ok]; self.assertEqual(len(r), TASK['checks'])
                if m: self.assertTrue(any(n.startswith(m['refused']) for n in bad), f"{m['refused']} accepts it. Refused: {bad}")
                else: self.assertEqual(bad, [])
                print(f"{m['to'][:50] if m else 'reference':50} refused by {len(bad)} checks", flush=True)


if __name__ == '__main__':
    if '--part' in sys.argv: i = sys.argv.index('--part'); PART, OF = map(int, sys.argv[i + 1].split('/')); del sys.argv[i:i + 2]
    unittest.main()
