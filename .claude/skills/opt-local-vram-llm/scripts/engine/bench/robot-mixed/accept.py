# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Acceptance checks of the robot project in four languages, written from spec.md and the plans, never shown to the models.
Usage: python accept.py PROJECT_FOLDER     Output: one line per check as soon as it is known, then the score. Exit: 0 all pass.
Run it through gateway\\sandbox.py with the files of hidden\\ in the project folder: it builds and starts the code of the model."""
import copy, http.client, importlib.util, json, math, os, re, shutil, socket, subprocess, sys, threading, time
P = os.path.abspath(sys.argv[1]); os.chdir(P); R = []; EXE = os.path.join('core', 'target', 'release', 'robot_core.exe'); CARGO = ['--offline', '--manifest-path', 'core/Cargo.toml']


def say(name, ok, why=''):
    """Purpose: record and print one check."""
    R.append(ok); print('PASS' if ok else 'FAIL', name, '' if ok else ' '.join(str(why).split())[:200], flush=True)


def check(name):
    """Purpose: decorator that runs one check at once. The function returns a reason when it fails, else None."""
    def d(f):
        try: why = f()
        except BaseException as e: why = f'{type(e).__name__}: {e}'
        say(name, not why, why)
    return d


def command(args, seconds):
    """Output: (exit code, text). Raises subprocess.TimeoutExpired."""
    r = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=seconds, stdin=subprocess.DEVNULL); return r.returncode, r.stdout + r.stderr


def errors(text): return next((l for l in text.splitlines() if 'error' in l.lower()), text[-200:])


C = json.load(open('config.json', encoding='utf-8')) if os.path.exists('config.json') else {}


@check('build: core program')
def _(): code, t = command(['cargo', 'build', '--release', *CARGO], 120); return code and errors(t)
@check('build: service')
def _(): code, t = command(['go', 'build', '-C', 'service', '-o', 'service.exe', '.'], 120); return code and errors(t)
@check('build: page')
def _():
    code, t = command(['node', 'web/build.mjs'], 30); app = os.path.join('web', 'dist', 'app.js')
    if code or not os.path.exists(app) or os.path.getsize(app) < 200: return t[-200:] or 'web/dist/app.js is missing or empty'
    code, t = command(['node', '--check', app], 30); return code and errors(t)


RUST = dict(world=dict(obstacle_by_the_rule='obstacle on its cells, any grid', conversions='cells, points and polar', refusals_name_the_key='refusals name the key'),
            planner=dict(sight_is_exact='line of sight exact, corners included', path_around_the_obstacle='short path around the obstacle', large_grid_is_planned='grid of one million cells', refusals='impossible requests refused'),
            trajectory=dict(profile_is_exact='trapezoid exact', times_and_samples='time shares and samples', arc_that_enters_the_obstacle_is_reported='arc in the obstacle reported'))
for part, tests in RUST.items():   # one program for each part: a missing part does not fail the others
    try: _, t = command(['cargo', 'test', *CARGO, '--test', 'accept_' + part, '--no-run'], 90)
    except subprocess.TimeoutExpired: t = 'error: the build of the test took more than 90 s'
    exe = re.search(r'\(([^()\n]*accept_' + part + r'[^()\n]*\.exe)\)', t); exe = exe and next((p for p in (exe[1], os.path.join('core', exe[1])) if os.path.exists(p)), None)
    for test, title in tests.items():   # one start for each test, stopped after 45 s: a test without end must not cancel the others
        try: r = command([exe, '--exact', test, '--test-threads=1'], 45)[1] if exe else t
        except subprocess.TimeoutExpired: r = 'error: stopped after 45 s'
        say(f'{part}: {title}', bool(re.search(rf'(?m)^test {test} \.\.\. ok', r)), (re.search(rf"thread '{test}'[^\n]*\n([^\n]*)", r) or [0, errors(r)])[1])

spec = importlib.util.spec_from_file_location('reference_check', 'reference_check.py'); reference = importlib.util.module_from_spec(spec); spec.loader.exec_module(reference)
S = {}


def core(config, seconds='5'):
    """Purpose: run the core program. Inputs: configuration, final time. Output: finished process."""
    with open('accept-config.json', 'w', encoding='utf-8') as f: json.dump(config, f)
    return subprocess.run([EXE, '--config', 'accept-config.json', '--final-time', seconds], capture_output=True, text=True, timeout=30)


def changed(**k):
    """Input: part__key=value. Output: copy of the configuration with these values."""
    c = copy.deepcopy(C)
    for name, v in k.items(): a, b = name.split('__'); c[a][b] = v
    return c


@check('program: trajectory right, recomputed by the reference')
def _():
    for n, c, t in ((0, C, 5.0), (1, changed(arc__samples_per_segment=17, profile__accel_fraction=0.5, obstacle__center_cols=20, obstacle__center_rows=9), 0.75)):
        r = core(c, str(t)); v = json.loads(r.stdout); S.setdefault('run', v); k = len(v['waypoints']) - 1; count = c['arc']['samples_per_segment']
        if r.returncode or v['final_time_s'] != t or len(v['samples']) != k * (count - 1) + 1 or v['waypoints'][0] != [1, 1] or v['waypoints'][-1] != [62, 62]: return f'case {n}: wrong form'
        wrong = [x['name'] for x in reference.check(c, v) if not x['ok']]
        if wrong: return f'case {n}: ' + ', '.join(wrong)
@check('program: invalid input gives exit code 2 and one line')
def _():
    c = copy.deepcopy(C); del c['grid']['cols']
    for name, r in (('missing key', core(c)), ('time 0', core(C, '0')), ('no number', core(C, 'x')), ('start in the obstacle', core(changed(start__cell=[31, 31]))), ('missing file', subprocess.run([EXE, '--config', 'nowhere.json', '--final-time', '5'], capture_output=True, text=True, timeout=30))):
        if r.returncode != 2 or r.stdout.strip() or len(r.stderr.strip().splitlines()) != 1: return f'{name}: exit {r.returncode}, {len(r.stdout)} characters on stdout, {len(r.stderr.strip().splitlines())} lines on stderr'


class Service:
    """The service of the model, started in its own folder on a free port."""

    def __init__(self, name, **k):
        """Inputs: name of the folder, changes of the configuration."""
        with socket.socket() as s: s.bind(('127.0.0.1', 0)); self.port = s.getsockname()[1]
        self.root = os.path.abspath(name); os.makedirs(self.root); shutil.copytree('web', os.path.join(self.root, 'web')); self.c = changed(**{'service__port': self.port, 'service__core_program': os.path.abspath(EXE), **k}); self.write()
        self.p = subprocess.Popen([os.path.abspath(os.path.join('service', 'service.exe')), '--root', self.root], stdout=open(os.path.join(self.root, 'log.txt'), 'wb'), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL); end = time.time() + 10
        while True:
            try: socket.create_connection(('127.0.0.1', self.port), 0.3).close(); socket.create_connection(('127.0.0.1', self.port), 0.3).close(); self.ask('GET', '/api/state'); return   # a closed port gives no answer at all in the container   # a closed port gives no answer at all in the container
            except (OSError, http.client.HTTPException):
                if time.time() > end or self.p.poll() is not None: self.close(); raise RuntimeError(f'the service does not answer, exit {self.p.poll()}: ' + open(os.path.join(self.root, 'log.txt'), encoding='utf-8', errors='replace').read()[-200:])
                time.sleep(0.05)

    def write(self):
        with open(os.path.join(self.root, 'config.json'), 'w', encoding='utf-8') as f: json.dump(self.c, f)

    def ask(self, how, address, body=None, **headers):
        """Output: (code, content: JSON when possible, else text)."""
        h = http.client.HTTPConnection('127.0.0.1', self.port, timeout=15)
        try:
            h.request(how, address, body if body is None or isinstance(body, (bytes, str)) else json.dumps(body), headers); r = h.getresponse(); t = r.read().decode('utf-8', 'replace')
            try: return r.status, json.loads(t)
            except ValueError: return r.status, t
        finally: h.close()

    def compute(self, t): return self.ask('POST', '/api/compute', dict(final_time_s=t))

    def wait(self, state, seconds=12):
        end = time.time() + seconds
        while time.time() < end:
            s = self.ask('GET', '/api/state')[1]
            if s['state'] == state: return s
            time.sleep(0.03)
        raise RuntimeError(f'the state {state} never comes')

    def close(self): self.p.kill(); self.p.wait(10)
    def __enter__(self): return self
    def __exit__(self, *x): self.close()


class Page(threading.Thread):
    """A viewer: reads the events until the run is finished and all its samples are here, or until it is closed."""

    def __init__(self, service):
        super().__init__(daemon=True); self.events, self.h = [], http.client.HTTPConnection('127.0.0.1', service.port, timeout=15); self.h.request('GET', '/api/stream'); self.r = self.h.getresponse(); self.start()

    def run(self):
        name = last = None
        try:
            while line := self.r.readline():
                line = line.decode('utf-8').strip()
                if line.startswith('event:'): name = line[6:].strip()
                elif line.startswith('data:'):
                    self.events.append((name, json.loads(line[5:]))); last = self.events[-1][1] if name == 'state' else last
                    if last and last.get('state') == 'finished' and len(self.samples()) >= last.get('samples_sent', 0): return   # a late page is told the state first
        except (OSError, ValueError, AttributeError, http.client.HTTPException): pass

    def samples(self): return [d for n, d in self.events if n == 'sample']


def times(l): return [x['t'] for x in l]


@check('service: page, files and configuration, nothing else of the disk')
def _():
    with Service('s1') as s:
        a, b, c = s.ask('GET', '/'), s.ask('GET', '/dist/app.js'), s.ask('GET', '/api/config')
        if (a[0], b[0], c[0]) != (200, 200, 200) or '/dist/app.js' not in a[1] or c[1] != s.c: return f'codes {a[0]}, {b[0]}, {c[0]}'
        for x in ('/dist/../../config.json', '/dist/..%2f..%2fconfig.json', '/dist/..%5c..%5cconfig.json', '/config.json', '/app.ts', '/dist/none.js'):
            r = s.ask('GET', x)
            if r[0] == 200: return f'{x} is served'
@check('service: compute gives the trajectory without its samples')
def _():
    with Service('s2') as s:
        code, v = s.compute(2); st = s.ask('GET', '/api/state')[1]
        if code != 200 or 'samples' in v or v['waypoints'] != S['run']['waypoints'] or v['final_time_s'] != 2 or v['sample_count'] != len(S['run']['samples']) or 'collisions' not in v: return f'{code} {str(v)[:120]}'
        if st['state'] != 'ready' or st['t'] != 0 or st['final_time_s'] != 2 or st['samples_sent'] != 0 or st['sample_count'] != v['sample_count']: return st
@check('service: commands refused with the right code')
def _():
    with Service('s3') as s:
        ask = lambda *a, **k: s.ask('POST', *a, **k)[0]; got = [ask('/api/start'), ask('/api/stop')] + [ask('/api/compute', b) for b in (dict(final_time_s=0), dict(final_time_s='x'), {}, 'not json')]
        got += [ask('/api/compute', 'x' * 9000), ask('/api/compute', dict(final_time_s=2), Origin='http://example.org'), ask('/api/compute', dict(final_time_s=2), Origin=f'http://127.0.0.1:{s.port}'), ask('/api/stop')]
        want = [409, 409, 400, 400, 400, 400, 413, 403, 200, 409]; text = s.ask('POST', '/api/stop')[1]
        return None if got == want and isinstance(text, dict) and text.get('error') else f'{got} instead of {want}, {str(text)[:60]}'
@check('service: a whole run, every sample once and in order')
def _():
    with Service('s4') as s:
        page = Page(s); s.compute(1.5); t = time.time(); code = s.ask('POST', '/api/start')[0]; end = s.wait('finished'); took = time.time() - t; page.join(5); S['record'] = os.path.join(s.root, s.c['service']['record_file']); S['record_config'] = os.path.join(s.root, 'config.json'); time.sleep(0.2)
        got = page.samples(); names = [n for n, _ in page.events]; want = json.loads(core(C, '1.5').stdout)['samples']
        if code != 200 or got != want: return f'{len(got)} samples received of {len(want)}, start {code}'
        if 'computed' not in names or end['t'] != 1.5 or end['samples_sent'] != len(want) or end['viewers'] > 1: return end
        if not 1.0 < took < 4: return f'{took:.1f} s for a run of 1.5 s'
@check('service: record of the finished run')
def _():
    v = json.load(open(S['record'], encoding='utf-8')); wrong = [x['name'] for x in reference.check(C, v) if not x['ok']]; left = [x for x in os.listdir(os.path.dirname(S['record'])) if x != os.path.basename(S['record'])]
    return wrong or left or (None if v['samples'] and v['final_time_s'] == 1.5 else 'incomplete')
@check('service: stop, continue, and play again')
def _():
    with Service('s5') as s:
        page = Page(s); s.compute(1.2); s.ask('POST', '/api/start'); time.sleep(0.4); code, a = s.ask('POST', '/api/stop'); time.sleep(0.3); b = s.ask('GET', '/api/state')[1]
        if code != 200 or b['state'] != 'stopped' or b['t'] != a['t'] or not 0 < b['samples_sent'] < b['sample_count']: return f'after stop: {b}'
        s.ask('POST', '/api/start'); s.wait('finished'); page.join(5); t = times(page.samples())
        if len(t) != b['sample_count'] or t != sorted(set(t)): return f"{len(t)} samples of {b['sample_count']}, {len(set(t))} different"
        code = s.ask('POST', '/api/start')[0]; time.sleep(0.15); again = s.ask('GET', '/api/state')[1]; return None if code == 200 and again['state'] == 'running' and again['t'] < 0.8 else f'played again: {code} {again}'
@check('service: a late page receives the whole run, a blocked one stops nobody')
def _():
    with Service('s6', service__viewer_buffer=8, arc__samples_per_segment=3000) as s:
        s.compute(1.5); blocked = http.client.HTTPConnection('127.0.0.1', s.port, timeout=15); blocked.sock = socket.socket(); blocked.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048); blocked.sock.connect(('127.0.0.1', s.port)); blocked.request('GET', '/api/stream')   # never read
        t = time.time(); s.ask('POST', '/api/start'); end = s.wait('finished'); took = time.time() - t; late = Page(s); late.join(8); got = times(late.samples()); blocked.close()
        if took > 4: return f'the blocked page delays the run: {took:.1f} s'
        return None if len(got) == end['sample_count'] and got == sorted(set(got)) and late.events[0][0] == 'computed' and 'samples' not in late.events[0][1] else f"{len(got)} samples of {end['sample_count']}"
@check('service: failures of the core program, the run in place is kept')
def _():
    with Service('s7') as s:
        s.compute(2); s.c = changed(service__port=s.port, start__cell=[31, 31]); s.write(); a, text = s.compute(3); st = s.ask('GET', '/api/state')[1]
        if a != 422 or not text.get('error') or st['state'] != 'ready' or st['final_time_s'] != 2: return f'{a} {text} {st}'
    with Service('s8', service__core_program=os.path.abspath('nowhere.exe')) as s: return None if s.compute(2)[0] == 502 and s.ask('GET', '/api/state')[1]['state'] == 'idle' else 'a missing program is not told with 502'


PAGE = ['page: square cells inside the margins, obstacle on its cells', 'page: path, trail, robot and values', 'page: velocity curves, range and units', 'page: state, buttons, clock and final time']
try: _, t = command(['node', 'accept_page.mjs'], 60)
except subprocess.TimeoutExpired: t = 'too long'
for n in PAGE: m = re.search(rf'(?m)^(PASS|FAIL) {re.escape(n)}(.*)$', t); say(n, bool(m) and m[1] == 'PASS', m[2] if m else errors(t))


def model_check():
    """Output: the module report/check_run.py of the model."""
    if 'm' not in S:
        s = importlib.util.spec_from_file_location('check_run', os.path.join('report', 'check_run.py')); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); S['m'] = m
    return S['m']


def right():
    """Output: (configuration, a right record, made without the code of the model)."""
    if 'right' in S: return copy.deepcopy(S['right'])
    n, share, total = 33, 0.25, 4.0; c = changed(profile__accel_fraction=share, arc__samples_per_segment=n); way = [[43, 1], [1, 43], [1, 50]]; xy = [((a + .5), (b + .5)) for a, b in way]
    long = [math.dist(a, b) for a, b in zip(xy, xy[1:])]; samples, begin = [], 0
    for k, (a, b) in enumerate(zip(xy, xy[1:])):
        d = long[k] / sum(long) * total; p, q = [(math.hypot(*v), math.atan2(v[1], v[0])) for v in (a, b)]
        for i in range(1 if k else 0, n):
            t = d * i / (n - 1); ramp = share * d; e = min(t, d - t); v = min(1, e / ramp) / (d - ramp); s = t * t / (2 * ramp) / (d - ramp) if t < ramp else 1 - (d - t) ** 2 / (2 * ramp) / (d - ramp) if d - t < ramp else (t - ramp / 2) / (d - ramp)
            r, g = p[0] + (q[0] - p[0]) * s, p[1] + (q[1] - p[1]) * s; u, w = (q[0] - p[0]) * v, (q[1] - p[1]) * v; samples.append(dict(t=begin + t, x=r * math.cos(g), y=r * math.sin(g), r=r, angle=g, r_dot=u, angle_dot=w, speed=math.hypot(u, r * w), segment=k))
        begin += d
    samples[-1]['t'] = total; hits = [i for i, s in enumerate(samples) if 30 <= s['x'] < 33 and 30 <= s['y'] < 33]; S['right'] = (c, dict(final_time_s=total, waypoints=way, samples=samples, collisions=hits)); return copy.deepcopy(S['right'])


NAMES = ['order', 'polar', 'ends', 'rest', 'share', 'profile', 'speed', 'sight', 'collisions']


@check('report: a right record is accepted')
def _():
    c, v = right(); assert v['collisions'] and all(x['ok'] for x in reference.check(c, v)), 'defect of the bench'
    r = model_check().check(c, v); return None if [x['name'] for x in r] == NAMES and all(x['ok'] for x in r) and all(isinstance(float(x['worst']), float) and x['text'] for x in r) else [x['name'] for x in r if not x['ok']] or [x['name'] for x in r]
@check('report: every kind of wrong record is seen')
def _():
    missed = []
    def spoil(name, f):
        c, v = right(); f(v); r = {x['name']: x['ok'] for x in model_check().check(c, v)}
        if r.get(name) is not False: missed.append(name)
    def swap(v): a = v['samples']; a[5]['t'], a[6]['t'] = a[6]['t'], a[5]['t']
    def late(v):
        for s in v['samples'][1:33]: s['t'] *= 0.98
    spoil('order', swap); spoil('polar', lambda v: v['samples'][7].update(x=v['samples'][7]['x'] + 0.01)); spoil('ends', lambda v: v['waypoints'].__setitem__(-1, [1, 51])); spoil('rest', lambda v: v['samples'][32].update(r_dot=0.1)); spoil('share', late)
    spoil('profile', lambda v: v['samples'][16].update(angle_dot=v['samples'][16]['angle_dot'] * 1.01)); spoil('speed', lambda v: v['samples'][16].update(speed=v['samples'][16]['speed'] + 0.01)); spoil('sight', lambda v: v['waypoints'].__setitem__(1, [51, 18])); spoil('collisions', lambda v: v['collisions'].pop())
    return missed and 'not seen: ' + ', '.join(missed)
@check('report: unreadable records, figure and exit codes')
def _():
    m = model_check()
    for f in (lambda v: v.pop('waypoints'), lambda v: v.update(samples=[]), lambda v: v['samples'][3].pop('r'), lambda v: v['samples'][3].update(x=float('nan'))):
        c, v = right(); f(v)
        try: m.check(c, v); return 'an unreadable record raises no ValueError'
        except ValueError: pass
    c, v = right(); bad = copy.deepcopy(v); bad['samples'][7]['x'] += 0.5; got = []
    for name, o in (('c', c), ('good', v), ('bad', bad), ('broken', {})):
        with open(f'accept-{name}.json', 'w', encoding='utf-8') as f: json.dump(o, f)
    for name in ('good', 'bad', 'broken'): got.append(command([sys.executable, os.path.join('report', 'check_run.py'), '--config', 'accept-c.json', '--record', f'accept-{name}.json', '--out', 'accept-' + name], 60)[0])
    with open(os.path.join('accept-good', 'run.png'), 'rb') as f: picture = f.read()
    if got != [0, 1, 2] or not os.path.exists(os.path.join('accept-good', 'report.json')): return f'exit codes {got} instead of [0, 1, 2]'
    return None if picture[:4] == b'\x89PNG' and len(picture) > 8000 else 'no picture'
@check('whole chain: the report accepts the run recorded by the service')
def _(): code, t = command([sys.executable, os.path.join('report', 'check_run.py'), '--config', S['record_config'], '--record', S['record'], '--out', 'accept-chain'], 60); return code and t[-200:]


print(f'{sum(R)} of {len(R)} checks'); sys.exit(0 if all(R) else 1)
