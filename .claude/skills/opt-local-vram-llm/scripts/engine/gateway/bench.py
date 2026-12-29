# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

"""Coding bench: a score for a local model, given by programs. No language model takes a decision, no cloud model is called.

Purpose: the model writes programs, hidden tests run them, the score is the number of tests passed. One line is added to the history.
Levels: quick, ten small programs; hard, ten harder engineering tasks; full, a whole application in seven plans (projecttest.py), then a second opinion by the best other model (auditproject.py). The second opinion never changes the order.
Usage: python bench.py MODEL [--engine strata] [--level quick] [--context 65536] [--budget FILE] [--gpu NAME] [--dry-run]        python bench.py --ranking        python bench.py --audit     audits of the full level that miss or are too old
Roles: the tested model is the coder. The auditor is the best other model of the ranking (function auditor). When a new model becomes the best, it audits the saved programs again.
Files: config\\bench-coding.json (engines, options, limits), history in results\\bench\\benchmark-history.jsonl and audits.jsonl, progress in state\\bench.json.
Exit: 0 finished, 2 refused (nothing measured), 1 failure."""
import argparse, csv, datetime as dt, json, os, socket, statistics, subprocess, sys
import profiles
from runner import ROOT, Refused, Served, add_line, load, read, save

STATUS = os.path.join(ROOT, 'state', 'bench.json')


def history(path):
    """Input: history file. Output: list of runs, empty when there is none."""
    return [json.loads(l) for l in read(path).splitlines() if l.strip()] if os.path.exists(path) else []


def ranking(runs, level, gpu=None):
    """Purpose: order of the models. Inputs: runs of the history, level, card (None for all). Output: list of dict with 'place'. Only the last run of each model,
    engine and card counts. More checks first. Models that differ from the first of their group by no more than the spread share the place, and the time orders them."""
    last = {(r['model'], r['engine'], r['gpu']): r for r in runs if r['level'] == level and gpu in (None, r['gpu'])}
    left, out = sorted(last.values(), key=lambda r: -r['score']), []
    while left:
        top = left[0]; group = [r for r in left if top['score'] - r['score'] <= max(top['spread'], r['spread'])]; place = len(out) + 1
        out += [dict(r, place=place) for r in sorted(group, key=lambda r: r['seconds_per_repetition'])]; left = [r for r in left if r not in group]
    return out


def auditor(ranked, coder):
    """Purpose: who reads the code of the coder. Rule of the owner (2026-12-27): the best model of the ranking, never the coder itself. Inputs: ranking, coder. Output: its line of the ranking.
    Raises Refused when no other model has a score."""
    for r in ranked:
        if r['model'] != coder: return r
    raise Refused(f'no auditor for {coder}: test another model first')


def score(rows, seeds):
    """Purpose: result of one run from the CSV of codetest.py. Inputs: rows, seeds. Output: dict. The measures an engine does not give are left out."""
    n = lambda k, x=rows: [float(r[k]) for r in x if r.get(k) not in (None, '')]
    by = [[r for r in rows if int(r['seed']) == s] for s in seeds]; passed = [int(sum(n('passed', x))) for x in by]; times = [sum(n('total_ms', x)) / 1000 for x in by]; speeds = [sum(n('output_tokens', x)) / sum(n('decode_ms', x)) * 1000 for x in by]
    out = dict(scores=passed, score=round(statistics.mean(passed), 2), spread=max(passed) - min(passed), seconds_per_repetition=round(statistics.mean(times), 1), seconds_per_correct_program=round(sum(times) / sum(passed), 1) if sum(passed) else None,
               writing_tok_s=round(sum(n('output_tokens')) / sum(n('decode_ms')) * 1000, 1), writing_tok_s_min=round(min(speeds), 1), writing_tok_s_max=round(max(speeds), 1), output_tokens=int(sum(n('output_tokens'))), prompt_tokens=int(sum(n('prompt_tokens'))))
    w = n('total_ms')
    for name, key, how in (('jitter_ms', 'jitter_ms', None), ('power_mean_w', 'power_mean_w', None), ('power_min_w', 'power_min_w', min), ('power_max_w', 'power_max_w', max), ('temp_min_c', 'temp_min_c', min), ('temp_mean_c', 'temp_mean_c', None), ('temp_max_c', 'temp_max_c', max), ('vram_max_mib', 'vram_max_mib', max)):
        v = n(key)
        if len(v) == len(w): out[name] = how(v) if how else round(sum(a * b for a, b in zip(v, w)) / sum(w), 1)
    if 'power_mean_w' in out: out['joules_per_token'] = round(out['power_mean_w'] * sum(w) / 1000 / out['output_tokens'], 2)
    return out


