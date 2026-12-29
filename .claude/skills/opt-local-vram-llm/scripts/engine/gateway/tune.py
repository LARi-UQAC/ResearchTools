# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

"""Finds the fastest settings of one local model on the Strata engines, by fixed rules. No language model takes a decision.

Purpose: measure one axis after the other (config\\tuning.json) from the best settings so far, then compare the start and the best
settings on more repetitions, and keep the best only when speed, quality, reading and memory all pass. Then try the model once on every other
engine of config\\bench-coding.json: one that is faster passes the same final test, and the report names the best engine.
Usage: python tune.py MODEL [--context 65536] [--budget FILE] [--campaign NAME] [--start best|plain] [--apply] [--skip-engines] [--dry-run]
A campaign started again with the same name goes on after the last measure.
Results: results\\tuning\\CAMPAIGN\\ trials.jsonl (one line per measure), trials.csv, report.json, report.md. Progress: state\\tuning.json.
Exit: 0 finished, 2 refused (nothing measured, or the best settings failed the final test), 1 failure."""
import argparse, csv, datetime as dt, hashlib, json, os, socket, subprocess, sys
import bench, profiles
from runner import ROOT, Refused, Served, add_line, load, read, save


def options(axes, chosen):
    """Purpose: turn chosen values into engine options. Inputs: axes of the family, value name of each axis.
    Output: (list of arguments, dict of environment variables). An axis whose `when` is not met adds nothing."""
    args, env = [], {}
    for name, axis in axes.items():
        if not active(axis, chosen): continue
        v = axis['values'][chosen[name]]; args += v.get('args', []); env.update(v.get('env', {}))
    return args, env


def active(axis, chosen):
    """Output: True when the condition of the axis on the other axes is met."""
    return all(chosen[k] in v for k, v in axis.get('when', {}).items())


def missing(value):
    """Output: the first file that a value needs and that is not there, else None."""
    return next((f or 'a file that this model does not have' for f in value.get('files', []) if not f or not os.path.exists(os.path.expandvars(f))), None)


def key(chosen, axes, tests):
    """Output: name of a measure. Settings that change nothing (inactive axes) give the same name, so nothing is measured twice."""
    return json.dumps([{k: v for k, v in sorted(chosen.items()) if active(axes[k], chosen)}, tests], sort_keys=True)


def summary(rows, kind):
    """Purpose: one line of numbers from the CSV of a test. Inputs: rows, 'coding' or 'reading'. Output: dict. Speeds are total tokens over total time.
    What an engine does not measure is left out."""
    n = lambda k: [float(r[k]) for r in rows if r.get(k) not in (None, '')]
    if kind == 'reading':
        return dict(reading_tok_s=round((sum(n('tokens')) - sum(n('reused'))) / sum(n('prompt_ms')) * 1000, 1), reading_tokens=int(sum(n('tokens'))), direct=int(sum(n('direct'))), direct_of=8 * len(rows), sums=int(sum(n('sums'))),
                    reading_output_tokens=int(sum(n('output_tokens'))))
    w = n('total_ms'); mean = lambda v: round(sum(a * b for a, b in zip(v, w)) / sum(w), 1); known = {}
    for name, how in (('pass_ms_mean', mean), ('pass_ms_p99', max), ('jitter_ms', mean), ('power_min_w', min), ('power_mean_w', mean), ('power_max_w', max), ('temp_min_c', min), ('temp_mean_c', mean), ('temp_max_c', max), ('vram_max_mib', max), ('ram_max_mib', max), ('shared_max_mib', max)):
        if len(n(name)) == len(rows): known[name] = how(n(name))
    if 'power_mean_w' in known: known['joules_per_token'] = round(sum(a * b for a, b in zip(n('power_mean_w'), w)) / 1000 / sum(n('output_tokens')), 2)
    return dict(writing_tok_s=round(sum(n('output_tokens')) / sum(n('decode_ms')) * 1000, 1), passed=int(sum(n('passed'))), programs=len(rows), output_tokens=int(sum(n('output_tokens'))), prompt_tokens=int(sum(n('prompt_tokens'))), **known)


