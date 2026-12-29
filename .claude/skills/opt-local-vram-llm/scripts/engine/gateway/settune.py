# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Finds the best options of a gateway set: the models of one skill, measured while they are all on the card. No language model takes a decision.

Purpose: tune.py measures each model alone, but a skill keeps two in memory. This program starts the whole set, tries the values of config\\settune.json
one axis at a time (a value marked fallback only when no other one works), then compares the present options and the best ones on more repetitions. A value that takes too much memory or fails is set aside.
Usage: python settune.py SET [--context 65536] [--budget FILE] [--campaign NAME] [--apply] [--dry-run]
Results: results\\tuning\\CAMPAIGN\\ trials.jsonl, trials.csv, report.json, report.md. Progress: state\\tuning.json. --apply writes the options in config\\gateway.json of the data folder.
Exit: 0 finished, 2 refused (nothing measured, or the best options failed the final test), 1 failure."""
import argparse, contextlib, csv, datetime as dt, json, os, socket, subprocess, sys
import home
from runner import ROOT, Refused, Served, add_line, load, read, save
from tune import STATUS, step_seconds, summary

GATEWAY = home.config('gateway.json')
FIGURE = dict(coding='writing_tok_s', reading='reading_tok_s', together='together_tok_s', asking='together_tok_s', picture='pictures_per_min')
PROGRAM = dict(coding=('codetest.py', 'coding'), together=('codetest.py', 'coding'), reading=('readtest.py', 'reading'), asking=('asktest.py', 'asking'))   # program of each kind of test, end of the name of its result file
ROWS = [('Writing (tok/s)', 'writing_tok_s'), ('Several requests at once, total (tok/s)', 'together_tok_s'), ('Reading (tok/s)', 'reading_tok_s'), ('Standard step (s)', 'step_s'), ('First token (ms)', 'first_token_ms'), ('Time between passes, p99 (ms)', 'pass_ms_p99'),
        ('Jitter (ms)', 'jitter_ms'), ('Correct programs', 'passed'), ('Correct answers, several at once', 'together_passed'), ('Exact reading answers', 'direct'), ('Picture, first question (ms)', 'picture_first_ms'), ('Picture, second question (ms)', 'picture_again_ms'), ('Words found in the picture', 'picture_words'), ('Power, min (W)', 'power_min_w'), ('Power, mean (W)', 'power_mean_w'), ('Power, max (W)', 'power_max_w'),
        ('Temperature, max (C)', 'temp_max_c'), ('Energy (J per token)', 'joules_per_token'), ('VRAM of the card, max (MiB)', 'vram_max_mib'), ('RAM, max (MiB)', 'ram_max_mib'), ('Shared memory, max (MiB)', 'shared_max_mib')]


def combine(options, more):
    """Purpose: add options to those of a model. Inputs: list of options of gateway.json, dict with args (engine options as one text), env (dict) and flags (dict: option of llmserve.py -> value).
    Output: new list with one --args only: the server keeps the last one, and the engine keeps the last value of an option given twice."""
    out, engine, env, flags, i = [], [], {}, {}, 0
    while i < len(options):
        x = options[i]
        if x.startswith('--args='): engine.append(x[7:])
        elif x == '--env': k, v = options[i + 1].split('=', 1); env[k] = v; i += 1
        elif x == '--slots': flags[x] = options[i + 1]; i += 1
        else: out.append(x)
        i += 1
    env.update(more.get('env', {})); flags.update(more.get('flags', {})); engine += [more['args']] if more.get('args') else []
    for k, v in flags.items(): out += [k, str(v)]
    for k, v in env.items(): out += ['--env', f'{k}={v}']
    return out + (['--args=' + ' '.join(engine)] if engine else [])


def keep(name, campaign, report):
    """Purpose: write the options found for a set in the data folder, never in the shared file of the repository. Inputs: name of the set, campaign, report with options and finished. Output: the path written. Raises OSError, NotReady."""
    g, own = load(GATEWAY), home.data('config', 'gateway.json')
    for m in g['sets'][name]['models']: m['options'] = report['options'][m['name']]
    g['sets'][name]['measured'] = dict(campaign=campaign, finished=report['finished']); save(own, g); return own


def card_peak(path):
    """Purpose: most memory used on the card during a measure. Input: the card file written by llmserve.py (one line per 0.1 s, memory in MiB in the last column). Output: MiB, 0 without a file."""
    if not os.path.exists(path): return 0
    return max((float(r[-1]) for r in csv.reader(read(path).splitlines()) if len(r) == 7 and r[-1].strip().replace('.', '', 1).isdigit()), default=0)


def together(rows):
    """Purpose: speed of several requests served at once. Input: rows of codetest.py or asktest.py. Output: dict, total tokens over the time between the first start and the last end."""
    n = lambda k: [float(r[k]) for r in rows]; end = [dt.datetime.fromisoformat(r['time']).timestamp() for r in rows]; wall = max(end) - min(e - t / 1000 for e, t in zip(end, n('total_ms')))
    return dict(together_tok_s=round(sum(n('output_tokens')) / wall, 1), together_passed=int(sum(n('passed'))), together_programs=len(rows), together_slots=int(max(n('slots_busy'))), together_power_mean_w=round(sum(n('power_mean_w')) / len(rows), 1), together_power_max_w=max(n('power_max_w')))


def pictures(rows):
    """Purpose: speed of a picture asked twice. Input: rows of picturetest.py. Output: dict."""
    first, again = (float(r['wall_ms']) for r in rows)
    return dict(picture_first_ms=first, picture_again_ms=again, pictures_per_min=round(120000 / (first + again), 1), picture_words=sum(int(r['found']) for r in rows), picture_words_of=sum(int(r['words']) for r in rows))


def judge(base, best, rules):
    """Purpose: decide whether the best options replace the present ones. Inputs: final measures {model: numbers}, rules. Output: reasons to refuse, empty when accepted."""
    bad, better = [], False
    for m, b in best.items():
        a = base[m]
        if b.get('direct', 0) < b.get('direct_of', 0): bad.append(f"{m}, reading: {b['direct']} of {b['direct_of']} exact answers")
        if b.get('picture_words', 0) < a.get('picture_words', 0): bad.append(f"{m}, picture: {b['picture_words']} words found, {a['picture_words']} before")
        for k in ('passed', 'together_passed'):
            if b.get(k, 0) < a.get(k, 0) - rules['programsTolerance']: bad.append(f'{m}, quality: {b[k]} correct programs, {a[k]} before')
        better = better or b['step_s'] <= a['step_s'] * (1 - rules['minGainPct'] / 100) or b.get('together_tok_s', 0) >= a.get('together_tok_s', 0) * (1 + rules['minGainPct'] / 100) > 0 or b.get('pictures_per_min', 0) >= a.get('pictures_per_min', 0) * (1 + rules['minGainPct'] / 100) > 0
        if b['step_s'] > a['step_s'] * (1 + rules['maxLossPct'] / 100): bad.append(f"{m}, speed: {b['step_s']} s for a standard step, {a['step_s']} s before")
    return bad if bad or better else ['no model is faster']


class SetTuner:
    """One campaign on one set."""

    def __init__(self, a, conf):
        """Purpose: check the request before anything starts. Raises Refused."""
        self.a, self.c, self.gateway = a, conf, load(GATEWAY); sets = self.gateway['sets']
        if a.set not in sets or a.set not in conf['sets']: raise Refused(f"unknown set {a.set}. Known: {', '.join(sorted(set(sets) & set(conf['sets'])))}")
        self.models = {m['name']: m for m in sets[a.set]['models']}; self.context = sets[a.set].get('context') or a.context   # a set may need less than the general context
        self.axes, self.budget = conf['sets'][a.set], load(a.budget) if a.budget else conf['budget']
        if self.budget['inputTokens'] + self.budget['outputTokens'] > self.context: raise Refused(f"a standard step does not fit in the context of the set {a.set}, {self.context} tokens")
        for k, x in self.axes.items():
            if x['model'] not in self.models: raise Refused(f"axis {k}: {x['model']} is not in the set {a.set}")
        self.folder = home.data('results', 'tuning', a.campaign); self.trials, self.faults, self.t0 = [], 0, dt.datetime.now().isoformat(timespec='seconds')
        if os.path.exists(os.path.join(self.folder, 'trials.jsonl')): raise Refused(f'campaign {a.campaign} exists: choose another name')

    def status(self, state, **more):
        """Purpose: tell rt-dashboard where the campaign is. Inputs: running, done, refused or failed, other fields."""
        save(STATUS, dict(state=state, pid=os.getpid(), model=self.a.set, campaign=self.a.campaign, started=self.t0, updated=dt.datetime.now().isoformat(timespec='seconds'), measures=len(self.trials), folder=self.folder, **more))

    def options(self, chosen):
        """Input: value name of each axis that changes something. Output: {model: options}."""
        out = {n: m['options'] for n, m in self.models.items()}
        for k, v in chosen.items(): x = self.axes[k]; out[x['model']] = combine(out[x['model']], x['values'][v])
        return out

    def measure(self, name, chosen, tests):
        """Purpose: start the whole set, run the tests, stop it. Inputs: title, chosen values, {model: test names}. Output: {model: numbers}, or None when something failed (recorded).
        Raises RuntimeError after too many failures in a row."""
        c, conf = self.c, self.gateway; n = f'{len(self.trials) + 1:02d}-' + ''.join(x if x.isalnum() or x in '.-' else '-' for x in name); opts = self.options(chosen)
        self.status('running', now=name); t = dict(name=name, settings=chosen, tests=tests, options=opts, time=dt.datetime.now().isoformat(timespec='seconds'), error=None); out = {}
        try:
            with contextlib.ExitStack() as stack:
                served = {}
                for m, x in self.models.items():
                    label = n + '-' + x['profile']; limits = dict(port=x['port'], loadTimeoutS=conf['loadTimeoutS'], stopTimeoutS=c['stopTimeoutS'])
                    served[m] = Served('llmserve.py', [x['profile'], '--port', str(x['port']), '--ctx', str(x.get('context') or self.context), '--label', label, *opts[m]], self.folder, label, limits, dict(LLMSERVE_RAM_MIB=str(x['ramMiB'])))
                    h = stack.enter_context(served[m]); out[m] = dict(load_s=h['load_s'])
                for m, names in tests.items():
                    for test in names:
                        q = c['tests'][test]
                        if q['kind'] == 'picture': continue   # asked below, to every model
                        more = ['--source', os.path.join(ROOT, c['readingSource']), '--chars', str(int(self.budget['inputTokens'] * c['charsPerToken']))] if q['kind'] == 'reading' else ['--source', os.path.join(ROOT, c['readingSource'])] if q['kind'] == 'asking' else []; program, end = PROGRAM[q['kind']]
                        served[m].test(program, q['options'] + more, c['testTimeoutS'])
                        rows = list(csv.DictReader(read(os.path.join(self.folder, f"{served[m].label}-{end}.csv")).splitlines()))
                        out[m].update(together(rows) if q['kind'] in ('together', 'asking') else summary(rows, q['kind']))
                        if q['kind'] == 'coding': out[m]['first_token_ms'] = round(sum(float(r['first_token_ms']) for r in rows) / len(rows), 1)
                        out[m]['card_mib'] = max(out[m].get('card_mib', 0), max((float(r['vram_max_mib']) for r in rows if r.get('vram_max_mib')), default=0))
                    if 'reading_tok_s' in out[m] and 'writing_tok_s' in out[m]: out[m]['step_s'] = step_seconds(out[m], self.budget)
                for m in served if self.a.set in c.get('pictures', {}) else ():   # both models: the memory that a picture needs beside the other model is part of the proof
                    x = c['pictures'][self.a.set]; served[m].test('picturetest.py', ['--image', os.path.join(ROOT, x['image']), '--words', os.path.join(ROOT, x['words'])], c['testTimeoutS'])
                    out[m].update(pictures(list(csv.DictReader(read(os.path.join(self.folder, served[m].label + '-picture.csv')).splitlines()))))
            full = max([x.get('card_mib', 0) for x in out.values()] + [card_peak(os.path.join(self.folder, s.label + '-card.csv')) for s in served.values()])
            for m in tests: out[m]['card_mib'] = full
            if full > c['cardMiB'] - c['minFreeVramMiB']: raise RuntimeError(f"{full:.0f} MiB used, {c['minFreeVramMiB']} must stay free of {c['cardMiB']}")
        except (RuntimeError, OSError, subprocess.TimeoutExpired, KeyError, ValueError, ZeroDivisionError) as x: t['error'] = f'{type(x).__name__}: {x}'
        t['numbers'] = out; self.trials.append(t); add_line(os.path.join(self.folder, 'trials.jsonl'), t); self.faults = (self.faults if any(w in t['error'] for w in ('must stay free', 'MEMORY STOP')) else self.faults + 1) if t['error'] else 0   # an option that does not fit is a result, not a breakdown
        for m in tests: print(f'  {name:34} {m:26} ' + (f"SET ASIDE: {t['error']}" if t['error'] else '  '.join(f'{out[m][k]} {u}' for k, u in (('writing_tok_s', 'tok/s writing'), ('together_tok_s', 'tok/s in total'), ('reading_tok_s', 'tok/s reading'), ('passed', 'programs'), ('together_passed', 'right at once'), ('picture_first_ms', 'ms picture'), ('picture_again_ms', 'ms again'), ('power_mean_w', 'W'), ('card_mib', 'MiB')) if k in out[m])), flush=True)
        if self.faults >= c['rules']['maxFailuresInARow']: raise RuntimeError(f"{self.faults} failures in a row, last: {t['error']}")
        return None if t['error'] else out

    def run(self):
        """Purpose: the whole campaign. Output: report. Raises RuntimeError when the present options do not work."""
        now, choices = {}, []
        for k, x in self.axes.items():
            figure, m, tests = FIGURE[x['measure']], x['model'], {x['model']: ['screen-' + x['measure']]}; print(f"\n== {k}: {x['role']}", flush=True)
            ref = self.measure(f'{k}=present', now, tests); best, value = ref, None   # the present options may not fit in memory: any value that works is then better
            for v in sorted(x['values'], key=lambda v: bool(x['values'][v].get('fallback'))):
                if x['values'][v].get('fallback') and best is not None: continue   # tried only when nothing else fits on the card
                r = self.measure(f'{k}={v}', dict(now, **{k: v}), tests)
                if r and all(r[m].get(q, 0) >= (ref or r)[m].get(q, 0) for q in ('direct', 'picture_words')) and (best is None or r[m][figure] > best[m][figure]): best, value = r, v
            if best is None: raise RuntimeError(f"no value of {k} works: {self.trials[-1]['error']}")
            gain = round((best[m][figure] / ref[m][figure] - 1) * 100, 1) if ref else None
            if value and (ref is None or gain >= self.c['rules']['minGainPct']): now[k] = value
            choices.append(dict(axis=k, value=now.get(k, 'present'), gain_pct=gain if k in now else 0)); print(f"  kept: {k}={now.get(k, 'present')}", flush=True)
        print('\n== Final test', flush=True); tests = {m: ['final-coding', 'final-reading'] + sorted({'final-' + x['measure'] for x in self.axes.values() if x['model'] == m and x['measure'] in ('together', 'asking')}) for m in self.models}
        base = self.measure('final present', {}, tests); best = self.measure('final best', now, tests) if now else base
        if best is None: why = [f"the final test failed: {self.trials[-1]['error']}"]
        elif not now: why = []
        else: why = judge(base, best, self.c['rules']) if base else [f'{m}, reading: {b["direct"]} of {b["direct_of"]} exact answers' for m, b in best.items() if b['direct'] < b['direct_of']]
        if base is None and not now: why = ['the present options do not work']
        kept = {} if why else now
        return dict(set=self.a.set, campaign=self.a.campaign, started=self.t0, finished=dt.datetime.now().isoformat(timespec='seconds'), context=self.context, budget=self.budget, accepted=not why, unchanged=not now, reasons=why, settings=kept, options=self.options(kept), start=base, best=best, choices=choices, rules=self.c['rules'],
                    tokens_used=dict(read=sum(x.get('prompt_tokens', 0) + x.get('reading_tokens', 0) for t in self.trials for x in t['numbers'].values()), written=sum(x.get('output_tokens', 0) + x.get('reading_output_tokens', 0) for t in self.trials for x in t['numbers'].values())))

    def write(self, r):
        """Purpose: write report.json, report.md and trials.csv. Input: report of run()."""
        save(os.path.join(self.folder, 'report.json'), r); lines = [dict(trial=t['name'], model=m, settings=json.dumps(t['settings']), error=t['error'], time=t['time'], **x) for t in self.trials for m, x in t['numbers'].items()]
        with open(os.path.join(self.folder, 'trials.csv'), 'w', newline='', encoding='utf-8') as f: w = csv.DictWriter(f, list(dict.fromkeys(k for l in lines for k in l))); w.writeheader(); w.writerows(lines)
        text = [f"# Set {r['set']}: {'options accepted' if r['accepted'] else 'options refused'}", '', f"{r['started']} to {r['finished']}, context {r['context']} tokens, {len(self.trials)} measures, all the models of the set on the card.", '',
                f"Token budget: a standard step reads {self.budget['inputTokens']} tokens and writes {self.budget['outputTokens']}. Used by this optimization: {r['tokens_used']['read']} read, {r['tokens_used']['written']} written.", ''] + [f'- {x}' for x in r['reasons']]
        for m in self.models:
            a, b = (r['start'] or {}).get(m, {}), (r['best'] or {}).get(m, {})
            text += ['', f'## {m}', '', '| | Before | Best found |', '|---|---|---|'] + [f"| {n} | {a.get(k, '-')} | {b.get(k, '-')} |" for n, k in ROWS if k in a or k in b] + ['', 'Options: `' + ' '.join(r['options'][m]) + '`']
        text += ['', '| Setting | Kept | Gain when chosen (%) |', '|---|---|---|'] + [f"| {c['axis']} | {c['value']} | {'-' if c['gain_pct'] is None else c['gain_pct']} |" for c in r['choices']]
        with open(os.path.join(self.folder, 'report.md'), 'w', encoding='utf-8', newline='\n') as f: f.write('\n'.join(text) + '\n')


def main(argv=None):
    """Purpose: command line. Output: exit code (0 finished, 2 refused, 1 failure)."""
    p = argparse.ArgumentParser(); p.add_argument('set'); p.add_argument('--config', default=os.path.join(ROOT, 'config', 'settune.json')); p.add_argument('--context', type=int, default=65536); p.add_argument('--budget'); p.add_argument('--campaign'); p.add_argument('--apply', action='store_true'); p.add_argument('--dry-run', action='store_true'); a = p.parse_args(argv)
    a.campaign = a.campaign or f'{dt.datetime.now():%Y%m%d-%H%M%S}-set-{a.set}'; t = None
    try:
        if any(c in a.campaign for c in '\\/:') or a.campaign.startswith('.'): raise Refused('a campaign name holds no path')
        t = SetTuner(a, load(a.config))
        if a.dry_run:
            for k, x in t.axes.items(): print(f"  {k:16} {x['model']:26} {x['measure']:9} {', '.join(x['values'])}")
            print(f"{sum(len(x['values']) + 1 for x in t.axes.values()) + 2} measures at most, nothing was started"); return 0
        for m in t.models.values():
            with socket.socket() as s:
                if s.connect_ex(('127.0.0.1', m['port'])) == 0: t = None; raise Refused('a model is already served on a port of the set: run .\\Stop-Gateway.ps1 first')
        r = t.run(); t.write(r); print('\n' + read(os.path.join(t.folder, 'report.md')))
        if r['accepted'] and a.apply and r['settings']:
            print(f'Written to {keep(a.set, a.campaign, r)}: Start-Gateway.ps1 -Set {a.set} uses these options from now on.')
        t.status('done' if r['accepted'] else 'refused', reasons=r['reasons'], report=os.path.join(t.folder, 'report.json'), applied=bool(r['accepted'] and a.apply and r['settings'])); return 0 if r['accepted'] else 2
    except Refused as x: print(f'REFUSED: {x}'); return 2
    except KeyboardInterrupt: t and t.status('failed', reasons=['stopped by the user']); return 1
    except (RuntimeError, OSError, KeyError, ValueError) as x: t and t.status('failed', reasons=[str(x)]); print(f'ERROR: {type(x).__name__}: {x}'); return 1


if __name__ == '__main__': sys.exit(main())
