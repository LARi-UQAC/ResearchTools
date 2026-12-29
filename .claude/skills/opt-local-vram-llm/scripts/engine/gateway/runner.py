# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Start, watch and stop one model for a measuring program (tune.py, bench.py), with files written safely. No model name, no setting here."""
import json, os, subprocess, sys, time, urllib.error, urllib.request
import home

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


class Refused(Exception):
    """The request cannot be served: exit 2, the message tells why."""


def read(path):
    """Input: text file. Output: its text, without the mark that PowerShell puts first."""
    with open(path, encoding='utf-8-sig', errors='replace') as f: return f.read()


def load(path):
    """Input: JSON file. Output: its content, with the data folder in place of %RT_ENGINE_HOME%. Raises Refused when it is missing."""
    if not os.path.exists(path): raise Refused(f'missing file: {path}')
    return json.loads(home.fill(read(path)))


def save(path, content):
    """Purpose: write a JSON file in one step, so a reader never sees half of it. Raises OSError when Windows keeps it locked for 2 s."""
    os.makedirs(os.path.dirname(path), exist_ok=True); part = path + '.part'
    with open(part, 'w', encoding='utf-8') as f: json.dump(content, f, indent=1)
    for i in range(20):
        try: return os.replace(part, path)
        except PermissionError:   # antivirus or the dashboard reading the file
            if i == 19: raise
            time.sleep(0.1)


def add_line(path, content):
    """Purpose: add one JSON line to a file at once, so an interruption loses nothing. Inputs: file, content."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'a', encoding='utf-8') as f: f.write(json.dumps(content) + '\n')


class Served:
    """A model served for the time of a `with` block. Value of the block: the /health answer (load_s, vram_mib).
    Raises RuntimeError when the engine does not start, stops alone, is stopped by a guard or has to be killed."""

    def __init__(self, script, options, folder, label, limits, env=None):
        """Inputs: server program of this folder, its options, output folder, label of the files, limits (port, loadTimeoutS, stopTimeoutS), environment variables to add.
        The date written by a chat template is the one of config\\bench.json (promptDate), never today: the same model must give the same answers tomorrow."""
        self.command = [sys.executable, '-B', os.path.join(HERE, script), *options]; self.folder, self.label, self.limits = folder, label, limits
        self.env = dict(os.environ, LLMSERVE_OUT=folder, PYTHONUTF8='1', LLM_DATE=load(os.path.join(ROOT, 'config', 'bench.json'))['promptDate'], **(env or {})); self.url = f"http://127.0.0.1:{limits['port']}"; self.p = self.out = None

    def __enter__(self):
        os.makedirs(self.folder, exist_ok=True); self.out = open(os.path.join(self.folder, self.label + '.txt'), 'w', encoding='utf-8')
        try:
            self.p = subprocess.Popen(self.command, env=self.env, stdout=self.out, stderr=subprocess.STDOUT, cwd=HERE); end = time.time() + self.limits['loadTimeoutS']
            while True:
                if self.p.poll() is not None: self.out.flush(); raise RuntimeError('the engine did not start: ' + ' '.join(read(self.out.name).strip().splitlines()[-2:])[:400])
                if time.time() > end: raise RuntimeError(f"not ready after {self.limits['loadTimeoutS']} s")
                time.sleep(0.3)
                try:
                    with urllib.request.urlopen(self.url + '/health', timeout=5) as r: return json.load(r)
                except (urllib.error.URLError, OSError, ValueError): continue
        except BaseException as x: self.__exit__(type(x), x, None); raise   # __exit__ is not called by `with` when the start fails

    def __exit__(self, kind, error, trace):
        early, killed = self.p is not None and self.p.poll() is not None, not self.stop(); self.out.close(); f = os.path.join(self.folder, self.label + '-mem.csv.stop')
        if os.path.exists(f): raise RuntimeError('stopped by the protection: ' + read(f).strip()[:300]) from error
        if error is None and early: raise RuntimeError('the engine stopped during the test')
        if error is None and killed: raise RuntimeError('the engine had to be killed')

    def stop(self):
        """Purpose: stop the engine we started and nothing else. Output: False when it had to be killed."""
        if self.p is None: return True
        if self.p.poll() is None:
            try: urllib.request.urlopen(urllib.request.Request(self.url + '/shutdown', b'', method='POST'), timeout=10).close()
            except (urllib.error.URLError, OSError): pass
        try: self.p.wait(self.limits['stopTimeoutS']); return True
        except subprocess.TimeoutExpired: subprocess.run(['taskkill', '/PID', str(self.p.pid), '/T', '/F'], capture_output=True, timeout=30); self.p.wait(30); return False

    def test(self, script, options, timeout):
        """Purpose: run a test program of this folder on the served model. Inputs: program, options, limit in seconds. Raises RuntimeError with its last message."""
        r = subprocess.run([sys.executable, '-B', os.path.join(HERE, script), self.label, '--port', str(self.limits['port']), *options], env=self.env, cwd=HERE, capture_output=True, text=True, encoding='utf-8', timeout=timeout)
        if r.returncode: raise RuntimeError(f"{script}: {((r.stderr or r.stdout).strip().splitlines() or ['no message'])[-1][:300]}")