def memory(path):
    """Input: readings of the memory guard (time, RAM, shared, in MiB). Output: their maximums, empty when there is no reading."""
    if not os.path.exists(path): return {}
    rows = [l.split(',') for l in read(path).splitlines()]; rows = [r for r in rows if len(r) >= 3 and r[1].replace('.', '', 1).isdigit() and r[2].replace('.', '', 1).isdigit()]
    return dict(ram_max_mib=max(float(r[1]) for r in rows), shared_max_mib=max(float(r[2]) for r in rows)) if rows else {}


def known_models(c):
    """Purpose: the models that can be tested and their engines. Input: settings of the bench. Output: {name: (profile, RAM cap, {engine: options})}. Strata comes from tuning.json and converted.json."""
    t = load(os.path.join(ROOT, 'config', 'tuning.json')); f = os.path.join(ROOT, 'config', 'converted.json')
    m = {k: (v['profile'], v['ramMiB']) for k, v in t['models'].items()} | ({k: (k, t['ramMiB']) for k in load(f)} if os.path.exists(f) else {})
    return {k: (p, ram, dict(c['models'].get(k, {}), strata=[])) for k, (p, ram) in m.items()}


def check(a, c):
    """Purpose: refuse a request that cannot be served, before anything starts. Inputs: command line, settings. Output: (profile, RAM cap, engine options). Raises Refused."""
    level = c['levels'].get(a.level); models = known_models(c); need = os.path.join(load(os.path.join(ROOT, 'config', 'sandbox.json'))['folder'], 'python', 'python.exe')
    if not level: raise Refused(f"unknown level {a.level}. Known: {', '.join(c['levels'])}")
    if a.model not in models: raise Refused(f"unknown model {a.model}. Known: {', '.join(sorted(models))}")
    if level.get('audit') and not os.path.exists(need): raise Refused('the programs of a model must run protected: python gateway\\sandbox.py --install')
    profile, ram, engines = models[a.model]
    if a.engine not in c['engines']: raise Refused(f"unknown engine {a.engine}. Known: {', '.join(c['engines'])}")
    if a.engine not in engines: raise Refused(f"{a.model} has no settings for {a.engine}. Possible: {', '.join(sorted(engines))}")
    large = profile in profiles.PROFILES and profiles.too_large(profiles.PROFILES[profile]())
    if large: raise Refused(large)
    return profile, ram, engines[a.engine]


def server(c, engine, profile, ram, options, label, context, folder):
    """Purpose: the model behind the address of the bench. Inputs: settings, engine, profile, RAM cap, options of the engine, label of the files, context, folder. Output: Served, not started. Raises Refused when the port is taken."""
    with socket.socket() as s:
        if s.connect_ex(('127.0.0.1', c['port'])) == 0: raise Refused('a model is already served on the port of the bench: run .\\Stop-Gateway.ps1 first')
    e = c['engines'][engine]; base = [profile] + (['--label', label, '--maxc', str(c['maxTemperatureC'])] if engine == 'strata' else [label, '--engine', e['name']]) + ['--port', str(c['port']), '--ctx', str(context)]
    return Served(e['server'], base + options, folder, label, c, dict(LLMSERVE_RAM_MIB=str(ram)))


