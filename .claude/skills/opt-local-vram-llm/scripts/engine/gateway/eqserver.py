# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Equation reader of the grading skill (MinerU2.5, 1.2B) on the RTX 8000 only, with our llama.cpp build for CUDA.
Why: the program supplied with MinerU uses Vulkan, which does not see the RTX 8000 on this machine: it would run on the laptop card.
The skill uses a server that already answers on its port and leaves it alone, so nothing changes in the skill.
Usage: python eqserver.py KIT_SKILLS_FOLDER PDF2MD_PYTHON LABEL      Stop: create the file results\\equations\\LABEL.stop in the data folder (home.py)"""
import json, os, subprocess, sys, time, urllib.request
import home, profiles
HERE = os.path.dirname(os.path.abspath(__file__)); EXE = profiles.engine('llama.cpp'); skills, python, label = sys.argv[1:4]; L = home.data('results', 'equations', label); os.makedirs(os.path.dirname(L), exist_ok=True)
code = "import sys,json; sys.path.insert(0,sys.argv[1]); import pdf2md_models as m, pdf2md_server as s; print(json.dumps([s.DEFAULT_PORT, s.build_llama_server_args(m.resolve_vlm_paths(), n_parallel=1)]))"
port, cmd = json.loads(subprocess.run([python, '-B', '-c', code, os.path.join(skills, 'pdf2md', 'scripts')], capture_output=True, text=True, timeout=120, check=True).stdout.strip().splitlines()[-1])
for x in ('.stop', '-mem.csv', '-mem.csv.stop'):
    if os.path.exists(L + x): os.remove(L + x)
cmd = [EXE, *cmd[1:], '--host', '127.0.0.1', '--fit', 'off', '--load-mode', 'dio', '-ot', 'token_embd=CUDA0']
P = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=open(L + '.log', 'w'), env=dict(os.environ, CUDA_DEVICE_ORDER='PCI_BUS_ID', CUDA_VISIBLE_DEVICES=profiles.CARD), creationflags=0x80)
mem = subprocess.Popen(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', HERE + r'\mem.ps1', str(P.pid), L + '-mem.csv', '3000', '1500'], stdout=subprocess.DEVNULL)
t0 = time.time(); up = False
try:
    while P.poll() is None and not os.path.exists(L + '.stop') and time.time() - t0 < 3600:
        if not up:
            try: urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=2).close(); up = True; print(f'equation reader ready on {port}, {time.time() - t0:.1f} s', flush=True)
            except OSError:
                if time.time() - t0 > 120: print('equation reader did not start', flush=True); break
        time.sleep(.5)
finally:
    if P.poll() is None: P.kill()
    P.wait(30); mem.kill(); print('equation reader stopped', flush=True)
