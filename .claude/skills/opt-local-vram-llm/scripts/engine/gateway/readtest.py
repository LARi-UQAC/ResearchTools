# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Speed and quality of prompt reading: exact values hidden in long real code, asked back at temperature 0.
Usage: python readtest.py LABEL [--port 8090] [--prompts 4] [--chars 60000] [--effort off] --source FILE
Each prompt holds 10 constants at regular depths: 8 direct questions and 2 sums of two constants. Writes LABEL-reading.csv in LLMSERVE_OUT (default results\\gateway) and prints one line."""
import argparse, csv, json, os, pathlib, random, re, urllib.request
import home
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); OUT = os.environ.get('LLMSERVE_OUT') or home.data('results', 'gateway'); os.makedirs(OUT + '/answers', exist_ok=True)
a = argparse.ArgumentParser(); a.add_argument('label'); a.add_argument('--port', default='8090'); a.add_argument('--prompts', type=int, default=4); a.add_argument('--chars', type=int, default=60000); a.add_argument('--effort', default='off'); a.add_argument('--source', required=True, help='long text file, one constant is hidden at each tenth'); a = a.parse_args()
SRC = pathlib.Path(a.source).read_text(encoding='utf-8').splitlines()
WORDS = 'Amber Birch Cedar Delta Ember Flint Grove Heron Ivory Jade Kelp Lotus Maple Nickel Onyx Pearl Quartz Raven Slate Topaz Umber Violet Willow Zinc'.split()
rows = []; texts = []
for p in range(a.prompts):
    r = random.Random(1000 + p); start = 1500 + p * 1300; body = []; n = 0
    at = start % len(SRC)
    for l in SRC[at:] + SRC[:at]:
        body.append(l); n += len(l) + 1
        if n > a.chars: break
    names = [f'k{x}{y}Limit' for x, y in zip(r.sample(WORDS, 10), r.sample(WORDS, 10))]; vals = [r.randint(10000, 99999) for _ in names]
    for i in reversed(range(10)): body.insert(int((i + .5) * len(body) / 10), f'    constexpr int {names[i]} = {vals[i]};')
    q = [f'{i + 1}. value of {names[i]}' for i in range(8)] + [f'9. {names[8]} + {names[9]}', f'10. {names[0]} + {names[5]}']; want = vals[:8] + [vals[8] + vals[9], vals[0] + vals[5]]
    m = f'File part {p}.\n```\n' + '\n'.join(body) + '\n```\nAnswer from the file above. One line per question, only "number. value", nothing else.\n' + '\n'.join(q)
    b = dict(messages=[dict(role='user', content=m)], temperature=0, max_tokens=400 if a.effort == 'off' else 6000, reasoning_effort=a.effort)
    d = json.load(urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{a.port}/v1/chat/completions', json.dumps(b).encode(), {'Content-Type': 'application/json'}), timeout=300))
    t = d['choices'][0]['message']['content']; got = {int(x): int(y) for x, y in re.findall(r'^\s*(\d+)[.):]\s*(?:\S+\s*[=:]\s*)?(\d{4,6})\s*$', t, re.M)}; texts.append(t)
    ok = [got.get(i + 1) == w for i, w in enumerate(want)]; s = d['measures']
    rows.append(dict(label=a.label, prompt=p, tokens=s['prompt_tokens'], reused=s['reused_tokens'], prompt_ms=s['prompt_ms'], read_tok_s=round((s['prompt_tokens'] - s['reused_tokens']) / s['prompt_ms'] * 1000, 1), direct=sum(ok[:8]), sums=sum(ok[8:]), output_tokens=s.get('output_tokens'), power_mean_w=s.get('power_mean_w', ''), power_max_w=s.get('power_max_w', '')))
w = csv.DictWriter(open(f'{OUT}/{a.label}-reading.csv', 'w', newline='', encoding='utf-8'), rows[0]); w.writeheader(); w.writerows(rows)
pathlib.Path(f'{OUT}/answers/{a.label}-reading.txt').write_text('\n===\n'.join(texts), encoding='utf-8'); S = lambda k: sum(float(x[k]) for x in rows)
print(f"{a.label:12} reading {(S('tokens') - S('reused')) / S('prompt_ms') * 1000:.0f} tok/s on {S('tokens') / len(rows):.0f} tokens, direct {S('direct'):.0f}/{8 * len(rows)}, sums {S('sums'):.0f}/{2 * len(rows)}")
