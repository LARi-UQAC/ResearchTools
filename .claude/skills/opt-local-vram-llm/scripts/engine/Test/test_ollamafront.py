# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

"""/api/chat of ollamafront.py with a false engine: what the engines cannot do is refused by name, an empty field is not a request."""
import http.server, json, socket, subprocess, sys, threading, time, unittest, urllib.error, urllib.request
from pathlib import Path
PROGRAM = Path(__file__).resolve().parent.parent / 'gateway/ollamafront.py'


class Engine(http.server.BaseHTTPRequestHandler):
    """An engine that answers 'yes' to every request."""
    def log_message(self, *x): pass
    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length'])); m = dict(total_ms=1, prompt_tokens=1, prompt_ms=1, output_tokens=1, decode_ms=1)
        b = json.dumps(dict(choices=[dict(message=dict(content='yes'), finish_reason='stop')], measures=m)).encode(); self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)


class ChatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """One false engine and the real address in front of it, for all the tests."""
        cls.engine = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Engine); threading.Thread(target=cls.engine.serve_forever, daemon=True).start()
        with socket.socket() as s: s.bind(('127.0.0.1', 0)); cls.port = s.getsockname()[1]
        cls.front = subprocess.Popen([sys.executable, '-B', str(PROGRAM), '--port', str(cls.port), f'm={cls.engine.server_port}'], stdout=subprocess.DEVNULL)
        for _ in range(100):
            try: urllib.request.urlopen(f'http://127.0.0.1:{cls.port}/api/version', timeout=2).close(); return
            except OSError: time.sleep(.1)
        raise RuntimeError('ollamafront.py did not start')

    @classmethod
    def tearDownClass(cls): cls.front.kill(); cls.front.wait(10); cls.engine.shutdown(); cls.engine.server_close()

    def chat(self, message=None, **more):
        """Purpose: one request. Inputs: fields added to the message, fields added to the request. Output: (status, body)."""
        body = json.dumps(dict(dict(model='m', stream=False, messages=[dict(dict(role='user', content='x'), **(message or {}))]), **more)).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{self.port}/api/chat', body), timeout=20) as r: return r.status, json.load(r)
        except urllib.error.HTTPError as e: return e.code, json.load(e)

    def test_what_the_engines_cannot_do_is_refused_by_name(self):
        for name, asked in (('images', dict(message=dict(images=['aGk=']))), ('format', dict(format='json')), ('format', dict(format=dict(type='object'))), ('tools', dict(tools=[dict(type='function')]))):
            code, body = self.chat(**asked); self.assertEqual(400, code, asked); self.assertIn(f"'{name}'", body['error'])

    def test_an_empty_field_is_not_a_request(self):
        code, body = self.chat(message=dict(images=[]), format='', tools=[]); self.assertEqual((200, 'yes'), (code, body['message']['content']))


if __name__ == '__main__': unittest.main()
