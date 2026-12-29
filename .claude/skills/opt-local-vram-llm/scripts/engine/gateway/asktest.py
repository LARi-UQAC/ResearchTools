# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

"""Many short independent questions, as a grading skill asks them: speed of the whole pack, with answers that a script can check.
Purpose: codetest.py has answers of 300 to 4,000 tokens, so one long answer finishes alone and hides the gain of several requests at once. The questions here have
the shape measured on work-ugs-audit on 2026-12-27 (1,230 questions: 1,285 tokens read and 150 written, median; temperature 0.2).
Each question gives numbered lines of source code with three hidden marks. The answer is JSON: a description of a given length, the three marks, the exact copy of one line.
Usage: python asktest.py LABEL --source FILE [--port 8090] [--questions 48] [--jobs 1] [--temperature 0.2] [--effort off] [--chars 3600] [--maxtok 700]
Output: a summary and LABEL-asking.csv in LLMSERVE_OUT (default results\\gateway) with every measure, one line per question."""
import argparse, concurrent.futures, csv, json, os, random, re, time, urllib.request

LENGTHS = (15, 50, 80, 110, 170, 300)   # words asked, in turn: the spread of the real answers
RULES = 'You check an extract of source code. Answer with one JSON object only, no other text, with these keys: "description" (string), "marks" (list of the integers written after the word MARK, in order), "line" (string, exact copy of the line asked, without its number).\n'


def question(source, n, chars):
    """Purpose: build question n, always the same for the same n. Inputs: text, number, size of the extract. Output: (prompt, marks, line to copy)."""
    r = random.Random(n); lines = [x.strip() for x in source[(n * chars * 2) % (len(source) - chars * 2):][:chars].splitlines()[1:-1]]; marks = [r.randint(100, 999) for _ in range(3)]
    for m, i in zip(marks, sorted(r.sample(range(len(lines)), 3), reverse=True)): lines.insert(i, f'// MARK {m}')
    wanted = [i for i, x in enumerate(lines) if 15 <= len(x) <= 70 and 'MARK' not in x and '"' not in x and '\\' not in x and lines.count(x) == 1]; i = r.choice(wanted)
    text = '\n'.join(f'L{k + 1:03d}: {x}' for k, x in enumerate(lines))
    return RULES + f'The description says in about {LENGTHS[n % len(LENGTHS)]} words what the code does. The line to copy is L{i + 1:03d}.\n\n{text}\n', marks[::-1], lines[i]


def correct(answer, marks, line):
    """Purpose: check one answer. Inputs: text of the model, marks in the order of the text, line. Output: '' when right, else the reason."""
    found = re.search(r'\{.*\}', answer, re.DOTALL)
    try: o = json.loads(found[0] if found else '')
    except ValueError: return 'NOT JSON'
    if not isinstance(o, dict) or not str(o.get('description') or '').strip(): return 'NO DESCRIPTION'
    if o.get('marks') != marks: return 'WRONG MARKS'
    return '' if ' '.join(str(o.get('line')).split()) == ' '.join(line.split()) else 'WRONG LINE'


def main():
    """Purpose: ask every question, --jobs at once. Output: None. Raises OSError when the engine does not answer."""
    p = argparse.ArgumentParser(); p.add_argument('label'); p.add_argument('--source', required=True); p.add_argument('--port', type=int, default=8090); p.add_argument('--questions', type=int, default=48); p.add_argument('--jobs', type=int, default=1)
    p.add_argument('--temperature', type=float, default=0.2); p.add_argument('--effort', default='off'); p.add_argument('--chars', type=int, default=3600); p.add_argument('--maxtok', type=int, default=700); a = p.parse_args()
    out = os.environ.get('LLMSERVE_OUT') or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'results', 'gateway'); os.makedirs(out, exist_ok=True)
    with open(a.source, encoding='utf-8') as f: source = f.read()

    def one(n):
        """Input: number of the question. Output: line of the CSV file."""
        text, marks, line = question(source, n, a.chars); q = dict(messages=[dict(role='user', content=text)], reasoning_effort=a.effort, max_tokens=a.maxtok, temperature=a.temperature, top_p=0.95, seed=n + 1)
        r = urllib.request.Request(f'http://127.0.0.1:{a.port}/v1/chat/completions', json.dumps(q).encode(), {'Content-Type': 'application/json'})
        with urllib.request.urlopen(r, timeout=600) as x: o = json.load(x)
        why = correct(o['choices'][0]['message']['content'], marks, line); return dict(question=n, passed=int(not why), reason=why, **o['measures'])

    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool: rows = list(pool.map(one, range(a.questions)))
    wall = time.time() - t0
    with open(os.path.join(out, a.label + '-asking.csv'), 'w', newline='', encoding='utf-8') as f: w = csv.DictWriter(f, list(rows[0])); w.writeheader(); w.writerows(rows)
    n = sum(r['output_tokens'] for r in rows); bad = sorted({r['reason'] for r in rows if r['reason']})
    print(f"{a.label}: {sum(r['passed'] for r in rows)}/{len(rows)} right {bad or ''}, {a.jobs} at once ({max(r['slots_busy'] for r in rows)} slots used), {wall:.0f} s, {n} tokens, {n / wall:.1f} tok/s in total, {wall / len(rows):.2f} s per question, power {max(r['power_max_w'] for r in rows)} W max", flush=True)


if __name__ == '__main__': main()
