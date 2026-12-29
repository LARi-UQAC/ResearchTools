# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude
# Created: 2026-12-28

"""
Offline tests of model_server.py and of its use by ollama_bridge._post_generate.

Proves: without settings the installed Ollama answers; a declared server is started once and
used; bad settings, an address outside this computer, a missing program and a silent program
stop the run and never fall back. A small Python program plays the server, on a free port.

Run:
    python .claude/skills/loop-engineer/scripts/Test/test_model_server.py
"""

import json
import os
import socket
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import model_server  # noqa: E402
import ollama_bridge  # noqa: E402

TAG = "writer:test"
FAKE = """
import http.server, json, os, sys
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, d):
        b = json.dumps(d).encode(); self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.reply({'version': 'test'})
    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length'])); self.reply({'response': os.environ['WHO'], 'eval_count': 50, 'eval_duration': 10**9})
        self.server.left -= 1
s = http.server.HTTPServer(('127.0.0.1', int(sys.argv[1])), H); s.left = 1; s.timeout = 20
while s.left: s.handle_request()
"""


class ModelServerTest(unittest.TestCase):
    """Each test has its own folder, settings and port."""

    def setUp(self) -> None:
        """Purpose: write the fake server and its settings. Inputs: None. Outputs: None."""
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        (self.folder / "fake.py").write_text(FAKE, encoding="utf-8")
        self.entry = {"url": f"http://127.0.0.1:{self.port}", "program": sys.executable,
                      "arguments": [str(self.folder / "fake.py"), str(self.port)],
                      "environment": {"WHO": "own engine"}, "start_timeout_s": 15,
                      "log": str(self.folder / "server.log")}
        self.file = self.folder / "servers.json"

    def save(self, **changes: object) -> None:
        """Purpose: write the settings. Inputs: changes, keys to replace. Outputs: None."""
        self.file.write_text(json.dumps({"models": {TAG: {**self.entry, **changes}}}), encoding="utf-8")

    def test_no_file_or_no_entry_keeps_the_installed_ollama(self) -> None:
        self.assertEqual(model_server.base_url(TAG, "http://default", self.file), "http://default")
        self.save()
        self.assertEqual(model_server.base_url("other:tag", "http://default", self.file), "http://default")

    def test_the_bridge_starts_the_server_and_uses_it(self) -> None:
        self.save()
        self.assertFalse(model_server.answers(self.entry["url"], 0.5))
        with mock.patch.object(model_server, "DEFAULT_SERVERS_PATH", self.file), \
                mock.patch.dict(os.environ, {"RT_OLLAMA_URL": ""}):
            reply = ollama_bridge._post_generate({"model": TAG, "prompt": "x"}, 10)
        self.assertEqual(reply["response"], "own engine")
        self.assertEqual(ollama_bridge._speed(reply, "eval"), 50.0)
        self.assertIsNone(ollama_bridge._speed(reply, "prompt_eval"))

    def test_rt_ollama_url_keeps_priority(self) -> None:
        self.save(program="absent.exe")
        with mock.patch.object(model_server, "DEFAULT_SERVERS_PATH", self.file), \
                mock.patch.dict(os.environ, {"RT_OLLAMA_URL": "http://127.0.0.1:1"}), \
                mock.patch.object(ollama_bridge, "GENERATE_URL", "http://127.0.0.1:1/api/generate"):
            with self.assertRaisesRegex(ollama_bridge.BridgeError, "127.0.0.1:1/"):
                ollama_bridge._post_generate({"model": TAG, "prompt": "x"}, 5)

    def test_bad_settings_are_refused(self) -> None:
        self.file.write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(model_server.BridgeError, "not usable"):
            model_server.server_for(TAG, self.file)
        entry = dict(self.entry)
        del entry["log"]
        self.file.write_text(json.dumps({"models": {TAG: entry}}), encoding="utf-8")
        with self.assertRaisesRegex(model_server.BridgeError, "lacks log"):
            model_server.server_for(TAG, self.file)
        for url in ("http://example.org:11434", "https://127.0.0.1:1", "file:///c:/x"):
            self.save(url=url)
            with self.assertRaisesRegex(model_server.BridgeError, "local http address"):
                model_server.server_for(TAG, self.file)

    def test_a_server_that_cannot_start_stops_the_run(self) -> None:
        self.save(program=str(self.folder / "absent.exe"))
        with self.assertRaisesRegex(model_server.BridgeError, "program not found"):
            model_server.base_url(TAG, "http://default", self.file)
        self.save(arguments=["-c", "pass"], start_timeout_s=1)
        with self.assertRaisesRegex(model_server.BridgeError, "did not answer"):
            model_server.base_url(TAG, "http://default", self.file)


if __name__ == "__main__":
    unittest.main()