def step_seconds(m, budget):
    """Purpose: time of one standard step (read the prompt, write the answer) with the lengths of the token budget. Output: seconds."""
    return round(budget['inputTokens'] / m['reading_tok_s'] + budget['outputTokens'] / m['writing_tok_s'], 2)


def judge(base, best, rules):
    """Purpose: decide whether the best settings replace the start. Inputs: both final measures, rules of tuning.json. Output: list of reasons to refuse, empty when accepted."""
    bad = []
    if best['direct'] < best['direct_of']: bad.append(f"reading: {best['direct']} of {best['direct_of']} exact answers")
    if best['passed'] < base['passed'] - rules['programsTolerance']: bad.append(f"quality: {best['passed']} correct programs, {base['passed']} at the start")
    if best['step_s'] > base['step_s'] * (1 - rules['minGainPct'] / 100): bad.append(f"speed: {best['step_s']} s for a standard step, {base['step_s']} s at the start")
    return bad


class Tuner:
    """One campaign: settings, measures, files."""

    def __init__(self, a, conf):
        """Purpose: check the request before anything starts. Raises Refused."""
        self.a, self.conf = a, conf
        if a.model not in conf['models']: raise Refused(f"unknown model {a.model}. Known: {', '.join(sorted(conf['models']))}")
        self.model = conf['models'][a.model]; self.axes = {k: json.loads(json.dumps(v).replace('{draftPack}', self.model.get('draftPack', '').replace('\\', '/'))) for k, v in conf['families'][self.model['family']].items()}
        large = self.model['profile'] in profiles.PROFILES and profiles.too_large(profiles.PROFILES[self.model['profile']]())
        if large: raise Refused(large)
        self.budget = load(a.budget) if a.budget else conf['budget']
        tuned = load(TUNED).get(self.model['profile'], {}) if os.path.exists(TUNED) else {}
        self.start = {k: v['plain' if a.start == 'plain' else 'start'] for k, v in self.axes.items()}
        if a.start == 'best': self.start.update({k: v for k, v in dict(self.model.get('start', {}), **tuned.get('settings', {})).items() if k in self.axes and v in self.axes[k]['values']})
        for k, v in self.start.items():
            if active(self.axes[k], self.start) and missing(self.axes[k]['values'][v]): raise Refused(f"{k}={v} needs {missing(self.axes[k]['values'][v])}")
        self.bench = load(os.path.join(ROOT, 'config', 'bench-coding.json')); known = bench.known_models(self.bench).get(a.model)
        self.engines = {} if a.skip_engines or not known else {k: v for k, v in known[2].items() if k != OURS}
        self.folder = os.path.join(ROOT, 'results', 'tuning', a.campaign); self.log = os.path.join(self.folder, 'trials.jsonl'); self.done = {}
        self.print = hashlib.sha256(json.dumps([self.axes, self.model, conf['tests'], a.context, self.budget], sort_keys=True).encode()).hexdigest()
        self.t0 = dt.datetime.now().isoformat(timespec='seconds'); self.faults = 0; self.trials = []

    def resume(self):
        """Purpose: read the measures of a campaign of the same name. Raises Refused when its settings were not the same."""
        f = os.path.join(self.folder, 'campaign.json')
        if os.path.exists(f) and load(f)['fingerprint'] != self.print: raise Refused(f'campaign {self.a.campaign} exists with other settings: choose another name')
        save(f, dict(fingerprint=self.print, model=self.a.model, context=self.a.context, budget=self.budget, rules=self.conf['rules'], tests=self.conf['tests']))
        if os.path.exists(self.log):
            for l in read(self.log).splitlines():
                t = json.loads(l); self.trials.append(t)
                if not t['error']: self.done[t['key']] = t   # a failed measure is tried again

    def status(self, state, **more):
        """Purpose: tell rt-dashboard where the campaign is. Inputs: running, done, refused or failed, other fields."""
        save(STATUS, dict(state=state, pid=os.getpid(), model=self.a.model, campaign=self.a.campaign, started=self.t0, updated=dt.datetime.now().isoformat(timespec='seconds'), measures=len(self.trials), folder=self.folder, **more))

    def served(self, engine, label, args, env):
        """Purpose: the model on one engine. Inputs: engine, label of the files, options, environment. Output: Served, not started."""
        c = self.conf
        if engine != OURS: return bench.server(dict(c, engines=self.bench['engines']), engine, self.model['profile'], self.model['ramMiB'], args, label, self.a.context, self.folder)
        return Served('llmserve.py', [self.model['profile'], '--port', str(c['port']), '--ctx', str(self.a.context), '--label', label, '--maxc', str(c['maxTemperatureC']), '--args=' + ' '.join(args), *(x for kv in env.items() for x in ('--env', '='.join(kv)))],
                      self.folder, label, c, dict(LLMSERVE_UNTUNED='1', LLMSERVE_RAM_MIB=str(self.model['ramMiB'])))

    def measure(self, name, chosen, tests, engine='strata'):
        """Purpose: load the model with these settings, run the tests, unload. Inputs: title, chosen values, test names of tuning.json, engine (another one than Strata has its own options and no chosen values).
        Output: dict of numbers, or None when the engine or a test failed (recorded). Raises RuntimeError after too many failures in a row."""
        k = key(chosen, self.axes, tests) if engine == OURS else json.dumps([engine, self.engines[engine], tests])
        if k in self.done: return self.done[k]
        label = f'{len(self.trials) + 1:03d}-' + ''.join(c if c.isalnum() or c in '.-' else '-' for c in name); args, env = options(self.axes, chosen) if engine == OURS else (self.engines[engine], {})
        self.status('running', now=name); t = dict(key=k, name=name, label=label, engine=engine, settings=chosen, tests=tests, args=args, env=env, time=dt.datetime.now().isoformat(timespec='seconds'), error=None); c = self.conf
        try:
            run = self.served(engine, label, args, env)
            with run as h:
                t.update({k: h[k] for k in ('load_s', 'vram_mib', 'engine_version') if k in h})
                for test in tests:
                    q = c['tests'][test]; more = ['--source', os.path.join(ROOT, c['readingSource']), '--chars', str(int(self.budget['inputTokens'] * c['charsPerToken']))] if q['kind'] == 'reading' else []
                    run.test(dict(coding='codetest.py', reading='readtest.py')[q['kind']], q['options'] + more, c['testTimeoutS'])
                    t.update(summary(list(csv.DictReader(read(os.path.join(self.folder, f"{label}-{q['kind']}.csv")).splitlines())), q['kind']))
            if engine != OURS: t.update(bench.memory(os.path.join(self.folder, label + '-mem.csv')))   # this server gives no memory in its measures
        except (Refused, RuntimeError, OSError, subprocess.TimeoutExpired, KeyError, ValueError, ZeroDivisionError) as x: t['error'] = f'{type(x).__name__}: {x}'
        if not t['error'] and 'reading_tok_s' in t and 'writing_tok_s' in t: t['step_s'] = step_seconds(t, self.budget)
        self.trials.append(t); add_line(self.log, t); self.faults = self.faults + 1 if t['error'] else 0
        print(f"  {name:44} " + (f"SET ASIDE: {t['error']}" if t['error'] else '  '.join(f'{t[k]} {u}' for k, u in (('writing_tok_s', 'tok/s writing'), ('reading_tok_s', 'tok/s reading'), ('step_s', 's per step'), ('passed', 'programs'), ('power_mean_w', 'W'), ('temp_max_c', 'C max')) if k in t)), flush=True)
        if self.faults >= c['rules']['maxFailuresInARow']: raise RuntimeError(f"{self.faults} failures in a row, last: {t['error']}")
        if t['error']: return None
        self.done[k] = t; return t

    def plan(self):
        """Output: list of (axis, values to try) from the start settings, files that are missing left out. Conditions depend on the results, so this is the longest case."""
        return [(k, [v for v in x['values'] if v != self.start[k] and not missing(x['values'][v])]) for k, x in self.axes.items()]

    def compare(self, ours):
        """Purpose: try the model on the other engines. Input: final measure of the settings kept on Strata. Output: (final measure of the fastest engine that passes, list for the report).
        A short test first: only an engine that is faster there takes the long one."""
        best = dict(ours, engine=OURS); tried = [dict(engine=OURS, **{k: ours.get(k) for k in SHOWN})]
        for engine in self.engines:
            m = self.measure(f'engine {engine}', {}, ['screen-coding', 'screen-reading'], engine); self.faults = 0   # an engine that cannot run this model does not stop the others
            if m and m['step_s'] >= best['step_s']: why = [f"speed: {m['step_s']} s for a standard step, {best['step_s']} s with {best['engine']}"]
            else:
                if m: m = self.measure(f'final engine {engine}', {}, ['final-coding', 'final-reading'], engine); self.faults = 0
                why = judge(best, m, self.conf['rules']) if m else [self.trials[-1]['error']]
            if not why: best = m
            tried.append(dict(engine=engine, refused=why, **{k: m.get(k) for k in SHOWN if m}))
        return best, tried

    def run(self):
        """Purpose: the whole campaign. Output: report. Raises RuntimeError when the start settings do not work."""
        rules, now = self.conf['rules'], dict(self.start); choices = []
        for k, axis in self.axes.items():
            if not active(axis, now): continue
            tests, figure = ['screen-' + axis['measure']], dict(coding='writing_tok_s', reading='reading_tok_s')[axis['measure']]
            print(f"\n== {k}: {axis['role']}", flush=True); best = ref = self.measure(f'{k}={now[k]}', now, tests)
            if ref is None: raise RuntimeError(f"the present settings do not work: {self.trials[-1]['error']}")
            for v, x in axis['values'].items():
                if v == now[k]: continue
                if missing(x): print(f'  {k}={v}: left out, {missing(x)} is not there', flush=True); choices.append(dict(axis=k, value=v, left_out=missing(x))); continue
                m = self.measure(f'{k}={v}', dict(now, **{k: v}, **x.get('with', {})), tests)   # `with`: values of other axes that suit this one better
                if m and m.get('direct', 0) >= ref.get('direct', 0) and m[figure] > best[figure]: best = m
            gain = (best[figure] / ref[figure] - 1) * 100
            if best is not ref and gain >= rules['minGainPct']: now = dict(best['settings'])   # includes the values set by `with`
            choices.append(dict(axis=k, value=now[k], gain_pct=round(gain, 1) if now[k] != ref['settings'][k] else 0)); print(f'  kept: {k}={now[k]}', flush=True)
        print('\n== Final test', flush=True); base = self.measure('final start', self.start, ['final-coding', 'final-reading'])
        if base is None: raise RuntimeError(f"the final test of the start settings failed: {self.trials[-1]['error']}")
        same = key(now, self.axes, []) == key(self.start, self.axes, []); best = base if same else self.measure('final best', now, ['final-coding', 'final-reading'])
        why = ['no better settings: the start stays'] if same else judge(base, best, rules) if best else [f"final test failed: {self.trials[-1]['error']}"]
        if same and base['direct'] < base['direct_of']: why = [f"reading: {base['direct']} of {base['direct_of']} exact answers"]
        accepted = same and base['direct'] == base['direct_of'] or not why; kept = now if accepted else self.start; args, env = options(self.axes, kept)
        if self.engines: print('\n== Other engines', flush=True)
        fastest, engines = self.compare(best if accepted else base)
        return dict(model=self.a.model, profile=self.model['profile'], campaign=self.a.campaign, started=self.t0, finished=dt.datetime.now().isoformat(timespec='seconds'), context=self.a.context, budget=self.budget, accepted=accepted, unchanged=same, reasons=why,
                    settings=kept, args=args, env=env, start=base, best=best, engine=fastest['engine'], fastest=fastest, engines=engines, choices=choices, rules=rules,
                    tokens_used=dict(read=sum(t.get('prompt_tokens', 0) + t.get('reading_tokens', 0) for t in self.trials), written=sum(t.get('output_tokens', 0) + t.get('reading_output_tokens', 0) for t in self.trials)))

    def write(self, r):
        """Purpose: write report.json, report.md and trials.csv. Input: report of run()."""
        save(os.path.join(self.folder, 'report.json'), r); names = list(dict.fromkeys(k for t in self.trials for k in t if k not in ('key', 'args', 'env')))
        with open(os.path.join(self.folder, 'trials.csv'), 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, names, extrasaction='ignore'); w.writeheader(); w.writerows(dict(t, settings=json.dumps(t['settings']), tests=' '.join(t['tests'])) for t in self.trials)
        rows = [('Writing (tok/s)', 'writing_tok_s'), ('Reading (tok/s)', 'reading_tok_s'), ('Standard step (s)', 'step_s'), ('Correct programs', 'passed'), ('Exact reading answers', 'direct'), ('Jitter (ms)', 'jitter_ms'), ('Power, mean (W)', 'power_mean_w'), ('Power, max (W)', 'power_max_w'), ('Temperature, max (C)', 'temp_max_c'),
                ('Energy (J per token)', 'joules_per_token'), ('Loading (s)', 'load_s'), ('VRAM, max (MiB)', 'vram_max_mib'), ('RAM, max (MiB)', 'ram_max_mib'), ('Shared memory, max (MiB)', 'shared_max_mib')]
        b = r['best'] or {}; text = [f"# {r['model']}: {'settings accepted' if r['accepted'] else 'settings refused'}", '', f"{r['started']} to {r['finished']}, context {r['context']} tokens, {len(self.trials)} measures.", '',
                f"Token budget: a standard step reads {self.budget['inputTokens']} tokens and writes {self.budget['outputTokens']}. Used by this optimization: {r['tokens_used']['read']} read, {r['tokens_used']['written']} written.", '']
        text += [f'- {x}' for x in r['reasons']] + ['', '| | Start | Best found |', '|---|---|---|'] + [f"| {n} | {r['start'].get(k, '-')} | {b.get(k, '-')} |" for n, k in rows] + ['', '| Setting | Kept | Gain when chosen (%) |', '|---|---|---|']
        text[text.index('| Setting | Kept | Gain when chosen (%) |'):0] = ['## Engines', '', f"Best engine for this model: **{r['engine']}**.", '', '| Engine | Writing (tok/s) | Reading (tok/s) | Standard step (s) | Not kept because |', '|---|---|---|---|---|'] + [f"| {e['engine']} | {e.get('writing_tok_s', '-')} | {e.get('reading_tok_s', '-')} | {e.get('step_s', '-')} | {'; '.join(e.get('refused', [])) or '-'} |" for e in r['engines']] + ['', '## Settings of Strata', '']
        text += [f"| {c['axis']} | {r['settings'][c['axis']]} | {c['gain_pct']} |" for c in r['choices'] if 'gain_pct' in c] + ['', 'Engine options: `' + ' '.join(r['args']) + '`', '', 'Environment: `' + ' '.join(f'{k}={v}' for k, v in r['env'].items()) + '`', '']
        with open(os.path.join(self.folder, 'report.md'), 'w', encoding='utf-8', newline='\n') as f: f.write('\n'.join(text))


