# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

"""One picture asked twice, as the grading skill does (read it, then check the reading): time of each reading, words found, memory of the card.
Usage: python picturetest.py LABEL --image FILE.png --words FILE.json [--port 8090] [--effort off]   FILE.json: {"words": [...]}, the words written in the picture.
Output: one line and LABEL-picture.csv in LLMSERVE_OUT (default results\\gateway), one line per question. Use a fictitious picture: the answer is not kept, but the rule is simple."""
import argparse, base64, csv, json, os, time, urllib.request

ASKS = ('What kind of figure is this? Copy every word written in it, exactly as written.', 'List every word written in this picture, one per line, nothing else.')


def main():
    """Purpose: ask the two questions, one after the other. Output: None. Raises OSError when the engine does not answer."""
    p = argparse.ArgumentParser(); p.add_argument('label'); p.add_argument('--image', required=True); p.add_argument('--words', required=True); p.add_argument('--port', type=int, default=8090); p.add_argument('--effort', default='off'); a = p.parse_args()
    out = os.environ.get('LLMSERVE_OUT') or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'results', 'gateway'); os.makedirs(out, exist_ok=True); rows = []
    with open(a.words, encoding='utf-8') as f: want = json.load(f)['words']
    with open(a.image, 'rb') as f: url = 'data:image/png;base64,' + base64.b64encode(f.read()).decode()
    for n, ask in enumerate(ASKS):
        q = dict(messages=[dict(role='user', content=[dict(type='image_url', image_url=dict(url=url)), dict(type='text', text=ask)])], reasoning_effort=a.effort, max_tokens=300, temperature=0); t0 = time.time()
        r = urllib.request.Request(f'http://127.0.0.1:{a.port}/v1/chat/completions', json.dumps(q).encode(), {'Content-Type': 'application/json'})
        with urllib.request.urlopen(r, timeout=300) as x: o = json.load(x)
        text = o['choices'][0]['message']['content'].lower(); rows.append(dict(question=n, found=sum(w.lower() in text for w in want), words=len(want), wall_ms=round((time.time() - t0) * 1000, 1), **o['measures']))
    with open(os.path.join(out, a.label + '-picture.csv'), 'w', newline='', encoding='utf-8') as f: w = csv.DictWriter(f, list(rows[0])); w.writeheader(); w.writerows(rows)
    print(f"{a.label}: words {[r['found'] for r in rows]} of {len(want)}, reading {[r['prompt_ms'] for r in rows]} ms, total {[r['wall_ms'] for r in rows]} ms", flush=True)


if __name__ == '__main__': main()
