# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
Offline suite for scripts/docs/license_header_core.py, the pure half of the licence header tool
(Issue #137): the data file loader, the header text per comment kind, the placement rules, the
insertion and refresh of a header on bytes, and the classification of a file.

Every fixture is fictitious (R34) and built in memory or in a temporary folder (R21). Proves: each
required key of the data file is read and a missing key or a value without provenance is refused by
name, the header of every kind round-trips, a header lands after a shebang, an encoding cookie, a
#Requires line, a Dockerfile directive, YAML front matter or a doctype, CRLF and a byte order mark
survive, a second insertion changes no byte, a non-UTF-8 file raises, and every verdict of
classify is reached. Does not prove: anything about git or the command line.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts" / "docs"))

import license_header_core as core  # noqa: E402

DATA_FILE = REPO / "scripts" / "docs" / "license-header.json"
LICENCE_ID = "Example-1.0"
OTHER_ID = "Other-2.0"


def fixture_config() -> core.Config:
    """Purpose: a configuration built in memory, independent of the real data file (R21)."""
    return core.Config(
        holder="Example Holder",
        kinds={
            "hash": {"prefix": "# "},
            "html": {"open": "<!--", "close": "-->"},
            "slash": {"prefix": "// "},
            "block": {"open": "/*", "prefix": " * ", "close": " */"},
            "dashdash": {"prefix": "-- "},
            "jinja": {"open": "{#", "close": "#}"},
            "percent": {"prefix": "%% "},
            "rem": {"prefix": "REM "},
        },
        by_extension={".py": "hash", ".ps1": "hash", ".md": "html", ".html": "html", ".js": "slash",
                      ".css": "block", ".sql": "dashdash", ".j2": "jinja", ".mmd": "percent", ".bat": "rem"},
        by_name={"Dockerfile": "hash", "pre-commit": "hash"},
        glob_table=["**/*.json", "**/*.png"],
        excluded=["LICENSE"],
        third_party=[{"glob": "vendor/**", "identifier": "MIT", "reason": "vendored"}],
        authors={},
        git_timeout_s=30,
        history_timeout_s=120,
        test_timeout_s=300,
        header_scan_lines=20,
    )


def header_for(kind: str, config: core.Config) -> str:
    """Purpose: the standard fictitious header of a kind."""
    return core.build_header(config, kind, LICENCE_ID, 2026, "Jane Wick", "2026-01-15")


class TestLoadConfig(unittest.TestCase):
    """The data file is read into a frozen configuration, and its defects are named."""

    def test_load_config_reads_every_table(self):
        config = core.load_config(DATA_FILE)
        raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        self.assertEqual(config.holder, raw["holder"]["value"])
        self.assertEqual(config.kinds, raw["kinds"]["value"])
        self.assertEqual(config.by_extension, raw["by_extension"]["value"])
        self.assertEqual(config.by_name, raw["by_name"]["value"])
        self.assertEqual(config.glob_table, raw["glob_table"]["value"])
        self.assertEqual(config.excluded, raw["excluded"]["value"])
        self.assertEqual(config.third_party, raw["third_party"]["value"])
        self.assertEqual(config.authors, raw["authors"]["value"])
        self.assertEqual(config.git_timeout_s, raw["git_timeout_s"]["value"])
        self.assertEqual(config.history_timeout_s, raw["history_timeout_s"]["value"])
        self.assertEqual(config.test_timeout_s, raw["test_timeout_s"]["value"])
        self.assertEqual(config.header_scan_lines, raw["header_scan_lines"]["value"])
        for kind in ("hash", "html", "slash", "block", "dashdash", "jinja", "percent", "rem"):
            self.assertIn(kind, config.kinds)

    def test_every_value_of_the_data_file_has_provenance(self):
        raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        for key, entry in raw.items():
            self.assertTrue(str(entry.get("provenance", "")).strip(), f"{key} has no provenance (R4)")

    def test_missing_key_names_key_and_file(self):
        raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        del raw["holder"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lh.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaises(core.ConfigError) as ctx:
                core.load_config(path)
        self.assertIn("holder", str(ctx.exception))
        self.assertIn("lh.json", str(ctx.exception))

    def test_value_without_provenance_is_refused(self):
        raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        raw["holder"] = "Example Holder"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lh.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaises(core.ConfigError) as ctx:
                core.load_config(path)
        self.assertIn("holder", str(ctx.exception))

    def test_unreadable_or_non_json_file_is_a_config_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lh.json"
            path.write_text("not json", encoding="utf-8")
            with self.assertRaises(core.ConfigError):
                core.load_config(path)
            with self.assertRaises(core.ConfigError):
                core.load_config(Path(tmp) / "absent.json")


class TestBuildAndParse(unittest.TestCase):
    """The header text of each kind, and the way it is read back."""

    def setUp(self):
        self.config = fixture_config()

    def test_build_header_hash_kind_has_four_prefixed_lines(self):
        lines = header_for("hash", self.config).split("\n")
        self.assertEqual(len(lines), 4)
        for line in lines:
            self.assertTrue(line.startswith("# "), line)
        self.assertEqual(lines[0], f"# SPDX-License-Identifier: {LICENCE_ID}")
        self.assertEqual(lines[1], "# SPDX-FileCopyrightText: 2026 Example Holder")
        self.assertEqual(lines[2], "# SPDX-FileContributor: Jane Wick")
        self.assertEqual(lines[3], "# Created: 2026-01-15")

    def test_build_header_html_kind_is_one_comment(self):
        lines = header_for("html", self.config).split("\n")
        self.assertEqual(lines[0], "<!--")
        self.assertEqual(lines[-1], "-->")
        self.assertEqual(len(lines), 6)
        self.assertEqual(lines[1], f"SPDX-License-Identifier: {LICENCE_ID}")

    def test_build_header_block_kind_closes_the_comment(self):
        lines = header_for("block", self.config).split("\n")
        self.assertEqual(lines[0], "/*")
        self.assertEqual(lines[-1], " */")
        for line in lines[1:-1]:
            self.assertTrue(line.startswith(" * "), line)

    def test_build_header_unknown_kind_raises(self):
        with self.assertRaises(core.ConfigError):
            core.build_header(self.config, "nope", LICENCE_ID, 2026, "Jane Wick", "2026-01-15")

    def test_parse_header_round_trips_every_kind(self):
        for kind in self.config.kinds:
            text = header_for(kind, self.config) + "\nbody\n"
            parsed = core.parse_header(text, kind, self.config)
            self.assertIsNotNone(parsed, kind)
            self.assertEqual(parsed.licence_id, LICENCE_ID, kind)
            self.assertEqual(parsed.holder_line, "2026 Example Holder", kind)
            self.assertEqual(parsed.author, "Jane Wick", kind)
            self.assertEqual(parsed.created, "2026-01-15", kind)
            self.assertTrue(text[parsed.start:parsed.end].count("SPDX-License-Identifier") == 1, kind)

    def test_parse_header_returns_none_without_spdx_line(self):
        self.assertIsNone(core.parse_header("print('x')\n", "hash", self.config))

    def test_parse_header_ignores_the_identifier_outside_the_scan_window(self):
        text = "\n" * 30 + "# SPDX-License-Identifier: Example-1.0\n"
        self.assertIsNone(core.parse_header(text, "hash", self.config))

    def test_parse_header_ignores_an_identifier_that_is_not_in_a_comment_of_the_kind(self):
        text = "SPDX-License-Identifier: Example-1.0 is how a file says it\n"
        self.assertIsNone(core.parse_header(text, "hash", self.config))

    def test_parse_header_reads_a_crlf_text(self):
        text = header_for("hash", self.config).replace("\n", "\r\n") + "\r\nbody\r\n"
        parsed = core.parse_header(text, "hash", self.config)
        self.assertEqual(parsed.created, "2026-01-15")
        self.assertNotIn("\r", text[parsed.start:parsed.end].replace("\r\n", "\n"))


class TestInsertion(unittest.TestCase):
    """Where a header goes, and what insertion keeps."""

    def setUp(self):
        self.config = fixture_config()

    def insert(self, text: str, kind: str, raw: bool = False) -> str:
        data = text if raw else text.encode("utf-8")
        return core.insert_header(data, kind, header_for(kind, self.config), self.config).decode("utf-8")

    def test_insert_after_shebang(self):
        out = self.insert("#!/usr/bin/env python3\nprint(1)\n", "hash")
        self.assertTrue(out.startswith("#!/usr/bin/env python3\n# SPDX-License-Identifier:"))
        self.assertTrue(out.endswith("# Created: 2026-01-15\n\nprint(1)\n"))

    def test_insert_after_powershell_requires(self):
        out = self.insert("#Requires -Version 5.1\n<#\n.SYNOPSIS\n#>\n", "hash")
        self.assertTrue(out.startswith("#Requires -Version 5.1\n# SPDX-License-Identifier:"))
        self.assertIn("# Created: 2026-01-15\n\n<#", out)

    def test_insert_after_python_encoding_cookie(self):
        out = self.insert("#!/usr/bin/python\n# -*- coding: utf-8 -*-\nx = 1\n", "hash")
        self.assertTrue(out.startswith("#!/usr/bin/python\n# -*- coding: utf-8 -*-\n# SPDX-License-Identifier:"))

    def test_insert_after_dockerfile_parser_directive(self):
        out = self.insert("# syntax=docker/dockerfile:1\nFROM scratch\n", "hash")
        self.assertTrue(out.startswith("# syntax=docker/dockerfile:1\n# SPDX-License-Identifier:"))

    def test_insert_after_yaml_frontmatter_as_html_comment(self):
        out = self.insert("---\nname: demo\n---\n# Title\n", "html")
        self.assertTrue(out.startswith("---\nname: demo\n---\n<!--\nSPDX-License-Identifier:"))
        self.assertTrue(out.endswith("-->\n\n# Title\n"))

    def test_insert_after_the_title_of_a_markdown_file_with_no_front_matter(self):
        # A command with no front matter takes its first line as its description (Issue 143): the header goes below the title.
        out = self.insert("# Concise mode\n\nBody text.\n", "html")
        self.assertTrue(out.startswith("# Concise mode\n<!--\nSPDX-License-Identifier:"), out[:60])
        self.assertTrue(out.endswith("-->\n\nBody text.\n"))
        self.assertEqual(core.insert_header(out.encode("utf-8"), "html", header_for("html", self.config), self.config), out.encode("utf-8"))
        self.assertEqual(core.classify("docs/a.md", out.encode("utf-8"), self.config, LICENCE_ID), "ok")

    def test_a_header_at_the_top_is_still_found_when_a_title_follows_it(self):
        text = header_for("html", self.config) + "\n\n# Title\n"
        self.assertEqual(core.classify("docs/a.md", text.encode("utf-8"), self.config, LICENCE_ID), "ok")

    def test_a_markdown_file_that_does_not_start_with_a_title_gets_the_header_at_the_top(self):
        out = self.insert("Plain text first.\n", "html")
        self.assertTrue(out.startswith("<!--\nSPDX-License-Identifier:"))

    def test_insert_after_doctype(self):
        out = self.insert("<!DOCTYPE html>\n<html></html>\n", "html")
        self.assertTrue(out.startswith("<!DOCTYPE html>\n<!--\nSPDX-License-Identifier:"))

    def test_insert_at_top_when_nothing_leads(self):
        out = self.insert("print(1)\n", "hash")
        self.assertTrue(out.startswith("# SPDX-License-Identifier:"))
        self.assertTrue(out.endswith("print(1)\n"))

    def test_insert_into_a_file_without_a_final_newline_after_a_shebang(self):
        out = self.insert("#!/bin/sh", "hash")
        self.assertTrue(out.startswith("#!/bin/sh\n# SPDX-License-Identifier:"))

    def test_insert_into_an_empty_file(self):
        out = self.insert("", "hash")
        self.assertTrue(out.endswith("# Created: 2026-01-15\n"))

    def test_existing_blank_line_is_not_doubled(self):
        out = self.insert("#!/bin/sh\n\necho hi\n", "hash")
        self.assertNotIn("\n\n\n", out)

    def test_crlf_file_stays_crlf(self):
        out = self.insert("#!/bin/sh\r\necho hi\r\n", "hash")
        self.assertNotRegex(out, r"(?<!\r)\n")
        self.assertIn("# Created: 2026-01-15\r\n\r\necho hi\r\n", out)

    def test_bom_stays_first(self):
        data = b"\xef\xbb\xbfprint(1)\n"
        out = core.insert_header(data, "hash", header_for("hash", self.config), self.config)
        self.assertTrue(out.startswith(b"\xef\xbb\xbf# SPDX-License-Identifier:"))
        self.assertEqual(out.count(b"\xef\xbb\xbf"), 1)

    def test_second_insert_is_byte_identical(self):
        for kind, text in (("hash", "#!/bin/sh\necho hi\n"), ("html", "---\na: b\n---\ntext\n"), ("block", "a{}\n")):
            once = core.insert_header(text.encode("utf-8"), kind, header_for(kind, self.config), self.config)
            twice = core.insert_header(once, kind, header_for(kind, self.config), self.config)
            self.assertEqual(once, twice, kind)

    def test_a_long_front_matter_keeps_the_header_found_and_the_insert_idempotent(self):
        front = "---\n" + "".join(f"key{i}: value{i}\n" for i in range(30)) + "---\n"
        text = front + "# Title\n"
        once = core.insert_header(text.encode("utf-8"), "html", header_for("html", self.config), self.config)
        self.assertIsNotNone(core.parse_header(once.decode("utf-8"), "html", self.config),
                             "a header after a front matter longer than the scan window is not found")
        self.assertEqual(core.classify("docs/a.md", once, self.config, LICENCE_ID), "ok")
        self.assertEqual(core.insert_header(once, "html", header_for("html", self.config), self.config), once)

    def test_a_header_just_below_a_long_shebang_block_is_still_found(self):
        lines = "#!/bin/sh\n" + "".join(f"#Requires -Module m{i}\n" for i in range(3))
        out = self.insert(lines + "echo hi\n", "hash")
        self.assertIsNotNone(core.parse_header(out, "hash", self.config))

    def test_non_utf8_raises(self):
        with self.assertRaises(core.NotUtf8Error):
            core.insert_header(b"\xff\xfe\x00 not utf-8 \x80", "hash", header_for("hash", self.config), self.config)

    def test_body_bytes_are_untouched(self):
        body = "x = 'é'\n\ty = 2   \n"
        out = self.insert(body, "hash")
        self.assertTrue(out.endswith(body))


class TestRefresh(unittest.TestCase):
    """A refresh rewrites the header in place and nothing else."""

    def setUp(self):
        self.config = fixture_config()

    def test_refresh_keeps_position_and_body(self):
        text = "#!/bin/sh\n" + header_for("hash", self.config) + "\n\necho hi\n"
        new_header = core.build_header(self.config, "hash", "Example-2.0", 2026, "Jane Wick", "2026-01-15")
        out = core.refresh_header(text.encode("utf-8"), "hash", new_header, self.config).decode("utf-8")
        self.assertTrue(out.startswith("#!/bin/sh\n# SPDX-License-Identifier: Example-2.0\n"))
        self.assertTrue(out.endswith("\n\necho hi\n"))
        self.assertEqual(out.count("SPDX-License-Identifier"), 1)

    def test_refresh_without_a_header_changes_nothing(self):
        data = b"print(1)\n"
        self.assertEqual(core.refresh_header(data, "hash", header_for("hash", self.config), self.config), data)

    def test_refresh_keeps_crlf_and_html_markers(self):
        text = (header_for("html", self.config) + "\n\n# Title\n").replace("\n", "\r\n")
        new_header = core.build_header(self.config, "html", "Example-2.0", 2026, "Jane Wick", "2026-01-15")
        out = core.refresh_header(text.encode("utf-8"), "html", new_header, self.config).decode("utf-8")
        self.assertNotRegex(out, r"(?<!\r)\n")
        self.assertTrue(out.startswith("<!--\r\nSPDX-License-Identifier: Example-2.0\r\n"))
        self.assertEqual(out.count("<!--"), 1)


class TestKindFor(unittest.TestCase):
    """The comment kind comes from the base name first, then the extension."""

    def setUp(self):
        self.config = fixture_config()

    def test_kind_for_uses_name_before_extension(self):
        self.assertEqual(core.kind_for(".claude/hooks/git/pre-commit", self.config), "hash")
        self.assertEqual(core.kind_for("a/b/Dockerfile", self.config), "hash")
        self.assertEqual(core.kind_for("a/b/SCRIPT.PY", self.config), "hash")
        self.assertIsNone(core.kind_for("a/b/data.xyz", self.config))
        self.assertIsNone(core.kind_for("a/b/noextension", self.config))


class TestClassify(unittest.TestCase):
    """Every verdict, in the documented order."""

    def setUp(self):
        self.config = fixture_config()

    def classify(self, rel: str, text, licence_id: str = LICENCE_ID) -> str:
        data = text.encode("utf-8") if isinstance(text, str) else text
        return core.classify(rel, data, self.config, licence_id)

    def test_license_file_is_excluded(self):
        self.assertEqual(self.classify("LICENSE", "text"), "excluded")

    def test_json_is_table(self):
        self.assertEqual(self.classify("a/b/data.json", "{}"), "table")
        self.assertEqual(self.classify("data.json", "{}"), "table")

    def test_listed_third_party_passes_with_its_own_id(self):
        text = "# SPDX-License-Identifier: MIT\nprint(1)\n"
        self.assertEqual(self.classify("vendor/lib/a.py", text), "third_party")

    def test_listed_third_party_with_a_different_id_is_foreign(self):
        text = "# SPDX-License-Identifier: GPL-3.0-only\nprint(1)\n"
        self.assertEqual(self.classify("vendor/lib/a.py", text), "foreign")

    def test_other_licence_unlisted_is_foreign(self):
        text = f"# SPDX-License-Identifier: {OTHER_ID}\nprint(1)\n"
        self.assertEqual(self.classify("src/a.py", text), "foreign")

    def test_unknown_extension_is_unsupported(self):
        self.assertEqual(self.classify("src/a.xyz", "text"), "unsupported")

    def test_headerless_py_is_missing(self):
        self.assertEqual(self.classify("src/a.py", "print(1)\n"), "missing")

    def test_py_with_our_header_is_ok(self):
        text = header_for("hash", self.config) + "\n\nprint(1)\n"
        self.assertEqual(self.classify("src/a.py", text), "ok")

    def test_header_with_old_id_is_foreign(self):
        text = header_for("hash", self.config) + "\n\nprint(1)\n"
        self.assertEqual(self.classify("src/a.py", text, licence_id="Example-2.0"), "foreign")

    def test_non_utf8_data_is_not_utf8(self):
        self.assertEqual(self.classify("src/a.py", b"\xff\xfe\x80"), "not_utf8")

    def test_a_file_with_no_data_is_left_out(self):
        self.assertEqual(core.classify("src/gone.py", None, self.config, LICENCE_ID), "excluded")

    def test_glob_matching_uses_forward_slashes_and_double_star(self):
        self.assertTrue(core.glob_match("a/b/c.json", "**/*.json"))
        self.assertTrue(core.glob_match("c.json", "**/*.json"))
        self.assertFalse(core.glob_match("a/b/c.jsonl", "**/*.json"))
        self.assertTrue(core.glob_match("vendor/x/y.py", "vendor/**"))
        self.assertFalse(core.glob_match("vendors/x.py", "vendor/**"))


if __name__ == "__main__":
    unittest.main()