OURS = 'strata'   # the engines whose settings this program tunes; Start-Gateway.ps1 starts no other
SHOWN = ('label', 'writing_tok_s', 'reading_tok_s', 'step_s', 'passed', 'direct', 'power_mean_w', 'temp_max_c', 'vram_max_mib', 'shared_max_mib')
STATUS = os.path.join(ROOT, 'state', 'tuning.json')
TUNED = os.path.join(ROOT, 'config', 'tuned.json')


def main(argv=None):
    """Purpose: command line. Output: exit code (0 finished, 2 refused, 1 failure)."""
    p = argparse.ArgumentParser(); p.add_argument('model'); p.add_argument('--config', default=os.path.join(ROOT, 'config', 'tuning.json')); p.add_argument('--context', type=int, default=65536); p.add_argument('--budget'); p.add_argument('--campaign')
    p.add_argument('--start', choices=['best', 'plain'], default='best'); p.add_argument('--apply', action='store_true'); p.add_argument('--skip-engines', action='store_true', help='tune Strata only'); p.add_argument('--dry-run', action='store_true'); a = p.parse_args(argv)
    a.campaign = a.campaign or f'{dt.datetime.now():%Y%m%d-%H%M%S}-{a.model}'; t = None
    try:
        if any(c in a.campaign for c in '\\/:') or a.campaign.startswith('.'): raise Refused('a campaign name holds no path')
        conf = load(a.config); extra = os.path.join(ROOT, 'config', 'converted.json')   # models added by Convert-Model.ps1
        if os.path.exists(extra): conf['models'] = dict({k: dict(family=v['family'], profile=k, ramMiB=conf['ramMiB'], draftPack=v.get('draftPack', '')) for k, v in load(extra).items()}, **conf['models'])
        t = Tuner(a, conf)
        if a.dry_run:
            print(f'{a.model}, context {a.context}, start: ' + ', '.join(f'{k}={v}' for k, v in t.start.items()))
            for k, v in t.plan(): print(f"  {k:16} {t.axes[k]['measure']:8} {', '.join(v) or '-'}" + (f"   only when {t.axes[k]['when']}" if t.axes[k].get('when') else ''))
            if t.engines: print(f"  {'other engines':16} both     {', '.join(t.engines)}")
            print(f'{sum(len(v) for _, v in t.plan()) + len(t.axes) + 2 + 2 * len(t.engines)} measures at most, nothing was started'); return 0
        with socket.socket() as s:
            if s.connect_ex(('127.0.0.1', t.conf['port'])) == 0: t = None; raise Refused('a model is already served on the port of the optimizer: run .\\Stop-Gateway.ps1 first')
        t.resume(); r = t.run(); t.write(r); print('\n' + read(os.path.join(t.folder, 'report.md')))
        if r['accepted'] and a.apply:
            x = load(TUNED) if os.path.exists(TUNED) else {}; x[r['profile']] = dict({k: r[k] for k in ('model', 'settings', 'args', 'env', 'campaign', 'finished', 'context')}, writing_tok_s=r['best']['writing_tok_s'], reading_tok_s=r['best']['reading_tok_s'])
            save(TUNED, x); print(f'Written to {TUNED}: Start-Gateway.ps1 uses these settings from now on.' + ('' if r['engine'] == OURS else f" It starts Strata only: {r['engine']}, faster here, is not used."))
        t.status('done' if r['accepted'] else 'refused', reasons=r['reasons'], report=os.path.join(t.folder, 'report.json'), applied=bool(r['accepted'] and a.apply)); return 0 if r['accepted'] else 2
    except Refused as x: print(f'REFUSED: {x}'); return 2
    except KeyboardInterrupt: t and t.status('failed', reasons=['stopped by the user']); print('Stopped. The same campaign name goes on from here.'); return 1
    except (RuntimeError, OSError, KeyError, ValueError) as x: t and t.status('failed', reasons=[str(x)]); print(f'ERROR: {type(x).__name__}: {x}'); return 1


if __name__ == '__main__': sys.exit(main())