def progress(a, state, **k):
    """Purpose: write state\\bench.json for the page. Inputs: command line, state, other values."""
    save(STATUS, dict(state=state, pid=os.getpid(), model=a.model, engine=a.engine, level=a.level, updated=dt.datetime.now().isoformat(timespec='seconds'), **k))


def second_opinions(a, c):
    """Purpose: every program of the ranking is judged by the best other model, always the same one for comparable values. Inputs: command line, settings. Output: number of runs judged now.
    What is already judged by the right auditor is not done again. Raises RuntimeError."""
    level = c['levels'][a.level]; f = os.path.join(ROOT, c['audits']); ranked = ranking(history(os.path.join(ROOT, c['history'])), a.level); last = {x['run']: x['auditor'] for x in history(f)}; todo = {}; models = known_models(c); n = 0
    for r in ranked if level.get('audit') else []:
        try: who = auditor(ranked, r['model'])
        except Refused: continue   # one model only: judged when a second one has a score
        if last.get(r['id']) != who['model']: todo.setdefault((who['model'], who['engine']), []).append(r)
    for (name, engine), runs in todo.items():
        profile, ram, engines = models[name]; folder = os.path.join(ROOT, 'results', 'bench', f'{dt.datetime.now():%Y%m%d-%H%M%S}-audit-{name}'); where = {r['id']: [os.path.join(ROOT, 'results', 'bench', r['id'], f"{a.level}-run-{s}") for s in level['seeds']] for r in runs}
        progress(a, 'auditing', auditor=name, runs=[r['id'] for r in runs])
        judge = server(c, engine, profile, ram, engines[engine], 'audit', a.context, folder)
        with judge: judge.test('auditproject.py', [*level['audit']['options'], '--projects', *(p for x in where.values() for p in x)], level['audit']['testTimeoutS'] * len(runs))
        by = {os.path.normcase(x['project']): x for x in load(os.path.join(folder, 'audit-audit.json'))}
        for r in runs: v = [by[os.path.normcase(p)] for p in where[r['id']]]; add_line(f, dict(run=r['id'], model=r['model'], auditor=name, auditor_engine=engine, date=dt.datetime.now().isoformat(timespec='seconds'), scores=[x['score'] for x in v], score=round(statistics.mean(x['score'] for x in v), 1), starts=sum(x['starts'] for x in v), folder=os.path.basename(folder))); n += 1
    return n


def run(a, c):
    """Purpose: one bench. Inputs: command line, settings. Output: the line added to the history. Raises Refused or RuntimeError."""
    profile, ram, options = check(a, c); level = c['levels'][a.level]; stamp = dt.datetime.now(); name = f'{stamp:%Y%m%d-%H%M%S}-{a.model}-{a.engine}'; folder = os.path.join(ROOT, 'results', 'bench', name)
    model = server(c, a.engine, profile, ram, options, a.level, a.context, folder); info = dict(started=stamp.isoformat(timespec='seconds'), folder=folder); progress(a, 'running', **info)
    try:
        with model as h: model.test(level['test'], level['options'] + ['--seeds', ','.join(map(str, level['seeds']))], level['testTimeoutS'])
        rows = list(csv.DictReader(read(os.path.join(folder, f"{a.level}-{level['table']}.csv")).splitlines())); wanted = level['rowsPerSeed'] * len(level['seeds'])
        if len(rows) != wanted: raise RuntimeError(f'{len(rows)} results, {wanted} expected')
        r = dict(id=name, date=info['started'], source='coding-bench', level=a.level, model=a.model, profile=profile, engine=a.engine, options=options, gpu=a.gpu, context=a.context, effort='off', requests=1, checks=level['checks'], load_s=h['load_s'], engine_version=h.get('engine_version'), command=h.get('command'), budget=load(a.budget) if a.budget else None, **score(rows, level['seeds']), **memory(os.path.join(folder, f'{a.level}-mem.csv')))
        r['spread'] = max(r['spread'], level.get('minSpread', 0))   # one run alone shows no spread
        add_line(os.path.join(ROOT, c['history']), r)
        try: second_opinions(a, c)
        except (Refused, RuntimeError, OSError, subprocess.TimeoutExpired) as x: raise RuntimeError(f'the score is saved, the audit is not done (Bench-Model.ps1 -Audit does it later): {x}') from x
    except (Refused, RuntimeError, OSError, subprocess.TimeoutExpired, KeyboardInterrupt) as x: progress(a, 'failed', reason=str(x) or type(x).__name__, **info); raise
    progress(a, 'done', score=r['score'], checks=r['checks'], **info); return r


