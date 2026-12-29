# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Ten coding tasks with hidden tests, through llmserve.py.
Usage: python codetest.py LABEL [--port 8090] [--effort off|xhigh] [--seeds 0,1,2] [--tasks a,b] [--file coding-hard.json]   seed 0 = temperature 0, others = --temperature (0.6, the setting of Aider), top_p 0.95.
Output: one line per answer, a summary, and LABEL-coding.csv in LLMSERVE_OUT (default results\\gateway) with every measure. Answers are run by lib/code_check.py, which refuses any access to the computer."""
import argparse, concurrent.futures, csv, json, os, re, subprocess, sys, tempfile, time, urllib.request
import home
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); OUT = os.environ.get('LLMSERVE_OUT') or home.data('results', 'gateway')
a = argparse.ArgumentParser(); a.add_argument('label'); a.add_argument('--file', default='coding.json', help='list of tasks in config'); a.add_argument('--port', type=int, default=8090); a.add_argument('--effort', default='off'); a.add_argument('--seeds', default='0,1,2'); a.add_argument('--tasks', default=''); a.add_argument('--temperature', type=float, default=0.6); a.add_argument('--jobs', type=int, default=1, help='requests sent at once'); a.add_argument('--maxtok', type=int, default=0); a.add_argument('--prefix', type=int, default=0, help='characters of real source code (--source) placed before each task'); a.add_argument('--source', help='text file used by --prefix'); a = a.parse_args()
C = json.load(open(os.path.join(ROOT, 'config', os.path.basename(a.file)), encoding='utf-8-sig')); os.makedirs(OUT + '/answers', exist_ok=True); rows = []; t0 = time.time()
before = ('Reference file, not related to the task:\n```\n' + open(a.source, encoding='utf-8').read()[90000:90000 + a.prefix] + '\n```\n\n') if a.prefix else ''


def one(seed, t):
    """Purpose: ask one program and test it. Inputs: seed, task. Output: None, the measures are added to rows."""
    if True:
        q = dict(messages=[dict(role='user', content=before + t['prompt'])], reasoning_effort=a.effort, max_tokens=a.maxtok or C['maxTokens'][a.effort], temperature=a.temperature if seed else 0, top_p=0.95, seed=seed or 1)
        r = urllib.request.Request(f'http://127.0.0.1:{a.port}/v1/chat/completions', json.dumps(q).encode(), {'Content-Type': 'application/json'})
        o = json.load(urllib.request.urlopen(r, timeout=1200)); x = o['choices'][0]['message']['content']; m = o['measures']
        open(f'{OUT}/answers/{a.label}-{t["id"]}-{seed}.txt', 'w', encoding='utf-8').write(x)
        b = re.findall(r'(?s)```(?:python|py)?[ \t]*\r?\n(.*?)```', x)
        if not b: ok, why = False, 'TRUNCATED' if '```' in x or m['finish'] == 'length' else 'NO CODE BLOCK'
        else:
            try:
                p = subprocess.run([sys.executable, '-I', '-B', ROOT + r'\lib\code_check.py'], input=json.dumps(dict(code=b[-1], tests=t['tests'])), capture_output=True, text=True, encoding='utf-8', timeout=C['timeoutS'], cwd=tempfile.gettempdir())
                if p.returncode not in (0, 1, 2): sys.exit(f'checker failed: {p.stdout} {p.stderr}')
                ok, why = p.returncode == 0, p.stdout.strip()
            except subprocess.TimeoutExpired: ok, why = False, 'TIMEOUT'
        rows.append(dict(task=t['id'], seed=seed, passed=int(ok), reason=why[:200], **m))
        print(f"{t['id']:10} seed {seed} {'PASS' if ok else 'FAIL'} think {m['thinking_tokens']} out {m['answer_tokens']} {m['decode_tok_s']} tok/s {m['pass_ms_mean']} ms/pass {m['total_ms'] / 1000:.1f} s {'' if ok else why[:110]}", flush=True)


with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
    for x in [pool.submit(one, seed, t) for seed in map(int, a.seeds.split(',')) for t in C['tasks'] if not a.tasks or t['id'] in a.tasks.split(',')]: x.result()
with open(f'{OUT}/{a.label}-coding.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.DictWriter(f, list(rows[0])); w.writeheader(); w.writerows(rows)
n = sum(r['output_tokens'] for r in rows); d = sum(r['decode_ms'] for r in rows) / 1000; ok = sum(r['passed'] for r in rows); s = sum(r['total_ms'] for r in rows) / 1000
print(f"{a.label}: {ok}/{len(rows)} passed, {n / d:.1f} tok/s, {s:.0f} s, {s / ok if ok else 0:.1f} s per passed task, {n} tokens, power {sum(r['power_mean_w'] * r['total_ms'] for r in rows) / 1000 / s:.0f} W mean, {max(r['power_max_w'] for r in rows)} W max, {max(r['temp_max_c'] for r in rows)} C max" + (f", {a.jobs} at once: {n / (time.time() - t0):.1f} tok/s in total, {time.time() - t0:.0f} s, {max(r['slots_busy'] for r in rows)} slots used" if a.jobs > 1 else ''))
