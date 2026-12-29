# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""OpenAI-compatible address for the Strata engines, on 127.0.0.1 only.

Purpose: let Aider, or any OpenAI client, use an engine that only speaks token ids through a pipe. One request at a time,
or several with --slots N: a request alone keeps the drafts of the engine, requests that overlap share its batch.
Usage: python llmserve.py PROFILE [--port 8090] [--ctx 65536] [--label NAME] [--env K=V] [--args="..."] [--exe PATH]
Addresses: GET /health, GET /v1/models, POST /v1/chat/completions (stream or not), POST /shutdown.
Protection: high priority, RAM cap, stop on shared memory, RAM or temperature. Refuses to serve without a live guard.
Measures: one CSV line per request in results\\gateway\\LABEL-requests.csv (phases, delays, jitter, power, temperature, clock, memory), and LABEL-live.csv (live.py).
A streamed answer, or a request with "measures": "later", does not wait for the last readings of the card: its line is written just after the answer.
Exit: 0 after /shutdown, 1 when the engine or a guard fails."""
import argparse, base64, contextlib, ctypes, csv, datetime as dt, json, os, queue, re, statistics, struct, subprocess, sys, tempfile, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tokenizers.decoders import DecodeStream
import jinja2, jinja2.sandbox
import gguftok, home, live, profiles

HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = ['time', 'label', 'effort', 'temperature', 'prompt_tokens', 'reused_tokens', 'prompt_ms', 'prompt_tok_s', 'first_token_ms', 'thinking_tokens', 'thinking_ms',
          'thinking_tok_s', 'answer_tokens', 'answer_ms', 'answer_tok_s', 'output_tokens', 'decode_ms', 'decode_tok_s', 'total_ms', 'passes', 'pass_ms_mean', 'pass_ms_p50',
          'pass_ms_p95', 'pass_ms_p99', 'pass_ms_max', 'jitter_ms', 'accepted', 'offered', 'finish', 'power_min_w', 'power_mean_w', 'power_max_w', 'temp_min_c', 'temp_mean_c',
          'temp_max_c', 'clock_min_mhz', 'clock_mean_mhz', 'gpu_mean_pct', 'mem_mean_pct', 'vram_max_mib', 'ram_max_mib', 'shared_max_mib', 'joules_per_token', 'slots_busy']


def pictures_folder():
    """Purpose: folder of the pictures of a request. Inputs: None (LLMSERVE_TMP). Output: path (str), tests\\ of the data folder by default, created when absent."""
    d = os.environ.get('LLMSERVE_TMP') or home.data('tests'); os.makedirs(d, exist_ok=True); return d


class Engine:
    """One guarded engine process and its line protocol."""

    def __init__(self, profile, label, ctx, env, extra, exe, max_c, vision=False, slots=0):
        """Purpose: start the engine and its guards, wait until it is ready. Raises RuntimeError if either fails.
        slots: number of requests served at once, 0 or 1 for one at a time."""
        self._seats(slots)
        p = profiles.PROFILES[profile](); large = profiles.too_large(p)
        if large: raise RuntimeError(large)
        self.profile, self.name, self.label, self.ctx = p, profile, label, ctx
        OUT = os.environ.get('LLMSERVE_OUT') or home.data('results', 'gateway'); os.makedirs(OUT, exist_ok=True); L = self.path = f'{OUT}/{label}'
        meta = gguftok.metadata(p['gguf']); self.tok = gguftok.tokenizer(meta); self.sampling = {k: meta.get('general.sampling.' + k) for k in ('temp', 'top_p', 'top_k')}
        j = jinja2.sandbox.ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True, extensions=['jinja2.ext.loopcontrols'])
        def fail(m): raise ValueError(m)
        j.globals.update(raise_exception=fail, strftime_now=profiles.today)
        self.template = j.from_string(re.sub(r'\{%-?\s*(?:end)?generation\s*-?%\}', '', meta['tokenizer.chat_template']))   # marks used for training only
        self.think_end = self.tok.encode(p['think_end'], add_special_tokens=False).ids; self.marks = [self.tok.token_to_id(x) for x in p.get('marks', ())]   # opening and closing marks of a message header
        for x in ('-mem.csv', '-mem.csv.stop', '-thermal.json'):
            if os.path.exists(L + x): os.remove(L + x)
        e = dict(os.environ, CUDA_DEVICE_ORDER='PCI_BUS_ID', CUDA_VISIBLE_DEVICES=profiles.CARD, **p['env']); e.update(x.split('=', 1) for x in env)
        used = lambda: int(subprocess.run(['nvidia-smi', '-i', profiles.CARD, '--query-gpu=memory.used', '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=20).stdout)
        self.vision = p.get('vision') if vision else None; self.eye = None
        if vision and not self.vision: raise RuntimeError(f'profile {profile} has no image part')
        exe = exe or p['exe']; cmd = [exe] + p['args'](ctx) + (self.vision['args'] if self.vision else []) + (p['slots'](slots) if slots > 1 else []) + extra.split()   # complete before anything is started
        if not os.path.exists(exe): raise RuntimeError(f'engine not found: {exe}')
        self.version, self.command = profiles.version(exe), cmd[1:]; before = used(); t0 = time.time(); self.q = queue.Queue(); self.lock = threading.Lock()
        self.smi = subprocess.Popen(['nvidia-smi', '-i', profiles.CARD, '--query-gpu=timestamp,power.draw,utilization.gpu,utilization.memory,temperature.gpu,clocks.sm,memory.used',
                                     '--format=csv,noheader,nounits', '-lms', '100'], stdout=open(L + '-card.csv', 'w'))
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(L + '.log', 'w'), env=e, text=True,
                                  encoding='utf-8', errors='replace', creationflags=0x80, cwd=os.path.dirname(exe))
        k = ctypes.WinDLL('kernel32', use_last_error=True); k.SetProcessWorkingSetSizeEx.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_uint]
        if not k.SetProcessWorkingSetSizeEx(int(self.p._handle), 64 << 20, int(os.environ.get('LLMSERVE_RAM_MIB') or p['ram']) << 20, 4): self.close(); raise RuntimeError('RAM cap refused')
        ps = ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File']
        self.heat = subprocess.Popen(ps + [os.path.dirname(HERE) + r'\lib\Thermal-Guard.ps1', '-Root', str(self.p.pid), '-MaxC', str(max_c), '-SensorSilentS', '10', '-Output', L + '-thermal.json', '-Reader',
                                           'nvidia-smi', '-ReaderArguments', f'-i {profiles.CARD} --query-gpu=temperature.gpu --format=csv,noheader,nounits -lms 500'], stdout=subprocess.DEVNULL)
        self.mem = subprocess.Popen(ps + [HERE + r'\mem.ps1', str(self.p.pid), L + '-mem.csv', str(int(os.environ.get('LLMSERVE_RAM_MIB') or 1400) + 136), '400'], stdout=subprocess.DEVNULL)
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self._until(lambda x: x.startswith('READY'), 200)
            if self.vision and self.vision.get('reader'):   # separate program that turns a picture into rows for the engine
                self.eye = subprocess.Popen(self.vision['reader'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(L + '-vision.log', 'w'), env=e, text=True, encoding='utf-8', creationflags=0x80)
                x = self.eye.stdout.readline()
                if not x.startswith('READY'): raise RuntimeError(f'image reader: {x.strip()}')
        except (RuntimeError, queue.Empty): self.close(); raise
        end = time.time() + 30; guarded = lambda: os.path.exists(L + '-mem.csv') and os.path.getsize(L + '-mem.csv')
        while time.time() < end and self.mem.poll() is None and not guarded(): time.sleep(0.2)
        if self.mem.poll() is not None or not guarded() or self.heat.poll() is not None: self.close(); raise RuntimeError('a guard is not running')
        self._files()
        self.load_s = time.time() - t0; self.vram_mib = used() - before   # what this engine added to the card

    def _files(self):
        """Purpose: prepare the live file and the reading of the measures."""
        self.live, self.later, self.mem_from, self.mem_max = live.Live(self.path + '-live.csv', profiles.LIVE_S), [], 0, ()

    def _read(self):
        for x in self.p.stdout:
            x = x.strip()
            (self.slot_q[int(x.split()[1])] if x.startswith(('BT ', 'BDONE ')) else self.q).put((time.perf_counter(), x))
        for q in self.slot_q: q.put((time.perf_counter(), 'EOF'))
        self.q.put((time.perf_counter(), 'EOF'))

    def _seats(self, slots):
        """Purpose: prepare the places of the requests. Input: slots, the number of places."""
        self.slots, self.slot_q = slots if slots > 1 else 0, [queue.Queue() for _ in range(max(slots, 1))]
        self.gate, self.free, self.alone, self.waiting = threading.Condition(), list(range(slots if slots > 1 else 1)), False, 0
        self.admission, self.pipe, self.files = threading.Lock(), threading.Lock(), threading.Lock()

    @contextlib.contextmanager
    def seat(self, alone=False):
        """Purpose: a place in the engine for one request. Input: alone, True when the request cannot share the batch (a picture).
        Yields the slot number, or None when the request has the engine for itself (then it uses the drafts)."""
        if self.slots and not alone:   # requests that arrive together must not wait for the first one
            with self.gate: self.waiting += 1
            time.sleep(0.03)
            with self.gate: alone, self.waiting = self.waiting == 1 and len(self.free) == self.slots and not self.alone, self.waiting - 1
        full = max(self.slots, 1); alone = alone or not self.slots
        with self.gate:
            self.gate.wait_for(lambda: not self.alone and (len(self.free) == full if alone else self.free))
            if alone: self.alone, slot = True, None
            else: slot = self.free.pop(0)
        try: yield slot
        finally:
            with self.gate:
                if alone: self.alone = False
                else: self.free.append(slot); self.free.sort()
                self.gate.notify_all()

    def send(self, line):
        """Purpose: write one line to the engine. Input: the line without its end."""
        with self.pipe: self.p.stdin.write(line + '\n'); self.p.stdin.flush()

    def _run(self, slot, n, keys, ids, rows, limit):
        """Purpose: send one request and give its tokens as they come. Inputs: slot or None, output limit, sampling keys, prompt ids, picture rows, time limit in s.
        Yields (time, token id), then (None, fields of the DONE line). Raises ValueError when the engine refuses the prompt, RuntimeError when it stops."""
        text = ','.join(map(str, ids))
        if slot is None:
            self.send(f'GEN{"I" if rows else ""} {n} {keys} {rows + " " if rows else ""}{text}')
            while True:
                t, x = self._until(lambda x: x.startswith(('T ', 'DONE')), limit)
                if x.startswith('DONE'): yield None, x.split(); return
                yield t, int(x[2:])
        with self.admission:   # one prompt is read at a time; the other slots give their tokens between its blocks, or after it
            self.send(f'BGEN {slot} {n} {keys} {text}'); first, d = None, None
            while True:
                t, x = self._until(lambda x: x.startswith(('T ', 'DONE', 'BADM', 'ERR BGEN')), limit, ('ERR BGEN',))
                if x.startswith('ERR'): raise ValueError(x)
                if x.startswith('T '): first = (t, int(x[2:]))
                elif x.startswith('DONE'): d = x.split()
                else: break
        if first: yield first
        if x.split()[2] == '1':
            while True:
                t, x = self.slot_q[slot].get(timeout=limit)
                if x == 'EOF': raise RuntimeError(f'engine stopped, exit {self.p.poll()}, guard {self.guard_reason()}')
                f = x.split()
                if f[0] == 'BDONE': d[1], d[4], d[5] = f[2], f[4], f[3]; break
                yield t, int(f[2])
        yield None, d

    def _until(self, pred, limit, allowed=()):
        end = time.time() + limit
        while True:
            t, x = self.q.get(timeout=max(0.1, end - time.time()))
            if x == 'EOF' or x.startswith('ERR') and not x.startswith(tuple(allowed)): raise RuntimeError(f'engine: {x}, exit {self.p.poll()}, guard {self.guard_reason()}')
            if pred(x): return t, x

    def guard_reason(self):
        time.sleep(0.5 if self.p.poll() is not None else 0)
        return open(self.path + '-mem.csv.stop').read().strip() if os.path.exists(self.path + '-mem.csv.stop') else 'none'

    def prompt(self, messages, effort):
        """Inputs: OpenAI messages, effort ('off', 'low', 'high', 'xhigh'). Output: token ids."""
        def content(c):
            if isinstance(c, str): return c
            if any(x.get('type') == 'image_url' for x in c or []): return [dict(type='image') if x.get('type') == 'image_url' else x for x in c]
            return ''.join(x.get('text', '') for x in c or [])
        msgs = [dict(role=m['role'], content=content(m['content'])) for m in messages]
        off = self.profile['off'] if effort == 'off' else None
        text = self.template.render(messages=msgs, add_generation_prompt=True, reasoning_effort=off['effort'] if off else effort) + (off['start'] if off else '')
        return self.tok.encode(text, add_special_tokens=False).ids

    def pictures(self, messages, ids, folder):
        """Purpose: write the pictures of a request in a private folder and place them in the prompt. Inputs: OpenAI messages, prompt ids, folder
        (deleted by the caller after the answer: a picture may be confidential). Output: (ids, keys for the engine line, embeddings file or '').
        Raises ValueError without an image part, or when a picture is not base64 data or is refused by the reader."""
        urls = [x['image_url']['url'] for m in messages if isinstance(m['content'], list) for x in m['content'] if x.get('type') == 'image_url']
        if not urls: return ids, '', ''
        if not self.vision: raise ValueError('this engine was started without --vision')
        files = []
        for i, u in enumerate(urls):
            if not u.startswith('data:image/') or ';base64,' not in u: raise ValueError('a picture must be base64 data')
            f = os.path.join(folder, f'{i}.img'); files.append(f)
            with open(f, 'wb') as h: h.write(base64.b64decode(u.split(';base64,', 1)[1], validate=True))
        if not self.eye: return ids, ''.join(' image=' + urllib.parse.quote(f, safe='/:') for f in files), ''
        out, sizes = os.path.join(folder, 'all.sve'), []
        with open(out, 'wb') as h:
            for f in files:
                self.eye.stdin.write(f'ENC {f} {f}.sve\n'); self.eye.stdin.flush(); x = self.eye.stdout.readline()
                if not x.startswith('OK'): raise ValueError(f'image reader: {x.strip()}')
                b = open(f + '.sve', 'rb').read(); sizes.append(struct.unpack('<5i', b[:20])[1]); h.write(b)
        pad = self.tok.token_to_id('<|image_pad|>'); new = []
        if ids.count(pad) != len(sizes): raise ValueError('picture marks and pictures differ in number')
        for i in ids: new += [pad] * sizes.pop(0) if i == pad else [i]
        return new, '', out

    def pin(self, msgs, effort, ids):
        """Purpose: where to keep a checkpoint, for an engine that cannot step back without one: just before the files that Aider quotes and edits,
        so that the next correction reads only those files and the new result. Inputs: messages, effort, prompt ids.
        Output: number of prompt tokens before that place, 0 when there is none."""
        mark = os.environ.get('LLMSERVE_PIN') != '0' and self.profile.get('pin'); i = max((k for k, m in enumerate(msgs) if mark and isinstance(m.get('content'), str) and m['content'].startswith(mark)), default=0)
        if not i: return 0
        off = self.profile['off'] if effort == 'off' else None
        before = self.tok.encode(self.template.render(messages=msgs[:i], add_generation_prompt=False, reasoning_effort=off['effort'] if off else effort), add_special_tokens=False).ids
        n = next((k for k, (x, y) in enumerate(zip(before, ids)) if x != y), min(len(before), len(ids)))
        return n if n >= 1024 else 0

    def generate(self, ids, n, keys, effort, stops, emit, limit, rows='', slot=None, wait=True):
        """Purpose: run one request. Inputs: prompt ids, output limit, sampling keys, effort, stop texts, emit(kind, text), time limit in s, picture rows, slot, wait (for the readings of the card).
        Output: measures (also written to the CSV); without wait, those of the engine only."""
        n = min(n, self.ctx - len(ids) - 32)
        if n < 1: raise ValueError(f'prompt of {len(ids)} tokens does not fit in {self.ctx}')
        w0 = time.time(); s = time.perf_counter(); card_from = os.path.getsize(self.path + '-card.csv'); busy = self.slots - len(self.free) if slot is not None else 1
        dec, times, thinking, out, think_n, t_answer, sent, tail, stopped = DecodeStream(skip_special_tokens=True), [], effort != 'off', [], 0, None, False, '', False
        header, last, aside = None, '\n', False   # header: ids of a message header being written, last: last text sent, aside: the model writes to itself after its answer began
        for t, i in self._watched(self._run(slot, n, keys, ids, rows, limit)):
            if t is None: d = i; break
            out.append(i); times.append(t)
            if stopped: continue
            if thinking and out[-len(self.think_end):] == self.think_end:
                thinking, think_n, t_answer, dec, tail = False, len(out), t, DecodeStream(skip_special_tokens=True), ''; continue   # a stop text counts in the answer only
            if self.marks and not thinking:   # a model may open a second message inside its answer: its header is not text, and the new message starts on a new line
                if i == self.marks[0]: header = []; continue
                if header is not None:
                    if i != self.marks[1]: header.append(i); continue
                    aside, header, dec = 'to=user' not in self.tok.decode(header), None, DecodeStream(skip_special_tokens=True)
                    if not aside and not last.endswith('\n'): last = '\n'; tail += '\n'; stopped = emit('answer', '\n') is False
                    continue
            piece = dec.step(self.tok, i)
            if not piece: continue
            if aside: emit('thinking', piece); continue
            if not thinking: last = piece
            tail += piece
            cut = min((tail.find(y) for y in stops if y in tail), default=-1) if not thinking else -1
            if cut >= 0: piece = piece[:max(0, len(piece) - (len(tail) - cut))]; stopped = True
            tail = tail[-200:]
            if piece and emit('thinking' if thinking else 'answer', piece) is False: stopped = True
            if stopped and not sent: sent = True; self.send(self.profile['cancel'] if slot is None else f'BSTOP {slot}')
        return self._measure(w0, s, len(ids), effort, keys, d, times, think_n if t_answer else (len(out) if thinking else 0), t_answer, busy, card_from, wait)

    def _watched(self, tokens):
        """Purpose: write what the request does in the live file. Input: the tokens of _run. Yields them unchanged."""
        key = object(); self.live.start(key)
        try:
            for t, i in tokens:
                if t is not None: self.live.token(key)
                yield t, i
        finally: self.live.end(key)

    def _measure(self, w0, s, prompt, effort, keys, d, times, think_n, t_answer, busy=1, card_from=0, wait=True):
        end = time.perf_counter(); made, pms, dms = int(d[1]), float(d[3]), float(d[4]); reused = int(d[8]) if len(d) > 8 else 0
        gaps, last = [], None   # one pass gives several tokens at once: a gap above 1 ms separates two passes
        for t in times:
            if last is not None and t - last > 0.001: gaps.append((t - last) * 1000)
            last = t
        pc = lambda q: round(sorted(gaps)[min(len(gaps) - 1, int(q * len(gaps)))], 2) if gaps else ''
        rate = lambda n, ms: round(n / ms * 1000, 1) if ms > 0 and n else ''
        first = (times[0] - s) * 1000 if times else 0; th = (t_answer - times[0]) * 1000 if t_answer else (dms if think_n else 0); an = made - think_n
        r = dict(time=dt.datetime.now().isoformat(timespec='milliseconds'), label=self.label, effort=effort, temperature=keys.split()[0].split('=')[1], prompt_tokens=prompt, reused_tokens=reused,
                 prompt_ms=pms, prompt_tok_s=rate(prompt - reused, pms), first_token_ms=round(first, 1), thinking_tokens=think_n, thinking_ms=round(th, 1), thinking_tok_s=rate(think_n, th),
                 answer_tokens=an, answer_ms=round(dms - th, 1), answer_tok_s=rate(an, dms - th), output_tokens=made, decode_ms=dms, decode_tok_s=rate(made, dms),
                 total_ms=round((end - s) * 1000, 1), passes=len(gaps) + 1, pass_ms_mean=round(statistics.fmean(gaps), 2) if gaps else '', pass_ms_p50=pc(.5), pass_ms_p95=pc(.95),
                 pass_ms_p99=pc(.99), pass_ms_max=round(max(gaps), 2) if gaps else '', jitter_ms=round(statistics.pstdev(gaps), 2) if gaps else '', accepted=d[6], offered=d[7], finish=d[5], slots_busy=busy)
        if wait: return self._card(r, w0, end - s, card_from)
        t = threading.Thread(target=self._card, args=(dict(r), w0, end - s, card_from)); t.start(); self.later = [x for x in self.later if x.is_alive()] + [t]
        return r

    def _card(self, r, w0, spent, card_from):
        """Purpose: add the readings of the card and of the memory to the measures of a request, and write its line. Inputs: measures, start (s), duration (s), size of the card file at the start.
        Only the part of the card file written since the start is read: the whole file made every answer of a long run slower than the one before."""
        time.sleep(0.15); card = []   # the last readings arrive
        with open(self.path + '-card.csv', 'rb') as h: h.seek(max(0, card_from - 200)); text = h.read().decode('ascii', 'replace')
        for x in text.splitlines():
            c = [y.strip() for y in x.split(',')]
            try: t = dt.datetime.strptime(c[0], '%Y/%m/%d %H:%M:%S.%f').timestamp(); v = [float(y) for y in c[1:]]
            except (ValueError, IndexError): continue
            if len(v) == 6 and w0 <= t <= w0 + spent: card.append(v)
        with self.files:
            with open(self.path + '-mem.csv', 'rb') as h: h.seek(self.mem_from); new = h.read()
            new = new[:new.rfind(b'\n') + 1]; self.mem_from += len(new)
            for x in new.decode('ascii', 'replace').splitlines():
                c = x.split(',')
                if len(c) > 2 and c[1].strip().isdigit(): self.mem_max = tuple(map(max, self.mem_max or (0, 0), (int(c[1]), int(c[2]))))
            mem = self.mem_max
        col = lambda i, f: round(f([r[i] for r in card]), 1) if card else ''; made, busy = r['output_tokens'], r['slots_busy']
        r.update(power_min_w=col(0, min), power_mean_w=col(0, statistics.fmean), power_max_w=col(0, max), temp_min_c=col(3, min), temp_mean_c=col(3, statistics.fmean), temp_max_c=col(3, max),
                 clock_min_mhz=col(4, min), clock_mean_mhz=col(4, statistics.fmean), gpu_mean_pct=col(1, statistics.fmean), mem_mean_pct=col(2, statistics.fmean), vram_max_mib=col(5, max),
                 ram_max_mib=mem[0] if mem else '', shared_max_mib=mem[1] if mem else '',
                 joules_per_token=round(statistics.fmean(c[0] for c in card) * spent / made, 2) if card and made and busy == 1 else '')   # the energy of a shared card cannot be given to one request
        f = self.path + '-requests.csv'
        with self.files:
            new = not os.path.exists(f)
            with open(f, 'a', newline='', encoding='utf-8') as h: w = csv.DictWriter(h, FIELDS); new and w.writeheader(); w.writerow(r)
        return r

    def close(self):
        """Purpose: stop the engine and the programs started with it."""
        for t in getattr(self, 'later', ()): t.join(5)   # the lines of the last answers
        if hasattr(self, 'live'): self.live.close()
        if getattr(self, 'eye', None) is not None and self.eye.poll() is None:
            try: self.eye.stdin.write('QUIT\n'); self.eye.stdin.flush(); self.eye.wait(5)
            except (OSError, subprocess.TimeoutExpired): self.eye.kill()
        if self.p.poll() is None:
            try: self.p.stdin.write('QUIT\n'); self.p.stdin.flush(); self.p.wait(15)
            except (OSError, subprocess.TimeoutExpired): self.p.kill()
        for x in ('smi', 'heat', 'mem'):
            c = getattr(self, x, None)
            if c is None: continue
            try: c.wait(0.1 if x == 'smi' else 8)
            except subprocess.TimeoutExpired: subprocess.run(['taskkill', '/T', '/F', '/PID', str(c.pid)], capture_output=True, timeout=20)   # with its sensor reader


def handler(engine, token_limit, time_limit, default_effort):
    class H(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *a): pass
        def reply(self, code, o):
            b = json.dumps(o).encode(); self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
        def do_GET(self):
            if self.path == '/health': return self.reply(200 if engine.p.poll() is None else 503, dict(status='ok' if engine.p.poll() is None else 'stopped', profile=engine.name, load_s=round(engine.load_s, 1), vram_mib=engine.vram_mib, ctx=engine.ctx, engine_version=engine.version, command=engine.command))
            if self.path == '/v1/models': return self.reply(200, dict(object='list', data=[dict(id=engine.name, object='model')]))
            self.reply(404, dict(error='unknown address'))
        def do_POST(self):
            size = int(self.headers.get('Content-Length', 0))
            if size > 64 << 20: return self.reply(413, dict(error='request too large'))
            raw = self.rfile.read(size)
            if self.path == '/shutdown': self.reply(200, dict(status='stopping')); threading.Thread(target=self.server.shutdown).start(); return
            if self.path not in ('/v1/chat/completions', '/count'): return self.reply(404, dict(error='unknown address'))
            try:
                q = json.loads(raw); effort = q.get('reasoning_effort') or default_effort; ids = engine.prompt(q['messages'], effort)
                if self.path == '/count': return self.reply(200, dict(tokens=len(ids)))   # exact, by the tokenizer of the model: nothing is read by the engine (a picture counts as one mark)
                temp = q.get('temperature'); temp = engine.sampling['temp'] if temp is None else temp; top_p = q.get('top_p') or engine.sampling['top_p']
                keys = f'temperature={float(temp):g} top_p={float(top_p):g} top_k={int(q.get("top_k") or engine.sampling["top_k"] or 0)} seed={int(q["seed"]) if q.get("seed") is not None else time.time_ns() % (1 << 31)}' if float(temp) > 0 else 'temperature=0'
                pin = engine.pin(q['messages'], effort, ids); keys += f' pin={pin}' if pin else ''
                if os.environ.get('LLMSERVE_DUMP'): open(os.path.join(os.environ['LLMSERVE_DUMP'], f'{engine.label}-{time.time_ns()}.json'), 'w', encoding='utf-8').write(json.dumps(q))
                stops = [q['stop']] if isinstance(q.get('stop'), str) else list(q.get('stop') or [])
                n = int(q.get('max_completion_tokens') or q.get('max_tokens') or token_limit)
            except (KeyError, TypeError, ValueError, jinja2.TemplateError) as e: return self.reply(400, dict(error=dict(message=f'{type(e).__name__}: {e}')))
            made = dict(id=f'r{time.time_ns()}', created=int(time.time()), model=engine.name); parts, stream = dict(thinking=[], answer=[]), bool(q.get('stream'))
            def chunk(delta, finish=None, **more): self.wfile.write(b'data: ' + json.dumps(dict(made, object='chat.completion.chunk', choices=[dict(index=0, delta=delta, finish_reason=finish)], **more)).encode() + b'\n\n'); self.wfile.flush()
            def emit(kind, text):
                parts[kind].append(text)
                if stream:
                    try: chunk({'reasoning_content' if kind == 'thinking' else 'content': text})
                    except OSError: return False
            pics = any(isinstance(m.get('content'), list) and any(x.get('type') == 'image_url' for x in m['content']) for m in q['messages'])
            with engine.seat(pics) as slot, tempfile.TemporaryDirectory(prefix='llmserve-', dir=pictures_folder()) as folder:
                try:
                    ids, more, rows = engine.pictures(q['messages'], ids, folder)
                    if stream: self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.send_header('Connection', 'close'); self.end_headers(); self.close_connection = True
                    r = engine.generate(ids, n, keys + more, effort, stops, emit, time_limit, rows, slot, wait=not (stream or q.get('measures') == 'later'))
                except (RuntimeError, ValueError, queue.Empty) as e:
                    print('request failed:', type(e).__name__, e, flush=True)
                    if stream: self.wfile.write(b'data: ' + json.dumps(dict(error=dict(message=str(e)))).encode() + b'\n\n')
                    else: self.reply(400 if isinstance(e, ValueError) else 500, dict(error=dict(message=str(e))))
                    if not isinstance(e, ValueError): threading.Thread(target=self.server.shutdown).start()
                    return
            use = dict(prompt_tokens=r['prompt_tokens'], completion_tokens=r['output_tokens'], total_tokens=r['prompt_tokens'] + r['output_tokens'], prompt_tokens_details=dict(cached_tokens=r['reused_tokens']))
            finish = 'length' if r['finish'] == 'length' else 'stop'
            print(f"{r['time'][11:]} prompt {r['prompt_tokens']} (reused {r['reused_tokens']}) {r['prompt_ms']:.0f} ms, output {r['output_tokens']} at {r['decode_tok_s']} tok/s, {r['finish']}" + (f", {r['power_mean_w']} W" if 'power_mean_w' in r else ''), flush=True)
            if stream:
                try: chunk({}, finish, usage=use); self.wfile.write(b'data: [DONE]\n\n')
                except OSError: pass
            else:
                m = dict(role='assistant', content=''.join(parts['answer']))
                if parts['thinking']: m['reasoning_content'] = ''.join(parts['thinking'])
                self.reply(200, dict(made, object='chat.completion', choices=[dict(index=0, message=m, finish_reason=finish)], usage=use, measures=r))
    return H


def main():
    a = argparse.ArgumentParser(); a.add_argument('profile', choices=sorted(profiles.PROFILES)); a.add_argument('--port', type=int, default=8090); a.add_argument('--ctx', type=int, default=65536)
    a.add_argument('--label'); a.add_argument('--env', action='append', default=[]); a.add_argument('--args', default=''); a.add_argument('--exe'); a.add_argument('--maxc', type=int, default=profiles.MAX_C)
    a.add_argument('--vision', action='store_true'); a.add_argument('--slots', type=int, default=0); a.add_argument('--effort', default='off'); a.add_argument('--max-tokens', type=int, default=14336); a.add_argument('--limit', type=int, default=900); a = a.parse_args()
    try: e = Engine(a.profile, a.label or a.profile, a.ctx, a.env, a.args, a.exe, a.maxc, a.vision, a.slots)
    except (RuntimeError, queue.Empty) as x: print('start failed:', type(x).__name__, x); return 1
    try:
        s = ThreadingHTTPServer(('127.0.0.1', a.port), handler(e, a.max_tokens, a.limit, a.effort)); s.daemon_threads = True
        print(f'ready in {e.load_s:.1f} s: http://127.0.0.1:{a.port}/v1 {a.profile}, context {a.ctx}', flush=True); s.serve_forever(); return 0 if e.p.poll() is None else 1
    finally: e.close()


if __name__ == '__main__': sys.exit(main())
