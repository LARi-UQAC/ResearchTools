# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Which settings file the grading reads: the Ollama one by default, the one chosen in rt-dashboard when the data folder of the engines holds one. Offline."""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))
import ugs_config  # noqa: E402

ASSETS = SCRIPTS.parent / "assets"


class SettingsChoiceTest(unittest.TestCase):
    def test_without_a_choice_the_file_of_the_skill_is_read(self):
        with tempfile.TemporaryDirectory() as folder:
            for value in ("", folder):  # no variable, then a data folder without a choice
                with mock.patch.dict(os.environ, {"RT_ENGINE_HOME": value}):
                    self.assertEqual(ugs_config.default_path(), ASSETS / "ugs_config.json")
        self.assertFalse(ugs_config.load(ASSETS / "ugs_config.json")["driver.keep_models_loaded"])

    def test_the_choice_of_the_owner_is_read_and_a_broken_one_is_refused(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"RT_ENGINE_HOME": folder}):
            chosen = Path(folder) / "config" / "ugs_config.json"
            chosen.parent.mkdir()
            chosen.write_text('{"settings": "ugs_config.rtx8000.json"}', encoding="utf-8")
            self.assertEqual(ugs_config.default_path(), ASSETS / "ugs_config.rtx8000.json",
                             "the file of the skill itself, so an update of the skill is never missed")
            for name in ("missing.json", "../SKILL.md", 3):
                chosen.write_text(json.dumps({"settings": name}), encoding="utf-8")
                with self.assertRaises(ugs_config.ConfigError):
                    ugs_config.default_path()
            chosen.write_bytes((ASSETS / "ugs_config.rtx8000.json").read_bytes())
            self.assertEqual(ugs_config.default_path(), chosen)
            self.assertTrue(ugs_config.load(ugs_config.default_path())["driver.keep_models_loaded"])
            chosen.write_text("{}", encoding="utf-8")
            with self.assertRaises(ugs_config.ConfigError):
                ugs_config.load(ugs_config.default_path())

    def test_both_files_have_the_same_keys(self):
        one, two = (set(json.loads((ASSETS / name).read_text(encoding="utf-8")))
                    for name in ("ugs_config.json", "ugs_config.rtx8000.json"))
        self.assertEqual(one, two)

    def test_no_script_builds_the_path_itself(self):
        own = re.compile(r'/ "ugs_config\.json"')
        found = [p.name for p in SCRIPTS.glob("*.py") if p.name != "ugs_config.py" and own.search(p.read_text(encoding="utf-8"))]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
