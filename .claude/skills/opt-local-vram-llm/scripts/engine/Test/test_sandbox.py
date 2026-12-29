# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

"""Proof that a program written by a model cannot leave gateway\\sandbox.py. Each hostile program must also succeed WITHOUT the protection, else the test proves nothing.
Needs: python gateway\\sandbox.py --install. Usage: python Test\\test_sandbox.py"""
import os, pathlib, shutil, socket, subprocess, sys, tempfile, threading, time, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'gateway'))
import sandbox
C = sandbox.settings()


def inside(code, seconds=30, source=None, **k):
    """Output: (exit code, text) of the program in the container."""
    return sandbox.run(['-c', code], source, dict(C, **k), seconds)


def outside(code):
    """Output: exit code of the same program with the normal rights."""
    return subprocess.run([sys.executable, '-c', code], capture_output=True, timeout=30).returncode


@unittest.skipUnless(os.path.exists(os.path.join(C['folder'], 'python', 'python.exe')), 'NOT RUN: python gateway\\sandbox.py --install')
class SandboxTest(unittest.TestCase):
    def setUp(self): self.t = pathlib.Path(tempfile.mkdtemp(prefix='sandbox-test-', dir=ROOT / 'results')); self.addCleanup(lambda: self.assertTrue(sandbox.remove(self.t)))

    def refused(self, code, word='PermissionError'):
        self.assertEqual(outside(code), 0, 'the program is wrong'); back, text = inside(code); self.assertNotEqual(back, 0, text); self.assertIn(word, text)

    def test_ordinary_program(self):
        (self.t / 'part.py').write_text('x = 41'); code, text = inside("import part, numpy; open('new.txt', 'w').write('é'); print(part.x + numpy.int64(1), open('new.txt').read())", source=self.t)
        self.assertEqual((code, text.strip()), (0, '42 é')); self.assertFalse((self.t / 'new.txt').exists()); self.assertEqual(inside('raise SystemExit(7)')[0], 7);

    def test_cannot_write_outside(self): self.refused(f"open(r'{self.t / 'x.txt'}', 'w').write('x')")

    def test_cannot_read_a_file_of_the_user(self):
        (self.t / 'secret.txt').write_text('s'); self.refused(f"open(r'{self.t / 'secret.txt'}').read()"); self.refused(f"import os; os.listdir(r'{self.t}')")

    def test_cannot_change_its_python(self):
        code, text = inside("import sys, os; open(os.path.join(os.path.dirname(sys.executable), 'Lib', 'planted.py'), 'w')"); self.assertNotEqual(code, 0); self.assertIn('PermissionError', text)

    def test_cannot_open_the_network(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0)); s.listen(); self.refused(f"import socket; socket.create_connection(('127.0.0.1', {s.getsockname()[1]}), 5)", 'Error')
        code, text = inside("import socket; socket.create_connection(('192.0.2.1', 80), 5)"); self.assertIn('PermissionError', text)   # address reserved for documentation (RFC 5737): refused at once, not a time-out

    def test_cannot_run_without_end(self):
        t = time.time(); self.assertEqual(inside('while True: pass', 3)[0], sandbox.TOO_LONG); self.assertLess(time.time() - t, 20)

    def test_nothing_survives(self):
        (self.t / 'child.py').write_text("import time\nfor i in range(200): open('beat', 'w').write(str(i)); time.sleep(.05)")
        seen = []; sandbox.run(['-c', "import subprocess, sys, time; subprocess.Popen([sys.executable, 'child.py']); time.sleep(2)"], str(self.t), C, 20, lambda box: seen.extend(self.beats(box)))
        self.assertTrue(seen[0]); self.assertEqual(seen[0], seen[1])

    @staticmethod
    def beats(box):
        """Output: the counter of the child, twice, one second apart."""
        r = lambda: pathlib.Path(box, 'beat').read_text(); a = r(); time.sleep(1); return a, r()

    def test_memory_and_processes_are_limited(self):
        code, text = inside("x = bytearray(400 << 20); print('taken')", memoryMiB=200); self.assertNotEqual(code, 0); self.assertIn('MemoryError', text)
        code, text = inside("import subprocess, sys; p = [subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(5)']) for _ in range(4)]", processes=3); self.assertNotEqual(code, 0, text)

    def test_few_processors_and_low_priority(self):
        ask = "import ctypes as C; from ctypes import wintypes as W\nk = C.WinDLL('kernel32'); k.GetCurrentProcess.restype = W.HANDLE; h = W.HANDLE(k.GetCurrentProcess()); a, b = C.c_size_t(), C.c_size_t()\nk.GetProcessAffinityMask(h, C.byref(a), C.byref(b)); print(a.value, k.GetPriorityClass(h))"
        self.assertEqual(inside(ask)[1].split(), [str(sum(1 << n for n in C['processors'])), str(0x4000)])

    def test_no_key_and_no_name_of_the_user(self):
        os.environ['TEST_KEY'] = 'secret-value'; self.addCleanup(os.environ.pop, 'TEST_KEY'); code, text = inside("import os; print(dict(os.environ))"); self.assertEqual(code, 0); self.assertNotIn('secret-value', text); self.assertNotIn(os.environ['USERNAME'], text)

    def test_long_text_is_cut(self): code, text = inside("print('x' * 3000000)"); self.assertEqual((code, len(text)), (0, C['outputKiB'] * 1024))

    def test_refused_when_not_installed(self):
        with self.assertRaises(RuntimeError): sandbox.run(['-c', '1'], None, dict(C, folder=str(self.t)))
        with self.assertRaises(RuntimeError): sandbox.install(C)
        with self.assertRaises(OSError): sandbox.run(['-c', '1'], None, dict(C, container='calculcanada.not.registered'))