def table(ranked, audits=()):
    """Inputs: ranking, lines of audits.jsonl. Output: the ranking as text lines. An audit is shown with its auditor: two values are comparable only when it is the same."""
    last = {x['run']: x for x in audits}; seen = lambda r: f"{last[r['id']]['score']:.0f} % by {last[r['id']]['auditor']}" if r.get('id') in last else ''
    return ['Place  Model                Engine         Score            tok/s   s per series   Date        Audit'] + [f"{r['place']:>5}  {r['model']:20} {r['engine']:14} {r['score']:4.1f} of {r['checks']} ({min(r['scores'])}-{max(r['scores'])})  {r['writing_tok_s']:6.1f}  {r['seconds_per_repetition']:8.1f}       {r['date'][:10]}  {seen(r)}".rstrip() for r in ranked]


def main(argv=None):
    """Purpose: command line. Output: exit code (0 finished, 2 refused, 1 failure)."""
    p = argparse.ArgumentParser(); p.add_argument('model', nargs='?'); p.add_argument('--engine', default='strata'); p.add_argument('--level', default='quick'); p.add_argument('--context', type=int, default=65536); p.add_argument('--gpu', default='not given'); p.add_argument('--budget')
    p.add_argument('--config', default=os.path.join(ROOT, 'config', 'bench-coding.json')); p.add_argument('--ranking', action='store_true'); p.add_argument('--audit', action='store_true'); p.add_argument('--dry-run', action='store_true'); a = p.parse_args(argv)
    try:
        c = load(a.config); f = os.path.join(ROOT, c['history']); seen = lambda: history(os.path.join(ROOT, c['audits']))
        if a.audit: n = second_opinions(a, c); progress(a, 'done', audited=n); print(f'{n} runs audited.\n' + '\n'.join(table(ranking(history(f), a.level), seen()))); return 0
        if a.ranking or not a.model:
            ranked = ranking(history(f), a.level); print('\n'.join(table(ranked, seen())) if ranked else 'No result yet.')
            if not a.ranking: print('Models: ' + '; '.join(f"{k} ({', '.join(sorted(v[2]))})" for k, v in known_models(c).items())); return 2
            return 0
        if a.dry_run: _, _, o = check(a, c); q = c['levels'][a.level]; print(f"{a.model} on {a.engine} {' '.join(o)}: {q['role']}, {len(q['seeds'])} times. Nothing was started."); return 0
        r = run(a, c); print(f"{a.model} on {a.engine}: {r['score']} of {r['checks']} ({', '.join(map(str, r['scores']))}), {r['writing_tok_s']} tok/s, {r['seconds_per_repetition']} s per series\n"); ranked = ranking(history(f), a.level); print('\n'.join(table(ranked, seen())))
        try: print(f'\nAuditor of the code of {a.model}: {auditor(ranked, a.model)["model"]}')
        except Refused as x: print(f'\n{x}')
        return 0
    except Refused as x: print(f'REFUSED: {x}'); return 2
    except KeyboardInterrupt: print('Stopped.'); return 1
    except (RuntimeError, OSError, KeyError, ValueError, subprocess.TimeoutExpired) as x: print(f'ERROR: {type(x).__name__}: {x}'); return 1


if __name__ == '__main__': sys.exit(main())
