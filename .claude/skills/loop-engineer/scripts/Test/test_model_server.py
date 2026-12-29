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
Room on the small card (2026-12-29): the model of a declared server that runs is unloaded and
read back before a load on the installed Ollama, never for another address, never by starting
the server, and a model that does not leave in time is an error.

Run:
    python .claude/skills/loop-engineer/scripts/Test/test_model_server.py
"""

import http.server
import json
import os
import socket
import sys
import tempfile
import threading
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


class ServerCase(unittest.TestCase):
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


class ModelServerTest(ServerCase):
    """Which server answers, and how it starts."""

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


class HeldModel(http.server.BaseHTTPRequestHandler):
    """An Ollama that holds one model; `lag` reads of /api/ps pass before it leaves."""

    def log_message(self, *_: object) -> None:
        """Purpose: stay silent. Inputs: not used. Outputs: None."""

    def reply(self, content: dict) -> None:
        """Purpose: answer in JSON. Inputs: content (dict). Outputs: None."""
        body = json.dumps(content).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        """Purpose: /api/version and /api/ps. Inputs, outputs: None."""
        if self.path == "/api/version":
            return self.reply({"version": "test"})
        if self.server.leaving:
            self.server.lag -= 1
        gone = self.server.leaving and self.server.lag < 0
        self.reply({"models": [] if gone else [{"name": TAG}]})

    def do_POST(self) -> None:
        """Purpose: the unload request. Inputs, outputs: None."""
        self.server.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.server.leaving = True
        self.reply({})


class RoomOnTheCardTest(ServerCase):
    """model_server.release, on a server of this process."""

    def hold(self, lag: int = 1) -> http.server.HTTPServer:
        """Purpose: start the server and declare it. Inputs: lag (int). Outputs: the server."""
        server = http.server.HTTPServer(("127.0.0.1", self.port), HeldModel)
        server.lag, server.leaving, server.asked = lag, False, []
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.save()
        return server

    def release(self, host: str = "http://localhost:11434/", wait_s: float = 5) -> list:
        """Purpose: ask for room. Inputs: host (str), wait_s (float). Outputs: names unloaded."""
        return model_server.release(host, 2, wait_s, 0.01, self.file)

    def test_a_load_on_the_same_card_unloads_the_model_and_reads_it_back(self) -> None:
        server = self.hold(lag=2)
        self.assertEqual([TAG], self.release())
        self.assertEqual([{"model": TAG, "keep_alive": 0}], server.asked)
        self.assertLess(server.lag, 0, "the list was read until the model was gone")

    def test_a_load_at_another_address_touches_nothing(self) -> None:
        server = self.hold()
        self.assertEqual([], self.release("http://127.0.0.1:11444"))
        self.assertEqual([], server.asked)

    def test_a_server_that_does_not_run_is_not_started(self) -> None:
        self.assertEqual([], self.release(), "no settings file")
        self.save()
        with mock.patch.object(model_server, "start") as start:
            self.assertEqual([], self.release())
        start.assert_not_called()

    def test_a_model_that_stays_is_an_error(self) -> None:
        self.hold(lag=10**6)
        with self.assertRaisesRegex(model_server.BridgeError, "still on the card"):
            self.release(wait_s=0.1)

    def test_the_command_line(self) -> None:
        self.hold(lag=10**6)
        ask = ["--release", "--for", "http://127.0.0.1:11434", "--timeout", "2", "--wait", "0.1", "--poll", "0.01"]
        with mock.patch.object(model_server, "DEFAULT_SERVERS_PATH", self.file):
            self.assertEqual(1, model_server.main(ask))
            ask[2] = "http://127.0.0.1:11444"
            self.assertEqual(0, model_server.main(ask))
        with self.assertRaises(SystemExit):
            model_server.main([])


if __name__ == "__main__":
    unittest.main()