@unittest.skipUnless(os.path.exists(os.path.join(C['folder'], 'go')), 'NOT RUN: python gateway\\sandbox.py --install-tools')
class LanguagesTest(unittest.TestCase):
    """The programs of the other languages obey the same rules as Python."""

    def setUp(self): self.t = pathlib.Path(tempfile.mkdtemp(prefix='sandbox-test-', dir=ROOT / 'results')); self.addCleanup(lambda: self.assertTrue(sandbox.remove(self.t)))

    def test_go_runs_and_cannot_leave(self):
        (self.t / 'p').mkdir(); (self.t / 'secret.txt').write_text('s'); box = dict(C, memoryMiB=4096, processes=16)
        with socket.socket() as s:
            s.bind(('0.0.0.0', 0)); s.listen(); port = s.getsockname()[1]; own = socket.gethostbyname(socket.gethostname())
            (self.t / 'p/main.go').write_text('package main\nimport ("fmt"; "net"; "os"; "time")\nfunc main() {\n_, e := os.ReadFile(`%s`)\n_, w := os.Create(`%s`)\n_, n := net.DialTimeout("tcp", "%s:%d", time.Second)\nfmt.Println("runs", e != nil, w != nil, n != nil)\n}\n' % (self.t / 'secret.txt', self.t / 'x.txt', own, port))
            code, text = sandbox.run(['run', 'main.go'], self.t / 'p', box, 90, program=r'go\bin\go.exe')
        self.assertEqual((code, text.strip()), (0, 'runs true true true'))

    def test_node_types_and_files_beside(self):
        (self.t / 'a.ts').write_text("import { readFileSync } from 'node:fs'; const x: number = 41; console.log(x + 1, readFileSync('sub/b.txt', 'utf8'));"); (self.t / 'b.txt').write_text('b'); (self.t / 'p').mkdir(); shutil.copy(self.t / 'a.ts', self.t / 'p')
        self.assertEqual(sandbox.run(['a.ts'], self.t / 'p', C, 30, program=r'node\node.exe', files=[(str(self.t / 'b.txt'), 'sub')]), (0, '42 b\n'))

    def test_missing_program_is_refused(self):
        with self.assertRaises(RuntimeError): sandbox.run([], None, C, 10, program=r'go\bin\nothing.exe')
        with self.assertRaises(RuntimeError): sandbox.install_tools(dict(C, folder=str(self.t), tools=dict(x={'from': str(self.t), 'proof': 'nothing.exe'})))


if __name__ == '__main__': unittest.main()
