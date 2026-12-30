# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Real start of the application in four languages: the three parts are built, the service starts and gives its page and its state. Run in gateway\\sandbox.py, in the project folder. Exit: 0 it starts."""
import json, os, socket, subprocess, sys, time, urllib.request
LIMIT_S = 60


def build(name, *command):
    """Purpose: one build. Inputs: name of the part, command. Raises SystemExit with the end of the text when it fails."""
    r = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=LIMIT_S)
    if r.returncode: sys.exit(f'{name} is not built: ' + (r.stdout + r.stderr)[-500:])


build('the calculation', 'cargo', 'build', '--release', '--offline', '--manifest-path', 'core/Cargo.toml'); build('the page', 'node', 'web/build.mjs'); build('the service', 'go', 'build', '-C', 'service', '-o', 'service.exe', '.')
with open('config.json', encoding='utf-8') as f: c = json.load(f)
with socket.socket() as s: s.bind(('127.0.0.1', 0)); c['service']['port'] = s.getsockname()[1]
with open('config.json', 'w', encoding='utf-8') as f: json.dump(c, f)
p = subprocess.Popen([os.path.abspath('service/service.exe'), '--root', '.'], stdin=subprocess.DEVNULL); end = time.time() + 10
while True:
    try: socket.create_connection(('127.0.0.1', c['service']['port']), 0.3).close(); break   # a closed port gives no answer at all in the container
    except OSError:
        if p.poll() is not None or time.time() > end: p.kill(); sys.exit('the service does not answer')
        time.sleep(0.05)
try:
    for address in ('/', '/api/state'):
        with urllib.request.urlopen(f"http://127.0.0.1:{c['service']['port']}{address}", timeout=10) as r: r.read()
finally: p.kill()
print('the application starts')
