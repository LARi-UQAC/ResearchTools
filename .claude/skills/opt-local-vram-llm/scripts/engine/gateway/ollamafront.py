# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Ollama-compatible address in front of llmserve.py, on 127.0.0.1 only.
Purpose: run the aider-setup kit, unmodified, on the Strata engines. The kit accepts only 'ollama_chat/<name>' models.
Usage: python ollamafront.py --port 11444 glimmer-aider=8090 qwen4-aider=8091
Addresses: GET /api/tags, /api/ps, /api/version, POST /api/show, /api/chat (stream or not), /api/generate (load request, or one prompt).
Pictures and a JSON schema go through /api/generate. /api/chat refuses them, and tools, with the status 400: an answer without them would look right.
The engines are started before this address and stay loaded, so an unload request changes nothing: use the kit with keep_models_loaded = true."""
import argparse, datetime as dt, json, sys, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
a = argparse.ArgumentParser(); a.add_argument('--port', type=int, default=11444); a.add_argument('--timeout', type=int, default=1800); a.add_argument('--wait', type=int, default=0, help='seconds a request waits for an engine that is not started yet; 0 = refuse at once'); a.add_argument('--context', type=int, default=65536, help='context told while the engine is not started'); a.add_argument('route', nargs='+'); a = a.parse_args()
R = dict(x.split('=') for x in a.route); now = lambda: dt.datetime.now(dt.timezone.utc).isoformat()
last = ['']   # name of the last model asked: listed first in /api/ps, because the watchdog of the kit reads only the first one


def loaded():
    """Purpose: the engines that answer now, as /api/ps of Ollama. They run only when entirely in VRAM (guards of llmserve.py). Output: list of dict."""
    out = []
    for n, port in sorted(R.items(), key=lambda x: x[0] != last[0]):
        try: h = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=5))
        except OSError: continue
        out.append(dict(name=n, model=n, size=h['vram_mib'] << 20, size_vram=h['vram_mib'] << 20, context_length=h['ctx'], expires_at='9999-12-31T00:00:00Z'))
    return out


def ready(n):
    """Purpose: hold a request until the engine of `n` answers, at most --wait seconds. Prints 'waiting NAME' once, so the caller knows it may start the engines. Output: True when it answers, False after the delay."""
    end = time.time() + a.wait; said = False
    while True:
        try: urllib.request.urlopen(f'http://127.0.0.1:{R[n]}/health', timeout=5).close(); return True
        except OSError:
            if time.time() >= end: return False
        if not said: print('waiting', n, flush=True); said = True
        time.sleep(1)


class H(BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def reply(self, code, o):
        b = json.dumps(o).encode(); self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_HEAD(self): self.send_response(200); self.send_header('Content-Length', '0'); self.end_headers()   # 'ollama list' starts with it
    def do_GET(self):
        o = {'/api/tags': dict(models=[dict(name=n, model=n, digest='0' * 64, size=1, modified_at='2026-12-27T00:00:00Z') for n in R]), '/api/ps': dict(models=loaded() if self.path == '/api/ps' else []), '/api/version': dict(version='0.0.0-strata')}.get(self.path)
        self.reply(200, o) if o else self.reply(404, dict(error='unknown address'))
    def do_POST(self):
        size = int(self.headers.get('Content-Length', 0))
        if size > 64 << 20: return self.reply(413, dict(error='request too large'))
        try: q = json.loads(self.rfile.read(size))
        except ValueError: return self.reply(400, dict(error='invalid JSON'))
        n = (q.get('model') or q.get('name') or '').removesuffix(':latest')
        if n not in R: return self.reply(404, dict(error=f"model '{n}' not found"))
        if self.path == '/api/show':
            c = next((x['context_length'] for x in loaded() if x['name'] == n), a.context)   # the engine tells its own; the option serves while it is not started
            return self.reply(200, dict(details=dict(family='strata'), capabilities=['completion', 'thinking'], template='', parameters=f'num_ctx {c}', model_info={'general.architecture': 'strata', 'strata.context_length': c}))
        if self.path == '/api/chat':
            asked = [k for k in ('format', 'tools') if q.get(k)] + ['images'] * any(isinstance(m, dict) and m.get('images') for m in q.get('messages') or [])
            if asked: return self.reply(400, dict(error=f"/api/chat of these engines does not support '{asked[0]}'" + ('' if asked[0] == 'tools' else ': use /api/generate')))
        if a.wait and q.get('keep_alive') != 0 and not ready(n): return self.reply(503, dict(error=f"the engine of '{n}' did not start"))
        if self.path == '/api/generate' and not q.get('prompt'):   # load or unload request
            if q.get('keep_alive') == 0 or any(x['name'] == n for x in loaded()): return self.reply(200, dict(model=n, created_at=now(), response='', done=True))
            return self.reply(503, dict(error=f"the engine of '{n}' is not running"))
        gen = self.path == '/api/generate'
        if not gen and self.path != '/api/chat': return self.reply(404, dict(error='unknown address'))
        if gen:
            t = q['prompt']   # the engines have no grammar: the schema is written in the prompt, and the caller validates the answer
            if q.get('format'): t += '\n\nAnswer with one JSON object only, no other text. It must follow this JSON schema:\n' + json.dumps(q['format'], ensure_ascii=False) if isinstance(q['format'], dict) else '\n\nAnswer with JSON only.'
            q['messages'] = [dict(role='user', content=[dict(type='image_url', image_url=dict(url='data:image/png;base64,' + x)) for x in q['images']] + [dict(type='text', text=t)] if q.get('images') else t)]
        last[0] = n
        o = q.get('options') or {}; think = q.get('think'); effort = 'off' if think in (False, None) else (think if isinstance(think, str) else 'xhigh')
        b = dict(messages=q.get('messages') or [], reasoning_effort=effort, stream=False, measures='later'); [b.__setitem__(k, o[v]) for k, v in dict(max_tokens='num_predict', temperature='temperature', top_p='top_p', top_k='top_k', seed='seed', stop='stop').items() if o.get(v) is not None]
        if b.get('max_tokens', 1) < 1: b.pop('max_tokens')
        count = o.get('num_predict') == 1 and not q.get('images')   # one token asked: the caller only wants the size of its prompt, given by the tokenizer without using the card
        try: r = json.load(urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{R[n]}/{"count" if count else "v1/chat/completions"}', json.dumps(b).encode(), {'Content-Type': 'application/json'}), timeout=a.timeout))
        except urllib.error.HTTPError as e: return self.reply(e.code, dict(error=e.read().decode('utf-8', 'replace')[:500]))
        except OSError as e: return self.reply(503, dict(error=f'engine of {n}: {e}'))
        if count: end = dict(model=n, created_at=now(), done=True, done_reason='length', prompt_eval_count=r['tokens'], eval_count=1); return self.reply(200, dict(end, response='') if gen else dict(end, message=dict(role='assistant', content='')))
        c, m = r['choices'][0], r['measures']; msg = dict(role='assistant', content=c['message']['content'])
        if c['message'].get('reasoning_content'): msg['thinking'] = c['message']['reasoning_content']
        # ':' stop marks and streaming: the whole answer is one line, then the final line, which every Ollama client accepts
        end = dict(model=n, created_at=now(), done=True, done_reason=c['finish_reason'], total_duration=int(m['total_ms'] * 1e6), prompt_eval_count=m['prompt_tokens'], prompt_eval_duration=int(m['prompt_ms'] * 1e6), eval_count=m['output_tokens'], eval_duration=int(m['decode_ms'] * 1e6))
        if gen:
            text = msg['content'].strip()
            if q.get('format') and text.startswith('```') and text.endswith('```'): text = text.split('\n', 1)[-1][:-3].strip()
            return self.reply(200, dict(end, response=text))
        if q.get('stream', True):
            b = (json.dumps(dict(model=n, created_at=now(), message=msg, done=False)) + '\n' + json.dumps(dict(end, message=dict(role='assistant', content=''))) + '\n').encode()
            self.send_response(200); self.send_header('Content-Type', 'application/x-ndjson'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
        else: self.reply(200, dict(end, message=msg))


print('front on', a.port, R, flush=True); ThreadingHTTPServer(('127.0.0.1', a.port), H).serve_forever()
