# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""llama.cpp, ik_llama.cpp or Ollama behind the same address and the same measures as llmserve.py, so codetest.py and quality8.py compare engines on identical prompts.
Purpose: control of quality and speed. The prompt is rendered and cut into tokens by our own code, then sent as numbers to llama-server: both engines read exactly the same thing.
Ollama takes text, not numbers, and starts as a separate instance on our own port, on the RTX 8000 only, with pruning off: the installed models are only read.
Usage: python llamaserve.py PROFILE LABEL [--engine llama|ik|ollama] [--tag NAME_IN_OLLAMA] [--drafts N, 0 for none] [--ram MiB] [--port 8090] [--args "..."]     Stop: POST /shutdown.   RTX 8000 only, model read straight from the disk, RAM and shared memory guard (mem.ps1), 65 C guard."""
import argparse, atexit, csv, ctypes, datetime as dt, json, os, re, subprocess, sys, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import jinja2, jinja2.sandbox, jinja2.ext, gguftok, home, live, llamarequest, profiles
HERE = os.path.dirname(os.path.abspath(__file__)); 
EXES = dict(llama=profiles.engine('llama.cpp'), ik=profiles.engine('ik_llama.cpp'), ollama=profiles.engine('ollama'))
a = argparse.ArgumentParser(); a.add_argument('model', choices=sorted(profiles.PROFILES)); a.add_argument('--tag', help='name of the model in Ollama'); a.add_argument('--engine', choices=list(EXES), default='llama'); a.add_argument('--drafts', type=int, default=None); a.add_argument('--ram', type=int, default=3000); a.add_argument('label'); a.add_argument('--port', type=int, default=8090); a.add_argument('--ctx', type=int, default=65536); a.add_argument('--args', default=''); a.add_argument('--back', type=int, default=8099, help='port of the engine itself; one for each engine started'); a.add_argument('--max-tokens', type=int, default=14336); a = a.parse_args(); BACK = a.back
p = profiles.PROFILES[a.model]()
if profiles.too_large(p): sys.exit('ERROR: ' + profiles.too_large(p))
meta = gguftok.metadata(p['gguf']); tok = gguftok.tokenizer(meta); OUT = os.environ.get('LLMSERVE_OUT') or home.data('results', 'gateway'); os.makedirs(OUT, exist_ok=True); L = f'{OUT}/{a.label}'
j = jinja2.sandbox.ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True, extensions=['jinja2.ext.loopcontrols']); j.globals.update(strftime_now=profiles.today)
template = j.from_string(re.sub(r'\{%-?\s*(?:end)?generation\s*-?%\}', '', meta['tokenizer.chat_template']))
G = 'draft' in p; n = a.drafts if a.drafts is not None else p.get('drafts', 2 if G else 1); EXE = EXES[a.engine]
if a.engine == 'ollama' and not a.tag: sys.exit('Ollama needs --tag, the name of the model')
common = [EXE, '-m', p['gguf'], '-ngl', '99', '-c', str(a.ctx), '-np', '1', '-fa', 'on', '--host', '127.0.0.1', '--port', str(BACK), '--ctx-checkpoints', '0', '-ot', 'token_embd=CUDA0']
draft = ['-md', p['draft'], '-ngld', '99'] if G and n else []
if a.engine == 'llama': cmd = common + ['--fit', 'off', '--cache-ram', '0', '--load-mode', 'dio', '-bs'] + draft + (['--spec-type', 'draft-dflash' if G else 'draft-mtp', '--spec-draft-n-max', str(n)] if n else [])
elif a.engine == 'ik': cmd = common + ['--no-mmap', '-cram', '0', '--jinja'] + draft + (['--spec-type', f"{'dflash' if G else 'mtp'}:n_max={n}"] if n else [])
else: cmd = [EXE, 'serve']
cmd += a.args.split()
env = dict(os.environ, CUDA_DEVICE_ORDER='PCI_BUS_ID', CUDA_VISIBLE_DEVICES=profiles.CARD)
if a.engine == 'ollama': env.update(OLLAMA_VULKAN='0', GGML_VK_VISIBLE_DEVICES='-1', OLLAMA_HOST=f'127.0.0.1:{BACK}', OLLAMA_NOPRUNE='1', OLLAMA_NUM_PARALLEL='1', OLLAMA_MAX_LOADED_MODELS='1', OLLAMA_KEEP_ALIVE='-1', OLLAMA_FLASH_ATTENTION='1', OLLAMA_CONTEXT_LENGTH=str(a.ctx))
for x in ('-mem.csv', '-mem.csv.stop', '-thermal.json'):
    if os.path.exists(L + x): os.remove(L + x)
t0 = time.time(); P = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=open(L + '.log', 'w'), env=env, creationflags=0x80)
smi = subprocess.Popen(['nvidia-smi', '-i', profiles.CARD, '--query-gpu=timestamp,power.draw,utilization.gpu,utilization.memory,temperature.gpu,clocks.sm,memory.used', '--format=csv,noheader,nounits', '-lms', '100'], stdout=subprocess.PIPE, text=True); S = []


def watch():
    """Purpose: keep the readings of the card, in memory and in LABEL-card.csv as llmserve.py does."""
    with open(L + '-card.csv', 'w', buffering=1) as f:
        for x in smi.stdout:
            f.write(x); c = x.split(',')
            try: S.append((time.time(), float(c[1]), float(c[4]), float(c[6])))
            except (ValueError, IndexError): pass   # a line without a number


threading.Thread(target=watch, daemon=True).start(); now = live.Live(L + '-live.csv', profiles.LIVE_S)
ps = ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File']
mem = subprocess.Popen(ps + [HERE + r'\mem.ps1', str(P.pid), L + '-mem.csv', str(a.ram), '1500'], stdout=subprocess.DEVNULL)
heat = subprocess.Popen(ps + [os.path.dirname(HERE) + r'\lib\Thermal-Guard.ps1', '-Root', str(P.pid), '-MaxC', str(profiles.MAX_C), '-SensorSilentS', '10', '-Output', L + '-thermal.json', '-Reader', 'nvidia-smi', '-ReaderArguments',
                              f'-i {profiles.CARD} --query-gpu=temperature.gpu --format=csv,noheader,nounits -lms 500'], stdout=subprocess.DEVNULL)


atexit.register(lambda: P.poll() is None and subprocess.run(['taskkill', '/T', '/F', '/PID', str(P.pid)], capture_output=True, timeout=30))   # an error on the way never leaves a model on the card


def stop(code):
    if P.poll() is None: subprocess.run(['taskkill', '/T', '/F', '/PID', str(P.pid)], capture_output=True, timeout=30)   # Ollama runs the model in a child
    for x in (smi, mem, heat): x.kill() if x.poll() is None else None
    os._exit(code)


while True:
    if P.poll() is not None or time.time() - t0 > 200: print('llama-server did not start, see', L + '.log', flush=True); stop(1)
    try: urllib.request.urlopen(f'http://127.0.0.1:{BACK}/' + ('api/version' if a.engine == 'ollama' else 'health'), timeout=2); break
    except OSError: time.sleep(.5)
if mem.poll() is not None or heat.poll() is not None: print('a guard is not running'); stop(1)


def post(path, body, wait=1500):
    """Inputs: path, body, seconds to wait. Output: the answer of the engine."""
    return json.load(urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{BACK}{path}', json.dumps(body).encode(), {'Content-Type': 'application/json'}), timeout=wait))


def stream(path, body, wait=1500):
    """Purpose: ask the engine and count its tokens as they come, for the live file. Inputs: path, body, seconds to wait. Output: the last piece, with the whole text, and the tokens when the engine gives them."""
    key, text, tokens, last = object(), [], [], {}; now.start(key)
    try:
        with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{BACK}{path}', json.dumps(dict(body, stream=True)).encode(), {'Content-Type': 'application/json'}), timeout=wait) as r:
            for x in r:
                x = x.strip().removeprefix(b'data: ')
                if not x or x == b'[DONE]': continue
                last = json.loads(x)
                if 'error' in last: raise RuntimeError(f"engine: {last['error']}")
                text.append(last.get('content', last.get('response', ''))); tokens += last.get('tokens') or []
                if not (last.get('stop') or last.get('done')): now.token(key)
    finally: now.end(key)
    if not (last.get('stop') or last.get('done')): raise RuntimeError('engine: the answer was cut')
    return dict(last, content=''.join(text), response=''.join(text), tokens=tokens)


if a.engine == 'ollama': post('/api/generate', dict(model=a.tag, options=dict(num_ctx=a.ctx)), 300)   # loads the model, no text


def render(messages, effort):
    """Inputs: messages (text only), effort. Output: token ids, the same as llmserve.Engine.prompt."""
    off = p['off'] if effort == 'off' else None
    return tok.encode(template.render(messages=messages, add_generation_prompt=True, reasoning_effort=off['effort'] if off else effort) + (off['start'] if off else ''), add_special_tokens=False).ids


class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *x): pass
    def reply(self, code, o): b = json.dumps(o).encode(); self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.reply(200, dict(status='ok', profile=a.engine + ' ' + a.model, load_s=round(LOAD, 1), ctx=a.ctx, vram_mib=int(max(0, S[-1][3] - S[0][3])) if S else 0, engine_version=profiles.version(EXE), command=cmd[1:]))
    def do_POST(self):
        size = int(self.headers.get('Content-Length', 0))
        if size > 64 << 20: return self.reply(413, dict(error='request too large'))
        raw = self.rfile.read(size)
        if self.path == '/shutdown': self.reply(200, {}); threading.Thread(target=self.server.shutdown).start(); return
        if self.path not in ('/v1/chat/completions', '/count'): return self.reply(404, dict(error='unknown address'))
        try:
            q = json.loads(raw); effort = q.get('reasoning_effort') or 'off'; ids = render(llamarequest.text_only(q['messages']), effort)
            if self.path == '/count': return self.reply(200, dict(tokens=len(ids)))   # by the tokenizer: the card is not used
            b = llamarequest.body(q, ids, a.ctx, meta.get('general.sampling.top_k'), a.max_tokens)
        except (KeyError, TypeError, ValueError, jinja2.TemplateError) as e: return self.reply(400, dict(error=dict(message=f'{type(e).__name__}: {e}')))
        try: self.answer(b, ids, effort, bool(q.get('stream')))
        except (RuntimeError, OSError, KeyError) as e: print('request failed:', type(e).__name__, e, flush=True); self.reply(500, dict(error=dict(message=f'{type(e).__name__}: {e}')))
    def answer(self, b, ids, effort, streamed=False):
        """Purpose: ask the engine, measure, answer. Inputs: body for the engine, token ids of the prompt, effort, streamed = the client asked for a stream."""
        w0 = time.time()
        if a.engine == 'ollama':
            o = stream('/api/generate', dict(model=a.tag, prompt=tok.decode(ids, skip_special_tokens=False), raw=True, options={k: b[k] for k in ('temperature', 'seed', 'top_p', 'top_k', 'min_p', 'stop') if k in b} | dict(num_predict=b['n_predict'], num_ctx=a.ctx)))
            g, h = o['eval_duration'] / 1e6, o.get('prompt_eval_duration', 0) / 1e6
            d = dict(content=o['response'], stop_type='limit' if o.get('done_reason') == 'length' else 'eos', timings=dict(prompt_n=o.get('prompt_eval_count', 0), prompt_ms=h, predicted_n=o['eval_count'], predicted_ms=g, predicted_per_second=o['eval_count'] / g * 1000))
        else: d = stream('/completion', b)
        w1 = time.time()
        out = d.get('tokens') or tok.encode(d['content'], add_special_tokens=False).ids; end = tok.encode(p['think_end'], add_special_tokens=False).ids; cut = 0
        if effort != 'off':
            cut = next((i + len(end) for i in range(len(out) - len(end) + 1) if out[i:i + len(end)] == end), len(out))
        x = tok.decode(out[cut:], skip_special_tokens=True); m = d['timings']; s = [r for r in S if w0 <= r[0] <= w1] or S[-1:]; W = [r[1] for r in s]; n = m['predicted_n']
        M = dict(prompt_tokens=len(ids), reused_tokens=len(ids) - m['prompt_n'], prompt_ms=round(m['prompt_ms'], 1), thinking_tokens=cut, answer_tokens=len(out) - cut, output_tokens=n, decode_ms=round(m['predicted_ms'], 1), decode_tok_s=round(m['predicted_per_second'], 1), total_ms=round((w1 - w0) * 1000, 1), pass_ms_mean='',
                 passes='', finish='length' if d.get('stop_type') == 'limit' else 'stop', power_mean_w=round(sum(W) / len(W), 1), power_min_w=min(W), power_max_w=max(W), temp_min_c=min(r[2] for r in s), temp_mean_c=round(sum(r[2] for r in s) / len(s), 1), temp_max_c=max(r[2] for r in s), vram_max_mib=max(r[3] for r in s))
        new = not os.path.exists(L + '-requests.csv')
        with open(L + '-requests.csv', 'a', newline='', encoding='utf-8') as f: w = csv.DictWriter(f, list(M)); new and w.writeheader(); w.writerow(M)   # one line per request, as llmserve.py
        said = dict(role='assistant', content=x)
        if cut: said['reasoning_content'] = tok.decode(out[:cut], skip_special_tokens=True)
        if not streamed: return self.reply(200, dict(choices=[dict(index=0, finish_reason=M['finish'], message=said)], measures=M))
        data = llamarequest.events(said, M['finish'], dict(prompt_tokens=len(ids), completion_tokens=n, total_tokens=len(ids) + n), a.model)
        self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)


LOAD = time.time() - t0; srv = ThreadingHTTPServer(('127.0.0.1', a.port), H); print(f'ready in {LOAD:.1f} s: http://127.0.0.1:{a.port}/v1 {a.engine} {a.model}, {n} drafts, context {a.ctx}', flush=True)
try: srv.serve_forever()
finally: stop(0 if not os.path.exists(L + '-mem.csv.stop') else 1)
