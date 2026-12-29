# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Second opinion on finished programs: the best local model reads the code and judges a fixed list of requirements. It never changes the main score (hidden checks).
Usage: python auditproject.py LABEL --projects DIR [DIR ...] [--port 8090] [--effort off] [--readings 3] [--task robot]
Rules: same list for every model; the auditor gets the result of a real start and of the tests of the project; each 'met' must name a file, a line and its text, and this program
checks that they exist, else the requirement is not counted; each requirement keeps the median of the readings; a program that does not start cannot pass the cap of requirements.json.
Output: LABEL-audit.json in LLMSERVE_OUT. Exit: 0 finished, 1 failure (no answer that can be read)."""
import argparse, json, os, re, statistics, sys, time, urllib.request
import home, projecttest, sandbox
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); VALUE = {'met': 1.0, 'partial': 0.5, 'missing': 0.0}
ASK = """You are the auditor of a program written by another model. Judge each requirement from the code itself. Do not trust comments, names or tests: follow the calculation.
Look first for errors that make the program fail: a call with missing arguments, a key that is not in config.json, a wrong formula, a module that is not used.

# Specification
{spec}

# What was observed when the program was run
{proof}

# Program, with line numbers
{code}

# Requirements
{list}

Answer with one JSON list and nothing else. One object for each requirement, in the same order:
{{"id": "...", "reason": "one short sentence", "verdict": "met" | "partial" | "missing", "file": "planner.py", "line": 42, "quote": "the exact text of this line"}}
The file, line and quote show where the requirement is met, or where it fails. A verdict without a true line is not counted."""


def program(folder, task):
    """Purpose: text of the program with line numbers. Inputs: project, task. Output: (text, {file: list of lines}). The tests are left out: their result is given instead."""
    files = {}
    for n in dict.fromkeys(f for i in range(len(task['plans'])) for f in projecttest.plan_of(task, i + 1)['files']):
        f = os.path.join(folder, n)
        if os.path.isfile(f) and not os.path.islink(f):
            with open(f, encoding='utf-8', errors='replace') as h: files[os.path.basename(n)] = h.read().splitlines()
    more = sorted(x for x in os.listdir(folder) if x.endswith('.py') and x not in files and os.path.isfile(os.path.join(folder, x)))
    for n in more:
        with open(os.path.join(folder, n), encoding='utf-8', errors='replace') as h: files[n] = h.read().splitlines()
    return '\n\n'.join(f'## {n}\n' + ('\n'.join(f'{i + 1}: {l}' for i, l in enumerate(v)) if v else '(empty)') for n, v in files.items()), files


def observed(folder, task, where):
    """Purpose: proof of execution. Output: (text for the auditor, starts, own tests pass)."""
    code, text = sandbox.run(['start.py'], folder, projecttest.boxed(task), task['testSeconds'], files=[os.path.join(where, 'start.py'), *projecttest.tree(os.path.join(where, 'given'))]); ok, tests, n = projecttest.all_tests(folder, task)
    return (f"Start of the application: {'it starts' if code == 0 else 'FAILS: ' + text.strip()[-700:]}\nTests written by its author: {n} run, {'all pass' if ok else 'NOT all pass: ' + tests.strip()[-1200:]}"), code == 0, ok


def judged(answer, wanted, files):
    """Purpose: turn an answer into points. Inputs: text of the model, requirements, lines of the program. Output: {id: (points 0 to 1, note)}. Raises ValueError when there is no list.
    A 'met' or 'partial' whose line does not exist, or does not hold the quoted text within two lines, gives 0."""
    m = re.search(r'\[\s*\{.*\}\s*\]', answer, re.S); flat = lambda s: re.sub(r'\W+', '', str(s)).lower()
    if not m: raise ValueError('no list in the answer')
    given = {str(x.get('id')): x for x in json.loads(m[0]) if isinstance(x, dict)}; out = {}
    for r in wanted:
        x = given.get(r['id'], {}); v = VALUE.get(str(x.get('verdict')).lower()); lines = files.get(os.path.basename(str(x.get('file')))) or []; q = flat(x.get('quote', ''))
        try: i = int(x.get('line'))
        except (TypeError, ValueError): i = 0
        true = 1 <= i <= len(lines) and q and any(q in flat(l) or (flat(l) and flat(l) in q) for l in lines[max(0, i - 3):i + 2])
        out[r['id']] = (0.0, 'no verdict') if v is None else (0.0, 'no true line') if v and not true else (v, str(x.get('reason', ''))[:200])
    return out


def score(readings, listed, starts, tests):
    """Purpose: final value in percent. Inputs: readings (output of judged), content of requirements.json, starts, own tests pass. Output: (score, score of each reading before the cap)."""
    w = {r['id']: r['weight'] for r in listed['requirements']}; pc = lambda points: 100 * sum(w[k] * points(k) for k in w) / sum(w.values()); s = pc(lambda k: statistics.median(r[k][0] for r in readings))
    if not starts: s = min(s, listed['caps']['doesNotStart'])
    if not tests: s = min(s, listed['caps']['ownTestsFail'])
    return round(s, 1), [round(pc(lambda k: r[k][0]), 1) for r in readings]


def ask(port, text, effort, most):
    """Inputs: port, prompt, effort, limit of tokens. Output: (answer, measures)."""
    q = json.dumps(dict(messages=[dict(role='user', content=text)], reasoning_effort=effort, max_tokens=most, temperature=0, seed=1)).encode()
    with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{port}/v1/chat/completions', q, {'Content-Type': 'application/json'}), timeout=1800) as r: o = json.load(r)
    return o['choices'][0]['message']['content'], o.get('measures', {})


def audit(folder, a, task, where, listed):
    """Purpose: audit of one program. Output: dict. The order of the requirements changes at each reading: at temperature 0 the same question would give the same answer."""
    with open(os.path.join(where, 'plans', 'spec.md'), encoding='utf-8') as f: spec = re.sub(r'(?s)^<!--.*?-->\s*', '', f.read())
    code, files = program(folder, task); proof, starts, tests = observed(folder, task, where); wanted, readings, failed, t = listed['requirements'], [], 0, time.time()
    for i in range(a.readings):
        k = i * len(wanted) // a.readings; order = wanted[k:] + wanted[:k]; answer, m = ask(a.port, ASK.format(spec=spec, proof=proof, code=code, list='\n'.join(f"- {r['id']}: {r['text']}" for r in order)), a.effort, task['maxTokens'][a.effort])
        try: readings.append(judged(answer, wanted, files))
        except ValueError as x: failed += 1; print(f'  reading {i + 1} not usable: {x}; tokens {m.get("output_tokens")}, end {m.get("finish")}', flush=True)
    if not readings: raise RuntimeError(f'{folder}: no answer of the auditor can be read')
    s, each = score(readings, listed, starts, tests); return dict(project=folder, score=s, readings=each, not_usable=failed, starts=starts, own_tests_pass=tests, seconds=round(time.time() - t, 1), verdicts=[{k: list(v) for k, v in r.items()} for r in readings])


def main():
    """Purpose: command line. Output: exit code."""
    a = argparse.ArgumentParser(); a.add_argument('label'); a.add_argument('--projects', nargs='+', required=True); a.add_argument('--port', type=int, default=8090); a.add_argument('--effort', default='off'); a.add_argument('--readings', type=int, default=3); a.add_argument('--task', default='robot'); a = a.parse_args()
    where = os.path.join(ROOT, 'bench', a.task); task, listed = sandbox.settings(os.path.join(where, 'task.json')), sandbox.settings(os.path.join(where, 'requirements.json')); out = []
    for p in a.projects:
        out.append(audit(os.path.abspath(p), a, task, where, listed)); r = out[-1]; print(f"{os.path.basename(p)}: audit {r['score']} % (readings {r['readings']}), {'starts' if r['starts'] else 'DOES NOT START'}, {r['seconds']} s", flush=True)
        with open(os.path.join(os.environ.get('LLMSERVE_OUT') or home.data('results', 'gateway'), a.label + '-audit.json'), 'w', encoding='utf-8') as f: json.dump(out, f, indent=1)
    return 0


if __name__ == '__main__': sys.exit(main())
