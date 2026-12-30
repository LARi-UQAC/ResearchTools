# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Data folder of the offline tests, so that they give the same result on every computer. Import it before a module of gateway\\: RT_ENGINE_HOME then names a
temporary folder with the example machine file. The tests of the protected container need the real folder: they call real()."""
import atexit, os, pathlib, shutil, subprocess, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent; KEY = 'RT_ENGINE_HOME'
OWNER = os.environ.get(KEY); EMPTY = tempfile.mkdtemp(prefix='engine-home-'); atexit.register(shutil.rmtree, EMPTY, True)


def machine(folder):
    """Purpose: put the example machine file in FOLDER\\config. Input: folder (path). Output: None."""
    d = pathlib.Path(folder) / 'config'; d.mkdir(parents=True, exist_ok=True); shutil.copy(ROOT / 'config/machine.example.json', d / 'machine.json')


def project(test, folder):
    """Purpose: make FOLDER, a small copy of the project, its own data folder until the end of the test. Inputs: test (TestCase), folder (path). Output: None."""
    (pathlib.Path(folder) / 'gateway').mkdir(parents=True, exist_ok=True); shutil.copy(ROOT / 'gateway/home.py', pathlib.Path(folder) / 'gateway'); machine(folder)
    before = os.environ[KEY]; os.environ[KEY] = str(folder); test.addCleanup(os.environ.__setitem__, KEY, before)


def run_tree(argv, timeout, env=None):
    """Purpose: run a program that starts others, and at the time limit stop them all: subprocess.run stops only the first one, and the fake engines stayed (2026-12-29).
    Inputs: argv (list), timeout (s), env (dict or None). Output: CompletedProcess with the text. Raises subprocess.TimeoutExpired."""
    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', env=env) as p:
        try: out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'] if os.name == 'nt' else ['kill', str(p.pid)], capture_output=True, timeout=30); raise
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


def real():
    """Purpose: use the folder of the owner when the variable named one before the tests. Inputs: None. Output: None."""
    if OWNER: os.environ[KEY] = OWNER


machine(EMPTY); os.environ[KEY] = EMPTY
