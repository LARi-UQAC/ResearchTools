# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis, Claude (co-author)
# Created: 2026-12-27
"""The models of the four roles stay on the card together (driver.keep_models_loaded), and the bridge and the resolver ask the
server named by RT_OLLAMA_URL. No model, no network."""
import importlib
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SCRIPTS), str(SCRIPTS.parents[1] / "loop-engineer" / "scripts")]
import model_resolver  # noqa: E402
import ollama_bridge  # noqa: E402
import ugs_config  # noqa: E402
import ugs_driver  # noqa: E402

OTHER = "http://127.0.0.1:11444"


class KeepLoaded(unittest.TestCase):
    def setUp(self):
        self.config = ugs_config.load(ugs_config.default_path())

    def test_no_unload_guard_when_the_models_stay_loaded(self):
        self.assertIsNone(ugs_driver._residency(dict(self.config, **{"driver.keep_models_loaded": True})))

    def test_one_model_at_a_time_when_off(self):
        with mock.patch.object(ugs_driver.atexit, "register") as register:
            guard = ugs_driver._residency(dict(self.config, **{"driver.keep_models_loaded": False}))
        self.assertIsInstance(guard, ugs_driver.Residency)
        register.assert_called_once()

    def test_a_missing_key_is_refused(self):
        with self.assertRaises(KeyError):
            ugs_driver._residency({k: v for k, v in self.config.items() if k != "driver.keep_models_loaded"})


class Address(unittest.TestCase):
    def tearDown(self):
        importlib.reload(ollama_bridge)

    def test_default_address_is_ollama(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("RT_OLLAMA_URL", None)
            self.assertEqual(importlib.reload(ollama_bridge).GENERATE_URL, "http://127.0.0.1:11434/api/generate")

    def test_the_variable_names_another_server(self):
        with mock.patch.dict(os.environ, RT_OLLAMA_URL=OTHER + "/"):
            self.assertEqual(importlib.reload(ollama_bridge).GENERATE_URL, OTHER + "/api/generate")

    def test_the_resolver_lists_the_models_of_the_same_server(self):
        done = mock.Mock(returncode=0, stdout="NAME ID SIZE MODIFIED\nreader:x 1 1 1\n")
        with mock.patch.dict(os.environ, RT_OLLAMA_URL=OTHER), mock.patch.object(model_resolver.subprocess, "run", return_value=done) as run:
            self.assertEqual(model_resolver.list_installed_models(), ["reader:x"])
        self.assertEqual(run.call_args.kwargs["env"]["OLLAMA_HOST"], OTHER)


if __name__ == "__main__":
    unittest.main()
